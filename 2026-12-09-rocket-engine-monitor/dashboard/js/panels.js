// panels.js : fault annunciator and table, alarm views, event log, system health.
import * as icd from './icd.js';
import { fmtNum } from './store.js';
import { h, setText, setClass, fmtUtcMs, fmtDev, fmtDur, toCsv, download, stamp } from './ui.js';

const SEV_CLASS = ['sev-info', 'sev-caution', 'sev-warning'];
const sevChip = (sev) => h('span.chip.' + SEV_CLASS[sev], { text: icd.SEVERITY_NAME[sev] });
const devS = (ms) => (ms === null || ms === undefined ? '' : (ms / 1000).toFixed(2));

// ------------------------------------------------------------ fault lamps
export class FaultMatrix {
  constructor(root, store) {
    this.store = store;
    this.lamps = [];
    for (let bit = 0; bit < icd.FAULT_COUNT; bit++) {
      const el = h('div.flamp.' + icd.FAULT_CLASS[bit].toLowerCase(), {
        title: `bit ${bit} ${icd.FAULT_NAME[bit]} (${icd.FAULT_CLASS[bit].toLowerCase()})\n${icd.FAULT_DESC[bit]}`,
      }, h('span.fl-bit', { text: String(bit).padStart(2, '0') }), h('span.fl-name', { text: icd.FAULT_NAME[bit] }));
      root.append(el);
      this.lamps.push(el);
    }
  }

  update() {
    const active = this.store.tlm ? this.store.tlm.fault_mask : 0;
    const sticky = (this.store.health ? this.store.health.fault_sticky : 0) | this.store.faultSeen;
    for (let bit = 0; bit < icd.FAULT_COUNT; bit++) {
      const b = 1 << bit;
      setClass(this.lamps[bit], 'on', (active & b) !== 0);
      setClass(this.lamps[bit], 'sticky', !(active & b) && (sticky & b) !== 0);
    }
  }
}

export class FaultTable {
  constructor(root, store) {
    this.store = store;
    this.rows = [];
    const tbody = h('tbody');
    root.append(h('table.grid-table.fault-table',
      h('thead', h('tr', ...['BIT', 'FAULT', 'CLASS', 'STATE', 'SETS', 'LAST SET t s', 'LAST CLEAR t s', 'DESCRIPTION'].map((x) => h('th', { text: x })))),
      tbody));
    for (let bit = 0; bit < icd.FAULT_COUNT; bit++) {
      const cells = {
        state: h('td.state'), sets: h('td.num'), set: h('td.num'), clr: h('td.num'),
      };
      const tr = h('tr', h('td.num', { text: String(bit) }), h('td.mono', { text: icd.FAULT_NAME[bit] }),
        h('td', h('span.chip.' + (icd.FAULT_CLASS[bit] === 'WARNING' ? 'sev-warning' : 'sev-caution') + '.outline', { text: icd.FAULT_CLASS[bit] })),
        cells.state, cells.sets, cells.set, cells.clr, h('td.desc', { text: icd.FAULT_DESC[bit] }));
      tbody.append(tr);
      this.rows.push({ tr, ...cells });
    }
    this.summary = root.parentElement.querySelector('.fault-summary');
  }

  update() {
    const s = this.store;
    const active = s.tlm ? s.tlm.fault_mask : 0;
    const devSticky = s.health ? s.health.fault_sticky : 0;
    let nAct = 0;
    let nSticky = 0;
    for (let bit = 0; bit < icd.FAULT_COUNT; bit++) {
      const b = 1 << bit;
      const r = this.rows[bit];
      const st = s.faultStats[bit];
      const on = (active & b) !== 0;
      const sticky = !on && ((devSticky | s.faultSeen) & b) !== 0;
      nAct += on ? 1 : 0;
      nSticky += sticky ? 1 : 0;
      setText(r.state, on ? 'ACTIVE' : sticky ? 'STICKY' : 'CLEAR');
      setClass(r.tr, 'active', on);
      setClass(r.tr, 'cls-warning', icd.FAULT_CLASS[bit] === 'WARNING');
      setClass(r.tr, 'sticky', sticky);
      setText(r.sets, st.count ? String(st.count) : '');
      setText(r.set, devS(st.lastSetMs));
      setText(r.clr, devS(st.lastClrMs));
    }
    if (this.summary) {
      setText(this.summary, `${nAct} active, ${nSticky} sticky since boot. Sticky = device HEALTH.fault_sticky or seen by this console.`);
    }
  }
}

// ---------------------------------------------------------------- alarms
export class ActiveAlarms {
  constructor(root, store) {
    this.root = root;
    this.store = store;
    this.key = '';
  }

  update() {
    const s = this.store;
    const open = [...s.openAlarms.values()].sort((a, b) => (b.cls === 'WARNING') - (a.cls === 'WARNING') || b.setMs - a.setMs);
    const key = open.map((a) => a.key).join(',') + '|' + (s.tlm ? s.tlm.warning_mask : '');
    if (!open.length) {
      if (this.key !== 'none') this.root.replaceChildren(h('div.empty', { text: 'No active alarm or fault' }));
      this.key = 'none';
      return;
    }
    if (key !== this.key) {
      this.root.replaceChildren(...open.map((a) => h('div.alarm-row', { dataset: { key: a.key } },
        h('span.chip.' + (a.cls === 'WARNING' ? 'sev-warning' : 'sev-caution'), { text: a.type === 'FAULT' ? 'FAULT' : a.type }),
        h('span.al-src', { text: a.source }),
        h('span.al-val'),
        h('span.al-since'))));
      this.key = key;
    }
    for (const row of this.root.children) {
      const a = s.openAlarms.get(row.dataset.key);
      if (!a) continue;
      const val = a.ch !== null && s.tlm ? fmtNum(s.tlm.values[a.ch], a.ch) + ' ' + a.unit : icd.FAULT_DESC[icd.FAULT[a.source]] ?? '';
      setText(row.children[2], val);
      setText(row.children[3], fmtDur((s.devMs - a.setMs) / 1000));
    }
  }
}

export class AlarmHistory {
  constructor(root, store) {
    this.store = store;
    this.tbody = h('tbody');
    root.append(h('table.grid-table.alarm-table',
      h('thead', h('tr', ...['#', 'TYPE', 'SOURCE', 'SET t s', 'VALUE', 'PEAK', 'CLEAR t s', 'DURATION', 'ACK t s'].map((x) => h('th', { text: x })))),
      this.tbody));
    this.ver = -1;
  }

  update() {
    const s = this.store;
    const list = s.alarms.slice(-300).reverse();
    const sig = list.length + ':' + (list[0]?.id ?? 0) + ':' + list.filter((a) => a.clrMs === null).length + ':' + (s.lastAckDevMs ?? 0);
    if (sig === this.ver && !s.openAlarms.size) return;
    this.ver = sig;
    const rows = list.map((a) => {
      const open = a.clrMs === null;
      const dur = ((open ? s.devMs : a.clrMs) - a.setMs) / 1000;
      const v = (x) => (a.ch === null ? '' : fmtNum(x, a.ch) + ' ' + a.unit);
      return h('tr' + (open ? '.open' : ''),
        h('td.num', { text: String(a.id) }),
        h('td', h('span.chip.' + (a.cls === 'WARNING' ? 'sev-warning' : 'sev-caution') + (open ? '' : '.outline'), { text: a.type })),
        h('td.mono', { text: a.source }), h('td.num', { text: devS(a.setMs) }), h('td.num', { text: v(a.setValue) }),
        h('td.num', { text: v(a.peak) }), h('td.num', { text: open ? 'ACTIVE' : devS(a.clrMs) }),
        h('td.num', { text: fmtDur(dur) }), h('td.num', { text: devS(a.ackMs) }));
    });
    this.tbody.replaceChildren(...(rows.length ? rows : [h('tr', h('td.empty', { colspan: 9, text: 'No alarm recorded in this session' }))]));
  }
}

// -------------------------------------------------------------- event log
export function eventCsv(events) {
  return toCsv(
    ['host_utc', 'device_t_s', 'source', 'severity', 'code', 'event', 'channel', 'value', 'text'],
    events.map((e) => [
      new Date(e.hostMs).toISOString(), fmtDev(e.devMs), e.src, icd.SEVERITY_NAME[e.sev],
      e.code === null ? '' : '0x' + icd.hex(e.code, 4), e.name, e.chan, e.value, e.text,
    ]),
  );
}

export class EventLog {
  /**
   * @param {HTMLElement} root container
   * @param {object} opt {compact: bool, max: rows}
   */
  constructor(root, store, opt = {}) {
    this.store = store;
    this.compact = !!opt.compact;
    this.max = opt.max ?? 400;
    this.filter = { sev: [true, true, true], src: { DEV: true, HOST: true }, text: '' };
    this.lastId = 0;
    this.tbody = h('tbody');
    const cols = this.compact ? ['DEVICE t s', 'SEV', 'EVENT', 'DETAIL'] : ['HOST UTC', 'DEVICE t s', 'SRC', 'SEV', 'CODE', 'EVENT', 'DETAIL'];
    this.table = h('table.grid-table.event-table' + (this.compact ? '.compact' : ''),
      h('thead', h('tr', ...cols.map((x) => h('th', { text: x })))), this.tbody);
    root.append(this.table);
    this.countEl = opt.countEl || null;
  }

  match(e) {
    const f = this.filter;
    if (!f.sev[e.sev] || !f.src[e.src]) return false;
    if (f.text) {
      const t = f.text.toLowerCase();
      if (!(`${e.name} ${e.text} ${e.chan}`.toLowerCase().includes(t))) return false;
    }
    return true;
  }

  filtered() {
    return this.store.events.filter((e) => this.match(e));
  }

  row(e) {
    const tr = h('tr.' + SEV_CLASS[e.sev]);
    if (this.compact) {
      tr.append(h('td.num', { text: devS(e.devMs) }), h('td', sevChip(e.sev)), h('td.mono.ev-name', { text: e.name }), h('td.desc', { text: e.text }));
    } else {
      tr.append(h('td.num', { text: fmtUtcMs(e.hostMs) }), h('td.num', { text: fmtDev(e.devMs) }), h('td.mono', { text: e.src }),
        h('td', sevChip(e.sev)), h('td.mono', { text: e.code === null ? '' : '0x' + icd.hex(e.code, 4) }),
        h('td.mono.ev-name', { text: e.name }), h('td.desc', { text: e.text }));
    }
    return tr;
  }

  rebuild() {
    const list = this.filtered().slice(-this.max).reverse();
    this.tbody.replaceChildren(...list.map((e) => this.row(e)));
    this.lastId = this.store.eventSeq;
    this._count();
  }

  update() {
    const s = this.store;
    if (s.eventSeq === this.lastId) return;
    if (s.eventSeq < this.lastId || !s.events.length) {
      this.rebuild();
      return;
    }
    const fresh = [];
    for (let i = s.events.length - 1; i >= 0 && s.events[i].id > this.lastId; i--) {
      if (this.match(s.events[i])) fresh.push(s.events[i]);
      if (fresh.length >= this.max) break;
    }
    this.lastId = s.eventSeq;
    if (!fresh.length) return;
    const frag = document.createDocumentFragment();
    for (const e of fresh) frag.append(this.row(e));
    this.tbody.prepend(frag);
    while (this.tbody.children.length > this.max) this.tbody.lastChild.remove();
    this._count();
  }

  _count() {
    if (this.countEl) setText(this.countEl, `${this.filtered().length} of ${this.store.events.length} events`);
  }

  exportCsv() {
    download(`rems_events_${stamp()}.csv`, eventCsv(this.filtered()));
  }
}

// ---------------------------------------------------------------- health
function kv(label, id, extra = '') {
  return h('div.kv' + extra, h('span.k', { text: label }), h('span.v', { 'data-id': id, text: '----' }));
}

export class HealthPanel {
  constructor(root, store, link) {
    this.store = store;
    this.link = link;
    const bits = Object.keys(icd.BIT);
    const rsts = Object.keys(icd.RST);
    root.append(
      h('div.health-grid',
        h('section.card', h('h3', { text: 'PROCESSOR' }),
          h('div.meter', h('div.meter-head', h('span', { text: 'CPU load' }), h('span.v', { 'data-id': 'cpu' })), h('div.meter-bar', h('div.meter-fill', { 'data-id': 'cpu-bar' }))),
          kv('Loop overruns (100 Hz deadline)', 'overruns'), kv('Uptime', 'uptime'), kv('Boot count', 'boot'),
          kv('VDDA (3.20 to 3.40 V)', 'vdda'), kv('ADS1220 rate per channel', 'ads'), kv('MAX31856 rate', 'tc')),
        h('section.card', h('h3', { text: 'LINK' }),
          kv('Device TX dropped', 'txdrop'), kv('Device RX errors (bad host frames)', 'rxerr'),
          kv('Console RX errors (CRC, COBS, length)', 'hostrx'), kv('Sequence gaps (lost packets)', 'seqlost'),
          kv('TLM rate (device time)', 'tlmrate'), kv('Packets received', 'packets'), kv('Last packet', 'lastpkt')),
        h('section.card', h('h3', { text: 'NOR FLASH LOG' }),
          h('div.meter', h('div.meter-head', h('span', { text: 'Log fill' }), h('span.v', { 'data-id': 'fill' })), h('div.meter-bar', h('div.meter-fill', { 'data-id': 'fill-bar' }))),
          kv('Records in flash', 'records'), kv('Remaining at 100 Hz', 'remain'), kv('Recording', 'recording')),
        h('section.card', h('h3', { text: 'BUILT IN TEST' }),
          h('div.kv', h('span.k', { text: 'Result' }), h('span.v', { 'data-id': 'bit' })),
          h('div.bit-list', ...bits.map((b) => h('div.bit-item', { 'data-bit': b },
            h('span.bit-lamp'), h('span.bit-name', { text: b }), h('span.bit-desc', { text: icd.BIT_DESC[b] + ((icd.BIT[b] & icd.BIT_CRITICAL) ? ' (critical)' : '') }))))),
        h('section.card', h('h3', { text: 'RESET CAUSE' }),
          h('div.rst-list', ...rsts.map((r) => h('div.rst-item', { 'data-rst': r }, h('span.bit-lamp'), h('span.bit-name', { text: r }), h('span.bit-desc', { text: icd.RST_DESC[r] }))))),
        h('section.card', h('h3', { text: 'IDENTITY (INFO)' }),
          kv('ICD version', 'icd'), kv('Firmware', 'fw'), kv('Hardware', 'hw'), kv('Unique id', 'uid'), kv('Build', 'build'))));
    this.v = Object.fromEntries([...root.querySelectorAll('[data-id]')].map((e) => [e.dataset.id, e]));
    this.bitEls = Object.fromEntries([...root.querySelectorAll('[data-bit]')].map((e) => [e.dataset.bit, e]));
    this.rstEls = Object.fromEntries([...root.querySelectorAll('[data-rst]')].map((e) => [e.dataset.rst, e]));
  }

  update() {
    const s = this.store;
    const hl = s.health;
    const V = this.v;
    const set = (id, txt) => setText(V[id], txt);
    if (hl) {
      set('cpu', (hl.cpu_load_permille / 10).toFixed(1) + ' %');
      V['cpu-bar'].style.width = Math.min(100, hl.cpu_load_permille / 10) + '%';
      setClass(V['cpu-bar'], 'hot', hl.cpu_load_permille > 800);
      set('overruns', String(hl.loop_overruns));
      setClass(V.overruns, 'bad', hl.loop_overruns > 0);
      set('uptime', fmtDur(hl.uptime_s));
      set('boot', String(hl.boot_count));
      set('vdda', hl.vdda_v.toFixed(3) + ' V');
      setClass(V.vdda, 'bad', !(hl.vdda_v >= 3.2 && hl.vdda_v <= 3.4));
      set('ads', hl.ads_rate_hz + ' Hz');
      set('tc', (hl.tc_rate_hz_x10 / 10).toFixed(1) + ' Hz');
      set('txdrop', String(hl.tx_dropped));
      setClass(V.txdrop, 'bad', hl.tx_dropped > 0);
      set('rxerr', String(hl.rx_errors));
      setClass(V.rxerr, 'bad', hl.rx_errors > 0);
      set('fill', (hl.log_fill_permille / 10).toFixed(1) + ' %');
      V['fill-bar'].style.width = Math.min(100, hl.log_fill_permille / 10) + '%';
      setClass(V['fill-bar'], 'hot', hl.log_fill_permille > 900);
      set('records', hl.log_records.toLocaleString('en-US'));
      set('remain', fmtDur(Math.max(0, 522240 - hl.log_records) / 100));
      const failed = icd.maskNames(hl.bit_result, icd.BIT);
      set('bit', hl.bit_result === 0 ? 'PASS (0x00)' : `FAIL 0x${icd.hex(hl.bit_result)}: ${failed.join(' ')}`);
      setClass(V.bit, 'bad', hl.bit_result !== 0);
      setClass(V.bit, 'good', hl.bit_result === 0);
      for (const [name, el] of Object.entries(this.bitEls)) {
        const bad = (hl.bit_result & icd.BIT[name]) !== 0;
        setClass(el, 'fail', bad);
        setClass(el, 'pass', !bad);
      }
      for (const [name, el] of Object.entries(this.rstEls)) setClass(el, 'set', (hl.reset_cause & icd.RST[name]) !== 0);
    }
    const d = this.link.deframer.stats;
    set('hostrx', `${d.crc + d.cobs + d.length + d.overflow}  (${d.crc} / ${d.cobs} / ${d.length + d.overflow})`);
    setClass(V.hostrx, 'bad', d.crc + d.cobs + d.length + d.overflow > 0);
    set('seqlost', String(s.seqLost));
    set('tlmrate', s.tlm ? s.tlmRate().toFixed(1) + ' Hz' : '----');
    set('packets', s.packets.toLocaleString('en-US'));
    set('lastpkt', s.lastPacketHostMs ? fmtUtcMs(s.lastPacketHostMs) + ' UTC' : '----');
    set('recording', s.tlm ? (s.tlm.mode === icd.MODE.RECORD ? 'YES (RECORD mode)' : 'no') : '----');
    const inf = s.info;
    if (inf) {
      set('icd', `v${inf.icd_version}` + (inf.icd_version === icd.ICD_VERSION ? ' (matches console)' : ` (console is v${icd.ICD_VERSION})`));
      setClass(V.icd, 'bad', inf.icd_version !== icd.ICD_VERSION);
      set('fw', inf.fw.join('.'));
      set('hw', inf.hw_rev === 0xff ? 'SIL (simulator, hw_rev 0xFF)' : `rev ${String.fromCharCode(65 + inf.hw_rev)} (hw_rev ${inf.hw_rev})`);
      set('uid', inf.uid.map((u) => icd.hex(u, 8)).join(' '));
      set('build', inf.build || '(empty)');
    }
  }
}
