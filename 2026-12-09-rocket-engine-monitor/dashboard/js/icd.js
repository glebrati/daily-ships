// icd.js : REMS ICD v1 for the ground console.
//
// Framing (COBS, CRC-16/CCITT-FALSE), a garbage tolerant streaming deframer,
// decoders for every device to host message, encoders for every host command
// and for every device message (used by the tests to prove byte exact round
// trips against docs/icd_vectors.json), and the constant tables of
// firmware/include/rems_icd.h.
//
// Pure module: no DOM, no Node APIs. Runs in the browser and under node:test.
// Field names follow tools/icd_ref.py (snake_case) so decoded objects compare
// directly with the golden vectors.

export const ICD_VERSION = 1;
export const HDR_LEN = 8;
export const CRC_LEN = 2;
export const MAX_PAYLOAD = 256;
export const MAX_PACKET = HDR_LEN + MAX_PAYLOAD + CRC_LEN;
// COBS worst case for MAX_PACKET bytes, without the 0x00 delimiter.
export const MAX_COBS = MAX_PACKET + Math.ceil(MAX_PACKET / 254) + 1;
export const ERASE_MAGIC = 0x45524153; // "ERAS" as u32 LE

// ------------------------------------------------------------------ ids
export const MSG = Object.freeze({
  INFO: 0x01, TLM: 0x10, HEALTH: 0x11, EVENT: 0x12, CONFIG: 0x20, LOG_DATA: 0x30, ACK: 0x7f,
});
export const CMD = Object.freeze({
  PING: 0x80, GET_INFO: 0x81, SET_MODE: 0x82, ACK_ALARMS: 0x83, SET_LIMITS: 0x84,
  SET_CAL: 0x85, GET_CONFIG: 0x86, LOG_DUMP: 0x87, LOG_ERASE: 0x88, EXC_ENABLE: 0x89,
  RUN_BIT: 0x8a, SAVE_CONFIG: 0x8b,
});
export const MSG_NAME = Object.freeze(Object.fromEntries([
  ...Object.entries(MSG).map(([k, v]) => [v, k]),
  ...Object.entries(CMD).map(([k, v]) => [v, 'CMD_' + k]),
]));
export const CMD_NAME = Object.freeze(Object.fromEntries(Object.entries(CMD).map(([k, v]) => [v, k])));

export const ACK_STATUS = Object.freeze({ OK: 0, BAD_LEN: 1, BAD_ARG: 2, BAD_STATE: 3, BUSY: 4, UNKNOWN: 5 });
export const ACK_STATUS_NAME = Object.freeze(Object.fromEntries(Object.entries(ACK_STATUS).map(([k, v]) => [v, k])));

export const MODE = Object.freeze({ BOOT: 0, BIT: 1, MONITOR: 2, RECORD: 3, CAL: 4, SAFE: 5 });
export const MODE_NAME = Object.freeze(['BOOT', 'BIT', 'MONITOR', 'RECORD', 'CAL', 'SAFE']);
/** Modes a host may request with SET_MODE. */
export const SETTABLE_MODES = Object.freeze([MODE.MONITOR, MODE.RECORD, MODE.CAL]);
/** Commands accepted in SAFE mode (ICD section 4). */
export const SAFE_ALLOWED = Object.freeze([CMD.GET_INFO, CMD.GET_CONFIG, CMD.PING, CMD.RUN_BIT, CMD.LOG_DUMP]);

export const MASTER = Object.freeze({ NORMAL: 0, CAUTION: 1, WARNING: 2 });
export const MASTER_NAME = Object.freeze(['NORMAL', 'CAUTION', 'WARNING']);
export const SEVERITY_NAME = Object.freeze(['INFO', 'CAUTION', 'WARNING']);

// ------------------------------------------------------------- channels
/** enum rems_ch, names exactly as in rems_icd.h (without REMS_CH_). */
export const CH = Object.freeze({
  TC1: 0, TC2: 1, AIN1: 2, AIN2: 3, AIN3: 4, AIN4: 5, VBUS: 6, IBUS: 7, PBUS: 8,
  V5: 9, VEXC: 10, CJ1: 11, CJ2: 12, MCU: 13,
});
export const CH_COUNT = 14;
export const CH_ENUM_NAME = Object.freeze(Object.keys(CH));

// Default configuration, docs/ICD.md section 5. name/unit are the CONFIG
// strings the firmware reports; a CONFIG message overrides them at run time.
const N = NaN;
const P_GAIN = Math.fround(1 / 0.009);
const P_OFF = Math.fround(-0.04 / 0.009);
//      name    unit   gain   offset  c_lo  c_hi   w_lo  w_hi   hyst  stale
const DEF = [
  ['TC1', 'degC', 1, 0, N, 150, N, 200, 2.0, 300],
  ['TC2', 'degC', 1, 0, N, 150, N, 200, 2.0, 300],
  ['P1', 'kPa', P_GAIN, P_OFF, N, 80, N, 95, 1.0, 50],
  ['P2', 'kPa', P_GAIN, P_OFF, N, 80, N, 95, 1.0, 50],
  ['AIN3', '%', 100, 0, N, 80, N, 95, 1.0, 50],
  ['AIN4', '%', 100, 0, N, 80, N, 95, 1.0, 50],
  ['VBUS', 'V', 1, 0, 10.0, 25.0, 9.0, 25.5, 0.2, 100],
  ['IBUS', 'A', 1, 0, N, 0.40, N, 0.45, 0.01, 100],
  ['PBUS', 'W', 1, 0, N, 5.0, N, 6.0, 0.1, 100],
  ['V5', 'V', 2, 0, 4.75, 5.25, 4.60, 5.40, 0.03, 200],
  ['VEXC', 'V', 2, 0, 4.75, 5.25, 4.60, 5.40, 0.03, 200],
  ['CJ1', 'degC', 1, 0, 0, 50, -10, 60, 1.0, 300],
  ['CJ2', 'degC', 1, 0, 0, 50, -10, 60, 1.0, 300],
  ['MCU', 'degC', 1, 0, N, 85, N, 100, 2.0, 500],
];
/** Default CONFIG content per channel (same shape as decodeConfig output). */
export const DEFAULT_CONFIG = Object.freeze(DEF.map((d, ch) => Object.freeze({
  ch, flags: 3, name: d[0], unit: d[1], gain: d[2], offset: d[3],
  caution_lo: d[4], caution_hi: d[5], warning_lo: d[6], warning_hi: d[7],
  hysteresis: d[8], persist: 5, stale_ms: d[9],
})));
export const CH_LABEL = Object.freeze(DEF.map((d) => d[0]));

// -------------------------------------------------------------- faults
export const FAULT = Object.freeze({
  TC1_OPEN: 0, TC1_RANGE: 1, TC2_OPEN: 2, TC2_RANGE: 3, AIN1_RANGE: 4, AIN2_RANGE: 5,
  AIN3_RANGE: 6, AIN4_RANGE: 7, EXC_OC: 8, VEXC_LOW: 9, V5_TOL: 10, VBUS_UV: 11,
  VBUS_OV: 12, IBUS_OC: 13, ADS_COMM: 14, TC1_COMM: 15, TC2_COMM: 16, INA_COMM: 17,
  FLASH_COMM: 18, LOG_FULL: 19, CAN_BUSOFF: 20, MCU_OVERT: 21, STALE: 22,
  CFG_DEFAULT: 23, WDG_RESET: 24, VDDA_TOL: 25,
});
export const FAULT_COUNT = 26;
export const FAULT_NAME = Object.freeze(Object.keys(FAULT));
const W = 'WARNING';
const C = 'CAUTION';
/** Fault class per bit (docs/ICD.md section 6). */
export const FAULT_CLASS = Object.freeze([
  C, C, C, C, C, C, C, C, W, C, W, C, W, W, W, W, W, W, C, C, C, W, C, C, C, W,
]);
/** Short operator description per bit. */
export const FAULT_DESC = Object.freeze([
  'TC1 thermocouple open',
  'TC1 converter fault (range, CJ)',
  'TC2 thermocouple open',
  'TC2 converter fault (range, CJ)',
  'AIN1 ratio out of 0.02 to 0.98',
  'AIN2 ratio out of 0.02 to 0.98',
  'AIN3 ratio out of 0.02 to 0.98',
  'AIN4 ratio out of 0.02 to 0.98',
  'Excitation switch overcurrent, excitation off',
  'VEXC below 4.5 V with excitation on',
  'V5 rail outside 4.5 to 5.5 V',
  'VBUS below 8.0 V',
  'VBUS above 26.0 V',
  'IBUS above 0.60 A',
  'ADS1220 readback or DRDY error',
  'MAX31856 #1 communication error',
  'MAX31856 #2 communication error',
  'INA226 NACK or bad ID',
  'NOR flash JEDEC or verify error',
  'Log region full',
  'CAN bus off',
  'MCU die above 100 degC',
  'Enabled channel older than stale limit',
  'Stored config CRC bad, defaults in use',
  'Last reset was the watchdog',
  'VDDA outside 3.20 to 3.40 V',
]);
const FB = FAULT;
/** Faults that invalidate a channel, used to explain "----" on a tile. */
export const CH_FAULTS = Object.freeze([
  [FB.TC1_COMM, FB.TC1_OPEN, FB.TC1_RANGE],
  [FB.TC2_COMM, FB.TC2_OPEN, FB.TC2_RANGE],
  [FB.EXC_OC, FB.ADS_COMM, FB.AIN1_RANGE],
  [FB.EXC_OC, FB.ADS_COMM, FB.AIN2_RANGE],
  [FB.EXC_OC, FB.ADS_COMM, FB.AIN3_RANGE],
  [FB.EXC_OC, FB.ADS_COMM, FB.AIN4_RANGE],
  [FB.INA_COMM], [FB.INA_COMM], [FB.INA_COMM],
  [FB.V5_TOL], [FB.EXC_OC, FB.VEXC_LOW],
  [FB.TC1_COMM, FB.TC1_RANGE], [FB.TC2_COMM, FB.TC2_RANGE],
  [FB.MCU_OVERT],
]);

// ------------------------------------------------------------- events
export const EV = Object.freeze({
  BOOT: 0x0001, MODE: 0x0002, BIT_PASS: 0x0003, BIT_FAIL: 0x0004, ALARM_ACK: 0x0005,
  LOG_START: 0x0006, LOG_STOP: 0x0007, LOG_ERASED: 0x0008, CFG_SAVED: 0x0009,
  FAULT_SET: 0x0100, FAULT_CLR: 0x0200, CAUTION_SET: 0x0300, CAUTION_CLR: 0x0400,
  WARNING_SET: 0x0500, WARNING_CLR: 0x0600,
});
const EV_SIMPLE = Object.fromEntries(Object.entries(EV).filter(([, v]) => v < 0x100).map(([k, v]) => [v, k]));
const EV_GROUP = Object.fromEntries(Object.entries(EV).filter(([, v]) => v >= 0x100).map(([k, v]) => [v, k]));

/**
 * Split an event code into its base name and argument.
 * @returns {{base: string, arg: number|null, argName: string|null, text: string}}
 */
export function eventName(code, chLabels = CH_LABEL) {
  if (EV_SIMPLE[code]) return { base: EV_SIMPLE[code], arg: null, argName: null, text: EV_SIMPLE[code] };
  const group = code & 0xff00;
  const arg = code & 0xff;
  const base = EV_GROUP[group];
  if (!base) return { base: 'UNKNOWN', arg: null, argName: null, text: 'EV_0x' + hex(code, 4) };
  const isFault = group === EV.FAULT_SET || group === EV.FAULT_CLR;
  const argName = isFault ? (FAULT_NAME[arg] ?? 'BIT' + arg) : (chLabels[arg] ?? 'CH' + arg);
  return { base, arg, argName, text: base + ' ' + argName };
}

// ---------------------------------------------------- reset cause, BIT
export const RST = Object.freeze({ POR: 0x01, PIN: 0x02, SW: 0x04, IWDG: 0x08, WWDG: 0x10, BOR: 0x20 });
export const BIT = Object.freeze({
  ADS_REG: 0x01, ADS_AVDD: 0x02, TC1: 0x04, TC2: 0x08, INA: 0x10, FLASH: 0x20, CFG: 0x40, RAILS: 0x80,
});
export const BIT_CRITICAL = BIT.ADS_REG | BIT.ADS_AVDD | BIT.RAILS;
export const BIT_DESC = Object.freeze({
  ADS_REG: 'ADS1220 config readback', ADS_AVDD: 'ADS1220 AVDD monitor', TC1: 'MAX31856 #1 readback',
  TC2: 'MAX31856 #2 readback', INA: 'INA226 identity', FLASH: 'W25Q JEDEC id', CFG: 'Stored config CRC',
  RAILS: 'V5 and VDDA tolerance',
});
export const RST_DESC = Object.freeze({
  POR: 'Power on', PIN: 'Reset pin', SW: 'Software', IWDG: 'Independent watchdog',
  WWDG: 'Window watchdog', BOR: 'Brown out',
});

/** Names of the set bits of a mask against a {NAME: bit} table. */
export function maskNames(mask, table) {
  return Object.entries(table).filter(([, b]) => (mask & b) !== 0).map(([k]) => k);
}

// ------------------------------------------------------- payload sizes
export const PAYLOAD_LEN = Object.freeze({
  TLM: 68, HEALTH: 40, EVENT: 8, INFO: 36, CONFIG: 50, ACK: 4, LOG_REC: 32, LOG_MAX_PER_MSG: 7,
});
const FIXED_LEN = {
  [MSG.TLM]: 68, [MSG.HEALTH]: 40, [MSG.EVENT]: 8, [MSG.INFO]: 36, [MSG.CONFIG]: 50, [MSG.ACK]: 4,
};
export const CMD_PAYLOAD_LEN = Object.freeze({
  [CMD.PING]: 0, [CMD.GET_INFO]: 0, [CMD.SET_MODE]: 1, [CMD.ACK_ALARMS]: 0, [CMD.SET_LIMITS]: 17,
  [CMD.SET_CAL]: 9, [CMD.GET_CONFIG]: 0, [CMD.LOG_DUMP]: 8, [CMD.LOG_ERASE]: 4, [CMD.EXC_ENABLE]: 1,
  [CMD.RUN_BIT]: 0, [CMD.SAVE_CONFIG]: 0,
});

/** Expected payload length check. null = unknown message (accepted as is). */
export function payloadLengthOk(msgId, len) {
  if (msgId in FIXED_LEN) return FIXED_LEN[msgId] === len;
  if (msgId === MSG.LOG_DATA) {
    if (len < 5) return false;
    const body = len - 5;
    return body % 32 === 0 && body / 32 <= PAYLOAD_LEN.LOG_MAX_PER_MSG;
  }
  if (msgId in CMD_PAYLOAD_LEN) return CMD_PAYLOAD_LEN[msgId] === len;
  return null;
}

// ------------------------------------------------------------ helpers
export function hex(n, width = 2) {
  return (n >>> 0).toString(16).toUpperCase().padStart(width, '0');
}

export function bytesToHex(b) {
  let s = '';
  for (let i = 0; i < b.length; i++) s += (b[i] < 16 ? '0' : '') + b[i].toString(16);
  return s;
}

export function hexToBytes(h) {
  const out = new Uint8Array(h.length >> 1);
  for (let i = 0; i < out.length; i++) out[i] = parseInt(h.substr(i * 2, 2), 16);
  return out;
}

function asU8(data) {
  if (data instanceof Uint8Array) return data;
  if (data instanceof ArrayBuffer) return new Uint8Array(data);
  if (ArrayBuffer.isView(data)) return new Uint8Array(data.buffer, data.byteOffset, data.byteLength);
  if (typeof data === 'string') return Uint8Array.from(data, (c) => c.charCodeAt(0) & 0xff);
  return Uint8Array.from(data);
}

function dv(p) {
  return new DataView(p.buffer, p.byteOffset, p.byteLength);
}

function readStr(p, off, n) {
  let s = '';
  for (let i = 0; i < n; i++) {
    const c = p[off + i];
    if (c === 0) break;
    s += String.fromCharCode(c);
  }
  return s;
}

function writeStr(p, off, n, s) {
  const str = String(s ?? '');
  for (let i = 0; i < n; i++) p[off + i] = i < str.length ? str.charCodeAt(i) & 0x7f : 0;
}

/** Python round(): half to even. Needed for byte exact log records. */
export function roundHalfEven(x) {
  const r = Math.round(x);
  if (Math.abs(x % 1) === 0.5 && r % 2 !== 0) return r - 1;
  return r;
}

const nan = (x) => x === null || x === undefined || Number.isNaN(x);

// ------------------------------------------------------------- CRC, COBS
let CRC_TABLE = null;
function crcTable() {
  if (CRC_TABLE) return CRC_TABLE;
  CRC_TABLE = new Uint16Array(256);
  for (let i = 0; i < 256; i++) {
    let c = i << 8;
    for (let k = 0; k < 8; k++) c = c & 0x8000 ? ((c << 1) ^ 0x1021) & 0xffff : (c << 1) & 0xffff;
    CRC_TABLE[i] = c;
  }
  return CRC_TABLE;
}

/** CRC-16/CCITT-FALSE over data[start, end). */
export function crc16(data, start = 0, end = undefined) {
  const d = asU8(data);
  const e = end === undefined ? d.length : end;
  const t = crcTable();
  let crc = 0xffff;
  for (let i = start; i < e; i++) crc = ((crc << 8) & 0xffff) ^ t[((crc >> 8) ^ d[i]) & 0xff];
  return crc;
}

/** COBS encode (no trailing delimiter). */
export function cobsEncode(data) {
  const src = asU8(data);
  const out = new Uint8Array(src.length + Math.ceil(src.length / 254) + 1);
  let codeIdx = 0;
  let code = 1;
  let o = 1;
  for (let i = 0; i < src.length; i++) {
    const b = src[i];
    if (b === 0) {
      out[codeIdx] = code;
      codeIdx = o++;
      code = 1;
    } else {
      out[o++] = b;
      code++;
      if (code === 0xff) {
        out[codeIdx] = code;
        codeIdx = o++;
        code = 1;
      }
    }
  }
  out[codeIdx] = code;
  return out.slice(0, o);
}

export class IcdError extends Error {
  constructor(kind, message) {
    super(message);
    this.kind = kind;
  }
}

/** COBS decode of one frame (no delimiter). Throws IcdError('cobs'). */
export function cobsDecode(data) {
  const src = asU8(data);
  const out = new Uint8Array(src.length);
  let o = 0;
  let i = 0;
  while (i < src.length) {
    const code = src[i];
    if (code === 0) throw new IcdError('cobs', 'zero byte inside COBS frame');
    i++;
    const end = i + code - 1;
    if (end > src.length) throw new IcdError('cobs', 'COBS overrun');
    for (; i < end; i++) {
      if (src[i] === 0) throw new IcdError('cobs', 'zero byte inside COBS frame');
      out[o++] = src[i];
    }
    if (code < 0xff && i < src.length) out[o++] = 0;
  }
  return out.slice(0, o);
}

/** Build header + payload + CRC, COBS encode, append 0x00. */
export function frame(msgId, seq, tMs, payload = new Uint8Array(0)) {
  const pl = asU8(payload);
  if (pl.length > MAX_PAYLOAD) throw new IcdError('length', 'payload too long');
  const pkt = new Uint8Array(HDR_LEN + pl.length + CRC_LEN);
  const v = dv(pkt);
  v.setUint8(0, msgId);
  v.setUint8(1, 0);
  v.setUint16(2, seq & 0xffff, true);
  v.setUint32(4, tMs >>> 0, true);
  pkt.set(pl, HDR_LEN);
  v.setUint16(HDR_LEN + pl.length, crc16(pkt, 0, HDR_LEN + pl.length), true);
  const enc = cobsEncode(pkt);
  const wire = new Uint8Array(enc.length + 1);
  wire.set(enc, 0);
  return wire;
}

/** Inverse of frame() for one frame without its 0x00. Throws IcdError. */
export function unframe(wire) {
  const pkt = cobsDecode(wire);
  return parsePacket(pkt);
}

function parsePacket(pkt) {
  if (pkt.length < HDR_LEN + CRC_LEN) throw new IcdError('length', 'short packet');
  if (pkt.length > MAX_PACKET) throw new IcdError('length', 'long packet');
  const v = dv(pkt);
  const n = pkt.length - CRC_LEN;
  if (crc16(pkt, 0, n) !== v.getUint16(n, true)) throw new IcdError('crc', 'bad CRC');
  return {
    msgId: pkt[0],
    flags: pkt[1],
    seq: v.getUint16(2, true),
    tMs: v.getUint32(4, true),
    payload: pkt.slice(HDR_LEN, n),
  };
}

// ----------------------------------------------------- device decoders
export function decodeTlm(p) {
  const v = dv(p);
  const values = new Array(CH_COUNT);
  for (let i = 0; i < CH_COUNT; i++) values[i] = v.getFloat32(12 + 4 * i, true);
  return {
    mode: p[0], master: p[1], caution_mask: v.getUint16(2, true), warning_mask: v.getUint16(4, true),
    valid_mask: v.getUint16(6, true), fault_mask: v.getUint32(8, true), values,
  };
}

const HEALTH_LAYOUT = [
  ['uptime_s', 'u32'], ['cpu_load_permille', 'u16'], ['loop_overruns', 'u16'], ['tx_dropped', 'u32'],
  ['rx_errors', 'u32'], ['log_records', 'u32'], ['log_fill_permille', 'u16'], ['reset_cause', 'u8'],
  ['bit_result', 'u8'], ['fault_sticky', 'u32'], ['vdda_v', 'f32'], ['ads_rate_hz', 'u16'],
  ['tc_rate_hz_x10', 'u16'], ['boot_count', 'u16'], ['reserved', 'u16'],
];
const SIZE = { u8: 1, u16: 2, u32: 4, f32: 4, i16: 2 };

function readLayout(p, layout, off = 0) {
  const v = dv(p);
  const out = {};
  for (const [k, t] of layout) {
    if (t === 'u8') out[k] = v.getUint8(off);
    else if (t === 'u16') out[k] = v.getUint16(off, true);
    else if (t === 'i16') out[k] = v.getInt16(off, true);
    else if (t === 'u32') out[k] = v.getUint32(off, true);
    else out[k] = v.getFloat32(off, true);
    off += SIZE[t];
  }
  return out;
}

function writeLayout(p, layout, obj, off = 0) {
  const v = dv(p);
  for (const [k, t] of layout) {
    const x = obj[k] ?? 0;
    if (t === 'u8') v.setUint8(off, x);
    else if (t === 'u16') v.setUint16(off, x, true);
    else if (t === 'i16') v.setInt16(off, x, true);
    else if (t === 'u32') v.setUint32(off, x >>> 0, true);
    else v.setFloat32(off, nan(x) ? NaN : x, true);
    off += SIZE[t];
  }
  return off;
}

export function decodeHealth(p) {
  return readLayout(p, HEALTH_LAYOUT);
}

export function decodeEvent(p) {
  const v = dv(p);
  return { code: v.getUint16(0, true), severity: p[2], channel: p[3], value: v.getFloat32(4, true) };
}

export function decodeInfo(p) {
  const v = dv(p);
  return {
    icd_version: p[0], fw: [p[1], p[2], p[3]], hw_rev: p[4], reset_cause: p[5],
    boot_count: v.getUint16(6, true),
    uid: [v.getUint32(8, true), v.getUint32(12, true), v.getUint32(16, true)],
    build: readStr(p, 20, 16),
  };
}

const CONFIG_F32 = ['gain', 'offset', 'caution_lo', 'caution_hi', 'warning_lo', 'warning_hi', 'hysteresis'];

export function decodeConfig(p) {
  const v = dv(p);
  const out = { ch: p[0], flags: p[1], name: readStr(p, 2, 8), unit: readStr(p, 10, 6) };
  CONFIG_F32.forEach((k, i) => { out[k] = v.getFloat32(16 + 4 * i, true); });
  out.persist = v.getUint16(44, true);
  out.stale_ms = v.getUint16(46, true);
  return out;
}

export function decodeAck(p) {
  const v = dv(p);
  return { cmd_id: p[0], status: p[1], cmd_seq: v.getUint16(2, true) };
}

const LOG_LAYOUT = [
  ['t_ms', 'u32'], ['session', 'u16'], ['mode', 'u8'], ['master', 'u8'], ['fault_mask', 'u32'],
  ['tc1', 'i16'], ['tc2', 'i16'], ['ain1', 'i16'], ['ain2', 'i16'], ['ain3', 'i16'], ['ain4', 'i16'],
  ['vbus', 'u16'], ['ibus', 'i16'], ['cj1', 'i16'],
];

/** One 32 byte log record. Invalid values decode to null. */
export function decodeLogRecord(r) {
  let erased = true;
  for (let i = 0; i < 32; i++) if (r[i] !== 0xff) { erased = false; break; }
  if (erased) return { erased: true };
  const raw = readLayout(r, LOG_LAYOUT);
  const s = (x, k) => (x === -32768 ? null : x / k);
  return {
    t_ms: raw.t_ms, session: raw.session, mode: raw.mode, master: raw.master, fault_mask: raw.fault_mask,
    tc1: s(raw.tc1, 10), tc2: s(raw.tc2, 10),
    ain: [s(raw.ain1, 10), s(raw.ain2, 10), s(raw.ain3, 10), s(raw.ain4, 10)],
    vbus: raw.vbus === 0xffff ? null : raw.vbus / 1000, ibus: s(raw.ibus, 1000), cj1: s(raw.cj1, 10),
    crc_ok: crc16(r, 0, 30) === dv(r).getUint16(30, true),
  };
}

export function decodeLogData(p) {
  const v = dv(p);
  const n = p[4];
  const records = [];
  for (let i = 0; i < n; i++) records.push(decodeLogRecord(p.subarray(5 + 32 * i, 37 + 32 * i)));
  return { first_index: v.getUint32(0, true), records };
}

const DECODERS = {
  [MSG.TLM]: decodeTlm, [MSG.HEALTH]: decodeHealth, [MSG.EVENT]: decodeEvent, [MSG.INFO]: decodeInfo,
  [MSG.CONFIG]: decodeConfig, [MSG.ACK]: decodeAck, [MSG.LOG_DATA]: decodeLogData,
};

/** Decode a device to host payload. Returns null for unknown ids. Throws on bad length. */
export function decodePayload(msgId, payload) {
  const ok = payloadLengthOk(msgId, payload.length);
  if (ok === false) throw new IcdError('length', `bad length ${payload.length} for 0x${hex(msgId)}`);
  if (msgId === MSG.LOG_DATA && payload.length !== 5 + 32 * payload[4]) {
    throw new IcdError('length', 'LOG_DATA count does not match length');
  }
  const dec = DECODERS[msgId];
  if (dec) return dec(payload);
  if (msgId in CMD_PAYLOAD_LEN) return decodeCommand(msgId, payload);
  return null;
}

// ----------------------------------------------------- device encoders
// The firmware and the SIL are the real producers. These exist so the tests
// can prove decode then encode is byte exact, and for tools and fixtures.
export function encodeTlm(f) {
  const p = new Uint8Array(68);
  const v = dv(p);
  p[0] = f.mode; p[1] = f.master;
  v.setUint16(2, f.caution_mask, true); v.setUint16(4, f.warning_mask, true);
  v.setUint16(6, f.valid_mask, true); v.setUint32(8, f.fault_mask >>> 0, true);
  for (let i = 0; i < CH_COUNT; i++) v.setFloat32(12 + 4 * i, nan(f.values[i]) ? NaN : f.values[i], true);
  return p;
}

export function encodeHealth(f) {
  const p = new Uint8Array(40);
  writeLayout(p, HEALTH_LAYOUT, { ...f, reserved: 0 });
  return p;
}

export function encodeEvent(f) {
  const p = new Uint8Array(8);
  const v = dv(p);
  v.setUint16(0, f.code, true); p[2] = f.severity; p[3] = f.channel;
  v.setFloat32(4, nan(f.value) ? NaN : f.value, true);
  return p;
}

export function encodeInfo(f) {
  const p = new Uint8Array(36);
  const v = dv(p);
  p[0] = f.icd_version ?? ICD_VERSION; p[1] = f.fw[0]; p[2] = f.fw[1]; p[3] = f.fw[2];
  p[4] = f.hw_rev; p[5] = f.reset_cause; v.setUint16(6, f.boot_count, true);
  f.uid.forEach((u, i) => v.setUint32(8 + 4 * i, u >>> 0, true));
  writeStr(p, 20, 16, f.build);
  return p;
}

export function encodeConfig(f) {
  const p = new Uint8Array(50);
  const v = dv(p);
  p[0] = f.ch; p[1] = f.flags;
  writeStr(p, 2, 8, f.name); writeStr(p, 10, 6, f.unit);
  CONFIG_F32.forEach((k, i) => v.setFloat32(16 + 4 * i, nan(f[k]) ? NaN : f[k], true));
  v.setUint16(44, f.persist, true); v.setUint16(46, f.stale_ms, true); v.setUint16(48, 0, true);
  return p;
}

export function encodeAck(f) {
  const p = new Uint8Array(4);
  p[0] = f.cmd_id; p[1] = f.status; dv(p).setUint16(2, f.cmd_seq, true);
  return p;
}

/** Encode one log record from decodeLogRecord() shaped fields, CRC included. */
export function encodeLogRecord(f) {
  const r = new Uint8Array(32);
  if (f.erased) { r.fill(0xff); return r; }
  const s16 = (x, k) => (nan(x) ? -32768 : Math.max(-32767, Math.min(32767, roundHalfEven(x * k))));
  const u16 = (x, k) => (nan(x) ? 0xffff : Math.max(0, Math.min(0xfffe, roundHalfEven(x * k))));
  writeLayout(r, LOG_LAYOUT, {
    t_ms: f.t_ms, session: f.session, mode: f.mode, master: f.master, fault_mask: f.fault_mask,
    tc1: s16(f.tc1, 10), tc2: s16(f.tc2, 10), ain1: s16(f.ain[0], 10), ain2: s16(f.ain[1], 10),
    ain3: s16(f.ain[2], 10), ain4: s16(f.ain[3], 10), vbus: u16(f.vbus, 1000), ibus: s16(f.ibus, 1000),
    cj1: s16(f.cj1, 10),
  });
  dv(r).setUint16(30, crc16(r, 0, 30), true);
  return r;
}

export function encodeLogData(f) {
  const recs = f.records.map((r) => (r instanceof Uint8Array ? r : encodeLogRecord(r)));
  if (recs.length > PAYLOAD_LEN.LOG_MAX_PER_MSG) throw new IcdError('length', 'too many records');
  const p = new Uint8Array(5 + 32 * recs.length);
  dv(p).setUint32(0, f.first_index >>> 0, true);
  p[4] = recs.length;
  recs.forEach((r, i) => p.set(r, 5 + 32 * i));
  return p;
}

const ENCODERS = {
  [MSG.TLM]: encodeTlm, [MSG.HEALTH]: encodeHealth, [MSG.EVENT]: encodeEvent, [MSG.INFO]: encodeInfo,
  [MSG.CONFIG]: encodeConfig, [MSG.ACK]: encodeAck, [MSG.LOG_DATA]: encodeLogData,
};

export function encodePayload(msgId, fields) {
  if (ENCODERS[msgId]) return ENCODERS[msgId](fields);
  if (msgId in CMD_PAYLOAD_LEN) return encodeCommand(msgId, fields);
  throw new IcdError('unknown', 'no encoder for 0x' + hex(msgId));
}

// ------------------------------------------------------ host commands
function f32(v, off, x) {
  v.setFloat32(off, nan(x) ? NaN : Number(x), true);
}

/**
 * Encode the payload of a host command.
 *   SET_MODE {mode}            only MONITOR, RECORD, CAL
 *   SET_LIMITS {ch, caution_lo, caution_hi, warning_lo, warning_hi}   null = disabled
 *   SET_CAL {ch, gain, offset}
 *   LOG_DUMP {first_index, count}
 *   LOG_ERASE {magic = ERASE_MAGIC}
 *   EXC_ENABLE {enable}
 *   others: no payload
 */
export function encodeCommand(cmdId, a = {}) {
  if (!(cmdId in CMD_PAYLOAD_LEN)) throw new IcdError('unknown', 'not an ICD host command');
  const p = new Uint8Array(CMD_PAYLOAD_LEN[cmdId]);
  const v = dv(p);
  const chk = (ch) => {
    if (!Number.isInteger(ch) || ch < 0 || ch >= CH_COUNT) throw new IcdError('arg', 'bad channel');
    return ch;
  };
  switch (cmdId) {
    case CMD.SET_MODE:
      if (!SETTABLE_MODES.includes(a.mode)) throw new IcdError('arg', 'mode not settable by host');
      p[0] = a.mode;
      break;
    case CMD.SET_LIMITS:
      p[0] = chk(a.ch);
      f32(v, 1, a.caution_lo); f32(v, 5, a.caution_hi); f32(v, 9, a.warning_lo); f32(v, 13, a.warning_hi);
      break;
    case CMD.SET_CAL:
      p[0] = chk(a.ch);
      if (!Number.isFinite(a.gain) || !Number.isFinite(a.offset)) throw new IcdError('arg', 'gain and offset must be finite');
      f32(v, 1, a.gain); f32(v, 5, a.offset);
      break;
    case CMD.LOG_DUMP:
      v.setUint32(0, a.first_index >>> 0, true); v.setUint32(4, a.count >>> 0, true);
      break;
    case CMD.LOG_ERASE:
      v.setUint32(0, (a.magic ?? ERASE_MAGIC) >>> 0, true);
      break;
    case CMD.EXC_ENABLE:
      p[0] = a.enable ? 1 : 0;
      break;
    default:
      break;
  }
  return p;
}

export function decodeCommand(cmdId, p) {
  const v = dv(p);
  switch (cmdId) {
    case CMD.SET_MODE: return { mode: p[0] };
    case CMD.SET_LIMITS: return {
      ch: p[0], caution_lo: v.getFloat32(1, true), caution_hi: v.getFloat32(5, true),
      warning_lo: v.getFloat32(9, true), warning_hi: v.getFloat32(13, true),
    };
    case CMD.SET_CAL: return { ch: p[0], gain: v.getFloat32(1, true), offset: v.getFloat32(5, true) };
    case CMD.LOG_DUMP: return { first_index: v.getUint32(0, true), count: v.getUint32(4, true) };
    case CMD.LOG_ERASE: return { magic: v.getUint32(0, true) };
    case CMD.EXC_ENABLE: return { enable: p[0] };
    default: return {};
  }
}

/** Host side command framer: one seq counter for the host direction. */
export class CommandEncoder {
  constructor(startSeq = 0) {
    this.seq = startSeq & 0xffff;
  }

  /** @returns {{seq:number, cmdId:number, payload:Uint8Array, wire:Uint8Array}} */
  build(cmdId, args = {}) {
    const payload = encodeCommand(cmdId, args);
    const seq = this.seq;
    this.seq = (this.seq + 1) & 0xffff;
    return { seq, cmdId, payload, wire: frame(cmdId, seq, 0, payload) };
  }
}

// ---------------------------------------------------------- deframer
/**
 * Streaming deframer. Feed arbitrary chunks; get whole decoded packets back.
 * Garbage tolerant: a bad frame is counted and dropped, and the deframer
 * resynchronises on the next 0x00. Oversized runs without a delimiter are
 * dropped as overflow.
 */
export class Deframer {
  constructor({ decode = true } = {}) {
    this.decode = decode;
    this.buf = new Uint8Array(MAX_COBS + 1);
    this.len = 0;
    this.overflow = false;
    this.stats = { bytes: 0, frames: 0, cobs: 0, crc: 0, length: 0, overflow: 0, unknown: 0 };
  }

  get errors() {
    const s = this.stats;
    return s.cobs + s.crc + s.length + s.overflow;
  }

  reset() {
    this.len = 0;
    this.overflow = false;
  }

  /**
   * @param {Uint8Array|ArrayBuffer|number[]} chunk
   * @param {(pkt:object)=>void} [onPacket] optional callback, else packets are returned
   * @returns {object[]} packets {msgId, flags, seq, tMs, payload, fields, name}
   */
  push(chunk, onPacket) {
    const data = asU8(chunk);
    const out = onPacket ? null : [];
    this.stats.bytes += data.length;
    for (let i = 0; i < data.length; i++) {
      const b = data[i];
      if (b !== 0) {
        if (this.overflow) continue;
        if (this.len >= MAX_COBS) {
          this.overflow = true;
          this.stats.overflow++;
          this.len = 0;
          continue;
        }
        this.buf[this.len++] = b;
        continue;
      }
      if (this.overflow) {
        this.overflow = false;
        continue;
      }
      if (this.len === 0) continue;
      const pkt = this._decodeFrame(this.buf.subarray(0, this.len));
      this.len = 0;
      if (pkt) {
        if (onPacket) onPacket(pkt);
        else out.push(pkt);
      }
    }
    return out ?? [];
  }

  _decodeFrame(wire) {
    let pkt;
    try {
      pkt = unframe(wire);
    } catch (e) {
      this._count(e.kind);
      return null;
    }
    pkt.name = MSG_NAME[pkt.msgId] ?? 'MSG_0x' + hex(pkt.msgId);
    pkt.fields = null;
    if (this.decode) {
      try {
        pkt.fields = decodePayload(pkt.msgId, pkt.payload);
      } catch (e) {
        this._count(e.kind ?? 'length');
        return null;
      }
      if (pkt.fields === null) this.stats.unknown++;
    }
    this.stats.frames++;
    return pkt;
  }

  _count(kind) {
    if (kind === 'cobs') this.stats.cobs++;
    else if (kind === 'crc') this.stats.crc++;
    else this.stats.length++;
  }
}

/**
 * Split a whole capture into frames with their device time, for replay
 * pacing. Frames that fail to decode keep the previous time so they are
 * still fed (and counted) in order.
 * @returns {{starts:Uint32Array, ends:Uint32Array, tMs:Float64Array, count:number}}
 */
export function indexCapture(bytes) {
  const data = asU8(bytes);
  let n = 0;
  for (let i = 0; i < data.length; i++) if (data[i] === 0) n++;
  const starts = new Uint32Array(n + 1);
  const ends = new Uint32Array(n + 1);
  const tMs = new Float64Array(n + 1);
  let count = 0;
  let start = 0;
  let lastRaw = null;
  let offset = 0;
  let lastT = 0;
  for (let i = 0; i <= data.length; i++) {
    if (i < data.length && data[i] !== 0) continue;
    const end = i < data.length ? i + 1 : i;
    if (end > start) {
      let t = lastT;
      if (i > start && i < data.length) {
        try {
          const p = unframe(data.subarray(start, i));
          // Unwrap: a large step backwards is a reboot or u32 wrap.
          if (lastRaw !== null && p.tMs + 5000 < lastRaw) offset += lastRaw - p.tMs + 10;
          lastRaw = p.tMs;
          t = Math.max(lastT, p.tMs + offset);
        } catch {
          /* keep previous time */
        }
      }
      starts[count] = start;
      ends[count] = end;
      tMs[count] = t;
      lastT = t;
      count++;
    }
    start = i + 1;
  }
  return { starts, ends, tMs, count };
}

/** Map NaN to null recursively (JSON view, as in the golden vectors). */
export function jsonView(x) {
  if (typeof x === 'number') return Number.isNaN(x) ? null : x;
  if (Array.isArray(x)) return x.map(jsonView);
  if (x && typeof x === 'object' && !(x instanceof Uint8Array)) {
    return Object.fromEntries(Object.entries(x).map(([k, v]) => [k, jsonView(v)]));
  }
  return x;
}
