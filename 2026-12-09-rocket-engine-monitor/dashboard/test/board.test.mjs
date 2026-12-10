// BOARD page: the geometry is the routed KiCad file, every part of the board
// belongs to exactly one block, every block and bus points at nets that exist,
// all 26 fault bits and 14 channels are covered, and the status logic follows
// the firmware rules (app_io.c for the LEDs, limit thresholds for channels).
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { createHash } from 'node:crypto';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import * as icd from '../js/icd.js';
import { SampleRing } from '../js/store.js';
import { BOARD_GEOM as G } from '../js/board_geom.js';
import {
  BLOCKS, BUSES, SRC, blockStatus, busState, ledStates, sparkPoints, blockOfRef, boardStats,
  checkOf, CounterWatch, WATCH_S, limitText,
} from '../js/board.js';
import { NODES, LINKS, W as SW, H as SH, nodeText, mcuRows, synopticMarkup } from '../js/synoptic.js';

const DASH = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const ROOT = path.resolve(DASH, '..');
const F = icd.FAULT;
const CH = icd.CH;
const NETS = new Set(G.nets);

function tlm(over = {}) {
  return {
    mode: icd.MODE.MONITOR, master: icd.MASTER.NORMAL, caution_mask: 0, warning_mask: 0,
    valid_mask: (1 << icd.CH_COUNT) - 1, fault_mask: 0, values: new Array(icd.CH_COUNT).fill(1), ...over,
  };
}
const linkStub = (stats = {}) => ({ deframer: { stats: { bytes: 0, frames: 0, crc: 0, cobs: 0, length: 0, overflow: 0, unknown: 0, ...stats } } });
const storeStub = (over = {}) => ({ seqLost: 0, tlmRate: () => 100, label: (c) => icd.CH_NAME?.[c] ?? 'CH' + c, unit: () => '', config: [], ...over });
function ctx(over = {}) {
  return { tlm: tlm(), health: null, info: null, stale: false, flowing: true, unacked: false, source: 'test', store: storeStub(), link: linkStub(), ...over };
}
const block = (id) => BLOCKS.find((b) => b.id === id);
const bus = (id) => BUSES.find((b) => b.id === id);

test('geometry was generated from the current KiCad board', () => {
  const pcb = readFileSync(path.join(ROOT, G.source));
  assert.equal(createHash('sha256').update(pcb).digest('hex').slice(0, 16), G.source_sha256_16,
    'board_geom.js is stale: run tools/make_board_geom.py');
  const s = boardStats();
  assert.deepEqual([s.w, s.h], [100, 76]);
  assert.equal(s.parts, 184);
  assert.equal(s.pads, 578);
  assert.equal(s.tracks, 1493);
  assert.equal(s.vias, 293);
  for (const t of Object.values(G.tracks)) for (const seg of t) assert.ok(seg[5] >= 0 && seg[5] < G.nets.length);
});

test('every part of the board belongs to exactly one block', () => {
  const unassigned = [];
  for (const fp of G.fp) {
    const [ref, group] = fp;
    const owners = BLOCKS.filter((b) => b.groups.includes(group));
    if (group === 'comms/mech') {
      assert.equal(owners.length, 0, `${ref}: mechanical parts are not electronics`);
      assert.equal(blockOfRef(ref), null);
      continue;
    }
    if (owners.length === 0) unassigned.push(ref);
    assert.ok(owners.length <= 1, `${ref} is in ${owners.map((b) => b.id)}`);
    if (owners.length === 1) assert.equal(blockOfRef(ref), owners[0].id);
  }
  assert.deepEqual(unassigned, []);
});

test('blocks are well formed and point at real parts and nets', () => {
  const ids = new Set();
  const refs = new Set(G.fp.map((f) => f[0]));
  for (const b of BLOCKS) {
    assert.ok(!ids.has(b.id), 'duplicate block ' + b.id);
    ids.add(b.id);
    assert.ok(b.name && b.role, b.id);
    for (const r of b.main) {
      assert.ok(refs.has(r), `${b.id}: ${r} is not on the board`);
      assert.equal(blockOfRef(r), b.id, `${b.id}: main part ${r} sits in another block`);
    }
    for (const n of b.nets || []) assert.ok(NETS.has(n), `${b.id}: net ${n} is not on the board`);
  }
  assert.equal(BLOCKS.length, 23);
});

test('buses point at real nets and have a known source', () => {
  for (const b of BUSES) {
    assert.ok(b.nets.length > 0, b.id);
    for (const n of b.nets) assert.ok(NETS.has(n), `${b.id}: net ${n} is not on the board`);
    assert.ok(b.src in SRC, b.id);
  }
});

test('all 26 fault bits and all 14 channels are shown on some block', () => {
  const faults = new Set(BLOCKS.flatMap((b) => b.faults || []));
  assert.equal(icd.FAULT_COUNT, 26);
  for (let f = 0; f < icd.FAULT_COUNT; f++) assert.ok(faults.has(f), 'fault not on the board page: ' + icd.FAULT_NAME[f]);
  const chans = new Set(BLOCKS.flatMap((b) => b.channels || []));
  for (let c = 0; c < icd.CH_COUNT; c++) assert.ok(chans.has(c), 'channel not on the board page: ' + c);
  // every channel alarm colours the block that owns the quantity; V5 is measured on V5_SYS after the
  // OR, so the buck and the USB OR are both candidate causes (as for the V5_TOL fault)
  const shared = { [CH.V5]: ['buck', 'oring'] };
  for (let c = 0; c < icd.CH_COUNT; c++) {
    const owners = BLOCKS.filter((b) => (b.alarmCh ?? b.channels ?? []).includes(c)).map((b) => b.id);
    assert.deepEqual(owners, shared[c] ?? [owners[0]], `channel ${c} alarm colours ${owners.join(', ') || 'nothing'}`);
    assert.ok(owners.length >= 1);
  }
  for (const b of BLOCKS) for (const c of b.alarmCh || []) assert.ok(b.channels.includes(c), `${b.id}: alarm on a channel it does not show`);
});

test('block status: no data, link lost, faults, channel masks', () => {
  const tc1 = block('tc1');
  assert.equal(blockStatus(tc1, ctx({ tlm: null })), 'nodata');
  assert.equal(blockStatus(tc1, ctx({ stale: true })), 'stale');
  assert.equal(blockStatus(tc1, ctx()), 'ok');
  assert.equal(blockStatus(tc1, ctx({ tlm: tlm({ caution_mask: 1 << CH.TC1 }) })), 'caution');
  assert.equal(blockStatus(tc1, ctx({ tlm: tlm({ warning_mask: 1 << CH.TC1 }) })), 'warning');
  assert.equal(blockStatus(tc1, ctx({ tlm: tlm({ caution_mask: 1 << CH.TC2 }) })), 'ok', 'another channel is not this block');
  const vexcWarn = ctx({ tlm: tlm({ warning_mask: 1 << CH.VEXC }) });
  assert.equal(blockStatus(block('exc'), vexcWarn), 'warning', 'the excitation switch owns VEXC');
  assert.equal(blockStatus(block('hk'), vexcWarn), 'ok', 'the sensing divider only measures it');
  assert.equal(blockStatus(block('adc'), ctx({ tlm: tlm({ caution_mask: 1 << CH.AIN2 }) })), 'ok');
  assert.equal(blockStatus(block('ain2'), ctx({ tlm: tlm({ caution_mask: 1 << CH.AIN2 }) })), 'caution');
  const pin = block('pwr_in');
  const warnFault = [F.VBUS_UV, F.VBUS_OV].find((f) => icd.FAULT_CLASS[f] === 'WARNING');
  if (warnFault !== undefined) assert.equal(blockStatus(pin, ctx({ tlm: tlm({ fault_mask: 1 << warnFault }) })), 'warning');
  for (const b of BLOCKS) {
    for (const f of b.faults || []) {
      const st = blockStatus(b, ctx({ tlm: tlm({ fault_mask: 1 << f }) }));
      assert.equal(st, icd.FAULT_CLASS[f] === 'WARNING' ? 'warning' : 'caution', `${b.id} with ${icd.FAULT_NAME[f]}`);
    }
  }
  const dbg = block('debug');
  assert.equal(blockStatus(dbg, ctx()), 'passive');
});

test('MCU check: BIT failure, and overruns only while they are recent', () => {
  const mcu = block('mcu');
  const hl = { loop_overruns: 0, bit_result: 0, cpu_load_permille: 200, tx_dropped: 0 };
  assert.equal(blockStatus(mcu, ctx({ health: hl })), 'ok');
  assert.equal(blockStatus(mcu, ctx({ health: { ...hl, bit_result: 1 } })), 'caution');
  assert.match(checkOf(mcu, ctx({ health: { ...hl, bit_result: 1 } })).why, /^BIT FAIL/);
  assert.equal(blockStatus(mcu, ctx({ health: { ...hl, loop_overruns: 3 }, grew: () => false })), 'ok', 'old overruns are history');
  assert.equal(blockStatus(mcu, ctx({ health: { ...hl, loop_overruns: 3 }, grew: (k) => k === 'overruns' })), 'caution');
});

test('USB check: link errors count only while they are recent', () => {
  const usb = block('usb');
  assert.equal(blockStatus(usb, ctx()), 'ok');
  const bad = ctx({ link: linkStub({ crc: 1 }) });
  assert.equal(blockStatus(usb, bad), 'caution', 'without a watch any error since connect counts');
  assert.equal(blockStatus(usb, { ...bad, grew: () => false }), 'ok');
  assert.equal(blockStatus(usb, { ...bad, grew: (k) => k === 'frame_errors' }), 'caution');
  assert.equal(blockStatus(usb, ctx({ store: storeStub({ seqLost: 2 }), grew: (k) => k === 'seq_lost' })), 'caution');
});

test('counter watch: rises are recent for WATCH_S seconds, resets do not count', () => {
  const w = new CounterWatch();
  w.note('e', 5, 100);
  assert.equal(w.recent('e', 100), false, 'the first value seen is the baseline');
  w.note('e', 5, 101);
  assert.equal(w.recent('e', 101), false);
  w.note('e', 6, 102);
  assert.equal(w.recent('e', 102), true);
  assert.equal(w.recent('e', 102 + WATCH_S), true);
  assert.equal(w.recent('e', 102 + WATCH_S + 0.1), false);
  w.note('e', 0, 200);
  assert.equal(w.recent('e', 200), false, 'a counter that went down is a new link');
  w.note('e', 1, 201);
  assert.equal(w.recent('e', 201), true);
  w.note('e', 1, 5);
  assert.equal(w.recent('e', 5), false, 'time going back (replay restart) clears the history');
  assert.equal(w.recent('nothing', 5), false);
});

test('bus state follows data, faults and the RECORD only flash bus', () => {
  assert.equal(busState(bus('spi1'), ctx({ tlm: null })), 'off');
  assert.equal(busState(bus('spi1'), ctx({ stale: true })), 'off');
  assert.equal(busState(bus('spi1'), ctx({ flowing: false })), 'idle');
  assert.equal(busState(bus('spi1'), ctx()), 'on');
  assert.equal(busState(bus('spi3'), ctx()), 'idle', 'flash is written in RECORD only');
  assert.equal(busState(bus('spi3'), ctx({ tlm: tlm({ mode: icd.MODE.RECORD }) })), 'on');
  assert.equal(busState(bus('spi3'), ctx({ tlm: tlm({ mode: icd.MODE.RECORD, fault_mask: 1 << F.FLASH_COMM }) })), 'fault');
  assert.equal(busState(bus('can'), ctx({ tlm: tlm({ fault_mask: 1 << F.CAN_BUSOFF }) })), 'fault');
  assert.equal(busState(bus('power'), ctx({ tlm: tlm({ fault_mask: 1 << F.VBUS_UV }) })), 'fault');
});

test('LEDs mirror the firmware annunciator logic', () => {
  const M = icd.MODE;
  assert.deepEqual(ledStates(ctx({ tlm: null })), { D5: 'off', D6: 'off', D7: 'off', D8: 'off', D9: 'off', BZ1: 'off' });
  assert.equal(ledStates(ctx()).D6, 'b1', 'RUN blinks 1 Hz in MONITOR');
  assert.equal(ledStates(ctx({ tlm: tlm({ mode: M.CAL }) })).D6, 'b1');
  assert.equal(ledStates(ctx({ tlm: tlm({ mode: M.RECORD }) })).D6, 'on', 'RUN steady in RECORD');
  assert.equal(ledStates(ctx({ tlm: tlm({ mode: M.SAFE }) })).D6, 'b4', 'RUN blinks 4 Hz in SAFE');
  assert.equal(ledStates(ctx({ tlm: tlm({ mode: M.RECORD }) })).D9, 'on', 'LOG on in RECORD');
  assert.equal(ledStates(ctx()).D9, 'off');
  assert.equal(ledStates(ctx()).D7, 'off');
  assert.equal(ledStates(ctx({ tlm: tlm({ caution_mask: 1 << CH.AIN2 }) })).D7, 'on');
  assert.equal(ledStates(ctx({ tlm: tlm({ master: icd.MASTER.CAUTION }) })).D7, 'on');
  const cf = icd.FAULT_CLASS.findIndex((c) => c === 'CAUTION');
  assert.equal(ledStates(ctx({ tlm: tlm({ fault_mask: 1 << cf }) })).D7, 'on', 'caution class fault');
  const warn = { tlm: tlm({ master: icd.MASTER.WARNING }) };
  assert.deepEqual([ledStates(ctx({ ...warn, unacked: true })).D8, ledStates(ctx({ ...warn, unacked: true })).BZ1], ['b2', 'b2']);
  assert.deepEqual([ledStates(ctx({ ...warn, unacked: false })).D8, ledStates(ctx({ ...warn, unacked: false })).BZ1], ['on', 'off']);
  assert.equal(ledStates(ctx({ stale: true })).D5, 'on', 'power LED does not depend on the link');
  assert.equal(ledStates(ctx({ stale: true })).D6, 'off');
});

test('limit text says when the alarm fires', () => {
  assert.equal(limitText({ caution_lo: NaN, caution_hi: 150, warning_lo: NaN, warning_hi: 200 }), 'caution above 150, warning above 200');
  assert.equal(limitText({ caution_lo: 0, caution_hi: 50, warning_lo: -10, warning_hi: 60 }), 'caution outside 0 to 50, warning outside -10 to 60');
  assert.equal(limitText({ caution_lo: 10, caution_hi: NaN, warning_lo: 9, warning_hi: NaN }), 'caution below 10, warning below 9');
  assert.equal(limitText({}), 'caution none, warning none');
});

test('sparkline covers the last 30 s of one channel and skips invalid samples', () => {
  const r = new SampleRing(1000);
  assert.equal(sparkPoints({ raw: r }, CH.TC1), '');
  for (let i = 0; i <= 600; i++) {
    const p = r.push(i * 0.1);
    r.v[p * icd.CH_COUNT + CH.TC1] = i === 300 ? NaN : i;
  }
  const pts = sparkPoints({ raw: r }, CH.TC1).split(' ').map((s) => s.split(',').map(Number));
  assert.ok(pts.length >= 100 && pts.length <= 301, String(pts.length));
  for (const [x, y] of pts) {
    assert.ok(x >= -0.01 && x <= 120.01, 'x in the 120 wide box');
    assert.ok(y >= 0.99 && y <= 25.01, 'y in the 26 high box');
  }
  assert.ok(pts[0][1] > pts[pts.length - 1][1], 'a rising value goes up the box');
  const flat = new SampleRing(10);
  for (let i = 0; i < 5; i++) flat.v[flat.push(i) * icd.CH_COUNT + CH.TC1] = 7;
  assert.ok(sparkPoints({ raw: flat }, CH.TC1).length > 0, 'a flat line still draws');
});

// ---------------------------------------------------------------- synoptic
const NODE = Object.fromEntries(NODES.map((n) => [n.id, n]));
const onEdge = (n, [x, y]) => {
  const inX = x >= n.x - 0.01 && x <= n.x + n.w + 0.01;
  const inY = y >= n.y - 0.01 && y <= n.y + n.h + 0.01;
  return (inY && (Math.abs(x - n.x) < 0.01 || Math.abs(x - n.x - n.w) < 0.01)) || (inX && (Math.abs(y - n.y) < 0.01 || Math.abs(y - n.y - n.h) < 0.01));
};
const segs = (l) => l.pts.slice(1).map((p, i) => [l.pts[i], p]);
const onSeg = ([[x1, y1], [x2, y2]], [x, y]) =>
  (x1 === x2 && Math.abs(x - x1) < 0.01 && y >= Math.min(y1, y2) && y <= Math.max(y1, y2))
  || (y1 === y2 && Math.abs(y - y1) < 0.01 && x >= Math.min(x1, x2) && x <= Math.max(x1, x2));

test('synoptic places every block once, inside the drawing, without overlap', () => {
  const ids = NODES.filter((n) => !n.ext).map((n) => n.id).sort();
  assert.deepEqual(ids, BLOCKS.map((b) => b.id).sort());
  for (const n of NODES) {
    if (n.ext) assert.ok(n.id.startsWith('x_'), n.id);
    assert.ok(n.x >= 0 && n.y >= 0 && n.x + n.w <= SW && n.y + n.h <= SH, `${n.id} outside the drawing`);
  }
  for (let i = 0; i < NODES.length; i++) {
    for (let j = i + 1; j < NODES.length; j++) {
      const a = NODES[i];
      const c = NODES[j];
      const apart = a.x + a.w + 10 <= c.x || c.x + c.w + 10 <= a.x || a.y + a.h + 6 <= c.y || c.y + c.h + 6 <= a.y;
      assert.ok(apart, `${a.id} and ${c.id} overlap or touch`);
    }
  }
});

test('synoptic lines are orthogonal, anchored to the boxes they join, and cross no box', () => {
  const busIds = new Set(BUSES.map((b) => b.id));
  const lids = new Set();
  for (const l of LINKS) {
    assert.ok(!lids.has(l.id), 'duplicate line ' + l.id);
    lids.add(l.id);
    assert.ok(NODE[l.from] && NODE[l.to], `${l.id}: unknown end`);
    assert.ok(l.bus === null || l.bus === 'debug' || busIds.has(l.bus), `${l.id}: unknown bus ${l.bus}`);
    assert.ok(['pwr', 'rail', 'data'].includes(l.kind), l.id);
    for (const [[x1, y1], [x2, y2]] of segs(l)) assert.ok(x1 === x2 || y1 === y2, `${l.id}: diagonal segment`);
    const first = l.pts[0];
    const last = l.pts[l.pts.length - 1];
    const ends = [NODE[l.from], NODE[l.to]];
    assert.ok(ends.some((n) => onEdge(n, first)), `${l.id}: does not start on ${l.from} or ${l.to}`);
    if (l.junction) {
      const joins = LINKS.some((o) => o !== l && segs(o).some((sg) => onSeg(sg, last)));
      assert.ok(joins, `${l.id}: junction end is not on another line`);
    } else {
      const other = ends.find((n) => !onEdge(n, first)) ?? ends[1];
      assert.ok(onEdge(other, last), `${l.id}: does not end on ${other.id}`);
    }
    // no segment runs through the inside of a box
    for (const n of NODES) {
      for (const [[x1, y1], [x2, y2]] of segs(l)) {
        const ix0 = Math.max(Math.min(x1, x2), n.x + 0.5);
        const ix1 = Math.min(Math.max(x1, x2), n.x + n.w - 0.5);
        const iy0 = Math.max(Math.min(y1, y2), n.y + 0.5);
        const iy1 = Math.min(Math.max(y1, y2), n.y + n.h - 0.5);
        assert.ok(!(ix0 <= ix1 && iy0 <= iy1), `${l.id} runs through ${n.id}`);
      }
    }
  }
  // every block with a data path is reached by at least one line
  for (const b of BLOCKS) {
    if (b.id === 'tp') continue; // test points are probed by hand, nothing flows
    assert.ok(LINKS.some((l) => l.from === b.id || l.to === b.id), `${b.id} is not connected`);
  }
});

test('synoptic texts: every box has a value, the MCU box its rows, and the markup is safe', () => {
  const x = ctx({ health: { cpu_load_permille: 237, loop_overruns: 0, bit_result: 0, uptime_s: 75, reset_cause: 0, vdda_v: 3.301, ads_rate_hz: 200, log_fill_permille: 243, tx_dropped: 0 } });
  for (const b of BLOCKS) {
    const [v, sub] = nodeText(b.id, x);
    assert.equal(typeof v, 'string', b.id);
    assert.equal(typeof sub, 'string', b.id);
    if (b.id !== 'mcu') assert.ok(v.length > 0 && v.length <= 15, `${b.id}: value "${v}" too long for its box`);
    if (b.id !== 'mcu') assert.ok(sub.length <= 24, `${b.id}: detail "${sub}" too long for its box`);
  }
  assert.equal(nodeText('ldo', x)[0], '3.301 V');
  assert.equal(nodeText('adc', x)[0], '200 Hz each');
  assert.equal(nodeText('can', ctx({ tlm: tlm({ fault_mask: 1 << F.CAN_BUSOFF }) }))[0], 'BUS OFF');
  assert.equal(nodeText('tc1', ctx({ stale: true }))[0], '----');
  assert.equal(mcuRows(x).length, 8);
  const svg = synopticMarkup();
  assert.ok(!/https?:/.test(svg));
  for (const b of BLOCKS) assert.ok(svg.includes(`data-blk="${b.id}"`), b.id);
});
