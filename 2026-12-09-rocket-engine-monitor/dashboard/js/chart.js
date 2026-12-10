// chart.js : canvas strip charts.
//
// Input is 100 Hz; drawing is decimated to the pixel grid. For each pixel
// column the first, min, max and last sample are kept (M4 aggregation), so
// spikes survive decimation and the path has at most 4 points per column.
// Windows up to 60 s read the raw ring; longer windows read the 100 ms
// min/max bucket ring (6000 buckets for 10 min instead of 60000 samples).
//
// Two layouts: "shared" (one y axis for series of the same unit) and
// "lanes" (one lane and one y axis per series, for mixed units; never a
// dual axis).

const COLORS = {
  bg: '#0d131a',
  grid: '#1c2733',
  axis: '#2b3948',
  ink: '#e6edf3',
  ink2: '#9fb0c2',
  ink3: '#6b7c8f',
  caution: '#fbb315',
  warning: '#ff5a5a',
  cross: '#c9d6e3',
};
const FONT = '11px ui-monospace, "SF Mono", "Cascadia Mono", "Roboto Mono", "DejaVu Sans Mono", Menlo, Consolas, monospace';
const FONT_SANS = '600 11px system-ui, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif';

/** "Nice" tick step for a span and a target count. */
export function niceStep(span, target = 5) {
  if (!(span > 0)) return 1;
  const raw = span / target;
  const p = Math.pow(10, Math.floor(Math.log10(raw)));
  const m = raw / p;
  const k = m < 1.5 ? 1 : m < 3 ? 2 : m < 7 ? 5 : 10;
  return k * p;
}

/** Range with padding and a minimum span, snapped to nice ticks. */
export function niceRange(lo, hi, minSpan, target = 4) {
  if (!Number.isFinite(lo) || !Number.isFinite(hi)) return null;
  let span = hi - lo;
  if (span < minSpan) {
    const c = (lo + hi) / 2;
    lo = c - minSpan / 2;
    hi = c + minSpan / 2;
    span = minSpan;
  }
  const pad = span * 0.08;
  lo -= pad;
  hi += pad;
  const step = niceStep(hi - lo, target);
  return { lo: Math.floor(lo / step) * step, hi: Math.ceil(hi / step) * step, step };
}

/**
 * M4 aggregation of one channel over [t0, t1] into `cols` columns.
 * src: {t, phys(i), count, lowerBound(t)} plus value arrays.
 * Writes first/min/max/last (NaN when empty) and gap flags into `out`.
 */
export function aggregate(src, ch, nch, t0, t1, cols, out, gapSec, bucketed) {
  const { first, min, max, last, gap } = out;
  first.fill(NaN, 0, cols); min.fill(NaN, 0, cols); max.fill(NaN, 0, cols); last.fill(NaN, 0, cols);
  gap.fill(0, 0, cols);
  let lo = Infinity;
  let hi = -Infinity;
  if (!src.count) return { lo, hi };
  const start = Math.max(0, src.lowerBound(t0) - 1);
  const scale = cols / (t1 - t0);
  let prevT = NaN;
  let prevValid = false;
  for (let i = start; i < src.count; i++) {
    const p = src.phys(i);
    const t = src.t[p];
    if (t > t1) break;
    const c = Math.floor((t - t0) * scale);
    let vmin;
    let vmax;
    let vfirst;
    let vlast;
    if (bucketed) {
      vmin = src.min[p * nch + ch];
      vmax = src.max[p * nch + ch];
      vfirst = src.first[p * nch + ch];
      vlast = src.last[p * nch + ch];
    } else {
      vmin = vmax = vfirst = vlast = src.v[p * nch + ch];
    }
    const valid = !Number.isNaN(vmin);
    const timeGap = Number.isFinite(prevT) && t - prevT > gapSec;
    prevT = t;
    if (c < 0 || c >= cols) {
      prevValid = valid;
      continue;
    }
    if (!valid) {
      gap[c] = 1;
      prevValid = false;
      continue;
    }
    if (timeGap || !prevValid) gap[c] = gap[c] || (Number.isNaN(first[c]) ? 1 : 0);
    prevValid = true;
    if (Number.isNaN(first[c])) first[c] = vfirst;
    if (Number.isNaN(min[c]) || vmin < min[c]) min[c] = vmin;
    if (Number.isNaN(max[c]) || vmax > max[c]) max[c] = vmax;
    last[c] = vlast;
    if (vmin < lo) lo = vmin;
    if (vmax > hi) hi = vmax;
  }
  return { lo, hi };
}

export class StripChart {
  /**
   * @param {HTMLCanvasElement} canvas
   * @param {object} opt {series:[{ch,color,dash}], layout:'shared'|'lanes', minSpan, limitCh, title}
   */
  constructor(canvas, opt) {
    this.canvas = canvas;
    this.ctx = canvas.getContext('2d');
    this.opt = opt;
    this.hoverX = null;
    this.cols = 0;
    this.bufs = [];
    this.ranges = new Map();
    canvas.addEventListener('mousemove', (e) => {
      const r = canvas.getBoundingClientRect();
      this.hoverX = e.clientX - r.left;
      this.dirty = true;
    });
    canvas.addEventListener('mouseleave', () => {
      this.hoverX = null;
      this.dirty = true;
    });
  }

  _ensure(cols) {
    if (cols === this.cols) return;
    this.cols = cols;
    this.bufs = this.opt.series.map(() => ({
      first: new Float32Array(cols), min: new Float32Array(cols), max: new Float32Array(cols),
      last: new Float32Array(cols), gap: new Uint8Array(cols),
    }));
  }

  /** Stable y range: grow at once, shrink only when well inside. */
  _range(key, lo, hi, minSpan) {
    const want = niceRange(lo, hi, minSpan);
    const cur = this.ranges.get(key);
    if (!want) return cur || { lo: 0, hi: 1, step: 0.25 };
    if (!cur || lo < cur.lo || hi > cur.hi || (hi - lo) < 0.45 * (cur.hi - cur.lo)) {
      this.ranges.set(key, want);
      return want;
    }
    return cur;
  }

  /**
   * @param {import('./store.js').TelemetryStore} store
   * @param {number} windowSec
   * @param {{labels:string[], units:string[], fmt:(x:number,ch:number)=>string}} view
   */
  draw(store, windowSec, view) {
    const cv = this.canvas;
    const dpr = window.devicePixelRatio || 1;
    const w = cv.clientWidth;
    const h = cv.clientHeight;
    if (w < 50 || h < 40) return;
    if (cv.width !== Math.round(w * dpr) || cv.height !== Math.round(h * dpr)) {
      cv.width = Math.round(w * dpr);
      cv.height = Math.round(h * dpr);
    }
    const ctx = this.ctx;
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.fillStyle = COLORS.bg;
    ctx.fillRect(0, 0, w, h);
    const lanes = this.opt.layout === 'lanes';
    const L = lanes ? 104 : 50;
    const R = lanes ? 86 : 10;
    const T = lanes ? 6 : 24;
    const B = 18;
    const pw = w - L - R;
    const ph = h - T - B;
    const tEnd = Number.isFinite(store.raw.lastTime()) ? store.raw.lastTime() : 0;
    const t0 = tEnd - windowSec;
    const bucketed = windowSec > 60;
    const src = bucketed ? store.buckets : store.raw;
    const cols = Math.max(10, Math.floor(pw * dpr));
    this._ensure(cols);
    const gapSec = bucketed ? 0.5 : 0.3;
    const series = this.opt.series;
    const ext = series.map((s, i) => aggregate(src, s.ch, 14, t0, tEnd, cols, this.bufs[i], gapSec, bucketed));

    // time grid
    const tStep = windowSec <= 30 ? 5 : windowSec <= 120 ? 20 : 60;
    ctx.font = FONT;
    ctx.textBaseline = 'top';
    ctx.textAlign = 'center';
    ctx.strokeStyle = COLORS.grid;
    ctx.lineWidth = 1;
    ctx.beginPath();
    for (let s = 0; s <= windowSec; s += tStep) {
      const x = Math.round(L + pw - (s / windowSec) * pw) + 0.5;
      ctx.moveTo(x, T);
      ctx.lineTo(x, T + ph);
    }
    ctx.stroke();
    ctx.fillStyle = COLORS.ink3;
    for (let s = 0; s <= windowSec; s += tStep) {
      const x = L + pw - (s / windowSec) * pw;
      const label = s === 0 ? 'now' : '-' + (windowSec > 120 && s % 60 === 0 ? s / 60 + ' min' : s + ' s');
      ctx.textAlign = s === 0 ? 'right' : s === windowSec ? 'left' : 'center';
      ctx.fillText(label, x, T + ph + 4);
    }

    const hasData = ext.some((e) => Number.isFinite(e.lo));
    if (lanes) {
      const laneH = ph / series.length;
      series.forEach((s, i) => {
        const y0 = T + i * laneH;
        const r = this._range('lane' + i, ext[i].lo, ext[i].hi, s.minSpan ?? 0.1);
        this._yGrid(ctx, r, L, pw, y0 + 3, laneH - 6, view, s.ch, true);
        this._trace(ctx, this.bufs[i], s, r, L, pw, y0 + 3, laneH - 6, cols, dpr);
        ctx.strokeStyle = COLORS.axis;
        ctx.beginPath();
        ctx.moveTo(L, Math.round(y0 + laneH) + 0.5);
        ctx.lineTo(L + pw, Math.round(y0 + laneH) + 0.5);
        ctx.stroke();
        // lane label and live value
        const label = view.labels[s.ch];
        ctx.textAlign = 'left';
        ctx.textBaseline = 'middle';
        ctx.font = FONT_SANS;
        ctx.fillStyle = COLORS.ink;
        this._swatch(ctx, 8, y0 + laneH / 2, s);
        ctx.fillText(label, 30, y0 + laneH / 2 - 7);
        ctx.font = FONT;
        ctx.fillStyle = COLORS.ink3;
        ctx.fillText(view.units[s.ch], 30, y0 + laneH / 2 + 7);
        ctx.textAlign = 'right';
        ctx.fillStyle = COLORS.ink;
        ctx.font = '600 12px ui-monospace, "SF Mono", "DejaVu Sans Mono", Menlo, Consolas, monospace';
        ctx.fillText(view.fmt(view.current[s.ch], s.ch), w - 8, y0 + laneH / 2);
      });
    } else {
      const lo = Math.min(...ext.map((e) => e.lo));
      const hi = Math.max(...ext.map((e) => e.hi));
      const r = this._range('shared', lo, hi, this.opt.minSpan ?? 1);
      this._yGrid(ctx, r, L, pw, T, ph, view, series[0].ch, false);
      if (this.opt.limitCh !== undefined) this._limits(ctx, store.config[this.opt.limitCh], r, L, pw, T, ph, view);
      series.forEach((s, i) => this._trace(ctx, this.bufs[i], s, r, L, pw, T, ph, cols, dpr));
      this._legend(ctx, series, view, L, w);
    }
    ctx.strokeStyle = COLORS.axis;
    ctx.strokeRect(L + 0.5, T + 0.5, pw - 1, ph - 1);
    if (!hasData) {
      ctx.fillStyle = COLORS.ink3;
      ctx.font = FONT_SANS;
      ctx.textAlign = 'center';
      ctx.textBaseline = 'middle';
      ctx.fillText('NO DATA IN WINDOW', L + pw / 2, T + ph / 2);
    }
    if (this.hoverX !== null && this.hoverX > L && this.hoverX < L + pw && hasData) {
      this._hover(ctx, store, src, bucketed, t0, tEnd, L, pw, T, ph, view, w);
    }
    this.dirty = false;
  }

  _swatch(ctx, x, y, s) {
    ctx.save();
    ctx.strokeStyle = s.color;
    ctx.lineWidth = 2;
    ctx.setLineDash(s.dash || []);
    ctx.beginPath();
    ctx.moveTo(x, y);
    ctx.lineTo(x + 16, y);
    ctx.stroke();
    ctx.restore();
  }

  _legend(ctx, series, view, L, w) {
    let x = L;
    const y = 12;
    ctx.textBaseline = 'middle';
    for (const s of series) {
      this._swatch(ctx, x, y, s);
      x += 21;
      ctx.font = FONT_SANS;
      ctx.fillStyle = COLORS.ink2;
      ctx.textAlign = 'left';
      const label = view.labels[s.ch];
      ctx.fillText(label, x, y);
      x += ctx.measureText(label).width + 6;
      ctx.font = FONT;
      ctx.fillStyle = COLORS.ink;
      const v = view.fmt(view.current[s.ch], s.ch);
      ctx.fillText(v, x, y);
      x += ctx.measureText(v).width + 3;
      ctx.fillStyle = COLORS.ink3;
      ctx.fillText(view.units[s.ch], x, y);
      x += ctx.measureText(view.units[s.ch]).width + 18;
      if (x > w - 60) break;
    }
  }

  _yGrid(ctx, r, L, pw, top, ph, view, ch, compact) {
    ctx.font = FONT;
    ctx.textBaseline = 'middle';
    ctx.textAlign = 'right';
    const step = compact ? r.hi - r.lo : r.step;
    const ticks = [];
    for (let v = r.lo; v <= r.hi + step * 1e-6; v += step) ticks.push(v);
    ctx.strokeStyle = COLORS.grid;
    ctx.beginPath();
    for (const v of ticks) {
      const y = Math.round(top + ph - ((v - r.lo) / (r.hi - r.lo)) * ph) + 0.5;
      ctx.moveTo(L, y);
      ctx.lineTo(L + pw, y);
    }
    ctx.stroke();
    ctx.fillStyle = COLORS.ink3;
    const dec = Math.max(0, -Math.floor(Math.log10(r.step) + 1e-9));
    for (const v of ticks) {
      const y = top + ph - ((v - r.lo) / (r.hi - r.lo)) * ph;
      const yy = compact ? Math.min(Math.max(y, top + 6), top + ph - 6) : y;
      ctx.fillText(v.toFixed(Math.min(dec, 3)), L - 6, yy);
    }
  }

  _limits(ctx, cfg, r, L, pw, T, ph, view) {
    if (!cfg) return;
    const lines = [
      [cfg.warning_hi, COLORS.warning, 'W'], [cfg.caution_hi, COLORS.caution, 'C'],
      [cfg.caution_lo, COLORS.caution, 'C'], [cfg.warning_lo, COLORS.warning, 'W'],
    ];
    const LH = 12; // label height in CSS px
    const placed = []; // [top, bottom] of labels already drawn
    const free = (a, b) => a >= T && b <= T + ph && placed.every(([p, q]) => b <= p || a >= q);
    ctx.save();
    ctx.setLineDash([2, 4]);
    ctx.font = FONT;
    ctx.textAlign = 'right';
    ctx.textBaseline = 'bottom';
    for (const [v, color, tag] of lines) {
      if (!Number.isFinite(v) || v < r.lo || v > r.hi) continue;
      const y = Math.round(T + ph - ((v - r.lo) / (r.hi - r.lo)) * ph) + 0.5;
      ctx.strokeStyle = color;
      ctx.lineWidth = 1;
      ctx.beginPath();
      ctx.moveTo(L, y);
      ctx.lineTo(L + pw, y);
      ctx.stroke();
      // label above the line, else below it, else left out (the tile shows every limit)
      const slot = free(y - 1 - LH, y - 1) ? [y - 1 - LH, y - 1] : free(y + 1, y + 1 + LH) ? [y + 1, y + 1 + LH] : null;
      if (!slot) continue;
      placed.push(slot);
      ctx.fillStyle = color;
      ctx.fillText(`${tag} ${view.labels[this.opt.limitCh]} ${v}`, L + pw - 4, slot[1]);
    }
    ctx.restore();
  }

  _trace(ctx, buf, s, r, L, pw, top, ph, cols, dpr) {
    const { first, min, max, last, gap } = buf;
    const ky = ph / (r.hi - r.lo);
    const y = (v) => top + ph - (v - r.lo) * ky;
    const dx = pw / cols;
    ctx.save();
    ctx.beginPath();
    ctx.rect(L, top, pw, ph);
    ctx.clip();
    ctx.strokeStyle = s.color;
    ctx.lineWidth = s.width ?? 1.6;
    ctx.lineJoin = 'round';
    ctx.setLineDash(s.dash || []);
    ctx.beginPath();
    let pen = false;
    for (let c = 0; c < cols; c++) {
      if (Number.isNaN(first[c])) {
        if (gap[c]) pen = false;
        continue;
      }
      const x = L + (c + 0.5) * dx;
      if (!pen || gap[c]) ctx.moveTo(x, y(first[c]));
      else ctx.lineTo(x, y(first[c]));
      if (min[c] !== max[c]) {
        ctx.lineTo(x, y(min[c]));
        ctx.lineTo(x, y(max[c]));
      }
      ctx.lineTo(x, y(last[c]));
      pen = true;
    }
    ctx.stroke();
    ctx.restore();
  }

  _hover(ctx, store, src, bucketed, t0, t1, L, pw, T, ph, view, w) {
    const t = t0 + ((this.hoverX - L) / pw) * (t1 - t0);
    let i = src.lowerBound(t);
    if (i >= src.count) i = src.count - 1;
    if (i < 0) return;
    const p = src.phys(i);
    const x = Math.round(L + ((src.t[p] - t0) / (t1 - t0)) * pw) + 0.5;
    ctx.save();
    ctx.strokeStyle = COLORS.cross;
    ctx.globalAlpha = 0.6;
    ctx.beginPath();
    ctx.moveTo(x, T);
    ctx.lineTo(x, T + ph);
    ctx.stroke();
    ctx.globalAlpha = 1;
    const rows = this.opt.series.map((s) => {
      const v = bucketed ? src.last[p * 14 + s.ch] : src.v[p * 14 + s.ch];
      return [view.labels[s.ch], view.fmt(v, s.ch) + ' ' + view.units[s.ch], s];
    });
    const head = `t ${(src.t[p] - t1).toFixed(bucketed ? 1 : 2)} s`;
    ctx.font = FONT;
    const bw = Math.max(ctx.measureText(head).width, ...rows.map((r) => ctx.measureText(r[0] + '  ' + r[1]).width)) + 34;
    const bh = 18 + rows.length * 15;
    let bx = x + 10;
    if (bx + bw > w - 4) bx = x - 10 - bw;
    const by = T + 6;
    ctx.fillStyle = 'rgba(8,12,17,0.94)';
    ctx.strokeStyle = '#3a4a5c';
    ctx.fillRect(bx, by, bw, bh);
    ctx.strokeRect(bx + 0.5, by + 0.5, bw - 1, bh - 1);
    ctx.textBaseline = 'middle';
    ctx.textAlign = 'left';
    ctx.fillStyle = COLORS.ink2;
    ctx.fillText(head, bx + 8, by + 10);
    rows.forEach(([label, val, s], k) => {
      const yy = by + 25 + k * 15;
      this._swatch(ctx, bx + 8, yy, { ...s, dash: s.dash });
      ctx.fillStyle = COLORS.ink;
      ctx.fillText(label, bx + 28, yy);
      ctx.textAlign = 'right';
      ctx.fillText(val, bx + bw - 8, yy);
      ctx.textAlign = 'left';
    });
    ctx.restore();
  }
}
