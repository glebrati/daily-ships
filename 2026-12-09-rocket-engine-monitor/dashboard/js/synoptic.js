// synoptic.js : the electronics of REMS-DAQ-01 as a mimic diagram, the way
// ground software shows a system: power enters top left and runs along the
// top, the 5V_SYS rail feeds the loads, sensor signals enter on the left,
// converge on the MCU, and leave on the right to the console, the CAN
// network and the local outputs. Every box is a block of board.js and shows
// its live value; every line belongs to a bus of board.js and takes its state.
//
// Coordinates are SVG user units in a W x H box. Lines are orthogonal and
// start and end on a box edge; test/board.test.mjs checks the layout (no
// overlap, every block placed once, every line anchored to the boxes it joins).
import * as icd from './icd.js';
import { fmtNum } from './store.js';
import { fmtDur } from './ui.js';

export const W = 1320;
export const H = 700;

const C = [10, 175, 380, 585, 790, 995, 1190];
const BW = 165;
const XW = 120;

// id: a block id of board.js, or x_ for something off the board
export const NODES = [
  // power, along the top
  { id: 'x_supply', x: C[0], y: 24, w: XW + 5, h: 64, ext: true, name: 'BENCH SUPPLY', sub: '9 to 24 V DC' },
  { id: 'pwr_in', x: C[1], y: 24, w: BW, h: 64, name: 'INPUT', ref: 'J1 F1 Q1 D1' },
  { id: 'pwr_mon', x: C[2], y: 24, w: BW, h: 64, name: 'POWER MONITOR', ref: 'U4' },
  { id: 'buck', x: C[3], y: 24, w: BW, h: 64, name: 'BUCK 5 V', ref: 'U1 L1' },
  { id: 'oring', x: C[4], y: 24, w: BW, h: 64, name: 'SUPPLY OR', ref: 'D3 D4' },
  { id: 'usb', x: C[5], y: 24, w: BW, h: 64, name: 'USB', ref: 'J4 U6' },
  { id: 'x_console', x: C[6], y: 24, w: XW, h: 64, ext: true, name: 'THIS CONSOLE', sub: 'USB CDC' },
  // loads of the 5V_SYS rail
  { id: 'exc', x: C[1], y: 130, w: BW, h: 64, name: 'EXCITATION', ref: 'U3' },
  { id: 'hk', x: C[2], y: 130, w: BW, h: 64, name: 'RAIL SENSE', ref: 'D5' },
  { id: 'ldo', x: C[4], y: 130, w: BW, h: 64, name: 'LDO 3.3 V', ref: 'U2' },
  // sensing
  { id: 'x_sensors', x: C[0], y: 262, w: XW + 5, h: 428, ext: true, name: 'SENSORS', sub: '4 analog, 2 type K' },
  { id: 'ain1', x: C[1], y: 262, w: BW, h: 58, name: 'AIN1', ref: 'J10' },
  { id: 'ain2', x: C[1], y: 334, w: BW, h: 58, name: 'AIN2', ref: 'J11' },
  { id: 'ain3', x: C[1], y: 406, w: BW, h: 58, name: 'AIN3', ref: 'J12' },
  { id: 'ain4', x: C[1], y: 478, w: BW, h: 58, name: 'AIN4', ref: 'J13' },
  { id: 'tc1', x: C[1], y: 566, w: BW, h: 58, name: 'TC1', ref: 'J8 U8' },
  { id: 'tc2', x: C[1], y: 632, w: BW, h: 58, name: 'TC2', ref: 'J9 U9' },
  { id: 'adc', x: C[2], y: 262, w: BW, h: 274, name: 'ADC 24 BIT', ref: 'U7' },
  // processing
  { id: 'mcu', x: C[3], y: 262, w: C[4] + BW - C[3], h: 330, name: 'MCU', ref: 'U5 Y1' },
  { id: 'debug', x: C[3], y: 620, w: BW, h: 64, name: 'DEBUG', ref: 'J2 J3' },
  { id: 'tp', x: C[4], y: 620, w: BW, h: 64, name: 'TEST POINTS', ref: '' },
  // outputs
  { id: 'can', x: C[5], y: 262, w: BW, h: 58, name: 'CAN', ref: 'U10 J5' },
  { id: 'flash', x: C[5], y: 334, w: BW, h: 58, name: 'LOG FLASH', ref: 'U11' },
  { id: 'display', x: C[5], y: 406, w: BW, h: 58, name: 'DISPLAY', ref: 'J6 Q3' },
  { id: 'hmi', x: C[5], y: 478, w: BW, h: 58, name: 'HMI', ref: 'D6 to D9 BZ1' },
  { id: 'i2c_ext', x: C[5], y: 550, w: BW, h: 58, name: 'QWIIC', ref: 'J7' },
  { id: 'x_can', x: C[6], y: 262, w: XW, h: 58, ext: true, name: 'CAN NETWORK', sub: '500 kbit/s' },
  { id: 'x_qwiic', x: C[6], y: 550, w: XW, h: 58, ext: true, name: 'I2C DEVICES', sub: 'optional' },
];

const N = Object.fromEntries(NODES.map((n) => [n.id, n]));
const cy = (id) => N[id].y + N[id].h / 2;
const cx = (id) => N[id].x + N[id].w / 2;
const R = (id) => N[id].x + N[id].w;
const B = (id) => N[id].y + N[id].h;
export const RAIL_Y = 110;
const SPI1_X = 565;

// kind: pwr (supply path), rail (5V_SYS bar), data (signal). bus: a bus id
// of board.js whose state the line takes; null follows the link itself.
// from, to: the node ids the line joins (checked against pts by the tests).
export const LINKS = [
  { id: 'vin', kind: 'pwr', bus: 'power', from: 'x_supply', to: 'pwr_in', pts: [[R('x_supply'), 56], [C[1], 56]] },
  { id: 'vin_prot', kind: 'pwr', bus: 'power', from: 'pwr_in', to: 'pwr_mon', pts: [[R('pwr_in'), 56], [C[2], 56]] },
  { id: 'vin_bus', kind: 'pwr', bus: 'power', from: 'pwr_mon', to: 'buck', pts: [[R('pwr_mon'), 56], [C[3], 56]] },
  { id: 'v5_buck', kind: 'pwr', bus: 'power', from: 'buck', to: 'oring', pts: [[R('buck'), 56], [C[4], 56]] },
  { id: 'vbus_usb', kind: 'pwr', bus: 'power', from: 'usb', to: 'oring', pts: [[C[5], 56], [R('oring'), 56]] },
  { id: 'v5_sys', kind: 'rail', bus: 'power', from: 'oring', to: 'ldo', pts: [[cx('oring'), B('oring')], [cx('oring'), N.ldo.y]],
    label: [cx('oring') + 8, 124, 'start'], text: (x) => `5V_SYS ${chv(x, icd.CH.V5)}` },
  { id: 'rail', kind: 'rail', bus: 'power', from: 'exc', to: 'oring', pts: [[cx('exc'), N.exc.y], [cx('exc'), RAIL_Y], [cx('oring'), RAIL_Y]], junction: true },
  { id: 'rail_hk', kind: 'rail', bus: 'power', from: 'hk', to: 'oring', pts: [[cx('hk'), N.hk.y], [cx('hk'), RAIL_Y]], junction: true },
  { id: 'v3v3', kind: 'pwr', bus: 'power', from: 'ldo', to: 'mcu', pts: [[cx('ldo'), B('ldo')], [cx('ldo'), N.mcu.y]],
    label: [cx('ldo') + 8, 236, 'start'], text: () => '+3V3' },
  { id: 'vexc', kind: 'pwr', bus: 'sense', from: 'exc', to: 'x_sensors', pts: [[C[1] + 45, B('exc')], [C[1] + 45, 240], [cx('x_sensors'), 240], [cx('x_sensors'), N.x_sensors.y]],
    label: [cx('x_sensors') + 8, 234, 'start'], text: (x) => `VEXC ${chv(x, icd.CH.VEXC)}` },
  { id: 'vexc_sense', kind: 'data', bus: 'sense', from: 'exc', to: 'hk', pts: [[R('exc'), 162], [C[2], 162]] },
  { id: 'hk_adc', kind: 'data', bus: 'sense', from: 'hk', to: 'mcu', pts: [[cx('hk'), B('hk')], [cx('hk'), 240], [610, 240], [610, N.mcu.y]],
    label: [538, 234, 'middle'], text: () => 'ADC1' },
  { id: 'i2c', kind: 'data', bus: 'i2c', from: 'pwr_mon', to: 'mcu', pts: [[R('pwr_mon'), 76], [563, 76], [563, 226], [650, 226], [650, N.mcu.y]],
    label: [570, 178, 'start'], text: () => 'I2C2' },
  ...['ain1', 'ain2', 'ain3', 'ain4'].map((a) => ({ id: 's_' + a, kind: 'data', bus: 'sense', from: 'x_sensors', to: a, pts: [[R('x_sensors'), cy(a)], [C[1], cy(a)]] })),
  ...['ain1', 'ain2', 'ain3', 'ain4'].map((a) => ({ id: a + '_adc', kind: 'data', bus: 'sense', from: a, to: 'adc', pts: [[R(a), cy(a)], [C[2], cy(a)]] })),
  ...['tc1', 'tc2'].map((t) => ({ id: 's_' + t, kind: 'data', bus: 'sense', from: 'x_sensors', to: t, pts: [[R('x_sensors'), cy(t)], [C[1], cy(t)]] })),
  { id: 'spi1', kind: 'data', bus: 'spi1', from: 'adc', to: 'mcu', pts: [[R('adc'), 399], [C[3], 399]], label: [SPI1_X, 391, 'middle'], text: () => 'SPI1' },
  ...['tc1', 'tc2'].map((t) => ({ id: t + '_spi', kind: 'data', bus: 'spi1', from: t, to: 'mcu', pts: [[R(t), cy(t)], [SPI1_X, cy(t)], [SPI1_X, 399]], junction: true })),
  { id: 'usb_data', kind: 'data', bus: 'usb', from: 'usb', to: 'mcu', pts: [[cx('usb'), B('usb')], [cx('usb'), 226], [930, 226], [930, N.mcu.y]],
    label: [cx('usb') - 8, 218, 'end'], text: (x) => (x.tlm ? `TLM ${x.store.tlmRate().toFixed(0)} Hz` : 'TLM') },
  { id: 'usb_host', kind: 'data', bus: 'usb', from: 'usb', to: 'x_console', pts: [[R('usb'), 56], [C[6], 56]] },
  { id: 'can', kind: 'data', bus: 'can', from: 'mcu', to: 'can', pts: [[R('mcu'), cy('can')], [C[5], cy('can')]] },
  { id: 'can_bus', kind: 'data', bus: 'can', from: 'can', to: 'x_can', pts: [[R('can'), cy('can')], [C[6], cy('can')]] },
  { id: 'spi3', kind: 'data', bus: 'spi3', from: 'mcu', to: 'flash', pts: [[R('mcu'), cy('flash')], [C[5], cy('flash')]] },
  { id: 'spi2', kind: 'data', bus: 'lcd', from: 'mcu', to: 'display', pts: [[R('mcu'), cy('display')], [C[5], cy('display')]] },
  { id: 'gpio', kind: 'data', bus: null, from: 'mcu', to: 'hmi', pts: [[R('mcu'), cy('hmi')], [C[5], cy('hmi')]] },
  { id: 'i2c_ext', kind: 'data', bus: 'i2c', from: 'mcu', to: 'i2c_ext', pts: [[R('mcu'), cy('i2c_ext')], [C[5], cy('i2c_ext')]] },
  { id: 'qwiic', kind: 'data', bus: 'i2c', from: 'i2c_ext', to: 'x_qwiic', pts: [[R('i2c_ext'), cy('i2c_ext')], [C[6], cy('i2c_ext')]] },
  { id: 'swd', kind: 'data', bus: 'debug', from: 'debug', to: 'mcu', pts: [[cx('debug'), N.debug.y], [cx('debug'), B('mcu')]], label: [cx('debug') + 8, 610, 'start'], text: () => 'SWD' },
];

const bit = (mask, b) => ((mask >>> b) & 1) === 1;
const dash = '----';
function chv(x, ch) {
  const t = x.tlm;
  if (!t || x.stale || !bit(t.valid_mask, ch)) return dash;
  return `${fmtNum(t.values[ch], ch)} ${x.store.unit(ch)}`;
}

/** Live lines of a box: [value, detail]. The detail names the part or the
 *  interface; an active fault replaces it (the box is coloured by board.js). */
export function nodeText(id, x) {
  const CH = icd.CH;
  const hl = x.health;
  const t = x.tlm;
  const two = (a, b) => `${chv(x, a)}  ${chv(x, b)}`;
  switch (id) {
    case 'pwr_in': return [chv(x, CH.VBUS), 'PTC, reverse FET, TVS'];
    case 'pwr_mon': return [two(CH.IBUS, CH.PBUS), 'INA226, 50 mOhm shunt'];
    case 'buck': return [chv(x, CH.V5), 'AP63200, sync buck'];
    case 'oring': return [chv(x, CH.V5), 'Schottky OR to 5V_SYS'];
    case 'usb': return [x.tlm ? `${x.store.tlmRate().toFixed(0)} Hz` : dash, 'USB C, full speed CDC'];
    case 'exc': return [chv(x, CH.VEXC), 'TPS2051C current limited'];
    case 'hk': return [chv(x, CH.V5), `VEXC ${chv(x, CH.VEXC)}, to ADC1`];
    case 'ldo': return [hl ? `${hl.vdda_v.toFixed(3)} V` : dash, 'AP7361C, VDDA reading'];
    case 'ain1': case 'ain2': case 'ain3': case 'ain4': {
      const ch = CH['AIN' + id.slice(3)];
      return [chv(x, ch), x.store.label(ch)];
    }
    case 'tc1': case 'tc2': {
      const n = id.slice(2);
      return [chv(x, CH['TC' + n]), `CJ ${chv(x, CH['CJ' + n])}, MAX31856`];
    }
    case 'adc': return [hl ? `${hl.ads_rate_hz} Hz each` : dash, 'ADS1220, ratiometric'];  // ads_rate_hz: per channel update rate
    case 'debug': return ['SWD, UART', 'SWD on J2, UART on J3'];
    case 'tp': return ['TP1 to TP6', 'probe points'];
    case 'can': return [t ? (bit(t.fault_mask, icd.FAULT.CAN_BUSOFF) ? 'BUS OFF' : 'running') : dash, 'MCP2562FD, FDCAN2'];
    case 'flash': return [hl ? `${(hl.log_fill_permille / 10).toFixed(1)} %` : dash, t && t.mode === icd.MODE.RECORD ? 'W25Q128, writing' : 'W25Q128, idle'];
    case 'display': return ['5 Hz redraw', 'ST7789, SPI2 write only'];
    case 'hmi': return [t ? icd.MODE_NAME[t.mode] : dash, '4 LEDs, buzzer, ACK'];
    case 'i2c_ext': return ['I2C2, shared', 'devices not reported'];
    default: return ['', ''];
  }
}

/** Rows inside the MCU box. */
export function mcuRows(x) {
  const hl = x.health;
  const t = x.tlm;
  const inf = x.info;
  return [
    ['MODE', t ? icd.MODE_NAME[t.mode] : dash],
    ['CPU LOAD', hl ? `${(hl.cpu_load_permille / 10).toFixed(1)} %` : dash],
    ['DIE', chv(x, icd.CH.MCU)],
    ['LOOP', hl ? `100 Hz, ${hl.loop_overruns} overruns` : dash],
    ['BIT', hl ? (hl.bit_result === 0 ? 'PASS' : 'FAIL') : dash],
    ['UPTIME', hl ? fmtDur(hl.uptime_s) : dash],
    ['RESET', hl ? icd.maskNames(hl.reset_cause, icd.RST).join(' ') || 'none' : dash],
    ['FIRMWARE', inf ? `${inf.fw.join('.')} ${inf.build}` : dash],
  ];
}

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const path = (pts) => 'M' + pts.map((p) => p.join(' ')).join('L');

/** Static SVG of the diagram; BoardView updates classes and texts. */
export function synopticMarkup() {
  const o = [`<svg viewBox="0 0 ${W} ${H}" preserveAspectRatio="xMidYMin meet" role="img" aria-label="REMS-DAQ-01 synoptic: power, sensing, processing and outputs">`];
  o.push('<g class="links">');
  for (const l of LINKS) {
    o.push(`<g class="lk lk-${l.kind} off" data-link="${l.id}"><path class="lk-base" d="${path(l.pts)}"/>`);
    if (l.kind === 'data') o.push(`<path class="lk-flow" d="${path(l.pts)}"/>`);
    if (l.junction) {
      const [jx, jy] = l.pts[l.pts.length - 1];
      o.push(`<circle class="lk-dot" cx="${jx}" cy="${jy}" r="3.5"/>`);
    }
    o.push('</g>');
  }
  o.push('</g><g class="lk-labels">');
  for (const l of LINKS) {
    if (!l.label) continue;
    o.push(`<text class="lk-lbl" data-lbl="${l.id}" x="${l.label[0]}" y="${l.label[1]}" text-anchor="${l.label[2]}">${esc(l.text({ tlm: null, store: null }))}</text>`);
  }
  o.push('</g><g class="nodes">');
  for (const n of NODES) {
    if (n.ext) {
      o.push(`<g class="nd ext" data-ext="${n.id}"><rect x="${n.x}" y="${n.y}" width="${n.w}" height="${n.h}" rx="4"/>`
        + `<text class="nd-name" x="${n.x + 10}" y="${n.y + 20}">${esc(n.name)}</text>`
        + `<text class="nd-sub" x="${n.x + 10}" y="${n.y + 38}">${esc(n.sub)}</text></g>`);
      continue;
    }
    const big = n.id === 'mcu';
    o.push(`<g class="nd st-nodata" data-blk="${n.id}" tabindex="0" role="button" aria-label="${esc(n.name)}">`
      + `<rect class="nd-box" x="${n.x}" y="${n.y}" width="${n.w}" height="${n.h}" rx="4"/>`
      + `<text class="nd-name" x="${n.x + 10}" y="${n.y + 19}">${esc(n.name)}</text>`
      + `<text class="nd-ref" x="${n.x + n.w - 10}" y="${n.y + 19}" text-anchor="end">${esc(n.ref)}</text>`);
    if (big) {
      o.push(`<text class="nd-sub" x="${n.x + 10}" y="${n.y + 38}">STM32G474, Cortex-M4F at 160 MHz</text>`);
      mcuRows({ tlm: null, health: null, info: null }).forEach(([k], i) => {
        const yy = n.y + 72 + i * 30;
        o.push(`<line class="nd-rule" x1="${n.x + 10}" x2="${n.x + n.w - 10}" y1="${yy + 9}" y2="${yy + 9}"/>`
          + `<text class="nd-k" x="${n.x + 10}" y="${yy}">${k}</text>`
          + `<text class="nd-v" data-row="${i}" x="${n.x + n.w - 10}" y="${yy}" text-anchor="end">${dash}</text>`);
      });
    } else {
      const vy = n.h >= 64 ? 43 : 39;
      const sy = n.h >= 64 ? 58 : 52;
      const tall = n.h > 100;
      o.push(`<text class="nd-val" x="${n.x + 10}" y="${n.y + (tall ? 48 : vy)}">${dash}</text>`
        + `<text class="nd-sub" x="${n.x + 10}" y="${n.y + (tall ? 66 : sy)}"></text>`);
    }
    o.push('</g>');
  }
  o.push('</g></svg>');
  return o.join('');
}
