// control.js : command panel, configuration panel, flash log download.
//
// Only ICD host commands exist here: mode MONITOR, RECORD or CAL, alarm ACK,
// limits, calibration, log dump and erase, excitation on or off, BIT, save
// config, ping, info and config requests. This console has no ignition,
// valve, propellant or pressurisation controls, and the ICD defines none.
import * as icd from './icd.js';
import { ACK_REASON } from './link.js';
import { h, $, setText, setClass, confirmDialog, toast, toCsv, download, stamp, fmtUtc } from './ui.js';

/** Send with user feedback (toast and event log). Returns the history entry. */
export async function sendCmd(link, cmdId, args = {}, text = '') {
  try {
    const e = await link.send(cmdId, args, text);
    const ok = e.statusName === 'OK';
    const what = `${e.name}${text ? ' ' + text : ''}`;
    const rtt = e.rttMs !== null ? ` (${e.rttMs} ms)` : '';
    if (ok) toast(`${what}: OK${rtt}`, 0);
    else if (e.status !== null) toast(`${what} rejected by the device: ${e.statusName}${ACK_REASON[e.status] ? ', ' + ACK_REASON[e.status] : ''}${rtt}`, 1, 7000);
    else toast(`${what}: ${e.statusName}`, 1, 7000);
    return e;
  } catch (err) {
    toast(`${icd.CMD_NAME[cmdId]} not sent: ${err.message}`, 1);
    return null;
  }
}

const MODE_TEXT = {
  [icd.MODE.MONITOR]: 'Acquisition, alarms and streaming. Logging to NOR flash stops if it was running.',
  [icd.MODE.RECORD]: 'MONITOR plus 100 Hz logging to NOR flash.',
  [icd.MODE.CAL]: 'MONITOR plus SET_CAL accepted. Alarm evaluation is inhibited and the master annunciator stays NORMAL while in CAL. Faults stay active.',
};

export async function requestMode(link, store, mode) {
  const cur = store.tlm ? icd.MODE_NAME[store.tlm.mode] : 'unknown';
  const ok = await confirmDialog({
    title: `Change mode to ${icd.MODE_NAME[mode]}`,
    body: h('div', h('p', `Current mode: ${cur}. Requested: ${icd.MODE_NAME[mode]}.`), h('p.muted', MODE_TEXT[mode])),
    confirm: `SET MODE ${icd.MODE_NAME[mode]}`,
    danger: mode === icd.MODE.CAL,
  });
  if (ok) await sendCmd(link, icd.CMD.SET_MODE, { mode }, icd.MODE_NAME[mode]);
}

export class CommandPanel {
  constructor(root, link, store) {
    this.link = link;
    this.store = store;
    const btn = (label, fn, cls = '') => h('button.cmd' + cls, { onclick: fn, type: 'button' }, label);
    this.modeBtns = {};
    for (const m of icd.SETTABLE_MODES) {
      this.modeBtns[m] = btn(icd.MODE_NAME[m], () => requestMode(link, store, m), '.mode-btn');
    }
    this.btns = [];
    const add = (b, cmdId) => {
      b.dataset.cmd = String(cmdId);
      this.btns.push(b);
      return b;
    };
    Object.entries(this.modeBtns).forEach(([, b]) => add(b, icd.CMD.SET_MODE));
    this.note = h('p.cmd-note');
    this.histBody = h('tbody');
    root.append(
      h('div.cmd-groups',
        h('section.card', h('h3', { text: 'MODE' }),
          h('div.kv', h('span.k', { text: 'Device mode' }), h('span.v.big', { 'data-id': 'mode' }, '----')),
          h('div.btn-row', ...Object.values(this.modeBtns)),
          h('p.muted', { text: 'BOOT, BIT and SAFE are entered by the firmware only. SAFE exits only through a passing RUN_BIT.' })),
        h('section.card', h('h3', { text: 'ALARMS' }),
          h('div.btn-row', add(btn('ACK ALARMS', () => sendCmd(link, icd.CMD.ACK_ALARMS)), icd.CMD.ACK_ALARMS)),
          h('p.muted', { text: 'Releases latched warnings whose condition is gone. Same as MASTER ACK (key A).' })),
        h('section.card', h('h3', { text: 'SENSOR EXCITATION' }),
          h('div.btn-row',
            add(btn('EXCITATION ON', () => this.excitation(true)), icd.CMD.EXC_ENABLE),
            add(btn('EXCITATION OFF', () => this.excitation(false)), icd.CMD.EXC_ENABLE)),
          h('p.muted', { text: '5 V supply of the ratiometric sensors (TPS2051 switch). Off makes P1, P2, AIN3 and AIN4 invalid.' })),
        h('section.card', h('h3', { text: 'DIAGNOSTICS' }),
          h('div.btn-row',
            add(btn('PING', () => sendCmd(link, icd.CMD.PING)), icd.CMD.PING),
            add(btn('GET INFO', () => sendCmd(link, icd.CMD.GET_INFO)), icd.CMD.GET_INFO),
            add(btn('RUN BIT', () => this.runBit()), icd.CMD.RUN_BIT))),
        h('section.card', h('h3', { text: 'CONFIGURATION' }),
          h('div.btn-row',
            add(btn('GET CONFIG', () => sendCmd(link, icd.CMD.GET_CONFIG)), icd.CMD.GET_CONFIG),
            add(btn('SAVE CONFIG', () => saveConfig(link)), icd.CMD.SAVE_CONFIG)),
          h('p.muted', { text: 'Limits and calibration are edited on the CONFIG page.' })),
        h('section.card', h('h3', { text: 'FLASH LOG' }),
          h('div.btn-row', add(btn('ERASE LOG', () => this.erase(), '.danger'), icd.CMD.LOG_ERASE)),
          h('p.muted', { text: 'Erases every log record in NOR flash. Download first.' }))),
      h('section.card.safety', h('h3', { text: 'SCOPE' }),
        h('p', { text: 'This console monitors only. It has no ignition, valve, propellant or pressurisation controls; the ICD defines no such command. Every command above gets exactly one ACK from the device.' })),
      this.note);
    this.modeEl = root.querySelector('[data-id="mode"]');
    const histRoot = $('#cmd-history');
    histRoot.append(h('table.grid-table.cmd-table',
      h('thead', h('tr', ...['SEQ', 'COMMAND', 'ARGS', 'SENT UTC', 'ACK', 'RTT ms'].map((x) => h('th', { text: x })))), this.histBody));
    link.onChange(() => this.renderHistory());
    this.renderHistory();
  }

  async excitation(on) {
    const ok = await confirmDialog({
      title: `Sensor excitation ${on ? 'ON' : 'OFF'}`,
      body: on ? 'Enable the 5 V excitation of the ratiometric sensors.' : 'Disable the 5 V excitation. P1, P2, AIN3 and AIN4 become invalid and VEXC drops.',
      confirm: on ? 'EXCITATION ON' : 'EXCITATION OFF',
    });
    if (ok) await sendCmd(this.link, icd.CMD.EXC_ENABLE, { enable: on ? 1 : 0 }, on ? 'ON' : 'OFF');
  }

  async runBit() {
    const ok = await confirmDialog({
      title: 'Run built in test',
      body: 'Runs the BIT. A critical failure puts the unit in SAFE mode; a pass exits SAFE.',
      confirm: 'RUN BIT',
    });
    if (ok) await sendCmd(this.link, icd.CMD.RUN_BIT);
  }

  async erase() {
    const n = this.store.health ? this.store.health.log_records.toLocaleString('en-US') : 'all';
    const ok = await confirmDialog({
      title: 'Erase the flash log',
      body: h('div', h('p', `This erases ${n} log records in NOR flash. It cannot be undone.`),
        h('p.muted', 'Sends LOG_ERASE with the magic word 0x45524153 ("ERAS").')),
      confirm: 'ERASE LOG', danger: true, typeToConfirm: 'ERASE',
    });
    if (ok) await sendCmd(this.link, icd.CMD.LOG_ERASE, { magic: icd.ERASE_MAGIC });
  }

  renderHistory() {
    const rows = this.link.history.slice(0, 60).map((e) => h('tr',
      h('td.num', { text: String(e.seq) }), h('td.mono', { text: e.name }), h('td.mono', { text: e.text || '' }),
      h('td.num', { text: fmtUtc(e.sentMs) }),
      h('td', h('span.chip.' + (e.statusName === 'OK' ? 'sev-ok' : e.statusName === 'PENDING' ? 'sev-info' : 'sev-caution'), {
        text: e.status > 0 ? `REJECTED ${e.statusName}` : e.statusName,
        title: e.status > 0 ? `Rejected by the device: ${ACK_REASON[e.status] ?? e.statusName}` : '',
      })),
      h('td.num', { text: e.rttMs === null ? '' : String(e.rttMs) })));
    this.histBody.replaceChildren(...(rows.length ? rows : [h('tr', h('td.empty', { colspan: 6, text: 'No command sent in this session' }))]));
  }

  update() {
    const can = this.link.canCommand;
    const mode = this.store.tlm ? this.store.tlm.mode : null;
    for (const b of this.btns) {
      const id = Number(b.dataset.cmd);
      const safeBlock = mode === icd.MODE.SAFE && !icd.SAFE_ALLOWED.includes(id);
      b.disabled = !can || safeBlock;
    }
    for (const [m, b] of Object.entries(this.modeBtns)) setClass(b, 'current', Number(m) === mode);
    setText(this.modeEl, mode === null ? '----' : icd.MODE_NAME[mode]);
    setText(this.note, commandNote(this.link, mode));
    setClass(this.note, 'ok', this.link.canCommand && mode !== icd.MODE.SAFE);
  }
}

export function commandNote(link, mode) {
  if (!link.transport) return 'Commands disabled: not connected.';
  if (link.transport.readOnly) return 'Commands disabled: the source is a replay (read only).';
  if (!link.canCommand) return `Commands disabled: link ${link.state}.`;
  if (mode === icd.MODE.SAFE) return 'SAFE mode: only GET INFO, GET CONFIG, PING, RUN BIT and LOG DUMP are accepted.';
  return 'Commands enabled.';
}

export async function saveConfig(link) {
  const ok = await confirmDialog({
    title: 'Save configuration to flash',
    body: 'Persists the current limits and calibration of all channels in the A/B config slots. Clears CFG_DEFAULT.',
    confirm: 'SAVE CONFIG',
  });
  if (ok) await sendCmd(link, icd.CMD.SAVE_CONFIG);
}

// ---------------------------------------------------------------- config
const num = (x, d = 4) => (Number.isFinite(x) ? String(Math.round(x * 10 ** d) / 10 ** d) : 'off');

/** Parse a limit input: blank or "off" = disabled (NaN). Throws on junk. */
export function parseLimit(s) {
  const t = String(s ?? '').trim().toLowerCase();
  if (t === '' || t === 'off' || t === 'nan') return NaN;
  const v = Number(t);
  if (!Number.isFinite(v)) throw new Error(`"${s}" is not a number`);
  return v;
}

/** Ordering rule for enabled limits: wl <= cl < ch <= wh. Returns an error string or ''. */
export function checkLimits({ caution_lo: cl, caution_hi: chh, warning_lo: wl, warning_hi: wh }) {
  const f = Number.isFinite;
  if (f(wl) && f(cl) && wl > cl) return 'warning low must be at or below caution low';
  if (f(chh) && f(wh) && chh > wh) return 'caution high must be at or below warning high';
  if (f(cl) && f(chh) && cl >= chh) return 'caution low must be below caution high';
  if (f(wl) && f(wh) && wl >= wh) return 'warning low must be below warning high';
  if (f(cl) && f(wh) && cl >= wh) return 'caution low must be below warning high';
  if (f(wl) && f(chh) && wl >= chh) return 'warning low must be below caution high';
  return '';
}

export class ConfigPanel {
  constructor(root, link, store) {
    this.link = link;
    this.store = store;
    this.sel = 0;
    this.tbody = h('tbody');
    const cols = ['CH', 'NAME', 'UNIT', 'EN', 'ALM', 'GAIN', 'OFFSET', 'CAUT LO', 'CAUT HI', 'WARN LO', 'WARN HI', 'HYST', 'PERSIST', 'STALE ms', 'SOURCE', ''];
    root.append(h('div.cfg-table-wrap', h('table.grid-table.cfg-table', h('thead', h('tr', ...cols.map((c) => h('th', { text: c })))), this.tbody)));
    const inp = (id, ph) => h('input.num-in', { id, type: 'text', inputmode: 'decimal', placeholder: ph, autocomplete: 'off', spellcheck: 'false' });
    this.ed = {
      title: h('h3'),
      cl: inp('ed-cl', 'off'), chh: inp('ed-ch', 'off'), wl: inp('ed-wl', 'off'), wh: inp('ed-wh', 'off'),
      gain: inp('ed-gain', 'gain'), offset: inp('ed-offset', 'offset'),
      limMsg: h('p.msg'), calMsg: h('p.msg'),
      sendLim: h('button.cmd', { type: 'button', onclick: () => this.sendLimits() }, 'SEND SET_LIMITS'),
      sendCal: h('button.cmd', { type: 'button', onclick: () => this.sendCal() }, 'SEND SET_CAL'),
      revert: h('button.cmd.ghost', { type: 'button', onclick: () => this.load(this.sel) }, 'REVERT'),
    };
    const E = this.ed;
    const field = (label, el) => h('label.field', h('span', { text: label }), el);
    const editor = h('div.cfg-editor',
      h('section.card', E.title,
        h('div.lim-grid', field('Warning low', E.wl), field('Caution low', E.cl), field('Caution high', E.chh), field('Warning high', E.wh)),
        h('p.muted', { text: 'Blank or "off" disables a limit (sent as NaN). Order: warning low <= caution low < caution high <= warning high.' }),
        h('div.btn-row', E.sendLim, E.revert), E.limMsg),
      h('section.card', h('h3', { text: 'CALIBRATION  eng = gain x raw + offset' }),
        h('div.lim-grid.two', field('Gain', E.gain), field('Offset', E.offset)),
        h('p.muted.cal-rule', { text: 'SET_CAL is accepted only in CAL mode.' }),
        h('div.btn-row', E.sendCal), E.calMsg),
      h('section.card', h('h3', { text: 'DEVICE CONFIG' }),
        h('div.btn-row',
          h('button.cmd', { type: 'button', dataset: { cmd: String(icd.CMD.GET_CONFIG) }, onclick: () => sendCmd(link, icd.CMD.GET_CONFIG) }, 'GET CONFIG'),
          h('button.cmd', { type: 'button', dataset: { cmd: String(icd.CMD.SAVE_CONFIG) }, onclick: () => saveConfig(link) }, 'SAVE CONFIG')),
        h('p.muted', { 'data-id': 'cfg-src' }),
        h('p.cmd-note', { 'data-id': 'cfg-cmd-note' })));
    root.append(editor);
    this.cmdNoteEl = editor.querySelector('[data-id="cfg-cmd-note"]');
    this.srcEl = editor.querySelector('[data-id="cfg-src"]');
    this.cmdBtns = [...editor.querySelectorAll('[data-cmd]')];
    store.on('config', () => { this.dirty = true; });
    this.render();
    this.load(0);
  }

  render() {
    const s = this.store;
    const rows = s.config.map((c, ch) => h('tr' + (ch === this.sel ? '.selected' : ''), { onclick: () => this.load(ch) },
      h('td.num', { text: String(ch) }), h('td.mono', { text: s.label(ch) }), h('td.mono', { text: s.unit(ch) }),
      h('td', { text: c.flags & 1 ? 'yes' : 'no' }), h('td', { text: c.flags & 2 ? 'yes' : 'no' }),
      h('td.num', { text: num(c.gain, 5) }), h('td.num', { text: num(c.offset, 5) }),
      h('td.num.lim-c', { text: num(c.caution_lo) }), h('td.num.lim-c', { text: num(c.caution_hi) }),
      h('td.num.lim-w', { text: num(c.warning_lo) }), h('td.num.lim-w', { text: num(c.warning_hi) }),
      h('td.num', { text: num(c.hysteresis) }), h('td.num', { text: String(c.persist) }), h('td.num', { text: String(c.stale_ms) }),
      h('td', h('span.chip' + (s.configFromDevice[ch] ? '.sev-ok' : '.outline.sev-info'), { text: s.configFromDevice[ch] ? 'DEVICE' : 'ICD DEFAULT' })),
      h('td', h('button.mini', { type: 'button', onclick: (e) => { e.stopPropagation(); this.load(ch); } }, 'EDIT'))));
    this.tbody.replaceChildren(...rows);
    const n = s.configFromDevice.filter(Boolean).length;
    setText(this.srcEl, n === 14 ? 'All 14 channels reported by the device (CONFIG).' : `${n} of 14 channels reported by the device; others show ICD defaults. Use GET CONFIG.`);
    this.dirty = false;
  }

  load(ch) {
    this.sel = ch;
    const c = this.store.config[ch];
    const E = this.ed;
    E.title.textContent = `LIMITS  ch ${ch}  ${this.store.label(ch)}  (${this.store.unit(ch)})`;
    const v = (x) => (Number.isFinite(x) ? String(Math.round(x * 1e4) / 1e4) : '');
    E.cl.value = v(c.caution_lo); E.chh.value = v(c.caution_hi); E.wl.value = v(c.warning_lo); E.wh.value = v(c.warning_hi);
    E.gain.value = String(Math.round(c.gain * 1e6) / 1e6); E.offset.value = String(Math.round(c.offset * 1e6) / 1e6);
    E.limMsg.textContent = '';
    E.calMsg.textContent = '';
    this.render();
  }

  async sendLimits() {
    const E = this.ed;
    let lim;
    try {
      lim = { ch: this.sel, caution_lo: parseLimit(E.cl.value), caution_hi: parseLimit(E.chh.value), warning_lo: parseLimit(E.wl.value), warning_hi: parseLimit(E.wh.value) };
    } catch (e) {
      E.limMsg.textContent = e.message;
      return;
    }
    const err = checkLimits(lim);
    if (err) {
      E.limMsg.textContent = err;
      return;
    }
    const label = this.store.label(this.sel);
    const ok = await confirmDialog({
      title: `Set limits of ${label}`,
      body: h('div', h('p', `Caution ${num(lim.caution_lo)} to ${num(lim.caution_hi)}, warning ${num(lim.warning_lo)} to ${num(lim.warning_hi)} ${this.store.unit(this.sel)}.`),
        h('p.muted', 'Takes effect at once in RAM. SAVE CONFIG persists it.')),
      confirm: 'SEND SET_LIMITS',
    });
    if (!ok) return;
    const e = await sendCmd(this.link, icd.CMD.SET_LIMITS, lim, label);
    E.limMsg.textContent = e ? `ACK ${e.statusName}` : 'not sent';
    if (e && e.statusName === 'OK') sendCmd(this.link, icd.CMD.GET_CONFIG);
  }

  async sendCal() {
    const E = this.ed;
    const gain = Number(E.gain.value);
    const offset = Number(E.offset.value);
    if (!Number.isFinite(gain) || !Number.isFinite(offset) || E.gain.value.trim() === '' || E.offset.value.trim() === '') {
      E.calMsg.textContent = 'gain and offset must be numbers';
      return;
    }
    if (gain === 0) {
      E.calMsg.textContent = 'gain must not be zero';
      return;
    }
    const label = this.store.label(this.sel);
    const ok = await confirmDialog({
      title: `Set calibration of ${label}`,
      body: `eng = ${gain} x raw + ${offset}`,
      confirm: 'SEND SET_CAL',
    });
    if (!ok) return;
    const e = await sendCmd(this.link, icd.CMD.SET_CAL, { ch: this.sel, gain, offset }, label);
    E.calMsg.textContent = e ? `ACK ${e.statusName}` : 'not sent';
    if (e && e.statusName === 'OK') sendCmd(this.link, icd.CMD.GET_CONFIG);
  }

  update() {
    if (this.dirty) {
      this.render();
      if (!document.activeElement?.classList.contains('num-in')) this.load(this.sel);
    }
    const can = this.link.canCommand;
    const mode = this.store.tlm ? this.store.tlm.mode : null;
    const safe = mode === icd.MODE.SAFE;
    this.ed.sendLim.disabled = !can || safe;
    this.ed.sendCal.disabled = !can || mode !== icd.MODE.CAL;
    for (const b of this.cmdBtns) b.disabled = !can || (safe && !icd.SAFE_ALLOWED.includes(Number(b.dataset.cmd)));
    const calRule = this.ed.calMsg.parentElement.querySelector('.cal-rule');
    setText(calRule, mode === icd.MODE.CAL ? 'Device is in CAL mode: SET_CAL accepted.'
      : `SET_CAL is accepted only in CAL mode (device mode: ${mode === null ? 'unknown' : icd.MODE_NAME[mode]}).`);
    setClass(calRule, 'warn-text', mode !== icd.MODE.CAL);
    setText(this.cmdNoteEl, commandNote(this.link, mode));
    setClass(this.cmdNoteEl, 'ok', can && !safe);
  }
}

// ------------------------------------------------------------- log dump
export function logCsv(records) {
  return toCsv(
    ['index', 't_ms', 'session', 'mode', 'master', 'fault_mask', 'tc1_degC', 'tc2_degC', 'ain1', 'ain2', 'ain3', 'ain4', 'vbus_V', 'ibus_A', 'cj1_degC', 'crc_ok'],
    records.map((r) => [r.index, r.t_ms, r.session, icd.MODE_NAME[r.mode] ?? r.mode, icd.MASTER_NAME[r.master] ?? r.master,
      '0x' + icd.hex(r.fault_mask, 8), r.tc1, r.tc2, r.ain[0], r.ain[1], r.ain[2], r.ain[3], r.vbus, r.ibus, r.cj1, r.crc_ok ? 1 : 0]),
  );
}

export class LogDump {
  constructor(root, link, store) {
    this.link = link;
    this.store = store;
    this.job = null;
    this.first = h('input.num-in', { type: 'text', inputmode: 'numeric', value: '0' });
    this.count = h('input.num-in', { type: 'text', inputmode: 'numeric', placeholder: 'records' });
    this.btn = h('button.cmd', { type: 'button', dataset: { cmd: String(icd.CMD.LOG_DUMP) }, onclick: () => this.start() }, 'DOWNLOAD CSV');
    this.cancelBtn = h('button.cmd.ghost', { type: 'button', onclick: () => this.finish('cancelled') }, 'STOP');
    this.bar = h('div.meter-fill');
    this.msg = h('p.msg');
    root.append(h('h3', { text: 'FLASH LOG DOWNLOAD (LOG_DUMP to CSV)' }),
      h('div.lim-grid.two', h('label.field', h('span', { text: 'First record' }), this.first), h('label.field', h('span', { text: 'Count' }), this.count)),
      h('div.btn-row', this.btn, this.cancelBtn),
      h('div.meter', h('div.meter-bar', this.bar)), this.msg,
      h('p.muted', { text: 'The device paces LOG_DATA (7 records each, at most 4 per 10 ms), about 2800 records per second, so TLM keeps flowing.' }));
    store.on('logdata', (f) => this.onData(f));
  }

  async start() {
    const first = Number(this.first.value || 0);
    const total = this.store.health ? this.store.health.log_records : 0;
    const count = Number(this.count.value || total);
    if (!Number.isInteger(first) || first < 0 || !Number.isInteger(count) || count <= 0) {
      this.msg.textContent = 'first and count must be positive integers';
      return;
    }
    this.job = { first, count, recs: [], erased: 0, bad: 0, lastMs: Date.now(), t0: Date.now() };
    this.msg.textContent = `requesting ${count} records from ${first}`;
    const e = await sendCmd(this.link, icd.CMD.LOG_DUMP, { first_index: first, count }, `${first}+${count}`);
    if (!e || e.statusName !== 'OK') {
      this.finish(e ? `refused: ${e.statusName}` : 'not sent');
      return;
    }
    this.watch = setInterval(() => {
      if (this.job && Date.now() - this.job.lastMs > 3000) this.finish('stream stopped');
    }, 500);
  }

  onData(f) {
    const j = this.job;
    if (!j) return;
    j.lastMs = Date.now();
    f.records.forEach((r, i) => {
      if (r.erased) j.erased++;
      else {
        if (!r.crc_ok) j.bad++;
        j.recs.push({ index: f.first_index + i, ...r });
      }
    });
    const got = j.recs.length + j.erased;
    this.bar.style.width = Math.min(100, (100 * got) / j.count) + '%';
    const rate = got / Math.max(0.1, (Date.now() - j.t0) / 1000);
    this.msg.textContent = `${got} of ${j.count} records, ${rate.toFixed(0)} per s, CRC errors ${j.bad}, erased ${j.erased}`;
    if (got >= j.count) this.finish('complete');
  }

  finish(why) {
    const j = this.job;
    clearInterval(this.watch);
    this.job = null;
    if (!j) return;
    if (j.recs.length) {
      download(`rems_log_${j.first}_${j.recs.length}_${stamp()}.csv`, logCsv(j.recs));
    }
    this.msg.textContent = `${why}: ${j.recs.length} records saved, ${j.erased} erased, ${j.bad} CRC errors`;
    toast(`Log download ${why}: ${j.recs.length} records`, why === 'complete' ? 0 : 1);
  }

  update() {
    const can = this.link.canCommand;
    this.btn.disabled = !can || !!this.job;
    this.cancelBtn.disabled = !this.job;
    if (!this.count.value && this.store.health && document.activeElement !== this.count) {
      this.count.placeholder = `${this.store.health.log_records} (all)`;
    }
  }
}

