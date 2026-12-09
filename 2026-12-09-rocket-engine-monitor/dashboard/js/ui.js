// ui.js : small DOM helpers, formatting, confirmation dialog, toasts, CSV.

/** h('div.cls#id', {attrs}, ...children) */
export function h(tag, attrs = {}, ...children) {
  // attrs is optional: a Node, string, number or array in its place is a child.
  if (attrs instanceof Node || typeof attrs === 'string' || typeof attrs === 'number' || Array.isArray(attrs)) {
    children.unshift(attrs);
    attrs = {};
  }
  const m = tag.match(/^([a-z0-9-]+)((?:[.#][\w-]+)*)$/i);
  const el = document.createElement(m ? m[1] : tag);
  if (m && m[2]) {
    for (const part of m[2].match(/[.#][\w-]+/g)) {
      if (part[0] === '.') el.classList.add(part.slice(1));
      else el.id = part.slice(1);
    }
  }
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k === 'text') el.textContent = v;
    else if (k.startsWith('on')) el.addEventListener(k.slice(2), v);
    else if (k === 'dataset') Object.assign(el.dataset, v);
    else el.setAttribute(k, v === true ? '' : v);
  }
  for (const c of children.flat()) {
    if (c === null || c === undefined || c === false) continue;
    el.append(c instanceof Node ? c : document.createTextNode(String(c)));
  }
  return el;
}

export const $ = (sel, root = document) => root.querySelector(sel);
export const $$ = (sel, root = document) => Array.from(root.querySelectorAll(sel));

/** Set textContent only when it changed (keeps layout work low at 10 Hz). */
export function setText(el, s) {
  if (el && el.textContent !== s) el.textContent = s;
}

export function setClass(el, cls, on) {
  if (el && el.classList.contains(cls) !== !!on) el.classList.toggle(cls, !!on);
}

const pad = (n, w = 2) => String(Math.floor(n)).padStart(w, '0');

export function fmtUtc(ms) {
  if (ms === null || ms === undefined) return '--:--:--';
  const d = new Date(ms);
  return `${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())}`;
}

export function fmtUtcMs(ms) {
  if (ms === null || ms === undefined) return '';
  const d = new Date(ms);
  return `${fmtUtc(ms)}.${pad(d.getUTCMilliseconds(), 3)}`;
}

/** T+HH:MM:SS.s */
export function fmtMet(ms) {
  if (ms === null || ms === undefined || !Number.isFinite(ms)) return 'T+--:--:--.-';
  const s = ms / 1000;
  return `T+${pad(s / 3600)}:${pad((s % 3600) / 60)}:${pad(s % 60)}.${Math.floor((ms % 1000) / 100)}`;
}

export function fmtDur(sec) {
  if (sec === null || sec === undefined || !Number.isFinite(sec)) return '----';
  if (sec < 60) return sec.toFixed(1) + ' s';
  if (sec < 3600) return `${Math.floor(sec / 60)} min ${pad(sec % 60)} s`;
  return `${Math.floor(sec / 3600)} h ${pad((sec % 3600) / 60)} min`;
}

/** Device time in seconds with ms resolution. */
export function fmtDev(ms) {
  return ms === null || ms === undefined ? '' : (ms / 1000).toFixed(3);
}

// ------------------------------------------------------------ dialog
let dlgResolve = null;

/**
 * Modal confirmation. opts: {title, body (string|Node), confirm, danger,
 * typeToConfirm}. Resolves true when confirmed.
 */
export function confirmDialog(opts) {
  const dlg = $('#dlg');
  $('#dlg-title').textContent = opts.title;
  const body = $('#dlg-body');
  body.replaceChildren(typeof opts.body === 'string' ? h('p', { text: opts.body }) : opts.body);
  const ok = $('#dlg-ok');
  ok.textContent = opts.confirm || 'CONFIRM';
  ok.classList.toggle('danger', !!opts.danger);
  const typed = $('#dlg-typed');
  const typedWrap = $('#dlg-typed-wrap');
  if (opts.typeToConfirm) {
    typedWrap.hidden = false;
    $('#dlg-typed-label').textContent = `Type ${opts.typeToConfirm} to confirm`;
    typed.value = '';
    ok.disabled = true;
    typed.oninput = () => { ok.disabled = typed.value.trim() !== opts.typeToConfirm; };
  } else {
    typedWrap.hidden = true;
    ok.disabled = false;
  }
  return new Promise((resolve) => {
    dlgResolve = resolve;
    dlg.showModal();
    (opts.typeToConfirm ? typed : $('#dlg-cancel')).focus();
  });
}

export function initDialog() {
  const dlg = $('#dlg');
  const done = (v) => {
    if (dlg.open) dlg.close();
    if (dlgResolve) dlgResolve(v);
    dlgResolve = null;
  };
  $('#dlg-ok').addEventListener('click', () => done(true));
  $('#dlg-cancel').addEventListener('click', () => done(false));
  dlg.addEventListener('cancel', (e) => { e.preventDefault(); done(false); });
}

// ------------------------------------------------------------ toasts
export function toast(text, sev = 0, ms = 4000) {
  const box = $('#toasts');
  const el = h('div.toast', { role: 'status' }, text);
  el.classList.add(['sev-info', 'sev-caution', 'sev-warning'][sev] || 'sev-info');
  box.prepend(el);
  while (box.children.length > 4) box.lastChild.remove();
  setTimeout(() => el.remove(), ms);
}

// --------------------------------------------------------------- CSV
export function csvCell(v) {
  if (v === null || v === undefined) return '';
  const s = typeof v === 'number' ? (Number.isFinite(v) ? String(v) : '') : String(v);
  return /[",\n\r]/.test(s) ? '"' + s.replace(/"/g, '""') + '"' : s;
}

export function toCsv(header, rows) {
  const lines = [header.map(csvCell).join(',')];
  for (const r of rows) lines.push(r.map(csvCell).join(','));
  return lines.join('\r\n') + '\r\n';
}

export function download(name, data, type = 'text/csv') {
  const blob = data instanceof Blob ? data : new Blob([data], { type });
  const url = URL.createObjectURL(blob);
  const a = h('a', { href: url, download: name });
  document.body.append(a);
  a.click();
  a.remove();
  setTimeout(() => URL.revokeObjectURL(url), 5000);
}

export function stamp(d = new Date()) {
  return d.toISOString().replace(/[-:]/g, '').replace(/\.\d+Z$/, 'Z');
}

export const reducedMotion = () =>
  typeof matchMedia !== 'undefined' && matchMedia('(prefers-reduced-motion: reduce)').matches;
