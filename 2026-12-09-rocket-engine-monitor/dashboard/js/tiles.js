// tiles.js : one tile per channel: value, unit, state, limit bar.
import * as icd from './icd.js';
import { fmtNum } from './store.js';
import { h, setText, setClass } from './ui.js';

/** Tile order: grouped like the strip charts (temperatures, analog, power). */
export const TILE_ORDER = [0, 1, 11, 12, 13, 2, 3, 4, 5, 6, 7, 8, 9, 10];
const DESC = [
  'Thermocouple 1', 'Thermocouple 2', 'Pressure 1', 'Pressure 2', 'Analog 3', 'Analog 4', 'Bus voltage',
  'Bus current', 'Bus power', '5 V rail', 'Excitation', 'Cold junction 1', 'Cold junction 2', 'MCU die',
];
/** Default bar range per channel; widened to include every enabled limit. */
const RANGE = [
  [0, 250], [0, 250], [0, 110], [0, 110], [0, 110], [0, 110], [6, 30], [0, 0.6], [0, 8],
  [4.4, 5.6], [4.4, 5.6], [-20, 70], [-20, 70], [0, 120],
];
const REASON = {
  TC1_OPEN: 'TC OPEN', TC2_OPEN: 'TC OPEN', TC1_RANGE: 'TC FAULT', TC2_RANGE: 'TC FAULT',
  AIN1_RANGE: 'RANGE', AIN2_RANGE: 'RANGE', AIN3_RANGE: 'RANGE', AIN4_RANGE: 'RANGE',
  EXC_OC: 'EXC OFF', VEXC_LOW: 'EXC LOW', ADS_COMM: 'ADC COMM', TC1_COMM: 'TC COMM', TC2_COMM: 'TC COMM',
  INA_COMM: 'INA COMM', V5_TOL: 'V5 TOL', MCU_OVERT: 'OVERTEMP',
};

export function barRange(ch, cfg) {
  let [lo, hi] = RANGE[ch];
  const lims = [cfg.caution_lo, cfg.caution_hi, cfg.warning_lo, cfg.warning_hi].filter(Number.isFinite);
  if (lims.length) {
    const span = Math.max(...lims, hi) - Math.min(...lims, lo);
    lo = Math.min(lo, Math.min(...lims) - 0.08 * span);
    hi = Math.max(hi, Math.max(...lims) + 0.08 * span);
  }
  return [lo, hi];
}

/** Zones of the limit bar as [from, to, kind] within [lo, hi]. */
export function barZones(cfg, lo, hi) {
  const f = (x) => Number.isFinite(x);
  const z = [];
  const wl = f(cfg.warning_lo) ? cfg.warning_lo : null;
  const cl = f(cfg.caution_lo) ? cfg.caution_lo : null;
  const ch = f(cfg.caution_hi) ? cfg.caution_hi : null;
  const wh = f(cfg.warning_hi) ? cfg.warning_hi : null;
  const nLo = cl ?? wl ?? lo;
  const nHi = ch ?? wh ?? hi;
  if (wl !== null) z.push([lo, wl, 'warning']);
  if (cl !== null) z.push([wl ?? lo, cl, 'caution']);
  z.push([nLo, nHi, 'normal']);
  if (ch !== null) z.push([ch, wh ?? hi, 'caution']);
  if (wh !== null) z.push([wh, hi, 'warning']);
  return z.filter(([a, b]) => b > a);
}

/** Why a channel shows "----". */
export function invalidReason(store, ch, linkStale) {
  if (linkStale) return 'NO LINK';
  const t = store.tlm;
  if (!t) return 'NO DATA';
  if (t.mode === icd.MODE.BOOT || t.mode === icd.MODE.BIT) return icd.MODE_NAME[t.mode];
  for (const bit of icd.CH_FAULTS[ch]) {
    if (t.fault_mask & (1 << bit)) return REASON[icd.FAULT_NAME[bit]] ?? icd.FAULT_NAME[bit];
  }
  if (!store.configFromDevice[ch] ? false : !(store.config[ch].flags & 1)) return 'DISABLED';
  if (t.fault_mask & (1 << icd.FAULT.STALE)) return 'STALE';
  if (!Number.isFinite(t.values[ch])) return 'NO DATA';
  return 'INVALID';
}

export class TileGrid {
  constructor(root, store) {
    this.root = root;
    this.store = store;
    this.tiles = [];
    this.cfgVersion = -1;
    for (const ch of TILE_ORDER) {
      const zones = h('div.bar-zones');
      const marker = h('div.bar-marker');
      const tile = h('div.tile', { dataset: { ch: String(ch) }, role: 'group', 'aria-label': icd.CH_LABEL[ch] },
        h('div.tile-head',
          h('span.tile-name', { text: icd.CH_LABEL[ch] }),
          h('span.tile-desc', { text: DESC[ch] }),
          h('span.tile-chip')),
        h('div.tile-main', h('span.tile-value', { text: '----' }), h('span.tile-unit', { text: icd.DEFAULT_CONFIG[ch].unit })),
        h('div.tile-bar', zones, marker),
        h('div.tile-scale', h('span.sc-lo'), h('span.sc-hi')));
      root.append(tile);
      this.tiles[ch] = {
        el: tile, name: tile.querySelector('.tile-name'), value: tile.querySelector('.tile-value'),
        unit: tile.querySelector('.tile-unit'), chip: tile.querySelector('.tile-chip'), zones, marker,
        lo: tile.querySelector('.sc-lo'), hi: tile.querySelector('.sc-hi'), range: [0, 1], state: '',
      };
    }
    store.on('config', () => this.layoutBars());
    this.layoutBars();
  }

  layoutBars() {
    for (let ch = 0; ch < icd.CH_COUNT; ch++) {
      const t = this.tiles[ch];
      const cfg = this.store.config[ch];
      const [lo, hi] = barRange(ch, cfg);
      t.range = [lo, hi];
      t.zones.replaceChildren(...barZones(cfg, lo, hi).map(([a, b, kind]) =>
        h('div.zone.' + kind, { style: `left:${((a - lo) / (hi - lo)) * 100}%;width:${((b - a) / (hi - lo)) * 100}%` })));
      setText(t.name, this.store.label(ch));
      setText(t.unit, this.store.unit(ch));
      const anyLo = Number.isFinite(cfg.caution_lo) || Number.isFinite(cfg.warning_lo);
      const anyHi = Number.isFinite(cfg.caution_hi) || Number.isFinite(cfg.warning_hi);
      setText(t.lo, anyLo ? `W ${fmtLim(cfg.warning_lo)}  C ${fmtLim(cfg.caution_lo)}` : '');
      setText(t.hi, anyHi ? `C ${fmtLim(cfg.caution_hi)}  W ${fmtLim(cfg.warning_hi)}` : '');
      t.el.title = `${this.store.label(ch)} (${DESC[ch]}), channel ${ch}\nCaution ${fmtLim(cfg.caution_lo)} to ${fmtLim(cfg.caution_hi)}\nWarning ${fmtLim(cfg.warning_lo)} to ${fmtLim(cfg.warning_hi)}`;
    }
  }

  update(linkStale) {
    const s = this.store;
    const f = s.tlm;
    for (let ch = 0; ch < icd.CH_COUNT; ch++) {
      const t = this.tiles[ch];
      const valid = f && !linkStale && ((f.valid_mask >> ch) & 1) && Number.isFinite(f.values[ch]);
      let state = 'normal';
      let chip = '';
      if (!valid) {
        state = 'invalid';
        chip = invalidReason(s, ch, linkStale);
        setText(t.value, '----');
      } else {
        const v = f.values[ch];
        setText(t.value, fmtNum(v, ch));
        const cfg = s.config[ch];
        if ((f.warning_mask >> ch) & 1) {
          const inside = !(v > cfg.warning_hi) && !(v < cfg.warning_lo);
          state = inside ? 'latched' : 'warning';
          chip = inside ? 'LATCHED' : 'WARNING';
        } else if ((f.caution_mask >> ch) & 1) {
          state = 'caution';
          chip = 'CAUTION';
        }
        const [lo, hi] = t.range;
        const x = Math.max(0, Math.min(1, (v - lo) / (hi - lo)));
        t.marker.style.left = (x * 100).toFixed(2) + '%';
      }
      setClass(t.marker, 'hidden', !valid);
      if (state !== t.state) {
        t.el.classList.remove('st-' + t.state);
        t.el.classList.add('st-' + state);
        t.state = state;
      }
      setText(t.chip, chip);
    }
  }
}

function fmtLim(x) {
  return Number.isFinite(x) ? String(Math.round(x * 1000) / 1000) : 'off';
}
