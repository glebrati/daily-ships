// Console logic outside the DOM: store, alarm episodes, chart decimation,
// CSV export, limit editor rules, time formats, and the recordings.
import { test } from 'node:test';
import assert from 'node:assert/strict';
import { readFileSync, existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import path from 'node:path';
import * as icd from '../js/icd.js';
import { TelemetryStore, SampleRing, BucketRing, fmtNum } from '../js/store.js';
import { aggregate, niceRange, niceStep } from '../js/chart.js';
import { csvCell, toCsv, fmtMet, fmtUtcMs, fmtDur } from '../js/ui.js';
import { eventCsv } from '../js/panels.js';
import { parseLimit, checkLimits, logCsv, commandNote } from '../js/control.js';

const DASH = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const DEMO = path.join(DASH, 'recordings', 'demo_faults.rems');
const SIL = path.join(DASH, 'recordings', 'sil_faults_demo.rems');

function replay(file) {
  const bytes = new Uint8Array(readFileSync(file));
  const df = new icd.Deframer();
  const store = new TelemetryStore();
  let host = 1.7e12;
  df.push(bytes, (p) => store.ingest(p, (host += 1)));
  return { df, store, bytes };
}

test('demo recording decodes with exactly the one deliberately corrupted frame', () => {
  const { df, store, bytes } = replay(DEMO);
  assert.equal(df.stats.bytes, bytes.length);
  assert.equal(df.stats.crc, 1);
  assert.equal(df.stats.cobs + df.stats.length + df.stats.overflow + df.stats.unknown, 0);
  assert.deepEqual(store.counts, { INFO: 1, TLM: 8999, HEALTH: 90, EVENT: 38, CONFIG: 14, ACK: 6 });
  assert.equal(store.seqLost, 1, 'the corrupted TLM shows up as one sequence gap');
  assert.equal(store.devMs, 90000);
  assert.ok(store.configFromDevice.every(Boolean));
  assert.equal(store.info.hw_rev, 0xff, 'synthetic data is marked as SIL hardware');
});

test('demo recording: alarm episodes derived from TLM mask edges', () => {
  const { store } = replay(DEMO);
  const list = store.alarms.map((a) => `${a.type} ${a.source} ${a.setMs}..${a.clrMs}`);
  assert.deepEqual(list, [
    'CAUTION TC1 22340..36640',
    'CAUTION P2 25270..26930',
    'WARNING TC1 36640..50000',
    'CAUTION TC2 36840..43340',
    'FAULT TC2_OPEN 52000..66000',
    'FAULT EXC_OC 58000..64000',
    'WARNING VEXC 58040..68000',
    'FAULT AIN1_RANGE 58050..64050',
    'FAULT AIN2_RANGE 58050..64050',
    'FAULT AIN3_RANGE 58050..64050',
    'FAULT AIN4_RANGE 58050..64050',
    'FAULT VEXC_LOW 58100..64100',
    'CAUTION VBUS 74530..79610',
  ]);
  const tc1w = store.alarms[2];
  assert.equal(tc1w.ackMs, 50000, 'ALARM_ACK event acknowledges the latched warning');
  assert.ok(tc1w.peak > tc1w.setValue, 'peak tracks the excursion beyond the set value');
  const vbus = store.alarms[12];
  assert.equal(vbus.dir, -1, 'low side alarm tracks the minimum');
  assert.ok(vbus.peak < vbus.setValue);
  assert.equal(store.alarms[5].cls, 'WARNING', 'EXC_OC is a warning class fault');
  assert.equal(store.openAlarms.size, 0, 'everything is clear at the end');
  assert.equal(store.tlm.master, icd.MASTER.NORMAL);
  assert.equal(store.tlm.mode, icd.MODE.MONITOR);
  const seen = icd.FAULT_NAME.filter((_, b) => (store.faultSeen >> b) & 1);
  assert.deepEqual(seen, ['TC2_OPEN', 'AIN1_RANGE', 'AIN2_RANGE', 'AIN3_RANGE', 'AIN4_RANGE', 'EXC_OC', 'VEXC_LOW']);
});

test('demo recording: events carry decoded names and text', () => {
  const { store } = replay(DEMO);
  const byName = (n) => store.events.find((e) => e.name === n);
  assert.match(byName('FAULT_SET EXC_OC').text, /EXC_OC set: Excitation switch overcurrent/);
  assert.equal(byName('FAULT_SET EXC_OC').sev, 2);
  assert.match(byName('WARNING_SET TC1').text, /^TC1 warning at 200\.\d degC$/);
  assert.deepEqual(store.events.filter((e) => e.name === 'MODE').map((e) => e.text), ['Mode BIT', 'Mode MONITOR', 'Mode RECORD', 'Mode MONITOR']);
  assert.ok(store.events.every((e) => e.src === 'DEV'));
  const csv = eventCsv(store.events);
  const lines = csv.trimEnd().split('\r\n');
  assert.equal(lines.length, store.events.length + 1);
  assert.equal(lines[0], 'host_utc,device_t_s,source,severity,code,event,channel,value,text');
  assert.ok(lines.some((l) => l.includes(',0x0108,FAULT_SET EXC_OC,')));
});

test('SIL capture decodes without errors (skipped until the SIL binary exists)', { skip: !existsSync(SIL) && 'recordings/sil_faults_demo.rems not captured' }, () => {
  const { df, store } = replay(SIL);
  assert.equal(df.errors, 0);
  assert.ok(store.counts.TLM > 1000);
  assert.ok(store.counts.HEALTH > 10);
  assert.ok(store.info, 'INFO at boot');
});

test('invalid samples are stored as NaN so charts break the trace', () => {
  const { store } = replay(DEMO);
  const r = store.raw;
  // TC2 is open from 52 s to 66 s, so the last 30 s window has NaN for TC2 in that range
  let nan = 0;
  let fin = 0;
  for (let i = r.lowerBound(53); i < r.count && r.t[r.phys(i)] < 65; i++) {
    const v = r.v[r.phys(i) * icd.CH_COUNT + icd.CH.TC2];
    if (Number.isNaN(v)) nan++;
    else fin++;
  }
  assert.ok(nan > 1000);
  assert.equal(fin, 0);
});

test('M4 aggregation keeps min, max, first and last per column', () => {
  const ring = new SampleRing(1000);
  for (let i = 0; i < 100; i++) {
    const p = ring.push(i / 100);
    for (let ch = 0; ch < icd.CH_COUNT; ch++) ring.v[p * icd.CH_COUNT + ch] = ch === 0 ? (i % 10 === 5 ? 50 : i) : 0;
  }
  const cols = 10;
  const mk = () => new Float32Array(cols);
  const out = { first: mk(), min: mk(), max: mk(), last: mk(), gap: new Uint8Array(cols) };
  const { lo, hi } = aggregate(ring, 0, icd.CH_COUNT, 0, 1, cols, out, 0.5, false);
  assert.equal(lo, 0);
  assert.equal(hi, 99);
  // column 0 holds samples 0..9 with a spike of 50 at sample 5
  assert.equal(out.first[0], 0);
  assert.equal(out.last[0], 9);
  assert.equal(out.min[0], 0);
  assert.equal(out.max[0], 50);
  // column 9 holds 90..99, the spike at 95 is below the ramp maximum
  assert.equal(out.min[9], 50);
  assert.equal(out.max[9], 99);
});

test('M4 aggregation marks gaps for invalid samples', () => {
  const ring = new SampleRing(100);
  for (let i = 0; i < 40; i++) {
    const p = ring.push(i / 10);
    ring.v[p * icd.CH_COUNT] = i >= 10 && i < 20 ? NaN : 1;
  }
  const cols = 4;
  const mk = () => new Float32Array(cols);
  const out = { first: mk(), min: mk(), max: mk(), last: mk(), gap: new Uint8Array(cols) };
  aggregate(ring, 0, icd.CH_COUNT, 0, 4, cols, out, 0.5, false);
  assert.ok(Number.isNaN(out.min[1]), 'column with only invalid samples is empty');
  assert.equal(out.gap[1], 1);
  assert.equal(out.min[2], 1);
});

test('bucket ring keeps min and max of each 100 ms bucket', () => {
  const b = new BucketRing(100, 100);
  const vals = new Float32Array(icd.CH_COUNT);
  for (let t = 0; t < 1000; t += 10) {
    vals[0] = t % 100 === 50 ? -5 : t;
    b.add(t, vals);
  }
  assert.equal(b.count, 10);
  const p = b.phys(3); // 300..390 ms
  assert.equal(b.min[p * icd.CH_COUNT], -5);
  assert.equal(b.max[p * icd.CH_COUNT], 390);
  assert.equal(b.first[p * icd.CH_COUNT], 300);
  assert.equal(b.last[p * icd.CH_COUNT], 390);
});

test('axis helpers produce round steps', () => {
  assert.equal(niceStep(97, 5), 20);
  assert.equal(niceStep(1, 5), 0.2);
  const r = niceRange(-3.2, 207, 6);
  assert.ok(r.lo <= -3.2 && r.hi >= 207);
});

test('CSV cells are quoted per RFC 4180', () => {
  assert.equal(csvCell('plain'), 'plain');
  assert.equal(csvCell('a,b'), '"a,b"');
  assert.equal(csvCell('say "hi"'), '"say ""hi"""');
  assert.equal(csvCell('two\nlines'), '"two\nlines"');
  assert.equal(csvCell(NaN), '');
  assert.equal(csvCell(null), '');
  assert.equal(csvCell(1.5), '1.5');
  assert.equal(toCsv(['a', 'b'], [[1, 'x,y']]), 'a,b\r\n1,"x,y"\r\n');
});

test('LOG_DUMP records export to CSV', () => {
  const rec = {
    index: 7, t_ms: 12340, session: 3, mode: icd.MODE.RECORD, master: icd.MASTER.CAUTION, fault_mask: 0x104,
    tc1: 25.5, tc2: NaN, ain: [0.5, 0.25, 0, 1], vbus: 12, ibus: 0.2, cj1: 24, crc_ok: true,
  };
  const lines = logCsv([rec]).trimEnd().split('\r\n');
  assert.equal(lines.length, 2);
  assert.equal(lines[1], '7,12340,3,RECORD,CAUTION,0x00000104,25.5,,0.5,0.25,0,1,12,0.2,24,1');
});

test('limit editor: parsing and ordering rules', () => {
  assert.ok(Number.isNaN(parseLimit('')));
  assert.ok(Number.isNaN(parseLimit(' off ')));
  assert.equal(parseLimit('150'), 150);
  assert.equal(parseLimit('-0.5'), -0.5);
  assert.throws(() => parseLimit('12a'));
  const ok = { caution_lo: 0, caution_hi: 50, warning_lo: -10, warning_hi: 60 };
  assert.equal(checkLimits(ok), '');
  assert.equal(checkLimits({ ...ok, caution_lo: NaN, warning_lo: NaN }), '');
  assert.match(checkLimits({ ...ok, warning_lo: 5 }), /warning low/);
  assert.match(checkLimits({ ...ok, caution_hi: 70 }), /caution high/);
  assert.match(checkLimits({ ...ok, caution_lo: 50 }), /caution low must be below caution high/);
  assert.equal(checkLimits({ caution_lo: NaN, caution_hi: NaN, warning_lo: NaN, warning_hi: NaN }), '');
});

test('command availability note', () => {
  assert.match(commandNote({ transport: null }, null), /not connected/);
  assert.match(commandNote({ transport: { readOnly: true } }, null), /replay/);
  assert.match(commandNote({ transport: {}, canCommand: false, state: 'CONNECTING' }, null), /CONNECTING/);
  assert.match(commandNote({ transport: {}, canCommand: true }, icd.MODE.SAFE), /SAFE/);
  assert.equal(commandNote({ transport: {}, canCommand: true }, icd.MODE.MONITOR), 'Commands enabled.');
});

test('time and number formats', () => {
  assert.equal(fmtMet(0), 'T+00:00:00.0');
  assert.equal(fmtMet(3723456), 'T+01:02:03.4');
  assert.equal(fmtMet(null), 'T+--:--:--.-');
  assert.equal(fmtUtcMs(Date.UTC(2026, 11, 9, 13, 4, 5, 67)), '13:04:05.067');
  assert.equal(fmtDur(5.25), '5.3 s');
  assert.equal(fmtDur(125), '2 min 05 s');
  assert.equal(fmtNum(NaN, 0), '----');
  assert.equal(fmtNum(25.04, icd.CH.TC1), '25.0');
  assert.equal(fmtNum(0.2291, icd.CH.IBUS), '0.229');
  assert.equal(fmtNum(-0.03, icd.CH.AIN1), '0.0');
  assert.equal(fmtNum(-0.06, icd.CH.AIN1), '-0.1');
});
