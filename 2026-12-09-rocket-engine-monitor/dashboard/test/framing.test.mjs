// COBS, CRC and deframer tests: edge cases, fuzz, split chunks, garbage.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import * as icd from '../js/icd.js';

// Deterministic PRNG (mulberry32) so failures reproduce.
function rng(seed) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

function randBytes(r, n, zeroBias = 0.1) {
  const b = new Uint8Array(n);
  for (let i = 0; i < n; i++) b[i] = r() < zeroBias ? 0 : 1 + Math.floor(r() * 255);
  return b;
}

const X = icd.bytesToHex;

test('CRC-16/CCITT-FALSE check value and empty input', () => {
  assert.equal(icd.crc16(new TextEncoder().encode('123456789')), 0x29b1);
  assert.equal(icd.crc16(new Uint8Array(0)), 0xffff);
  assert.equal(icd.crc16([0x00]), 0xe1f0);
});

test('CRC range arguments equal CRC of the slice', () => {
  const b = new TextEncoder().encode('xx123456789yy');
  assert.equal(icd.crc16(b, 2, 11), 0x29b1);
});

test('COBS known encodings (Cheshire and Baker examples)', () => {
  const cases = [
    ['', '01'],
    ['00', '0101'],
    ['0000', '010101'],
    ['1100', '021101'],
    ['110022', '02110222'],
    ['11223344', '0511223344'],
    ['11000000', '0211010101'],
  ];
  for (const [inp, out] of cases) {
    assert.equal(X(icd.cobsEncode(icd.hexToBytes(inp))), out, inp);
    assert.equal(X(icd.cobsDecode(icd.hexToBytes(out))), inp, out);
  }
});

test('COBS 254 and 255 byte non zero runs', () => {
  for (const n of [253, 254, 255, 256, 508, 509]) {
    const data = new Uint8Array(n).map((_, i) => (i % 255) + 1);
    const enc = icd.cobsEncode(data);
    assert.ok(!enc.includes(0), 'no zero in encoding');
    assert.ok(enc.length <= n + Math.ceil(n / 254) + 1);
    assert.deepEqual(icd.cobsDecode(enc), data);
  }
  // exactly 254 non zero bytes: 0xFF block then a final 0x01 block
  const d254 = new Uint8Array(254).fill(7);
  const e254 = icd.cobsEncode(d254);
  assert.equal(e254[0], 0xff);
  assert.equal(e254.length, 256);
  assert.equal(e254[255], 0x01);
});

test('COBS decoder rejects zero bytes and overruns', () => {
  assert.throws(() => icd.cobsDecode([0x00]), /zero/);
  assert.throws(() => icd.cobsDecode([0x05, 0x11, 0x22]), /overrun/);
  assert.throws(() => icd.cobsDecode([0x03, 0x11, 0x00]), /zero/);
});

test('COBS fuzz: 2000 random buffers round trip and never contain 0x00', () => {
  const r = rng(1234);
  for (let k = 0; k < 2000; k++) {
    const n = Math.floor(r() * 600);
    const data = randBytes(r, n, r() * 0.5);
    const enc = icd.cobsEncode(data);
    assert.ok(!enc.includes(0));
    assert.deepEqual(icd.cobsDecode(enc), data);
  }
});

function makeStream(r, count) {
  const frames = [];
  for (let i = 0; i < count; i++) {
    const n = Math.floor(r() * 120);
    const payload = randBytes(r, n, 0.2);
    frames.push({ seq: i, tMs: i * 10, payload, wire: icd.frame(0x3e, i, i * 10, payload) });
  }
  return frames;
}

function concat(arrs) {
  const n = arrs.reduce((s, a) => s + a.length, 0);
  const out = new Uint8Array(n);
  let o = 0;
  for (const a of arrs) { out.set(a, o); o += a.length; }
  return out;
}

test('deframer: random chunk splits give identical packets', () => {
  const r = rng(99);
  const frames = makeStream(r, 300);
  const stream = concat(frames.map((f) => f.wire));
  for (let trial = 0; trial < 20; trial++) {
    const d = new icd.Deframer();
    const got = [];
    let i = 0;
    while (i < stream.length) {
      const n = 1 + Math.floor(r() * (trial < 5 ? 3 : 200));
      got.push(...d.push(stream.subarray(i, i + n)));
      i += n;
    }
    assert.equal(d.errors, 0);
    assert.equal(got.length, frames.length);
    got.forEach((p, k) => {
      assert.equal(p.seq, frames[k].seq);
      assert.equal(p.tMs, frames[k].tMs);
      assert.deepEqual(p.payload, frames[k].payload);
    });
  }
});

test('deframer: byte by byte feed works', () => {
  const f = icd.frame(icd.MSG.ACK, 5, 77, icd.encodeAck({ cmd_id: 0x80, status: 0, cmd_seq: 3 }));
  const d = new icd.Deframer();
  const got = [];
  for (const b of f) got.push(...d.push([b]));
  assert.equal(got.length, 1);
  assert.deepEqual(got[0].fields, { cmd_id: 0x80, status: 0, cmd_seq: 3 });
});

test('deframer: garbage between frames is counted and good frames survive', () => {
  const r = rng(7);
  const frames = makeStream(r, 200);
  const parts = [];
  let garbageFrames = 0;
  for (const f of frames) {
    parts.push(f.wire);
    if (r() < 0.3) {
      // a burst of noise terminated by a delimiter: one bad frame
      const g = randBytes(r, 1 + Math.floor(r() * 40), 0);
      parts.push(g, new Uint8Array([0]));
      garbageFrames++;
    }
  }
  const d = new icd.Deframer();
  const got = d.push(concat(parts));
  assert.equal(got.length, frames.length);
  // Random bytes could in theory form a valid frame; with a CRC the odds are tiny.
  assert.equal(d.errors, garbageFrames);
  assert.deepEqual(got.map((p) => p.seq), frames.map((f) => f.seq));
});

test('deframer: corrupted frame is dropped, neighbours kept, CRC error counted', () => {
  const a = icd.frame(icd.MSG.ACK, 1, 0, icd.encodeAck({ cmd_id: 0x80, status: 0, cmd_seq: 1 }));
  const b = icd.frame(icd.MSG.ACK, 2, 0, icd.encodeAck({ cmd_id: 0x81, status: 0, cmd_seq: 2 }));
  const c = icd.frame(icd.MSG.ACK, 3, 0, icd.encodeAck({ cmd_id: 0x82, status: 0, cmd_seq: 3 }));
  const bad = b.slice();
  bad[bad.indexOf(0x81)] ^= 0x01; // flip a data bit (cmd_id), COBS structure intact
  const d = new icd.Deframer();
  const got = d.push(concat([a, bad, c]));
  assert.deepEqual(got.map((p) => p.seq), [1, 3]);
  assert.equal(d.stats.crc, 1);
});

test('deframer: stream that starts mid frame resyncs on the next 0x00', () => {
  const a = icd.frame(icd.MSG.ACK, 1, 0, icd.encodeAck({ cmd_id: 0x80, status: 0, cmd_seq: 1 }));
  const b = icd.frame(icd.MSG.ACK, 2, 0, icd.encodeAck({ cmd_id: 0x81, status: 0, cmd_seq: 2 }));
  const d = new icd.Deframer();
  const got = d.push(concat([a.subarray(5), b]));
  assert.deepEqual(got.map((p) => p.seq), [2]);
  assert.equal(d.errors, 1);
});

test('deframer: wrong payload length for a known message is dropped as length error', () => {
  const short = icd.frame(icd.MSG.TLM, 1, 0, new Uint8Array(67));
  const good = icd.frame(icd.MSG.EVENT, 2, 0, icd.encodeEvent({ code: 1, severity: 0, channel: 255, value: 1 }));
  const d = new icd.Deframer();
  const got = d.push(concat([short, good]));
  assert.deepEqual(got.map((p) => p.seq), [2]);
  assert.equal(d.stats.length, 1);
  const badLog = new Uint8Array(5 + 32);
  badLog[4] = 2; // claims 2 records, carries 1
  assert.equal(new icd.Deframer().push(icd.frame(icd.MSG.LOG_DATA, 3, 0, badLog)).length, 0);
});

test('deframer: runaway input without delimiter is an overflow, then resync', () => {
  const d = new icd.Deframer();
  const junk = new Uint8Array(5000).fill(0x55);
  const good = icd.frame(icd.MSG.ACK, 9, 0, icd.encodeAck({ cmd_id: 0x80, status: 0, cmd_seq: 1 }));
  const got = d.push(concat([junk, new Uint8Array([0]), good]));
  assert.equal(d.stats.overflow, 1);
  assert.deepEqual(got.map((p) => p.seq), [9]);
});

test('deframer: idle delimiters are ignored, short packets counted', () => {
  const d = new icd.Deframer();
  assert.equal(d.push([0, 0, 0, 0]).length, 0);
  assert.equal(d.errors, 0);
  d.push(concat([icd.cobsEncode([1, 2, 3]), new Uint8Array([0])]));
  assert.equal(d.stats.length, 1);
});

test('deframer fuzz: random bit flips never throw and never yield a corrupted packet', () => {
  const r = rng(2026);
  const frames = makeStream(r, 400);
  const stream = concat(frames.map((f) => f.wire));
  for (let trial = 0; trial < 30; trial++) {
    const s = stream.slice();
    for (let k = 0; k < 20; k++) s[Math.floor(r() * s.length)] ^= 1 << Math.floor(r() * 8);
    const d = new icd.Deframer();
    const got = d.push(s);
    for (const p of got) {
      const ref = frames[p.seq];
      assert.ok(ref, 'packet seq exists');
      assert.deepEqual(p.payload, ref.payload);
    }
    assert.ok(got.length >= frames.length - 45);
  }
});

test('frame rejects payloads above 256 bytes; max packet decodes', () => {
  assert.throws(() => icd.frame(0x3e, 0, 0, new Uint8Array(257)));
  const big = new Uint8Array(256).fill(0xab);
  const w = icd.frame(0x3e, 1, 2, big);
  assert.ok(w.length - 1 <= icd.MAX_COBS);
  const got = new icd.Deframer().push(w);
  assert.equal(got.length, 1);
  assert.deepEqual(got[0].payload, big);
});

test('indexCapture splits frames and unwraps device time across a reboot', () => {
  const frames = [
    icd.frame(icd.MSG.ACK, 0, 10000, icd.encodeAck({ cmd_id: 0x80, status: 0, cmd_seq: 0 })),
    icd.frame(icd.MSG.ACK, 1, 20000, icd.encodeAck({ cmd_id: 0x80, status: 0, cmd_seq: 0 })),
    new Uint8Array([1, 2, 3, 0]),
    icd.frame(icd.MSG.ACK, 0, 100, icd.encodeAck({ cmd_id: 0x80, status: 0, cmd_seq: 0 })),
  ];
  const idx = icd.indexCapture(concat(frames));
  assert.equal(idx.count, 4);
  assert.deepEqual(Array.from(idx.tMs.subarray(0, 4)), [10000, 20000, 20000, 20010]);
});

test('commands: encoders validate arguments and lengths', () => {
  assert.throws(() => icd.encodeCommand(icd.CMD.SET_MODE, { mode: icd.MODE.SAFE }));
  assert.throws(() => icd.encodeCommand(icd.CMD.SET_MODE, { mode: icd.MODE.BOOT }));
  assert.throws(() => icd.encodeCommand(icd.CMD.SET_LIMITS, { ch: 14 }));
  assert.throws(() => icd.encodeCommand(icd.CMD.SET_CAL, { ch: 0, gain: NaN, offset: 0 }));
  assert.throws(() => icd.encodeCommand(0x10, {}));
  for (const [name, id] of Object.entries(icd.CMD)) {
    const args = { mode: 2, ch: 1, gain: 1, offset: 0, first_index: 0, count: 10, enable: 1 };
    const p = icd.encodeCommand(id, args);
    assert.equal(p.length, icd.CMD_PAYLOAD_LEN[id], name);
    assert.equal(icd.payloadLengthOk(id, p.length), true);
  }
  const erase = icd.encodeCommand(icd.CMD.LOG_ERASE);
  assert.equal(X(erase), '53415245');
  assert.deepEqual(icd.decodeCommand(icd.CMD.LOG_DUMP, icd.encodeCommand(icd.CMD.LOG_DUMP, { first_index: 7, count: 99 })), { first_index: 7, count: 99 });
  assert.deepEqual(icd.decodeCommand(icd.CMD.EXC_ENABLE, icd.encodeCommand(icd.CMD.EXC_ENABLE, { enable: true })), { enable: 1 });
  assert.deepEqual(icd.jsonView(icd.decodeCommand(icd.CMD.SET_CAL, icd.encodeCommand(icd.CMD.SET_CAL, { ch: 2, gain: 2, offset: -1.5 }))), { ch: 2, gain: 2, offset: -1.5 });
});

test('host encoder seq wraps at 16 bits', () => {
  const e = new icd.CommandEncoder(0xffff);
  assert.equal(e.build(icd.CMD.PING).seq, 0xffff);
  assert.equal(e.build(icd.CMD.PING).seq, 0);
});
