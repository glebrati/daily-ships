// Cross check the constant tables of js/icd.js against the text of
// firmware/include/rems_icd.h (authoritative) and docs/ICD.md (fault classes,
// default limits). The header is parsed here, not trusted from memory.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import * as icd from '../js/icd.js';

const ROOT = fileURLToPath(new URL('../../', import.meta.url));
const header = readFileSync(ROOT + 'firmware/include/rems_icd.h', 'utf8');
const icdMd = readFileSync(ROOT + 'docs/ICD.md', 'utf8');

const stripComments = (s) => s.replace(/\/\*[\s\S]*?\*\//g, '').replace(/\/\/.*$/gm, '');
const H = stripComments(header);

function parseEnum(name) {
  const m = H.match(new RegExp(`enum\\s+${name}\\s*\\{([\\s\\S]*?)\\}`));
  assert.ok(m, `enum ${name} found in rems_icd.h`);
  const out = {};
  let next = 0;
  for (const raw of m[1].split(',')) {
    const item = raw.trim();
    if (!item) continue;
    const [k, v] = item.split('=').map((x) => x.trim());
    const val = v === undefined ? next : Number(v.replace(/u$/i, ''));
    out[k] = val;
    next = val + 1;
  }
  return out;
}

function parseDefines(prefix) {
  const out = {};
  const re = new RegExp(`#define\\s+(${prefix}\\w*)\\s+\\(?\\s*(0x[0-9A-Fa-f]+|\\d+)u?\\s*\\)?`, 'g');
  for (const m of H.matchAll(re)) out[m[1]] = Number(m[2]);
  return out;
}

const strip = (obj, prefix) => Object.fromEntries(Object.entries(obj).map(([k, v]) => [k.replace(prefix, ''), v]));

test('message ids match enum rems_msg_id', () => {
  const e = parseEnum('rems_msg_id');
  const dev = strip(Object.fromEntries(Object.entries(e).filter(([k]) => k.startsWith('REMS_MSG_'))), 'REMS_MSG_');
  const cmd = strip(Object.fromEntries(Object.entries(e).filter(([k]) => k.startsWith('REMS_CMD_'))), 'REMS_CMD_');
  assert.deepEqual({ ...icd.MSG }, dev);
  assert.deepEqual({ ...icd.CMD }, cmd);
  for (const v of Object.values(icd.CMD)) assert.ok(v >= 0x80 && v <= 0x9f, 'host command range');
});

test('ACK status, modes and master match the header', () => {
  assert.deepEqual({ ...icd.ACK_STATUS }, strip(parseEnum('rems_ack_status'), 'REMS_ACK_'));
  assert.deepEqual({ ...icd.MODE }, strip(parseEnum('rems_mode'), 'REMS_MODE_'));
  assert.deepEqual({ ...icd.MASTER }, strip(parseEnum('rems_master'), 'REMS_MASTER_'));
  icd.MODE_NAME.forEach((n, i) => assert.equal(icd.MODE[n], i));
  icd.MASTER_NAME.forEach((n, i) => assert.equal(icd.MASTER[n], i));
});

test('channel enum names and indices match enum rems_ch', () => {
  const e = strip(parseEnum('rems_ch'), 'REMS_CH_');
  assert.equal(e.COUNT, icd.CH_COUNT);
  delete e.COUNT;
  assert.deepEqual({ ...icd.CH }, e);
  assert.equal(icd.CH_ENUM_NAME.length, icd.CH_COUNT);
  assert.equal(icd.DEFAULT_CONFIG.length, icd.CH_COUNT);
  assert.equal(icd.CH_FAULTS.length, icd.CH_COUNT);
});

test('all 26 fault bits: names and values match enum rems_fault_bit', () => {
  const e = strip(parseEnum('rems_fault_bit'), 'REMS_F_');
  assert.equal(Object.keys(e).length, 26);
  assert.deepEqual({ ...icd.FAULT }, e);
  assert.equal(icd.FAULT_COUNT, 26);
  Object.entries(e).forEach(([name, bit]) => assert.equal(icd.FAULT_NAME[bit], name));
  assert.equal(icd.FAULT_CLASS.length, 26);
  assert.equal(icd.FAULT_DESC.length, 26);
});

test('fault classes match the table in docs/ICD.md section 6', () => {
  const sec = icdMd.split('## 6. Faults')[1].split('## 7.')[0];
  const seen = new Set();
  for (const line of sec.split('\n')) {
    const cells = line.split('|').map((c) => c.trim());
    if (cells.length < 5 || !/^\d/.test(cells[1])) continue;
    const cls = cells[3].toUpperCase();
    const bits = [];
    for (const part of cells[1].split(',')) {
      const r = part.trim().split('..').map(Number);
      for (let b = r[0]; b <= (r[1] ?? r[0]); b++) bits.push(b);
    }
    for (const b of bits) {
      assert.equal(icd.FAULT_CLASS[b], cls, `fault bit ${b} (${icd.FAULT_NAME[b]})`);
      // every threshold quoted in the operator description must be the one in the ICD detection column
      for (const n of icd.FAULT_DESC[b].match(/\d+\.\d+|\b\d{2,}\b/g) ?? []) {
        assert.ok(cells[4].includes(n), `fault bit ${b} (${icd.FAULT_NAME[b]}): "${icd.FAULT_DESC[b]}" quotes ${n}, ICD.md says "${cells[4]}"`);
      }
      seen.add(b);
    }
  }
  assert.equal(seen.size, 26, 'every fault bit has a class in ICD.md');
});

test('event codes match enum rems_event and decode to names', () => {
  assert.deepEqual({ ...icd.EV }, strip(parseEnum('rems_event'), 'REMS_EV_'));
  assert.equal(icd.eventName(0x0102).text, 'FAULT_SET TC2_OPEN');
  assert.equal(icd.eventName(0x0219).text, 'FAULT_CLR VDDA_TOL');
  assert.equal(icd.eventName(0x0500).text, 'WARNING_SET TC1');
  assert.equal(icd.eventName(0x0302).text, 'CAUTION_SET P1');
  assert.equal(icd.eventName(0x0005).text, 'ALARM_ACK');
  assert.equal(icd.eventName(0x0700).base, 'UNKNOWN');
});

test('reset cause and BIT bitmasks match the header defines', () => {
  assert.deepEqual({ ...icd.RST }, strip(parseDefines('REMS_RST_'), 'REMS_RST_'));
  const bits = strip(parseDefines('REMS_BIT_'), 'REMS_BIT_');
  delete bits.CRITICAL; // defined as an expression, checked below
  assert.deepEqual({ ...icd.BIT }, bits);
  assert.equal(icd.BIT_CRITICAL, icd.BIT.ADS_REG | icd.BIT.ADS_AVDD | icd.BIT.RAILS);
  assert.match(header, /REMS_BIT_CRITICAL\s+\(REMS_BIT_ADS_REG \| REMS_BIT_ADS_AVDD \| REMS_BIT_RAILS\)/);
  assert.deepEqual(Object.keys(icd.BIT_DESC), Object.keys(icd.BIT));
  assert.deepEqual(Object.keys(icd.RST_DESC), Object.keys(icd.RST));
});

test('payload sizes, framing constants, magic and version match the header', () => {
  const d = parseDefines('REMS_');
  assert.equal(d.REMS_ICD_VERSION, icd.ICD_VERSION);
  assert.equal(d.REMS_HDR_LEN, icd.HDR_LEN);
  assert.equal(d.REMS_CRC_LEN, icd.CRC_LEN);
  assert.equal(d.REMS_MAX_PAYLOAD, icd.MAX_PAYLOAD);
  assert.equal(d.REMS_ERASE_MAGIC, icd.ERASE_MAGIC);
  assert.equal(d.REMS_TLM_PAYLOAD_LEN, icd.PAYLOAD_LEN.TLM);
  assert.equal(d.REMS_HEALTH_PAYLOAD_LEN, icd.PAYLOAD_LEN.HEALTH);
  assert.equal(d.REMS_EVENT_PAYLOAD_LEN, icd.PAYLOAD_LEN.EVENT);
  assert.equal(d.REMS_INFO_PAYLOAD_LEN, icd.PAYLOAD_LEN.INFO);
  assert.equal(d.REMS_CONFIG_PAYLOAD_LEN, icd.PAYLOAD_LEN.CONFIG);
  assert.equal(d.REMS_ACK_PAYLOAD_LEN, icd.PAYLOAD_LEN.ACK);
  assert.equal(d.REMS_LOG_REC_LEN, icd.PAYLOAD_LEN.LOG_REC);
  assert.equal(d.REMS_LOG_MAX_PER_MSG, icd.PAYLOAD_LEN.LOG_MAX_PER_MSG);
  // MAX_WIRE in the header includes the delimiter; MAX_COBS here does not.
  const maxWire = icd.MAX_PACKET + Math.floor(icd.MAX_PACKET / 254) + 2;
  assert.ok(icd.MAX_COBS + 1 >= maxWire);
});

test('command payload lengths agree with the header comments', () => {
  // e.g. "REMS_CMD_SET_LIMITS = 0x84, /* u8 ch, f32 cl, f32 chh, f32 wl, f32 wh */"
  const size = { u8: 1, u16: 2, u32: 4, f32: 4 };
  let checked = 0;
  for (const m of header.matchAll(/REMS_CMD_(\w+)\s*=\s*0x[0-9A-F]+,\s*\/\*([^*]*)\*\//gi)) {
    const id = icd.CMD[m[1]];
    const types = [...m[2].matchAll(/\b(u8|u16|u32|f32)\b/g)].map((t) => size[t[1]]);
    const n = types.reduce((a, b) => a + b, 0);
    assert.equal(icd.CMD_PAYLOAD_LEN[id], n, m[1]);
    checked++;
  }
  assert.equal(checked, Object.keys(icd.CMD).length);
});

test('default channel table matches docs/ICD.md section 5', () => {
  const sec = icdMd.split('## 5.')[1].split('Alarm rules')[0];
  const num = (s) => (s === 'off' ? NaN : Number(s));
  let rows = 0;
  for (const line of sec.split('\n')) {
    const c = line.split('|').map((x) => x.trim());
    if (c.length < 11 || !/^\d+$/.test(c[1])) continue;
    const ch = Number(c[1]);
    const d = icd.DEFAULT_CONFIG[ch];
    assert.equal(d.name, c[2], `name ch ${ch}`);
    assert.equal(d.unit, c[3], `unit ch ${ch}`);
    assert.ok(Math.abs(d.gain - Number(c[4])) < 1e-3, `gain ch ${ch}`);
    assert.ok(Math.abs(d.offset - Number(c[5])) < 1e-3, `offset ch ${ch}`);
    const [cl, chh] = c[6].split('/').map((x) => num(x.trim()));
    const [wl, wh] = c[7].split('/').map((x) => num(x.trim()));
    const same = (a, b) => (Number.isNaN(a) && Number.isNaN(b)) || a === b;
    assert.ok(same(d.caution_lo, cl) && same(d.caution_hi, chh), `caution ch ${ch}`);
    assert.ok(same(d.warning_lo, wl) && same(d.warning_hi, wh), `warning ch ${ch}`);
    assert.equal(d.hysteresis, Number(c[8]), `hyst ch ${ch}`);
    assert.equal(d.stale_ms, Number(c[9]), `stale ch ${ch}`);
    rows++;
  }
  assert.equal(rows, 14);
});

test('reference Python channel list agrees with the header enum', () => {
  const py = readFileSync(ROOT + 'tools/icd_ref.py', 'utf8');
  const m = py.match(/CHANNELS = \[([\s\S]*?)\]/);
  const names = [...m[1].matchAll(/"(\w+)"/g)].map((x) => x[1]);
  assert.deepEqual(names, icd.CH_ENUM_NAME);
});
