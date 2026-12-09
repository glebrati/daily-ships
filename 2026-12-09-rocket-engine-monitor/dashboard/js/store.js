// store.js : telemetry state of one link session.
//
// Pure module (no DOM). Fed with decoded packets from the Deframer, it keeps
// the latest snapshot of every message type, ring buffers for the strip
// charts (raw 100 Hz samples and 100 ms min/max buckets), the event log, the
// alarm history (derived from TLM mask edges so it always agrees with what
// is displayed) and per fault statistics.
import * as icd from './icd.js';

const NCH = icd.CH_COUNT;

/** Time ordered ring of samples, NCH values per sample. */
export class SampleRing {
  constructor(capacity) {
    this.cap = capacity;
    this.t = new Float64Array(capacity);
    this.v = new Float32Array(capacity * NCH);
    this.head = 0;
    this.count = 0;
  }

  clear() {
    this.head = 0;
    this.count = 0;
  }

  /** Physical index of logical sample i (0 = oldest). */
  phys(i) {
    return (this.head - this.count + i + this.cap) % this.cap;
  }

  push(t) {
    const p = this.head;
    this.t[p] = t;
    this.head = (this.head + 1) % this.cap;
    if (this.count < this.cap) this.count++;
    return p;
  }

  /** Logical index of the first sample with time >= t (count if none). */
  lowerBound(t) {
    let lo = 0;
    let hi = this.count;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (this.t[this.phys(mid)] < t) lo = mid + 1;
      else hi = mid;
    }
    return lo;
  }

  lastTime() {
    return this.count ? this.t[this.phys(this.count - 1)] : NaN;
  }
}

/** Min/max bucket ring (one bucket per bucketMs of device time). */
export class BucketRing {
  constructor(capacity, bucketMs) {
    this.bucketMs = bucketMs;
    this.cap = capacity;
    this.t = new Float64Array(capacity); // bucket centre, seconds
    this.min = new Float32Array(capacity * NCH);
    this.max = new Float32Array(capacity * NCH);
    this.first = new Float32Array(capacity * NCH);
    this.last = new Float32Array(capacity * NCH);
    this.head = 0;
    this.count = 0;
    this.cur = -1;
    this.curP = -1;
  }

  clear() {
    this.head = 0;
    this.count = 0;
    this.cur = -1;
  }

  phys(i) {
    return (this.head - this.count + i + this.cap) % this.cap;
  }

  lowerBound(t) {
    let lo = 0;
    let hi = this.count;
    while (lo < hi) {
      const mid = (lo + hi) >> 1;
      if (this.t[this.phys(mid)] < t) lo = mid + 1;
      else hi = mid;
    }
    return lo;
  }

  add(tMs, values) {
    const b = Math.floor(tMs / this.bucketMs);
    if (b !== this.cur) {
      this.cur = b;
      const p = this.head;
      this.head = (this.head + 1) % this.cap;
      if (this.count < this.cap) this.count++;
      this.curP = p;
      this.t[p] = ((b + 0.5) * this.bucketMs) / 1000;
      this.min.fill(NaN, p * NCH, p * NCH + NCH);
      this.max.fill(NaN, p * NCH, p * NCH + NCH);
      this.first.fill(NaN, p * NCH, p * NCH + NCH);
      this.last.fill(NaN, p * NCH, p * NCH + NCH);
    }
    const o = this.curP * NCH;
    for (let ch = 0; ch < NCH; ch++) {
      const x = values[ch];
      if (Number.isNaN(x)) continue;
      const i = o + ch;
      if (Number.isNaN(this.first[i])) this.first[i] = x;
      if (Number.isNaN(this.min[i]) || x < this.min[i]) this.min[i] = x;
      if (Number.isNaN(this.max[i]) || x > this.max[i]) this.max[i] = x;
      this.last[i] = x;
    }
  }
}

const SEV = { INFO: 0, CAUTION: 1, WARNING: 2 };

export class TelemetryStore {
  constructor({ seconds = 600, bucketMs = 100, maxEvents = 20000, maxAlarms = 3000 } = {}) {
    this.seconds = seconds;
    this.raw = new SampleRing(seconds * 100 + 500);
    this.buckets = new BucketRing(Math.ceil((seconds * 1000) / bucketMs) + 50, bucketMs);
    this.maxEvents = maxEvents;
    this.maxAlarms = maxAlarms;
    this.listeners = new Map();
    this._vals = new Float32Array(NCH);
    this.reset();
  }

  reset() {
    this.raw.clear();
    this.buckets.clear();
    this.info = null;
    this.health = null;
    this.healthDevMs = null;
    this.config = icd.DEFAULT_CONFIG.map((c) => ({ ...c }));
    this.configFromDevice = new Array(NCH).fill(false);
    this.tlm = null;
    this.tlmDevMs = null;
    this.tlmHostMs = null;
    this.lastPacketHostMs = null;
    this.counts = {};
    this.packets = 0;
    this.lastSeq = null;
    this.seqLost = 0;
    this.rawLast = null;
    this.timeOffset = 0;
    this.devMs = null;
    this.firstDevMs = null;
    this.events = [];
    this.eventSeq = 0;
    this.alarms = [];
    this.openAlarms = new Map();
    this.faultStats = Array.from({ length: icd.FAULT_COUNT }, () => ({ count: 0, lastSetMs: null, lastClrMs: null }));
    this.faultSeen = 0;
    this.lastAckDevMs = null;
    this.version = 0;
  }

  on(name, fn) {
    if (!this.listeners.has(name)) this.listeners.set(name, new Set());
    this.listeners.get(name).add(fn);
    return () => this.listeners.get(name).delete(fn);
  }

  emit(name, ...args) {
    const s = this.listeners.get(name);
    if (s) for (const fn of s) fn(...args);
  }

  get labels() {
    return this.config.map((c, i) => c.name || icd.CH_LABEL[i]);
  }

  label(ch) {
    return this.config[ch]?.name || icd.CH_LABEL[ch] || 'CH' + ch;
  }

  unit(ch) {
    return this.config[ch]?.unit ?? icd.DEFAULT_CONFIG[ch].unit;
  }

  /** Mission elapsed time in ms of device time since the first packet. */
  metMs() {
    return this.devMs === null ? null : this.devMs - this.firstDevMs;
  }

  /** TLM packets per second of device time over the last second. */
  tlmRate() {
    const r = this.raw;
    if (r.count < 2) return 0;
    const tEnd = r.lastTime();
    const i = r.lowerBound(tEnd - 1.0);
    const n = r.count - i;
    const span = tEnd - r.t[r.phys(i)];
    return span > 0 ? (n - 1) / span : 0;
  }

  // ---------------------------------------------------------- ingest
  _unwrap(tMs, hostMs) {
    if (this.rawLast !== null && tMs + 5000 < this.rawLast) {
      this.timeOffset += this.rawLast - tMs + 10;
      this.hostEvent(SEV.CAUTION, 'DEVICE TIME', 'Device time stepped back (reboot or wrap)', hostMs);
    }
    this.rawLast = tMs;
    const t = tMs + this.timeOffset;
    this.devMs = this.devMs === null ? t : Math.max(this.devMs, t);
    if (this.firstDevMs === null) this.firstDevMs = this.devMs;
    return this.devMs;
  }

  /** @param {object} pkt packet from icd.Deframer (fields decoded) */
  ingest(pkt, hostMs = Date.now()) {
    this.packets++;
    this.lastPacketHostMs = hostMs;
    this.counts[pkt.name] = (this.counts[pkt.name] || 0) + 1;
    if (this.lastSeq !== null) {
      const gap = (pkt.seq - this.lastSeq - 1) & 0xffff;
      if (gap > 0 && gap < 1000) this.seqLost += gap;
    }
    this.lastSeq = pkt.seq;
    const devMs = this._unwrap(pkt.tMs, hostMs);
    const f = pkt.fields;
    this.version++;
    switch (pkt.msgId) {
      case icd.MSG.TLM: return this._tlm(f, devMs, hostMs);
      case icd.MSG.HEALTH:
        this.health = f;
        this.healthDevMs = devMs;
        this.emit('health', f);
        return undefined;
      case icd.MSG.EVENT: return this._event(f, devMs, hostMs);
      case icd.MSG.INFO:
        if (this.info) this.hostEvent(SEV.INFO, 'INFO', 'Device identity received again (boot or request)', hostMs, devMs);
        this.info = f;
        if (f.icd_version !== icd.ICD_VERSION) {
          this.hostEvent(SEV.WARNING, 'ICD VERSION', `Device ICD v${f.icd_version}, console ICD v${icd.ICD_VERSION}`, hostMs, devMs);
        }
        this.emit('info', f);
        return undefined;
      case icd.MSG.CONFIG:
        if (f.ch < NCH) {
          this.config[f.ch] = f;
          this.configFromDevice[f.ch] = true;
          this.emit('config', f);
        }
        return undefined;
      case icd.MSG.ACK:
        this.emit('ack', f, devMs, hostMs);
        return undefined;
      case icd.MSG.LOG_DATA:
        this.emit('logdata', f);
        return undefined;
      default:
        this.emit('unknown', pkt);
        return undefined;
    }
  }

  _tlm(f, devMs, hostMs) {
    const prev = this.tlm;
    this.tlm = f;
    this.tlmDevMs = devMs;
    this.tlmHostMs = hostMs;
    const p = this.raw.push(devMs / 1000);
    const vals = this._vals;
    for (let ch = 0; ch < NCH; ch++) {
      const ok = (f.valid_mask >> ch) & 1;
      const x = f.values[ch];
      vals[ch] = ok && Number.isFinite(x) ? x : NaN;
      this.raw.v[p * NCH + ch] = vals[ch];
    }
    this.buckets.add(devMs, vals);
    this._edges(prev, f, devMs, hostMs);
    this.emit('tlm', f, devMs);
  }

  _edges(prev, f, devMs, hostMs) {
    const pc = prev ? prev.caution_mask : 0;
    const pw = prev ? prev.warning_mask : 0;
    const pf = prev ? prev.fault_mask : 0;
    for (let ch = 0; ch < NCH; ch++) {
      const b = 1 << ch;
      const v = f.values[ch];
      if ((f.caution_mask & b) && !(pc & b)) this._openAlarm('CAUTION', 'C' + ch, ch, this.label(ch), devMs, v);
      if (!(f.caution_mask & b) && (pc & b)) this._closeAlarm('C' + ch, devMs);
      if ((f.warning_mask & b) && !(pw & b)) this._openAlarm('WARNING', 'W' + ch, ch, this.label(ch), devMs, v);
      if (!(f.warning_mask & b) && (pw & b)) this._closeAlarm('W' + ch, devMs);
    }
    // peak tracking for open channel alarms
    for (const a of this.openAlarms.values()) {
      if (a.ch === null) continue;
      const v = f.values[a.ch];
      if (!Number.isFinite(v) || !((f.valid_mask >> a.ch) & 1)) continue;
      if (a.dir > 0 ? v > a.peak : v < a.peak) a.peak = v;
    }
    const changed = (f.fault_mask ^ pf) >>> 0;
    if (changed) {
      for (let bit = 0; bit < icd.FAULT_COUNT; bit++) {
        const b = 1 << bit;
        if (!(changed & b)) continue;
        const st = this.faultStats[bit];
        if (f.fault_mask & b) {
          st.count++;
          st.lastSetMs = devMs;
          this.faultSeen |= b;
          this._openAlarm('FAULT', 'F' + bit, null, icd.FAULT_NAME[bit], devMs, null, icd.FAULT_CLASS[bit]);
        } else {
          st.lastClrMs = devMs;
          this._closeAlarm('F' + bit, devMs);
        }
      }
      this.emit('faults', f.fault_mask, pf);
    }
    if (prev && prev.master !== f.master) this.emit('master', f.master, prev.master);
    if (prev && prev.mode !== f.mode) this.emit('mode', f.mode, prev.mode);
  }

  _openAlarm(type, key, ch, source, devMs, value, cls = type) {
    if (this.openAlarms.has(key)) return;
    let dir = 1;
    if (ch !== null && Number.isFinite(value)) {
      const c = this.config[ch];
      const lo = type === 'WARNING' ? c.warning_lo : c.caution_lo;
      if (Number.isFinite(lo) && value <= lo) dir = -1;
    }
    const a = {
      id: this.alarms.length ? this.alarms[this.alarms.length - 1].id + 1 : 1,
      type, cls, key, ch, source, setMs: devMs, setValue: value, peak: value, dir,
      clrMs: null, ackMs: null, unit: ch === null ? '' : this.unit(ch),
    };
    this.alarms.push(a);
    if (this.alarms.length > this.maxAlarms) this.alarms.splice(0, this.alarms.length - this.maxAlarms);
    this.openAlarms.set(key, a);
    this.emit('alarm', a);
  }

  _closeAlarm(key, devMs) {
    const a = this.openAlarms.get(key);
    if (!a) return;
    a.clrMs = devMs;
    this.openAlarms.delete(key);
    this.emit('alarm', a);
  }

  _event(f, devMs, hostMs) {
    const en = icd.eventName(f.code, this.labels);
    let chan = '';
    if (f.channel !== 0xff && f.channel < NCH) chan = this.label(f.channel);
    const text = this.describeEvent(f, en);
    if (en.base === 'ALARM_ACK') {
      this.lastAckDevMs = devMs;
      for (const a of this.alarms) if (a.ackMs === null && (a.type === 'WARNING')) a.ackMs = devMs;
    }
    this._push({
      hostMs, devMs, sev: Math.min(2, f.severity), src: 'DEV', code: f.code, name: en.text, chan,
      value: Number.isFinite(f.value) ? f.value : null, text,
    });
  }

  describeEvent(f, en) {
    const v = f.value;
    const ch = f.channel;
    const unit = ch < NCH ? this.unit(ch) : '';
    const num = (x) => (Number.isFinite(x) ? fmtNum(x, ch < NCH ? ch : -1) : 'NaN');
    switch (en.base) {
      case 'BOOT': return 'Boot, reset cause ' + (icd.maskNames(v, icd.RST).join(' ') || 'none');
      case 'MODE': return 'Mode ' + (icd.MODE_NAME[v] ?? v);
      case 'BIT_PASS': return 'Built in test passed';
      case 'BIT_FAIL': return 'Built in test failed: ' + icd.maskNames(v, icd.BIT).join(' ');
      case 'ALARM_ACK': return 'Latched warnings acknowledged';
      case 'LOG_START': return `Logging started at record ${v}`;
      case 'LOG_STOP': return `Logging stopped, ${v} records written`;
      case 'LOG_ERASED': return 'Log erased';
      case 'CFG_SAVED': return 'Configuration saved to flash';
      case 'FAULT_SET': return `${en.argName} set: ${icd.FAULT_DESC[en.arg] ?? ''}`;
      case 'FAULT_CLR': return `${en.argName} cleared`;
      case 'CAUTION_SET': return `${en.argName} caution at ${num(v)} ${unit}`;
      case 'CAUTION_CLR': return `${en.argName} caution cleared at ${num(v)} ${unit}`;
      case 'WARNING_SET': return `${en.argName} warning at ${num(v)} ${unit}`;
      case 'WARNING_CLR': return `${en.argName} warning released at ${num(v)} ${unit}`;
      default: return `Event 0x${icd.hex(f.code, 4)} value ${num(v)}`;
    }
  }

  /** Host side event (link, commands, decoder). */
  hostEvent(sev, name, text, hostMs = Date.now(), devMs = this.devMs) {
    this._push({ hostMs, devMs, sev, src: 'HOST', code: null, name, chan: '', value: null, text });
  }

  _push(e) {
    e.id = ++this.eventSeq;
    this.events.push(e);
    if (this.events.length > this.maxEvents) this.events.splice(0, this.events.length - this.maxEvents);
    this.emit('event', e);
  }

  /** Host acknowledged (MASTER ACK pressed). */
  markHostAck(hostMs = Date.now()) {
    for (const a of this.alarms) if (a.ackMs === null && a.type === 'WARNING') a.ackMs = this.devMs;
    this.emit('hostack', hostMs);
  }
}

// Display precision per channel.
export const DECIMALS = [1, 1, 1, 1, 1, 1, 2, 3, 2, 3, 3, 1, 1, 1];

export function fmtNum(x, ch = -1, decimals = undefined) {
  if (x === null || x === undefined || !Number.isFinite(x)) return '----';
  const d = decimals ?? (ch >= 0 ? DECIMALS[ch] : Math.abs(x) >= 100 ? 1 : Math.abs(x) >= 1 ? 2 : 3);
  const t = x.toFixed(d);
  return /^-0(\.0*)?$/.test(t) ? t.slice(1) : t; // no "-0.0" for tiny negative noise
}
