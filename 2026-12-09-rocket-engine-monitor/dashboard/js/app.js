// app.js : REMS ground console bootstrap, top bar, pages, render loop.
import * as icd from './icd.js';
import { TelemetryStore, fmtNum } from './store.js';
import { Link } from './link.js';
import { StripChart } from './chart.js';
import { SerialTransport, BridgeTransport, ReplayTransport } from './transports.js';
import { TileGrid } from './tiles.js';
import { FaultMatrix, FaultTable, ActiveAlarms, AlarmHistory, EventLog, HealthPanel } from './panels.js';
import { CommandPanel, ConfigPanel, LogDump, sendCmd } from './control.js';
import { BoardView } from './board.js';
import { $, $$, setText, setClass, fmtUtc, fmtMet, initDialog, toast, download, stamp, reducedMotion } from './ui.js';

const DEMO_URL = 'recordings/demo_faults.rems';
const LINK_STALE_MS = 500; // GSE-005: 50 missed TLM frames at 100 Hz
const C1 = '#338ced';
const C2 = '#e24d8b';
const DASH = [6, 4];

const store = new TelemetryStore({ seconds: 600 });
const link = new Link(store);
const state = {
  page: 'monitor',
  windowSec: 30,
  bridgeStatus: null,
  replay: null,
  unackedWarning: false,
  lastMaster: null,
  lastWarnMask: 0,
  lastWarnFaults: 0,
  reduced: reducedMotion(),
};
const WARNING_FAULT_MASK = icd.FAULT_CLASS.reduce((m, c, b) => (c === 'WARNING' ? m | (1 << b) : m), 0);

// ------------------------------------------------------------ build UI
initDialog();
const tiles = new TileGrid($('#tiles'), store);
const charts = [
  new StripChart($('#chart-temp'), {
    layout: 'shared', minSpan: 10, limitCh: icd.CH.TC1,
    series: [{ ch: 0, color: C1 }, { ch: 1, color: C2 }, { ch: 11, color: C1, dash: DASH }, { ch: 12, color: C2, dash: DASH }],
  }),
  new StripChart($('#chart-press'), {
    layout: 'shared', minSpan: 10, limitCh: icd.CH.AIN1,
    series: [{ ch: 2, color: C1 }, { ch: 3, color: C2 }, { ch: 4, color: C1, dash: DASH }, { ch: 5, color: C2, dash: DASH }],
  }),
  new StripChart($('#chart-power'), {
    layout: 'lanes',
    series: [
      { ch: 6, color: C1, minSpan: 0.5 }, { ch: 7, color: C1, minSpan: 0.02 }, { ch: 8, color: C1, minSpan: 0.2 },
      { ch: 9, color: C1, minSpan: 0.05 }, { ch: 10, color: C1, minSpan: 0.05 },
    ],
  }),
];
const faultMatrix = new FaultMatrix($('#fault-matrix'), store);
const activeAlarms = new ActiveAlarms($('#active-alarms'), store);
const recentEvents = new EventLog($('#recent-events'), store, { compact: true, max: 60 });
const faultTable = new FaultTable($('#fault-table'), store);
const alarmHistory = new AlarmHistory($('#alarm-history'), store);
const eventLog = new EventLog($('#event-log'), store, { max: 500, countEl: $('#ev-count') });
const health = new HealthPanel($('#health'), store, link);
const commands = new CommandPanel($('#commands'), link, store);
const config = new ConfigPanel($('#config'), link, store);
const logDump = new LogDump($('#logdump'), link, store);
const board = new BoardView($('#board'), store, link, () => ({
  stale: linkStale(),
  flowing: !!store.tlm && !linkStale() && link.state === 'connected' && !(state.replay && !state.replay.playing),
  unacked: state.unackedWarning,
  source: sourceDescription().join(', '),
}));

const pages = {
  monitor: [faultMatrix, activeAlarms, recentEvents],
  faults: [faultTable, alarmHistory],
  events: [eventLog],
  system: [health],
  command: [commands, logDump],
  config: [config],
  board: [board],
};

// --------------------------------------------------------------- pages
function showPage(name) {
  if (!pages[name]) return;
  state.page = name;
  for (const t of $$('.tab')) {
    const on = t.dataset.page === name;
    setClass(t, 'active', on);
    t.setAttribute('aria-selected', on ? 'true' : 'false');
  }
  for (const p of $$('.page')) setClass(p, 'active', p.id === 'page-' + name);
  setClass(document.body, 'pg-board', name === 'board'); // the board page has its own KPI row
  if (name === 'events') eventLog.rebuild();
  updatePanels(true);
  for (const c of charts) c.ranges.clear();
}
for (const t of $$('.tab')) t.addEventListener('click', () => showPage(t.dataset.page));
for (const b of $$('[data-goto]')) b.addEventListener('click', () => showPage(b.dataset.goto));

for (const b of $$('#win-seg button')) {
  b.addEventListener('click', () => {
    state.windowSec = Number(b.dataset.win);
    for (const x of $$('#win-seg button')) setClass(x, 'active', x === b);
    for (const c of charts) {
      c.ranges.clear();
      c.dirty = true; // redraw even when no new data arrives (paused or ended replay)
    }
  });
}

// event log filters
for (const c of $$('#page-events input[type=checkbox]')) {
  c.addEventListener('change', () => {
    if (c.dataset.sev !== undefined) eventLog.filter.sev[Number(c.dataset.sev)] = c.checked;
    else eventLog.filter.src[c.dataset.src] = c.checked;
    eventLog.rebuild();
  });
}
$('#ev-search').addEventListener('input', (e) => {
  eventLog.filter.text = e.target.value.trim();
  eventLog.rebuild();
});
$('#ev-export').addEventListener('click', () => eventLog.exportCsv());

// ------------------------------------------------------------ master ACK
async function masterAck() {
  state.unackedWarning = false;
  store.markHostAck();
  updateTop();
  if (link.canCommand) {
    await sendCmd(link, icd.CMD.ACK_ALARMS);
  } else {
    toast(link.transport ? 'Acknowledged on this console only: the source is read only.' : 'Acknowledged on this console only: not connected.', 0);
    store.hostEvent(0, 'MASTER ACK', 'Console side acknowledge (no command link)');
  }
}
$('#ack-btn').addEventListener('click', masterAck);

store.on('tlm', (f) => {
  const newWarnBits = f.warning_mask & ~state.lastWarnMask;
  const wf = f.fault_mask & WARNING_FAULT_MASK;
  const newWarnFaults = wf & ~state.lastWarnFaults;
  if ((f.master === icd.MASTER.WARNING && state.lastMaster !== icd.MASTER.WARNING) || newWarnBits || newWarnFaults) {
    if (f.master === icd.MASTER.WARNING) state.unackedWarning = true;
  }
  if (f.master !== icd.MASTER.WARNING) state.unackedWarning = false;
  state.lastMaster = f.master;
  state.lastWarnMask = f.warning_mask;
  state.lastWarnFaults = wf;
});

// ---------------------------------------------------------- keyboard
document.addEventListener('keydown', (e) => {
  if (e.ctrlKey || e.metaKey || e.altKey) return;
  const tag = (e.target && e.target.tagName) || '';
  if (['INPUT', 'TEXTAREA', 'SELECT'].includes(tag) || $('#dlg').open) return;
  if (e.key === 'a' || e.key === 'A') {
    e.preventDefault();
    masterAck();
  } else if (/^[1-7]$/.test(e.key)) {
    showPage(Object.keys(pages)[Number(e.key) - 1]);
  } else if (e.key === ' ' && state.replay) {
    e.preventDefault();
    toggleReplay();
  }
});

// -------------------------------------------------------- connections
async function connect(transport) {
  try {
    await link.connect(transport);
  } catch (e) {
    if (e && e.name !== 'NotFoundError') toast(`${transport.label}: ${e.message}`, 1);
    return false;
  }
  state.replay = transport.kind === 'replay' ? transport : null;
  state.unackedWarning = false;
  state.lastMaster = null;
  state.lastWarnMask = 0;
  state.lastWarnFaults = 0;
  for (const c of charts) c.ranges.clear();
  eventLog.rebuild();
  recentEvents.rebuild();
  config.render();
  tiles.layoutBars();
  setupReplayBar();
  return true;
}

async function startReplay(bytes, name, opts = {}) {
  const r = new ReplayTransport(bytes, name);
  r.setSpeed(opts.speed ?? 1);
  if (!(await connect(r))) return null;
  r.onProgress = updateReplayBar;
  if (opts.autoplay !== false) r.play();
  updateReplayBar(r);
  return r;
}

async function loadUrl(url, opts) {
  const res = await fetch(url, { cache: 'no-store' });
  if (!res.ok) throw new Error(`${url}: HTTP ${res.status}`);
  return startReplay(new Uint8Array(await res.arrayBuffer()), url.split('/').pop(), opts);
}

$('#btn-serial').addEventListener('click', () => {
  if (!SerialTransport.supported()) {
    toast('Web Serial is not available in this browser. Use Chromium or Edge, or the bridge.', 1, 6000);
    return;
  }
  connect(new SerialTransport());
});
$('#btn-bridge').addEventListener('click', async () => {
  const st = await BridgeTransport.probe();
  if (!st) {
    toast('No bridge found at this address.', 1);
    return;
  }
  state.bridgeStatus = st;
  connect(new BridgeTransport('', st));
});
$('#file-in').addEventListener('change', async (e) => {
  const f = e.target.files && e.target.files[0];
  if (!f) return;
  await startReplay(new Uint8Array(await f.arrayBuffer()), f.name);
  e.target.value = '';
});
$('#btn-demo').addEventListener('click', async () => {
  try {
    await loadUrl(DEMO_URL, { speed: 1 });
  } catch (err) {
    toast(`Demo not loadable here (${err.message}). Use OPEN .REMS and pick dashboard/recordings/demo_faults.rems.`, 1, 7000);
  }
});
$('#btn-disconnect').addEventListener('click', async () => {
  await link.disconnect();
  state.replay = null;
  setupReplayBar();
});
$('#btn-capture').addEventListener('click', () => {
  const b = link.captureBlob();
  if (b && b.size) download(`${stamp()}.rems`, b, 'application/octet-stream');
  else toast('Nothing captured yet.', 0);
});

// --------------------------------------------------------------- replay
function setupReplayBar() {
  $('#replay-bar').hidden = !state.replay;
  $('#hint').hidden = !!link.transport;
  if (state.replay) {
    setText($('#rp-name'), state.replay.name);
    updateReplayBar(state.replay);
  }
}

function toggleReplay() {
  const r = state.replay;
  if (!r) return;
  if (r.playing) r.pause();
  else if (r.ended) restartReplay();
  else r.play();
}

async function restartReplay() {
  const r = state.replay;
  if (!r) return;
  await startReplay(r.bytes, r.name, { speed: r.speed });
}

function updateReplayBar(r) {
  if (r !== state.replay) return;
  setText($('#rp-play'), r.playing ? 'PAUSE' : r.ended ? 'REPLAY' : 'PLAY');
  $('#rp-fill').style.width = (r.progress * 100).toFixed(2) + '%';
  setText($('#rp-pos'), `${(Math.min(r.clockMs, r.durationMs) / 1000).toFixed(1)} / ${(r.durationMs / 1000).toFixed(1)} s`);
  for (const b of $$('#rp-speed button')) setClass(b, 'active', Number(b.dataset.speed) === r.speed);
}
$('#rp-play').addEventListener('click', toggleReplay);
$('#rp-restart').addEventListener('click', restartReplay);
for (const b of $$('#rp-speed button')) b.addEventListener('click', () => state.replay?.setSpeed(Number(b.dataset.speed)));

// --------------------------------------------------------------- top bar
const top = {
  lamp: $('#link-lamp'), linkText: $('#link-text'), linkSub: $('#link-sub'), src: $('#source-text'), srcSub: $('#source-sub'),
  mode: $('#mode-text'), modeSub: $('#mode-sub'), master: $('#master'), masterText: $('#master-text'), masterSub: $('#master-sub'),
  ack: $('#ack-btn'), recNor: $('#rec-nor'), recCap: $('#rec-cap'), recCapText: $('#rec-cap-text'), utc: $('#clock-utc'), met: $('#clock-met'),
  counters: $('#counters'), badgeFaults: $('#badge-faults'),
};

function linkStale() {
  if (!link.transport || !store.tlm) return false;
  if (state.replay) return false; // replay time is frozen when paused
  return Date.now() - store.tlmHostMs > LINK_STALE_MS;
}

function sourceDescription() {
  const t = link.transport;
  const sil = store.info && store.info.hw_rev === 0xff;
  if (!t) return ['NONE', 'no hardware exists yet'];
  if (t.kind === 'replay') return ['REPLAY', t.name + (sil ? ' (simulated)' : '')];
  if (t.kind === 'bridge') {
    const k = link.bridge?.source?.kind ?? state.bridgeStatus?.source?.kind ?? '?';
    if (k === 'sil') return ['SIL SIMULATOR', 'via local bridge'];
    if (k === 'replay') return ['REPLAY', 'via local bridge, ' + (link.bridge?.source?.detail ?? '')];
    if (k === 'serial') return [sil ? 'SIL (SERIAL)' : 'HARDWARE', 'serial via bridge'];
    return ['BRIDGE', k];
  }
  return [sil ? 'SIL (SERIAL)' : 'HARDWARE', 'Web Serial ' + (t.detail ?? '')];
}

function updateTop() {
  const s = store;
  const stale = linkStale();
  const t = link.transport;
  let lampCls = 'off';
  let linkTxt = 'NO LINK';
  if (t) {
    if (link.state === 'connected' || link.state === 'ended') {
      lampCls = stale || !s.tlm ? 'caution' : 'ok';
      linkTxt = stale ? 'LINK LOST' : s.tlm ? `${t.label} ${Math.round(s.tlmRate())} Hz` : `${t.label} NO TLM`;
      if (state.replay && !state.replay.playing) linkTxt = state.replay.ended ? 'REPLAY END' : 'REPLAY PAUSED';
    } else {
      lampCls = 'caution';
      linkTxt = `${t.label} ${link.state.toUpperCase()}`;
    }
  }
  top.lamp.className = 'lamp ' + lampCls;
  setText(top.linkText, linkTxt);
  const errs = link.deframer.errors;
  setText(top.linkSub, t ? `rx err ${errs}  lost ${s.seqLost}` : 'not connected');
  setClass(top.linkSub, 'warn-text', errs > 0);
  const [src, srcSub] = sourceDescription();
  setText(top.src, src);
  setText(top.srcSub, srcSub);
  setClass(top.src, 'sim', src !== 'HARDWARE' && src !== 'NONE');

  const f = s.tlm;
  setText(top.mode, f ? icd.MODE_NAME[f.mode] ?? 'MODE ' + f.mode : '----');
  setText(top.modeSub, f ? (f.mode === icd.MODE.CAL ? 'alarms inhibited' : f.mode === icd.MODE.SAFE ? 'excitation off' : f.mode === icd.MODE.RECORD ? 'logging 100 Hz' : ' ') : ' ');
  top.mode.className = 'tb-value mode-' + (f ? icd.MODE_NAME[f.mode]?.toLowerCase() : 'none');

  let mcls = 'st-nodata';
  let mtxt = 'NO DATA';
  let msub = ' ';
  if (f && stale) {
    mcls = 'st-nodata';
    mtxt = 'LINK LOST';
  } else if (f) {
    mtxt = icd.MASTER_NAME[f.master] ?? '?';
    mcls = ['st-normal', 'st-caution', 'st-warning'][f.master] ?? 'st-nodata';
    const nW = popcount(f.warning_mask) + popcount(f.fault_mask & WARNING_FAULT_MASK);
    const nC = popcount(f.caution_mask) + popcount(f.fault_mask & ~WARNING_FAULT_MASK);
    msub = nW || nC ? `${nW} warning  ${nC} caution` : 'all channels nominal';
    if (f.master === icd.MASTER.WARNING && state.unackedWarning) {
      mcls += state.reduced ? ' unack-static' : ' unack';
      msub = 'UNACKNOWLEDGED  press A';
    }
  }
  if (top.master.className !== 'annunciator ' + mcls) top.master.className = 'annunciator ' + mcls;
  setText(top.masterText, mtxt);
  setText(top.masterSub, msub);
  setClass(top.ack, 'attention', state.unackedWarning);

  setClass(top.recNor, 'on', !!f && f.mode === icd.MODE.RECORD && !stale);
  const bridgeRec = link.bridge?.recording;
  const capOn = !!(t && t.kind !== 'replay' && (bridgeRec || link.capture));
  setClass(top.recCap, 'on', capOn && link.state === 'connected');
  setText(top.recCapText, bridgeRec ? 'BRIDGE FILE' : t && t.kind === 'serial' ? 'BROWSER CAPTURE' : 'CAPTURE');
  top.recCapText.parentElement.title = bridgeRec ? `bridge writes recordings/${bridgeRec}` : 'bytes kept in this browser; SAVE CAPTURE writes a .rems file';

  setText(top.utc, fmtUtc(Date.now()));
  setText(top.met, fmtMet(s.metMs()));
  const nF = f ? popcount(f.fault_mask) : 0;
  setText(top.badgeFaults, nF ? String(nF) : '');
  setClass(top.badgeFaults, 'warn', !!f && (f.fault_mask & WARNING_FAULT_MASK) !== 0);

  $('#btn-disconnect').disabled = !t;
  $('#btn-capture').disabled = !(t && t.kind !== 'replay');
  const kb = (n) => (n > 1048576 ? (n / 1048576).toFixed(1) + ' MB' : (n / 1024).toFixed(0) + ' kB');
  const ds = link.deframer.stats;
  setText(top.counters, t ? `rx ${kb(ds.bytes)}  frames ${ds.frames}  crc ${ds.crc}  cobs ${ds.cobs}  len ${ds.length + ds.overflow}  seq lost ${s.seqLost}  unknown ${ds.unknown}` : '');
}

function popcount(x) {
  let n = 0;
  for (let v = x >>> 0; v; v &= v - 1) n++;
  return n;
}

// ------------------------------------------------------------ render loop
function updatePanels(force = false) {
  for (const p of pages[state.page]) p.update(force);
  setText($('#health-age'), store.health ? `HEALTH at device t ${(store.healthDevMs / 1000).toFixed(1)} s, 1 Hz` : 'waiting for HEALTH (1 Hz)');
}

function chartView() {
  const f = store.tlm;
  const stale = linkStale();
  const current = new Array(icd.CH_COUNT).fill(NaN);
  if (f && !stale) for (let ch = 0; ch < icd.CH_COUNT; ch++) if ((f.valid_mask >> ch) & 1) current[ch] = f.values[ch];
  return {
    labels: store.labels,
    units: store.config.map((c, i) => store.unit(i)),
    fmt: (x, ch) => fmtNum(x, ch),
    current,
  };
}

let lastChart = 0;
let lastTiles = 0;
let lastPanels = 0;
let lastVersion = -1;
function frame(now) {
  const chartEvery = state.reduced ? 250 : 50;
  if (state.page === 'monitor' && now - lastChart >= chartEvery) {
    const changed = store.version !== lastVersion || charts.some((c) => c.dirty);
    if (changed || now - lastChart > 1000) {
      const view = chartView();
      for (const c of charts) c.draw(store, state.windowSec, view);
      lastVersion = store.version;
    }
    lastChart = now;
  }
  if (now - lastTiles >= 100) {
    tiles.update(linkStale());
    updateTop();
    lastTiles = now;
  }
  if (now - lastPanels >= 250) {
    updatePanels();
    lastPanels = now;
  }
  requestAnimationFrame(frame);
}

if (typeof matchMedia !== 'undefined') {
  matchMedia('(prefers-reduced-motion: reduce)').addEventListener?.('change', (e) => { state.reduced = e.matches; });
}
link.onChange(() => {
  updateTop();
  setupReplayBar();
});
store.on('alarm', () => { /* tables refresh on their own cadence */ });

// ----------------------------------------------------------------- start
async function boot() {
  const q = new URLSearchParams(location.search);
  if (q.get('page')) showPage(q.get('page'));
  if (q.get('window')) $(`#win-seg button[data-win="${q.get('window')}"]`)?.click();
  $('#btn-serial').title = SerialTransport.supported() ? 'Connect to the board USB CDC port (921600 baud)' : 'Web Serial needs a Chromium based browser';
  if (location.protocol === 'file:') {
    $('#btn-demo').title = 'From file:// the browser cannot fetch files; use OPEN .REMS';
  }
  requestAnimationFrame(frame);
  const rp = q.get('replay');
  if (rp) {
    try {
      await loadUrl(rp, { speed: Number(q.get('speed') || 1), autoplay: q.get('autoplay') !== '0' });
    } catch (e) {
      toast(e.message, 1, 8000);
    }
    return;
  }
  if (location.protocol === 'file:') {
    // no bridge behind a file:// page; probing would only log a blocked fetch
    $('#btn-bridge').title = 'Open the console through dashboard/bridge/bridge.py to use the bridge';
    return;
  }
  const st = await BridgeTransport.probe();
  if (st) {
    state.bridgeStatus = st;
    $('#btn-bridge').disabled = false;
    $('#btn-bridge').title = `Local bridge: ${st.source.kind} ${st.source.detail}`;
    if (st.source.kind !== 'none') await connect(new BridgeTransport('', st));
  } else {
    $('#btn-bridge').title = 'Open this page through dashboard/bridge/bridge.py to use the bridge';
  }
}

// Test and automation hook (screenshots, debugging from the console).
window.remsConsole = { store, link, state, showPage, startReplay, loadUrl, masterAck, icd };
boot();
