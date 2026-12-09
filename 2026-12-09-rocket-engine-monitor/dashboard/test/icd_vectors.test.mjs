// Golden vector tests: every vector in docs/icd_vectors.json must decode to
// its fields and re-encode byte for byte (payload and full wire frame).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import * as icd from '../js/icd.js';

const ROOT = fileURLToPath(new URL('../../', import.meta.url));
const doc = JSON.parse(readFileSync(ROOT + 'docs/icd_vectors.json', 'utf8'));
const H = icd.hexToBytes;
const X = icd.bytesToHex;

test('vector file is ICD v1 and non empty', () => {
  assert.equal(doc.icd_version, icd.ICD_VERSION);
  assert.ok(doc.vectors.length >= 12);
});

test('CRC check value from the vector file and the ICD', () => {
  const input = new TextEncoder().encode(doc.crc_check.input);
  assert.equal(icd.crc16(input), doc.crc_check.crc16);
  assert.equal(icd.crc16(new TextEncoder().encode('123456789')), 0x29b1);
});

for (const v of doc.vectors) {
  test(`vector ${v.name}: unframe matches header and payload`, () => {
    const wire = H(v.wire_hex);
    assert.equal(wire[wire.length - 1], 0, 'wire ends with delimiter');
    const p = icd.unframe(wire.subarray(0, wire.length - 1));
    assert.equal(p.msgId, v.msg_id);
    assert.equal(p.flags, 0);
    assert.equal(p.seq, v.seq);
    assert.equal(p.tMs, v.t_ms);
    assert.equal(X(p.payload), v.payload_hex);
  });

  test(`vector ${v.name}: frame() reproduces wire bytes exactly`, () => {
    assert.equal(X(icd.frame(v.msg_id, v.seq, v.t_ms, H(v.payload_hex))), v.wire_hex);
  });

  test(`vector ${v.name}: deframer yields the same packet`, () => {
    const d = new icd.Deframer();
    const pkts = d.push(H(v.wire_hex));
    assert.equal(pkts.length, 1);
    assert.equal(d.errors, 0);
    assert.equal(X(pkts[0].payload), v.payload_hex);
  });

  if (v.fields && v.fields.note === undefined) {
    test(`vector ${v.name}: decoded fields equal the vector fields`, () => {
      const fields = icd.decodePayload(v.msg_id, H(v.payload_hex));
      assert.deepEqual(icd.jsonView(fields), v.fields);
    });

    test(`vector ${v.name}: encode(decode(payload)) is byte exact`, () => {
      const fields = icd.decodePayload(v.msg_id, H(v.payload_hex));
      assert.equal(X(icd.encodePayload(v.msg_id, fields)), v.payload_hex);
    });

    test(`vector ${v.name}: encode(vector fields) is byte exact`, () => {
      // Fields straight from JSON (null for NaN) must encode identically.
      assert.equal(X(icd.encodePayload(v.msg_id, v.fields)), v.payload_hex);
    });
  }
}

test('command vectors through CommandEncoder with matching seq', () => {
  const byName = Object.fromEntries(doc.vectors.map((v) => [v.name, v]));
  const enc = new icd.CommandEncoder(41);
  const a = enc.build(icd.CMD.SET_MODE, { mode: icd.MODE.RECORD });
  assert.equal(X(a.wire), byName.cmd_set_mode_record.wire_hex);
  const b = enc.build(icd.CMD.LOG_ERASE, {});
  assert.equal(X(b.wire), byName.cmd_log_erase.wire_hex);
  const c = enc.build(icd.CMD.SET_LIMITS, { ch: 0, caution_lo: null, caution_hi: 150, warning_lo: null, warning_hi: 200 });
  assert.equal(X(c.wire), byName.cmd_set_limits_tc1.wire_hex);
  assert.equal(enc.seq, 44);
});

test('all vectors concatenated decode in one stream with zero errors', () => {
  const all = doc.vectors.map((v) => H(v.wire_hex));
  const total = all.reduce((n, w) => n + w.length, 0);
  const buf = new Uint8Array(total);
  let o = 0;
  for (const w of all) { buf.set(w, o); o += w.length; }
  const d = new icd.Deframer();
  const pkts = d.push(buf);
  assert.equal(pkts.length, doc.vectors.length);
  assert.equal(d.errors, 0);
  assert.deepEqual(pkts.map((p) => p.msgId), doc.vectors.map((v) => v.msg_id));
  assert.equal(d.stats.unknown, 1, 'only the 0x3F framing vector is unknown');
});

test('log record helpers: erased, invalid values, CRC flag', () => {
  const v = doc.vectors.find((x) => x.name === 'log_data_two');
  const f = icd.decodePayload(v.msg_id, H(v.payload_hex));
  assert.equal(f.records[0].crc_ok, true);
  assert.equal(f.records[0].tc2, null);
  assert.deepEqual(f.records[1], { erased: true });
  const rec = icd.encodeLogRecord(f.records[0]);
  rec[12] ^= 1; // corrupt tc1
  assert.equal(icd.decodeLogRecord(rec).crc_ok, false);
});

test('roundHalfEven matches Python round()', () => {
  const cases = [[0.5, 0], [1.5, 2], [2.5, 2], [-0.5, -0], [-1.5, -2], [-2.5, -2], [2.4999, 2], [2.5001, 3], [235, 235]];
  for (const [x, want] of cases) assert.equal(icd.roundHalfEven(x) + 0, want + 0, String(x));
});

test('log record saturates on overflow like the reference', () => {
  const r = icd.decodeLogRecord(icd.encodeLogRecord({
    t_ms: 1, session: 1, mode: 3, master: 0, fault_mask: 0, tc1: 99999, tc2: -99999,
    ain: [0, 0, 0, 0], vbus: 99, ibus: -99, cj1: 0,
  }));
  assert.equal(r.tc1, 3276.7);
  assert.equal(r.tc2, -3276.7);
  assert.equal(r.vbus, 65.534);
  assert.equal(r.ibus, -32.767);
});
