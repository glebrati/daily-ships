// link.js : one transport, one deframer, one store, host commands with ACK
// correlation. Commands are limited to the ICD host command set (icd.CMD).
import * as icd from './icd.js';

export const ACK_TIMEOUT_MS = 1500;

/** Operator wording for a rejecting ACK status (ICD section 3, ACK). */
export const ACK_REASON = Object.freeze({
  [icd.ACK_STATUS.BAD_LEN]: 'payload length does not match the command',
  [icd.ACK_STATUS.BAD_ARG]: 'argument out of range',
  [icd.ACK_STATUS.BAD_STATE]: 'not accepted in the current mode',
  [icd.ACK_STATUS.BUSY]: 'device busy',
  [icd.ACK_STATUS.UNKNOWN]: 'unknown command id',
});

export class Link {
  /** @param {import('./store.js').TelemetryStore} store */
  constructor(store) {
    this.store = store;
    this.deframer = new icd.Deframer();
    this.encoder = new icd.CommandEncoder(0);
    this.transport = null;
    this.state = 'idle';
    this.detail = 'not connected';
    this.bridge = null;
    this.pending = new Map();
    this.history = [];
    this.listeners = new Set();
    this.capture = null; // browser side capture (chunks) for live links
    this.captureBytes = 0;
    store.on('ack', (f, devMs, hostMs) => this._onAck(f, hostMs));
  }

  onChange(fn) {
    this.listeners.add(fn);
  }

  _changed() {
    for (const fn of this.listeners) fn(this);
  }

  get connected() {
    return this.transport !== null && (this.state === 'connected' || this.state === 'ended');
  }

  get canCommand() {
    return this.transport !== null && !this.transport.readOnly && this.state === 'connected';
  }

  async connect(transport) {
    await this.disconnect();
    this.store.reset();
    this.deframer = new icd.Deframer();
    this.pending.clear();
    this.history = [];
    this.transport = transport;
    this.state = 'connecting';
    this.detail = transport.label;
    this.capture = transport.kind === 'replay' ? null : [];
    this.captureBytes = 0;
    this._changed();
    try {
      await transport.connect((b) => this.ingest(b), (st) => this._status(st));
    } catch (e) {
      this.transport = null;
      this.state = 'error';
      this.detail = e.message || String(e);
      this.store.hostEvent(1, 'LINK', `${transport.label} connect failed: ${this.detail}`);
      this._changed();
      throw e;
    }
  }

  _status(st) {
    const was = this.state;
    this.state = st.state;
    this.detail = st.detail || this.detail;
    if (st.bridge) this.bridge = st.bridge;
    if (was !== st.state) {
      const sev = st.state === 'connected' || st.state === 'ended' ? 0 : 1;
      this.store.hostEvent(sev, 'LINK', `${this.transport?.label ?? 'link'} ${st.state}: ${this.detail}`);
    }
    this._changed();
  }

  async disconnect() {
    if (!this.transport) return;
    const t = this.transport;
    this.transport = null;
    try {
      await t.disconnect();
    } finally {
      for (const p of this.pending.values()) clearTimeout(p.timer);
      this.pending.clear();
      this.state = 'idle';
      this.detail = 'not connected';
      this.bridge = null;
      this.store.hostEvent(0, 'LINK', `${t.label} disconnected`);
      this._changed();
    }
  }

  ingest(bytes) {
    if (this.capture) {
      this.capture.push(bytes.slice());
      this.captureBytes += bytes.length;
    }
    const now = Date.now();
    const before = this.deframer.errors;
    this.deframer.push(bytes, (pkt) => this.store.ingest(pkt, now));
    const errs = this.deframer.errors - before;
    if (errs > 0) {
      const s = this.deframer.stats;
      this.store.hostEvent(1, 'RX ERROR', `${errs} bad frame(s) dropped (total CRC ${s.crc}, COBS ${s.cobs}, length ${s.length}, overflow ${s.overflow})`, now);
    }
  }

  /** Raw bytes received in this session (live links only). */
  captureBlob() {
    return this.capture ? new Blob(this.capture, { type: 'application/octet-stream' }) : null;
  }

  /**
   * Send one ICD host command. Resolves with {status, statusName, rttMs}
   * when the ACK arrives, or statusName 'TIMEOUT'.
   */
  send(cmdId, args = {}, text = '') {
    if (!this.canCommand) {
      const why = this.transport?.readOnly ? 'source is read only (replay)' : 'no command link';
      return Promise.reject(new Error(why));
    }
    if (this.store.tlm && this.store.tlm.mode === icd.MODE.SAFE && !icd.SAFE_ALLOWED.includes(cmdId)) {
      return Promise.reject(new Error('not accepted in SAFE mode'));
    }
    const { seq, wire } = this.encoder.build(cmdId, args);
    const name = icd.CMD_NAME[cmdId];
    const entry = { seq, cmdId, name, text, sentMs: Date.now(), status: null, statusName: 'PENDING', rttMs: null };
    this.history.unshift(entry);
    if (this.history.length > 200) this.history.pop();
    this.store.hostEvent(0, 'CMD', `${name}${text ? ' ' + text : ''} sent, seq ${seq}`);
    return new Promise((resolve) => {
      const timer = setTimeout(() => {
        this.pending.delete(seq);
        entry.statusName = 'TIMEOUT';
        this.store.hostEvent(1, 'CMD', `${name} seq ${seq}: no ACK within ${ACK_TIMEOUT_MS} ms`);
        this._changed();
        resolve(entry);
      }, ACK_TIMEOUT_MS);
      this.pending.set(seq, { entry, resolve, timer });
      this._changed();
      this.transport.write(wire).catch((e) => {
        clearTimeout(timer);
        this.pending.delete(seq);
        entry.statusName = 'NOT SENT';
        this.store.hostEvent(1, 'CMD', `${name} not sent: ${e.message}`);
        this._changed();
        resolve(entry);
      });
    });
  }

  _onAck(f, hostMs) {
    const p = this.pending.get(f.cmd_seq);
    const statusName = icd.ACK_STATUS_NAME[f.status] ?? 'STATUS ' + f.status;
    if (!p || p.entry.cmdId !== f.cmd_id) {
      // an ACK that answers nothing pending: late (after TIMEOUT), from another host, or garbled
      const what = icd.CMD_NAME[f.cmd_id] ?? '0x' + icd.hex(f.cmd_id, 2);
      if (this.transport?.kind === 'replay') {
        // a replay sends nothing, so every ACK in it answered a command of the recorded session
        this.store.hostEvent(0, 'ACK', `Recorded ACK for ${what} seq ${f.cmd_seq}: ${statusName}`, hostMs);
        return;
      }
      this.store.hostEvent(1, 'ACK', `Unmatched ACK for ${what} seq ${f.cmd_seq}: ${statusName}`, hostMs);
      return;
    }
    clearTimeout(p.timer);
    this.pending.delete(f.cmd_seq);
    const e = p.entry;
    e.status = f.status;
    e.statusName = statusName;
    e.rttMs = hostMs - e.sentMs;
    const text = f.status === icd.ACK_STATUS.OK
      ? `${e.name} seq ${e.seq}: OK (${e.rttMs} ms)`
      : `${e.name} seq ${e.seq} rejected by the device: ${statusName}${ACK_REASON[f.status] ? ', ' + ACK_REASON[f.status] : ''} (${e.rttMs} ms)`;
    this.store.hostEvent(f.status === 0 ? 0 : 1, 'ACK', text, hostMs);
    this._changed();
    p.resolve(e);
  }
}
