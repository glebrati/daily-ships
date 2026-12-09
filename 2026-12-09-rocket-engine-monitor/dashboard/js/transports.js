// transports.js : byte sources for the single decoder.
//
// Every transport delivers raw device bytes (Uint8Array chunks) through
// onBytes, so Web Serial, the bridge and file replay share one Deframer.
//   SerialTransport  Web Serial API (Chromium) to the board USB CDC
//   BridgeTransport  local bridge: Server Sent Events in, POST /cmd out
//   ReplayTransport  a .rems capture played in the browser (read only)
import { indexCapture } from './icd.js';

export class SerialTransport {
  static supported() {
    return typeof navigator !== 'undefined' && 'serial' in navigator;
  }

  constructor(baudRate = 921600) {
    this.kind = 'serial';
    this.label = 'WEB SERIAL';
    this.readOnly = false;
    this.baudRate = baudRate;
    this.port = null;
    this.reader = null;
    this.closing = false;
  }

  async connect(onBytes, onStatus) {
    this.port = await navigator.serial.requestPort();
    await this.port.open({ baudRate: this.baudRate, bufferSize: 65536 });
    const pi = this.port.getInfo ? this.port.getInfo() : {};
    const id = pi.usbVendorId ? `USB ${pi.usbVendorId.toString(16)}:${(pi.usbProductId ?? 0).toString(16)}` : 'serial port';
    this.detail = `${id}, ${this.baudRate} baud`;
    onStatus({ state: 'connected', detail: this.detail });
    this._loop(onBytes, onStatus);
  }

  async _loop(onBytes, onStatus) {
    while (this.port && this.port.readable && !this.closing) {
      this.reader = this.port.readable.getReader();
      try {
        for (;;) {
          const { value, done } = await this.reader.read();
          if (done) break;
          if (value && value.length) onBytes(value);
        }
      } catch (e) {
        onStatus({ state: 'error', detail: 'serial read error: ' + e.message });
      } finally {
        this.reader.releaseLock();
        this.reader = null;
      }
    }
    if (!this.closing) onStatus({ state: 'disconnected', detail: 'serial port closed' });
  }

  async write(bytes) {
    if (!this.port || !this.port.writable) throw new Error('serial port not open');
    const w = this.port.writable.getWriter();
    try {
      await w.write(bytes);
    } finally {
      w.releaseLock();
    }
  }

  async disconnect() {
    this.closing = true;
    try {
      if (this.reader) await this.reader.cancel();
      if (this.port) await this.port.close();
    } catch {
      /* already closed */
    }
    this.port = null;
  }
}

function b64ToBytes(s) {
  const bin = atob(s);
  const out = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

export class BridgeTransport {
  /** @returns {Promise<object|null>} bridge status JSON, or null if no bridge */
  static async probe(base = '') {
    if (typeof location === 'undefined' || !location.protocol.startsWith('http')) return null;
    try {
      const r = await fetch(base + '/status', { cache: 'no-store' });
      if (!r.ok) return null;
      const j = await r.json();
      return j && j.bridge === 'rems-bridge' ? j : null;
    } catch {
      return null;
    }
  }

  constructor(base = '', status = null) {
    this.kind = 'bridge';
    this.label = 'BRIDGE';
    this.base = base;
    this.es = null;
    this.status = status;
    this.readOnly = status ? !!status.source?.read_only : false;
  }

  async connect(onBytes, onStatus) {
    this.es = new EventSource(this.base + '/events');
    this.es.addEventListener('data', (e) => onBytes(b64ToBytes(e.data)));
    this.es.addEventListener('status', (e) => {
      const st = JSON.parse(e.data);
      this.status = st;
      this.readOnly = !!st.source?.read_only;
      onStatus({
        state: 'connected', detail: `${st.source.kind.toUpperCase()} ${st.source.detail}`,
        bridge: st,
      });
    });
    this.es.onerror = () => onStatus({ state: 'reconnecting', detail: 'bridge connection lost, retrying' });
  }

  async write(bytes) {
    const r = await fetch(this.base + '/cmd', {
      method: 'POST', body: bytes, headers: { 'Content-Type': 'application/octet-stream', 'X-REMS-Client': 'dashboard' },
    });
    if (!r.ok) {
      let msg = r.statusText;
      try {
        msg = (await r.json()).error || msg;
      } catch {
        /* keep status text */
      }
      throw new Error(`bridge refused command: ${msg}`);
    }
  }

  async disconnect() {
    if (this.es) this.es.close();
    this.es = null;
  }
}

/**
 * Replays a capture paced by device time. Feeds raw bytes, frame by frame,
 * so the replay goes through the same Deframer as live data.
 */
export class ReplayTransport {
  constructor(bytes, name = 'capture.rems') {
    this.kind = 'replay';
    this.label = 'REPLAY';
    this.readOnly = true;
    this.bytes = bytes instanceof Uint8Array ? bytes : new Uint8Array(bytes);
    this.name = name;
    this.detail = name;
    this.idx = indexCapture(this.bytes);
    this.pos = 0; // next frame index
    this.speed = 1;
    this.playing = false;
    this.timer = null;
    this.clockMs = 0; // device ms since the first frame
    this.t0 = this.idx.count ? this.idx.tMs[0] : 0;
    this.durationMs = this.idx.count ? this.idx.tMs[this.idx.count - 1] - this.t0 : 0;
    this.onBytes = null;
    this.onStatus = null;
    this.onProgress = null;
  }

  async connect(onBytes, onStatus) {
    this.onBytes = onBytes;
    this.onStatus = onStatus;
    onStatus({ state: 'connected', detail: `${this.name}, ${(this.durationMs / 1000).toFixed(1)} s, ${this.idx.count} frames` });
  }

  _feedUntil(devMs) {
    const { starts, ends, tMs, count } = this.idx;
    if (this.pos >= count) return;
    let j = this.pos;
    while (j < count && tMs[j] - this.t0 <= devMs) j++;
    if (j > this.pos) {
      this.onBytes(this.bytes.subarray(starts[this.pos], ends[j - 1]));
      this.pos = j;
    }
  }

  _tick() {
    const now = performance.now();
    const dt = Math.min(250, now - this.lastWall);
    this.lastWall = now;
    this.clockMs += dt * this.speed;
    this._feedUntil(this.clockMs);
    this.onProgress?.(this);
    if (this.pos >= this.idx.count) {
      this.pause();
      this.ended = true;
      this.onStatus?.({ state: 'ended', detail: `${this.name} finished` });
    }
  }

  play() {
    if (this.playing) return;
    if (this.pos >= this.idx.count) return;
    this.playing = true;
    this.ended = false;
    this.lastWall = performance.now();
    this.timer = setInterval(() => this._tick(), 20);
    this.onProgress?.(this);
  }

  pause() {
    this.playing = false;
    if (this.timer) clearInterval(this.timer);
    this.timer = null;
    this.onProgress?.(this);
  }

  setSpeed(x) {
    this.speed = x;
    this.onProgress?.(this);
  }

  /** Feed everything up to device time sec (from the start) at once. */
  runTo(sec) {
    this.clockMs = Math.max(this.clockMs, sec * 1000);
    this._feedUntil(this.clockMs);
    this.lastWall = performance.now();
    this.onProgress?.(this);
  }

  get progress() {
    return this.durationMs ? Math.min(1, this.clockMs / this.durationMs) : 0;
  }

  async write() {
    throw new Error('replay is read only');
  }

  async disconnect() {
    this.pause();
  }
}
