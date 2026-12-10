// board.js : BOARD page. The routed REMS-DAQ-01 drawn from the KiCad file
// (board_geom.js, generated), with every electronic block of the schematic
// tied to the telemetry that describes it: values, limits, fault bits, bus
// activity on the real copper, LED states and the parts that make it.
//
// The pure parts (BLOCKS, BUSES, blockStatus, busState, ledStates,
// sparkPoints, blockOfRef) are exported for the node tests. BoardView is the
// DOM part. Every value says where it comes from (SRC): measured on the board,
// measured by this console, derived from the firmware behaviour, or not
// reported at all. Nothing is invented to fill a gap.
import * as icd from './icd.js';
import { BOARD_GEOM as G } from './board_geom.js';
import { fmtNum } from './store.js';
import { invalidReason } from './tiles.js';
import { h, setText, setClass, fmtDur } from './ui.js';
import { synopticMarkup, LINKS as SYN_LINKS, nodeText, mcuRows } from './synoptic.js';

const F = icd.FAULT;
const CH = icd.CH;
const NCH = icd.CH_COUNT;
const LOG_CAPACITY = 522240; // records, same figure as the SYSTEM HEALTH page

/** Where a value comes from. */
export const SRC = Object.freeze({
  M: 'measured on the board, sent in TLM, HEALTH or INFO',
  L: 'measured by this console on the link',
  D: 'derived from the firmware behaviour, not measured',
  N: 'not reported by the ICD',
});

const bit = (mask, b) => ((mask >>> b) & 1) === 1;
const dash = '----';
/** True when counter `k` went up recently (x.grew from BoardView); a bare
 *  context, as in the node tests, falls back to "nonzero since connect". */
const grew = (x, k, v) => (x.grew ? x.grew(k) : v > 0);
const chv = (x, ch, unit) => (x.tlm && bit(x.tlm.valid_mask, ch) ? `${fmtNum(x.tlm.values[ch], ch)} ${unit}` : dash);

function ain(n) {
  const j = 'J' + (9 + n);
  return {
    id: 'ain' + n, name: `Analog input ${n}`, groups: [`afe/ain${n}`], main: [j], channels: [CH['AIN' + n]],
    role: `Terminal ${j} (EXC, SIG, GND): series resistor, clamp diodes and RC filter into the ADS1220. Ratiometric to the 5 V excitation.`,
    faults: [F[`AIN${n}_RANGE`]], nets: [`AIN${n}_SIG`, `AIN${n}_CLP`, `AIN${n}_ADC`, '5V_EXC'],
  };
}

function tc(n) {
  return {
    id: 'tc' + n, name: `Thermocouple ${n}`, groups: [`afe/tc${n}`], main: ['U' + (7 + n), 'J' + (7 + n)],
    channels: [CH['TC' + n], CH['CJ' + n]],
    role: `MAX31856 on SPI1: type K thermocouple on J${7 + n}, cold junction compensation, open circuit detection.`,
    faults: [F[`TC${n}_OPEN`], F[`TC${n}_RANGE`], F[`TC${n}_COMM`]],
    nets: [`TC${n}_P`, `TC${n}_N`, `TC${n}_CS_N`, `TC${n}_DRDY_N`, `TC${n}_FAULT_N`],
    rows: (x) => [['Conversion rate', x.health ? (x.health.tc_rate_hz_x10 / 10).toFixed(1) + ' Hz' : dash, '', 'M']],
  };
}

/** Annunciator outputs as the firmware drives them (firmware/app/app_io.c). */
export function ledStates(x) {
  const t = x.tlm;
  if (!t || x.stale) return { D5: t ? 'on' : 'off', D6: 'off', D7: 'off', D8: 'off', D9: 'off', BZ1: 'off' };
  const M = icd.MODE;
  const run = t.mode === M.MONITOR || t.mode === M.CAL ? 'b1' : t.mode === M.SAFE ? 'b4' : 'on';
  const cautionFaults = icd.FAULT_CLASS.reduce((m, c, b) => (c === 'CAUTION' ? m | (1 << b) : m), 0);
  const caution = t.master === icd.MASTER.CAUTION || t.caution_mask !== 0 || (t.fault_mask & cautionFaults) !== 0;
  const warning = t.master === icd.MASTER.WARNING;
  return {
    D5: 'on',
    D6: run,
    D7: caution ? 'on' : 'off',
    D8: warning ? (x.unacked ? 'b2' : 'on') : 'off',
    D9: t.mode === M.RECORD ? 'on' : 'off',
    BZ1: warning && x.unacked ? 'b2' : 'off',
  };
}

const LED_TEXT = { on: 'on', off: 'off', b1: 'blinking 1 Hz', b2: 'blinking 2 Hz', b4: 'blinking 4 Hz' };

export const BLOCKS = [
  {
    id: 'pwr_in', name: 'Power input and protection', groups: ['power/pwr_in'], main: ['J1', 'F1', 'Q1', 'D1'],
    role: 'Bench supply (9 to 24 V) on J1, 0.5 A PTC fuse, reverse polarity P MOSFET and 24 V TVS clamp.',
    channels: [CH.VBUS], faults: [F.VBUS_UV, F.VBUS_OV], nets: ['VIN_RAW', 'VIN_F', 'VIN_PROT', 'VIN_BUS', 'Q1_G'],
  },
  {
    id: 'pwr_mon', name: 'Power monitor', groups: ['power/pwr_mon'], main: ['U4', 'R2'],
    role: 'INA226 on I2C2 with a 50 mOhm Kelvin shunt: bus voltage, current and power of the whole board.',
    channels: [CH.VBUS, CH.IBUS, CH.PBUS], alarmCh: [CH.IBUS, CH.PBUS], faults: [F.IBUS_OC, F.INA_COMM], nets: ['VIN_BUS', 'INA_ALERT_N', 'I2C_SCL', 'I2C_SDA'],
  },
  {
    id: 'buck', name: '5 V buck converter', groups: ['power/buck'], main: ['U1', 'L1'],
    role: 'AP63200 synchronous buck converter: input bus to the 5 V system rail.',
    channels: [CH.V5], faults: [F.V5_TOL], nets: ['BUCK_SW', 'BUCK_BST', 'BUCK_FB', 'BUCK_EN', 'V5_BUCK'],
  },
  {
    id: 'oring', name: 'USB and supply OR', groups: ['power/oring'], main: ['D3', 'D4', 'F2'],
    role: 'Schottky OR of the buck output and USB VBUS into V5_SYS, so the board also runs from USB for programming.',
    channels: [CH.V5], faults: [F.V5_TOL], nets: ['V5_BUCK', 'VBUS_F', 'V5_SYS'],
  },
  {
    id: 'ldo', name: '3.3 V regulator and analog supplies', groups: ['power/ldo', 'power/analog_pwr'], main: ['U2', 'FB1', 'FB2'],
    role: 'AP7361C regulator for the 3.3 V rail; ferrite filtered 5V_A and 3V3_A for the converters.',
    faults: [F.VDDA_TOL], nets: ['+3V3', '3V3_A', '5V_A'],
    rows: (x) => [['VDDA (MCU analog supply)', x.health ? x.health.vdda_v.toFixed(3) + ' V' : dash,
      x.health && !(x.health.vdda_v >= 3.2 && x.health.vdda_v <= 3.4) ? 'bad' : '', 'M']],
  },
  {
    id: 'exc', name: 'Sensor excitation switch', groups: ['power/exc'], main: ['U3'],
    role: 'TPS2051C current limited switch that feeds 5 V to the external sensors; the firmware turns it off on overcurrent.',
    channels: [CH.VEXC], faults: [F.EXC_OC, F.VEXC_LOW], nets: ['5V_EXC', 'EXC_EN', 'EXC_FLT_N', 'VREF_EXC'],
  },
  {
    id: 'hk', name: 'Rail sensing and power LED', groups: ['power/hk'], main: ['D5'],
    role: 'Dividers that bring V5 and VEXC to the MCU ADC, and the green PWR LED.',
    channels: [CH.V5, CH.VEXC], alarmCh: [], faults: [], nets: ['V5_SENSE', 'VEXC_SENSE', 'LED_PWR_A'],
    rows: (x) => [['PWR LED (D5)', x.tlm ? 'on' : 'unknown', '', 'D']],
  },
  {
    id: 'tp', name: 'Test points', groups: ['power/tp', 'mcu/tp'], main: ['TP1', 'TP2', 'TP3', 'TP4', 'TP5', 'TP6'],
    role: 'Probe points for bring up (GUIDE_CONSTRUCTION.md section 5), with the matching telemetry where it exists. TP7 and TP8 are spare MCU pins.',
    faults: [], nets: [],
    rows: (x) => [
      ['TP1 VIN_BUS, expect supply minus 0.1 V max', chv(x, CH.VBUS, 'V'), '', 'M'],
      ['TP2 V5_SYS, expect 4.75 to 5.24 V', chv(x, CH.V5, 'V'), '', 'M'],
      ['TP3 +3V3, expect 3.234 to 3.366 V', 'not in telemetry', '', 'N'],
      ['TP4 5V_EXC, expect 5.00 V when on', chv(x, CH.VEXC, 'V'), '', 'M'],
      ['TP5 5V_A, expect TP2 within 10 mV', 'not in telemetry', '', 'N'],
      ['TP6 GND', 'reference', '', 'N'],
    ],
  },
  {
    id: 'adc', name: '24 bit sensor ADC', groups: ['afe/adc', 'afe/ain_exc'], main: ['U7'],
    role: 'ADS1220 on SPI1, ratiometric to the 5 V excitation, scans the four analog inputs.',
    channels: [CH.AIN1, CH.AIN2, CH.AIN3, CH.AIN4], alarmCh: [], faults: [F.ADS_COMM], nets: ['ADS_CS_N', 'ADS_DRDY_N', 'VREF_EXC'],
    rows: (x) => [['Conversion rate per channel', x.health ? x.health.ads_rate_hz + ' Hz' : dash, '', 'M']],
  },
  ain(1), ain(2), ain(3), ain(4),
  tc(1), tc(2),
  {
    id: 'mcu', name: 'Microcontroller', groups: ['mcu/mcu', 'mcu/mcu_dec', 'mcu/clock', 'mcu/reset'], main: ['U5', 'Y1', 'SW1', 'SW2'],
    role: 'STM32G474 at 160 MHz from the 16 MHz crystal: 100 Hz acquisition, filters, alarms, logging and links. JLCPCB fits the RBT6 (128 KB flash, same pinout).',
    channels: [CH.MCU], faults: [F.MCU_OVERT, F.WDG_RESET, F.STALE, F.CFG_DEFAULT], nets: ['OSC_IN', 'OSC_OUT', 'NRST', 'BOOT0', 'HW_REV'],
    rows: (x) => {
      const hl = x.health;
      const t = x.tlm;
      const inf = x.info;
      return [
        ['Mode', t ? icd.MODE_NAME[t.mode] : dash, t && t.mode === icd.MODE.SAFE ? 'bad' : '', 'M'],
        ['CPU load', hl ? (hl.cpu_load_permille / 10).toFixed(1) + ' %' : dash, hl && hl.cpu_load_permille > 800 ? 'bad' : '', 'M'],
        ['Loop overruns (10 ms deadline)', hl ? String(hl.loop_overruns) : dash, hl && hl.loop_overruns > 0 ? 'bad' : '', 'M'],
        ['Uptime', hl ? fmtDur(hl.uptime_s) : dash, '', 'M'],
        ['Reset cause', hl ? icd.maskNames(hl.reset_cause, icd.RST).join(' ') || 'none' : dash, '', 'M'],
        ['Boot count', hl ? String(hl.boot_count) : dash, '', 'M'],
        ['Built in test', hl ? (hl.bit_result === 0 ? 'PASS' : 'FAIL ' + icd.maskNames(hl.bit_result, icd.BIT).join(' ')) : dash,
          hl ? (hl.bit_result === 0 ? 'good' : 'bad') : '', 'M'],
        ['Firmware', inf ? `${inf.fw.join('.')} ${inf.build}` : 'waiting for INFO', '', 'M'],
        ['Unique id', inf ? inf.uid.map((u) => icd.hex(u, 8)).join(' ') : dash, '', 'M'],
      ];
    },
    check: (x) => {
      const hl = x.health;
      if (!hl) return 'ok';
      if (hl.bit_result !== 0) return { st: 'caution', why: 'BIT FAIL ' + icd.maskNames(hl.bit_result, icd.BIT).join(' ') };
      if (grew(x, 'overruns', hl.loop_overruns)) return { st: 'caution', why: `loop overrun in the last ${WATCH_S} s` };
      return 'ok';
    },
  },
  {
    id: 'usb', name: 'USB link to the console', groups: ['mcu/usb'], main: ['J4', 'U6'],
    role: 'USB C, full speed CDC serial port to this console, ESD protected by the USBLC6.',
    faults: [], nets: ['USB_DP', 'USB_DM', 'USB_CC1', 'USB_CC2', 'VBUS', 'VBUS_DET', 'USB_SHLD'],
    rows: (x) => {
      const ds = x.link.deframer.stats;
      const hl = x.health;
      const kb = (n) => (n > 1048576 ? (n / 1048576).toFixed(2) + ' MB' : (n / 1024).toFixed(0) + ' kB');
      return [
        ['Data source', x.source, '', 'L'],
        ['Received', kb(ds.bytes), '', 'L'],
        ['Frames', String(ds.frames), '', 'L'],
        ['CRC, COBS and length errors', String(ds.crc + ds.cobs + ds.length + ds.overflow), ds.crc + ds.cobs + ds.length + ds.overflow ? 'bad' : '', 'L'],
        ['Sequence gaps', String(x.store.seqLost), x.store.seqLost ? 'bad' : '', 'L'],
        ['TLM rate', x.store.tlmRate().toFixed(1) + ' Hz', '', 'L'],
        ['Device TX dropped', hl ? String(hl.tx_dropped) : dash, hl && hl.tx_dropped ? 'bad' : '', 'M'],
        ['Device RX errors', hl ? String(hl.rx_errors) : dash, hl && hl.rx_errors ? 'bad' : '', 'M'],
      ];
    },
    check: (x) => {
      const ds = x.link.deframer.stats;
      if (grew(x, 'frame_errors', ds.crc + ds.cobs + ds.length + ds.overflow)) return { st: 'caution', why: `bad frames in the last ${WATCH_S} s` };
      if (grew(x, 'seq_lost', x.store.seqLost)) return { st: 'caution', why: `frames lost in the last ${WATCH_S} s` };
      if (x.health && grew(x, 'tx_dropped', x.health.tx_dropped)) return { st: 'caution', why: `device dropped frames in the last ${WATCH_S} s` };
      return 'ok';
    },
  },
  {
    id: 'can', name: 'CAN bus', groups: ['comms/can'], main: ['U10', 'J5', 'SW4'],
    role: 'MCP2562FD transceiver on FDCAN2 at 500 kbit/s: four summary frames (0x101 to 0x104) at 10 Hz. SW4 switches the split 120 Ohm termination.',
    faults: [F.CAN_BUSOFF], nets: ['CAN_TX', 'CAN_RX', 'CANH', 'CANL', 'CAN_STBY', 'CAN_MID', 'CAN_TH', 'CAN_TL'],
    rows: (x) => [
      ['Controller state', !x.tlm ? dash : bit(x.tlm.fault_mask, F.CAN_BUSOFF) ? 'BUS OFF' : 'running', x.tlm && bit(x.tlm.fault_mask, F.CAN_BUSOFF) ? 'bad' : '', 'M'],
      ['Frames sent', '40 per second by schedule, no counter in the ICD', '', 'D'],
      ['Termination SW4', 'position not reported', '', 'N'],
    ],
  },
  {
    id: 'flash', name: 'Log memory', groups: ['comms/flash'], main: ['U11'],
    role: 'W25Q128JV 16 MB NOR flash on SPI3: one record every 10 ms while in RECORD mode.',
    faults: [F.FLASH_COMM, F.LOG_FULL], nets: ['SPI3_SCK', 'SPI3_MOSI', 'SPI3_MISO', 'FLASH_CS_N', 'FLASH_WP_N', 'FLASH_HOLD_N'],
    rows: (x) => {
      const hl = x.health;
      const t = x.tlm;
      return [
        ['Recording', t ? (t.mode === icd.MODE.RECORD ? 'yes, 100 Hz' : 'no') : dash, '', 'M'],
        ['Log fill', hl ? (hl.log_fill_permille / 10).toFixed(1) + ' %' : dash, hl && hl.log_fill_permille > 900 ? 'bad' : '', 'M'],
        ['Records', hl ? hl.log_records.toLocaleString('en-US') : dash, '', 'M'],
        ['Remaining at 100 Hz', hl ? fmtDur(Math.max(0, LOG_CAPACITY - hl.log_records) / 100) : dash, '', 'M'],
      ];
    },
  },
  {
    id: 'display', name: 'Display connector', groups: ['comms/display'], main: ['J6', 'Q3'],
    role: '2.0 inch ST7789 SPI display on J6 with a switched backlight; the firmware redraws it at 5 Hz.',
    faults: [], nets: ['LCD_SCK', 'LCD_MOSI', 'LCD_SCK_MCU', 'LCD_MOSI_MCU', 'LCD_CS_N', 'LCD_DC', 'LCD_RST_N', 'LCD_BL', 'LCD_BL_N'],
    rows: () => [['Refresh', '5 Hz by schedule', '', 'D'], ['Display fitted', 'not reported (write only bus)', '', 'N']],
  },
  {
    id: 'hmi', name: 'LEDs, buzzer and ACK button', groups: ['mcu/hmi'], main: ['D6', 'D7', 'D8', 'D9', 'BZ1', 'SW3'],
    role: 'RUN, CAUTION, WARNING and LOG LEDs, the buzzer and the local ACK button, driven by the annunciator task every millisecond.',
    faults: [], nets: ['LED_RUN', 'LED_CAUTION', 'LED_WARNING', 'LED_LOG', 'BUZZER', 'BUZ_DRV', 'USER_BTN_N'],
    rows: (x) => {
      const L = ledStates(x);
      return [
        ['RUN LED D6 (green)', LED_TEXT[L.D6], '', 'D'],
        ['CAUTION LED D7 (yellow)', LED_TEXT[L.D7], L.D7 !== 'off' ? 'bad' : '', 'D'],
        ['WARNING LED D8 (red)', LED_TEXT[L.D8], L.D8 !== 'off' ? 'bad' : '', 'D'],
        ['LOG LED D9 (blue)', LED_TEXT[L.D9], '', 'D'],
        ['Buzzer BZ1', L.BZ1 === 'b2' ? '2 Hz pattern' : 'quiet (100 ms chirp on a new caution)', L.BZ1 !== 'off' ? 'bad' : '', 'D'],
        ['ACK button SW3', 'press not reported; acknowledges like MASTER ACK', '', 'N'],
      ];
    },
  },
  {
    id: 'debug', name: 'Debug and service headers', groups: ['mcu/debug'], main: ['J2', 'J3'],
    role: 'J2: 10 pin SWD for an ST LINK probe. J3: UART fallback link at 921600 baud.',
    faults: [], nets: ['SWDIO', 'SWCLK', 'SWO', 'NRST', 'DBG_TX', 'DBG_RX'],
    rows: () => [['Probe attached', 'not reported', '', 'N']],
  },
  {
    id: 'i2c_ext', name: 'Qwiic expansion', groups: ['comms/i2c'], main: ['J7'],
    role: 'Qwiic connector on I2C2 (shared with the power monitor) and the 2.2 kOhm bus pull ups. Nothing is connected in rev A.',
    faults: [], nets: ['I2C_SCL', 'I2C_SDA'],
    rows: () => [['Devices on the connector', 'not reported', '', 'N']],
  },
];

const AIN_SIG = [1, 2, 3, 4].flatMap((n) => [`AIN${n}_SIG`, `AIN${n}_CLP`, `AIN${n}_ADC`]);
export const BUSES = [
  { id: 'power', name: 'Power path', src: 'M', dur: 2.6,
    nets: ['VIN_RAW', 'VIN_F', 'VIN_PROT', 'VIN_BUS', 'V5_BUCK', 'V5_SYS', '+3V3', '3V3_A', '5V_A', '5V_EXC'],
    faults: [F.VBUS_UV, F.VBUS_OV, F.IBUS_OC, F.V5_TOL] },
  { id: 'sense', name: 'Sensor signals', src: 'M', dur: 3.4,
    nets: [...AIN_SIG, 'TC1_P', 'TC1_N', 'TC2_P', 'TC2_N'], faults: [] },
  { id: 'spi1', name: 'SPI1: ADC and thermocouple converters', src: 'M', dur: 1.0,
    nets: ['SPI1_SCK', 'SPI1_MOSI', 'SPI1_MISO', 'ADS_CS_N', 'ADS_DRDY_N', 'TC1_CS_N', 'TC1_DRDY_N', 'TC2_CS_N', 'TC2_DRDY_N'],
    faults: [F.ADS_COMM, F.TC1_COMM, F.TC2_COMM] },
  { id: 'i2c', name: 'I2C2: power monitor', src: 'M', dur: 1.8, nets: ['I2C_SCL', 'I2C_SDA'], faults: [F.INA_COMM] },
  { id: 'usb', name: 'USB: this console', src: 'L', dur: 0.7, nets: ['USB_DP', 'USB_DM'], faults: [] },
  { id: 'spi3', name: 'SPI3: log flash (RECORD only)', src: 'D', dur: 0.9,
    nets: ['SPI3_SCK', 'SPI3_MOSI', 'SPI3_MISO', 'FLASH_CS_N'], faults: [F.FLASH_COMM],
    active: (x) => x.tlm.mode === icd.MODE.RECORD },
  { id: 'lcd', name: 'SPI2: display', src: 'D', dur: 1.4,
    nets: ['LCD_SCK_MCU', 'LCD_MOSI_MCU', 'LCD_SCK', 'LCD_MOSI', 'LCD_CS_N', 'LCD_DC'], faults: [] },
  { id: 'can', name: 'FDCAN2: CAN bus', src: 'D', dur: 1.6, nets: ['CAN_TX', 'CAN_RX', 'CANH', 'CANL'], faults: [F.CAN_BUSOFF] },
];

/** A block check as { st, why }; checks may return a bare status string. */
export function checkOf(b, x) {
  if (!b.check) return { st: 'ok', why: '' };
  const c = b.check(x);
  return typeof c === 'string' ? { st: c, why: '' } : c;
}

/** Counters that only matter when they move: a CRC error an hour ago is
 *  history (the rows still show the total), one in the last WATCH_S seconds
 *  of device time is a caution. A counter that goes down (new link) only
 *  resets its baseline; time that goes back (restarted replay) resets all. */
export const WATCH_S = 10;
export class CounterWatch {
  constructor(windowS = WATCH_S) { this.w = windowS; this.m = new Map(); this.lastT = -Infinity; }
  note(k, v, t) {
    if (t < this.lastT) this.m.clear();
    this.lastT = t;
    const e = this.m.get(k);
    if (!e) { this.m.set(k, { v, t: -Infinity }); return; }
    if (v > e.v) e.t = t;
    e.v = v;
  }
  recent(k, t) {
    const e = this.m.get(k);
    return !!e && t - e.t <= this.w;
  }
}

/** ok, caution, warning, stale, nodata, or passive (nothing reported). */
export function blockStatus(b, x) {
  if (!x.tlm) return 'nodata';
  if (x.stale) return 'stale';
  const t = x.tlm;
  let st = 'ok';
  for (const f of b.faults || []) {
    if (bit(t.fault_mask, f)) {
      if (icd.FAULT_CLASS[f] === 'WARNING') return 'warning';
      st = 'caution';
    }
  }
  // a channel alarm colours the block that owns the quantity (the excitation
  // switch for VEXC), not every block that only measures it (alarmCh)
  for (const ch of b.alarmCh ?? b.channels ?? []) {
    if (bit(t.warning_mask, ch)) return 'warning';
    if (bit(t.caution_mask, ch)) st = 'caution';
  }
  if (b.check) {
    const c = checkOf(b, x).st;
    if (c === 'warning') return c;
    if (c === 'caution') st = 'caution';
  }
  if (st === 'ok' && !(b.faults || []).length && !(b.channels || []).length && !b.check) return 'passive';
  return st;
}

/** off (no data), fault, on (traffic expected now), idle. */
export function busState(bus, x) {
  if (!x.tlm || x.stale) return 'off';
  for (const f of bus.faults) if (bit(x.tlm.fault_mask, f)) return 'fault';
  if (!x.flowing) return 'idle';
  return !bus.active || bus.active(x) ? 'on' : 'idle';
}

const REF_BLOCK = new Map();
for (const b of BLOCKS) for (const fp of G.fp) if (b.groups.includes(fp[1])) REF_BLOCK.set(fp[0], b.id);
/** Block id of a reference designator, or null (mounting holes, fiducials). */
export function blockOfRef(ref) {
  return REF_BLOCK.get(ref) ?? null;
}

/** Polyline points of the last `sec` seconds of one channel in a 120 x 26 box. */
export function sparkPoints(store, ch, sec = 30, n = 120) {
  const r = store.raw;
  if (r.count < 2) return '';
  const tEnd = r.lastTime();
  const i0 = r.lowerBound(tEnd - sec);
  const cnt = r.count - i0;
  if (cnt < 2) return '';
  const step = Math.max(1, Math.floor(cnt / n));
  const xs = [];
  const ys = [];
  let lo = Infinity;
  let hi = -Infinity;
  for (let i = i0; i < r.count; i += step) {
    const p = r.phys(i);
    const v = r.v[p * NCH + ch];
    if (!Number.isFinite(v)) continue;
    xs.push(r.t[p]);
    ys.push(v);
    if (v < lo) lo = v;
    if (v > hi) hi = v;
  }
  if (ys.length < 2) return '';
  if (hi - lo < 1e-6) {
    hi += 0.5;
    lo -= 0.5;
  }
  const t0 = tEnd - sec;
  return xs.map((t, k) => `${(((t - t0) / sec) * 120).toFixed(1)},${(25 - ((ys[k] - lo) / (hi - lo)) * 24).toFixed(1)}`).join(' ');
}

export function limitText(cfg) {
  const f = (v) => (Number.isFinite(v) ? String(+v.toFixed(3)) : null);
  // a limit is a threshold: caution when the value goes above caution_hi or below caution_lo
  const band = (lo, hi) => (f(lo) && f(hi) ? `outside ${f(lo)} to ${f(hi)}` : f(hi) ? `above ${f(hi)}` : f(lo) ? `below ${f(lo)}` : 'none');
  return `caution ${band(cfg.caution_lo, cfg.caution_hi)}, warning ${band(cfg.warning_lo, cfg.warning_hi)}`;
}

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const STATUS_TEXT = { ok: 'NOMINAL', caution: 'CAUTION', warning: 'WARNING', stale: 'LINK LOST', nodata: 'NO DATA', passive: 'NOT MONITORED' };
const STATUS_CHIP = { ok: 'sev-ok', caution: 'sev-caution', warning: 'sev-warning', stale: 'outline sev-info', nodata: 'outline sev-info', passive: 'outline sev-info' };
const BUS_TEXT = { on: 'ACTIVE', idle: 'IDLE', fault: 'FAULT', off: 'NO DATA' };
const BUS_CHIP = { on: 'sev-ok', idle: 'outline sev-info', fault: 'sev-warning', off: 'outline sev-info' };
const LEDS = { D5: 'g', D6: 'g', D7: 'y', D8: 'r', D9: 'b', BZ1: 'w' };

/** Stats of the drawn board, for the overview. */
export function boardStats() {
  const tracks = Object.values(G.tracks).reduce((n, a) => n + a.length, 0);
  return { parts: G.fp.length, pads: G.pads.length, tracks, vias: G.vias.length, nets: G.nets.length - 1, w: G.w / 100, h: G.h / 100 };
}

export class BoardView {
  constructor(root, store, link, ctxFn) {
    this.store = store;
    this.link = link;
    this.ctxFn = ctxFn;
    this.sel = null;
    this.watch = new CounterWatch();
    this.netIdx = new Map(G.nets.map((n, i) => [n, i]));
    this.fpByRef = new Map(G.fp.map((f) => [f[0], f]));

    this.kpiEls = {};
    const KPI = [['VBUS', CH.VBUS], ['IBUS', CH.IBUS], ['PBUS', CH.PBUS], ['V5', CH.V5], ['VEXC', CH.VEXC], ['TC1', CH.TC1], ['TC2', CH.TC2], ['MCU', CH.MCU]];
    this.kpis = KPI;
    const kpiRow = h('div.bv-kpis', ...KPI.map(([k]) => {
      const v = h('span.bv-kpi-v', { text: dash });
      this.kpiEls[k] = v;
      return h('div.bv-kpi', h('span.bv-kpi-k', { text: k }), v);
    }), ...['CPU', 'LINK', 'LOG'].map((k) => {
      const v = h('span.bv-kpi-v', { text: dash });
      this.kpiEls[k] = v;
      return h('div.bv-kpi', h('span.bv-kpi-k', { text: k }), v);
    }));

    this.svgWrap = h('div.bv-svg.bv-pcb');
    this.svgWrap.innerHTML = this.svgMarkup();
    this.svg = this.svgWrap.firstElementChild;
    this.synWrap = h('div.bv-svg.bv-syn');
    this.synWrap.innerHTML = synopticMarkup();
    this.syn = this.synWrap.firstElementChild;

    const toggle = (label, cls, on) => {
      const i = h('input', { type: 'checkbox', checked: on ? true : null });
      if (!on) this.svg.classList.add(cls);
      i.addEventListener('change', () => setClass(this.svg, cls, !i.checked));
      return h('label.chk', i, label);
    };
    this.viewBtns = {};
    const seg = h('div.seg.bv-views', ...[['syn', 'SYNOPTIC'], ['pcb', 'PCB']].map(([k, t]) => {
      const b = h('button', { type: 'button', text: t, onclick: () => this.setView(k) });
      this.viewBtns[k] = b;
      return b;
    }));
    this.pcbTools = h('span.bv-layers',
      toggle('Top copper', 'hide-F', true), toggle('Inner 2', 'hide-In2', true), toggle('Bottom', 'hide-B', false),
      toggle('Signal flow', 'hide-flow', true), toggle('Labels', 'hide-lbl', true));
    const tools = h('div.bv-tools', seg, this.pcbTools,
      h('span.bv-legend', ...['caution', 'warning', 'passive'].map((s) => h('span.bv-leg', h('i.bv-dot.st-' + s), STATUS_TEXT[s].toLowerCase())),
        h('span.bv-leg.muted', { text: 'nominal blocks stay neutral' })));

    this.detail = h('aside.bv-detail');
    this.left = h('div.bv-left', kpiRow, tools, h('div.bv-stage', this.synWrap, this.svgWrap));
    root.append(h('div.bv', this.left, this.detail));

    // element indexes for fast updates
    this.blkEls = new Map([...this.svg.querySelectorAll('g.blk')].map((g) => [g.dataset.blk, g]));
    this.busEls = new Map([...this.svg.querySelectorAll('g.bus')].map((g) => [g.dataset.bus, g]));
    this.ledEls = new Map([...this.svg.querySelectorAll('[data-led]')].map((e) => [e.dataset.led, e]));
    this.bboxEls = new Map([...this.svg.querySelectorAll('rect.bbox')].map((e) => [e.dataset.bbox, e]));
    this.netEls = new Map();
    for (const e of this.svg.querySelectorAll('.cu [data-net]')) {
      const n = e.dataset.net;
      if (!this.netEls.has(n)) this.netEls.set(n, []);
      this.netEls.get(n).push(e);
    }
    this.hlEls = [];

    // synoptic indexes
    this.synNodes = new Map();
    for (const g of this.syn.querySelectorAll('g.nd[data-blk]')) {
      this.synNodes.set(g.dataset.blk, { g, val: g.querySelector('.nd-val'), sub: g.querySelector('.nd-sub'), rows: [...g.querySelectorAll('.nd-v')] });
    }
    this.synLinks = new Map([...this.syn.querySelectorAll('g.lk')].map((g) => [g.dataset.link, g]));
    this.synLbls = new Map([...this.syn.querySelectorAll('text.lk-lbl')].map((e) => [e.dataset.lbl, e]));

    const pick = (e) => {
      const g = e.target.closest && e.target.closest('[data-blk]');
      this.select(g ? (this.sel === g.dataset.blk ? null : g.dataset.blk) : null);
    };
    this.svg.addEventListener('click', pick);
    this.syn.addEventListener('click', pick);
    this.syn.addEventListener('keydown', (e) => {
      if (e.key !== 'Enter' && e.key !== ' ') return;
      e.preventDefault();
      pick(e);
    });
    this.svg.addEventListener('pointerover', (e) => {
      const g = e.target.closest && e.target.closest('[data-blk]');
      this.hover(g ? g.dataset.blk : null);
    });
    this.svg.addEventListener('pointerleave', () => this.hover(null));
    this.setView('syn');
    this.select(null);
  }

  setView(v) {
    this.view = v;
    setClass(this.left, 'v-syn', v === 'syn');
    setClass(this.left, 'v-pcb', v === 'pcb');
    for (const [k, b] of Object.entries(this.viewBtns)) {
      setClass(b, 'active', k === v);
      b.setAttribute('aria-pressed', k === v ? 'true' : 'false');
    }
  }

  /** State of a synoptic line: off, on, idle, fault, or unk (not reported). */
  linkState(l, x) {
    if (!x.tlm || x.stale) return 'off';
    if (l.id === 'vbus_usb') return 'unk'; // USB VBUS presence is not in the ICD
    const t = x.tlm;
    if (l.id === 'vexc') return bit(t.fault_mask, F.EXC_OC) || bit(t.fault_mask, F.VEXC_LOW) || !bit(t.valid_mask, CH.VEXC) ? 'fault' : 'on';
    const bus = BUSES.find((b) => b.id === l.bus);
    if (l.kind !== 'data') return bus && bus.faults.some((f) => bit(t.fault_mask, f)) ? 'fault' : 'on';
    if (bus) return busState(bus, x);
    if (l.bus === 'debug') return 'idle';
    return x.flowing ? 'on' : 'idle';
  }

  svgMarkup() {
    const out = [];
    const W = G.w;
    const H = G.h;
    out.push(`<svg viewBox="-120 -120 ${W + 240} ${H + 240}" preserveAspectRatio="xMidYMid meet" role="img" aria-label="REMS-DAQ-01 rev A, top view">`);
    out.push(`<rect class="sub" x="0" y="0" width="${W}" height="${H}" rx="60"/>`);
    // copper: bottom, inner 2, top; one path per net and width
    out.push('<g class="cu">');
    for (const [lay, cls] of [['B', 'ly-B'], ['In2', 'ly-In2'], ['F', 'ly-F']]) {
      const groups = new Map();
      for (const [x1, y1, x2, y2, w, n] of G.tracks[lay]) {
        const k = n + '|' + w;
        groups.set(k, (groups.get(k) || '') + `M${x1} ${y1}L${x2} ${y2}`);
      }
      out.push(`<g class="${cls}">`);
      for (const [k, d] of groups) {
        const [n, w] = k.split('|');
        out.push(`<path class="tr" data-net="${n}" stroke-width="${w}" d="${d}"/>`);
      }
      out.push('</g>');
    }
    out.push('<g class="ly-pads">');
    for (const [x, y, w, hh, rnd, tht, n] of G.pads) {
      const rx = rnd ? Math.min(w, hh) / 2 : Math.min(w, hh) * 0.12;
      out.push(`<rect class="pad${tht ? ' tht' : ''}" data-net="${n}" x="${x}" y="${y}" width="${w}" height="${hh}" rx="${rx.toFixed(0)}"/>`);
    }
    for (const [x, y, d, n] of G.vias) out.push(`<circle class="via" data-net="${n}" cx="${x}" cy="${y}" r="${d / 2}"/>`);
    out.push('</g></g>');

    // signal flow overlays, one group per bus
    out.push('<g class="flow">');
    for (const bus of BUSES) {
      const ids = new Set(bus.nets.map((nm) => this.netIdx.get(nm)).filter((i) => i !== undefined));
      let d = '';
      for (const lay of ['B', 'In2', 'F']) for (const [x1, y1, x2, y2, , n] of G.tracks[lay]) if (ids.has(n)) d += `M${x1} ${y1}L${x2} ${y2}`;
      out.push(`<g class="bus bus-${bus.id}" data-bus="${bus.id}"><path class="sig" style="animation-duration:${bus.dur}s" d="${d}"/></g>`);
    }
    out.push('</g>');

    // parts, grouped per block
    const byBlock = new Map();
    const loose = [];
    for (const f of G.fp) {
      const b = blockOfRef(f[0]);
      if (b) {
        if (!byBlock.has(b)) byBlock.set(b, []);
        byBlock.get(b).push(f);
      } else loose.push(f);
    }
    const body = (f) => {
      const [ref, , x, y, w, hh, , value, mpn, desc] = f;
      const tip = esc([ref, value, mpn, desc].filter(Boolean).join('  '));
      const led = LEDS[ref] ? ` data-led="${ref}"` : '';
      const cls = LEDS[ref] ? `fp led led-${LEDS[ref]}` : ref.startsWith('TP') ? 'fp tp' : 'fp';
      return `<rect class="${cls}"${led} x="${x}" y="${y}" width="${w}" height="${hh}" rx="${Math.min(30, Math.min(w, hh) / 4).toFixed(0)}"><title>${tip}</title></rect>`;
    };
    out.push('<g class="parts">');
    for (const f of loose) {
      const [ref, , x, y, w, hh] = f;
      if (ref.startsWith('H')) out.push(`<circle class="hole" cx="${x + w / 2}" cy="${y + hh / 2}" r="${w / 2}"><title>${esc(ref)} mounting hole</title></circle>`);
      else out.push(`<circle class="fid" cx="${x + w / 2}" cy="${y + hh / 2}" r="${Math.min(w, hh) / 4}"><title>${esc(ref)} fiducial</title></circle>`);
    }
    for (const b of BLOCKS) {
      const fs = byBlock.get(b.id) || [];
      out.push(`<g class="blk st-nodata" data-blk="${b.id}"><title>${esc(b.name)}</title>${fs.map(body).join('')}</g>`);
    }
    out.push('</g>');

    // selection outlines and labels
    out.push('<g class="bboxes">');
    for (const b of BLOCKS) {
      const fs = byBlock.get(b.id) || [];
      if (!fs.length) continue;
      const x0 = Math.min(...fs.map((f) => f[2])) - 60;
      const y0 = Math.min(...fs.map((f) => f[3])) - 60;
      const x1 = Math.max(...fs.map((f) => f[2] + f[4])) + 60;
      const y1 = Math.max(...fs.map((f) => f[3] + f[5])) + 60;
      out.push(`<rect class="bbox" data-bbox="${b.id}" x="${x0}" y="${y0}" width="${x1 - x0}" height="${y1 - y0}" rx="50"/>`);
    }
    out.push('</g><g class="lbls">');
    for (const f of G.fp) {
      const [ref, , x, y, w, hh] = f;
      if (!/^(U|J|Y|L|SW|BZ|F)\d/.test(ref)) continue;
      const fsz = Math.max(80, Math.min(190, Math.min(w, hh) * 0.4));
      out.push(`<text class="lbl" x="${x + w / 2}" y="${y + hh / 2 + fsz * 0.35}" font-size="${fsz.toFixed(0)}">${esc(ref)}</text>`);
    }
    out.push(`</g><text class="ttl" x="0" y="${H + 100}" font-size="80">REMS-DAQ-01 rev A  ${G.w / 100} x ${G.h / 100} mm  top view from ${esc(G.source)}</text>`);
    out.push('</svg>');
    return out.join('');
  }

  ctx() {
    const c = this.ctxFn();
    const s = this.store;
    // device time, so a 10x replay keeps a 10 s window of data
    const now = s.devMs !== null && s.devMs !== undefined ? s.devMs / 1000 : performance.now() / 1000;
    const ds = this.link.deframer.stats;
    const w = this.watch;
    w.note('frame_errors', ds.crc + ds.cobs + ds.length + ds.overflow, now);
    w.note('seq_lost', s.seqLost, now);
    if (s.health) {
      w.note('tx_dropped', s.health.tx_dropped, now);
      w.note('overruns', s.health.loop_overruns, now);
    }
    return { tlm: s.tlm, health: s.health, info: s.info, stale: c.stale, flowing: c.flowing, unacked: c.unacked, source: c.source, store: s, link: this.link,
      grew: (k) => w.recent(k, now) };
  }

  hover(id) {
    for (const [bid, e] of this.bboxEls) setClass(e, 'hov', bid === id && bid !== this.sel);
  }

  select(id) {
    this.sel = id;
    for (const e of this.hlEls) e.classList.remove('hl');
    this.hlEls = [];
    setClass(this.svg, 'focus', !!id);
    for (const [bid, g] of this.blkEls) setClass(g, 'sel', bid === id);
    for (const [bid, e] of this.bboxEls) setClass(e, 'on', bid === id);
    setClass(this.syn, 'focus', !!id);
    for (const [bid, n] of this.synNodes) setClass(n.g, 'sel', bid === id);
    for (const l of SYN_LINKS) setClass(this.synLinks.get(l.id), 'hl', !!id && (l.from === id || l.to === id));
    const b = BLOCKS.find((x) => x.id === id);
    if (b) {
      for (const nm of b.nets) {
        const i = this.netIdx.get(nm);
        for (const e of this.netEls.get(String(i)) || []) {
          e.classList.add('hl');
          this.hlEls.push(e);
        }
      }
    }
    this.buildDetail(b);
    this.update(true);
  }

  buildDetail(b) {
    const D = this.detail;
    D.replaceChildren();
    this.dv = { rows: [], ch: [], faults: [] };
    const x = this.ctx();
    if (!b) {
      const st = boardStats();
      this.dv.overview = h('div.bv-ov');
      this.dv.buses = BUSES.map((bus) => ({ bus, chip: h('span.chip') }));
      this.dv.subs = BLOCKS.map((b) => {
        const dot = h('i.bv-dot');
        const sum = h('span.bv-sub-v');
        const row = h('button.bv-sub', { type: 'button', dataset: { blk: b.id }, onclick: () => this.select(b.id) }, dot, h('span.bv-sub-k', { text: b.name }), sum);
        return { b, row, dot, sum };
      });
      D.append(
        h('div.bv-dhead', h('h3', { text: 'REMS-DAQ-01 REV A' }), h('span.muted.small', { text: 'select a block' })),
        h('p.bv-role', { text: `${st.w} x ${st.h} mm, 4 layers, ${st.parts} parts, ${st.tracks} track segments, ${st.vias} vias, ${st.nets} nets, from the routed KiCad file. Each block is tied to the telemetry that describes it.` }),
        this.dv.overview,
        h('h4', { text: 'SUBSYSTEMS' }), h('div.bv-subs', ...this.dv.subs.map((r) => r.row)),
        h('h4', { text: 'BUSES' }),
        h('div.bv-rows', ...this.dv.buses.map(({ bus, chip }) =>
          h('div.bv-row', h('span.k', bus.name), h('span.v', chip), h('span.src', { text: bus.src, title: SRC[bus.src] })))),
        this.legend());
      return;
    }
    this.dv.chip = h('span.chip');
    const head = h('div.bv-dhead', h('h3', { text: b.name.toUpperCase() }), this.dv.chip);
    const parts = G.fp.filter((f) => b.groups.includes(f[1]));
    const main = b.main.map((r) => this.fpByRef.get(r)).filter(Boolean);
    const passives = parts.filter((f) => !b.main.includes(f[0])).map((f) => `${f[0]} ${f[7]}`);
    D.append(head, h('p.bv-role', { text: b.role }));

    if ((b.channels || []).length) {
      D.append(h('h4', { text: 'CHANNELS' }));
      for (const ch of b.channels) {
        const v = h('span.bv-ch-v');
        const st = h('span.chip');
        const sp = h('span.bv-spark');
        sp.innerHTML = '<svg viewBox="0 0 120 26" preserveAspectRatio="none"><polyline points=""/></svg>';
        const lim = h('div.bv-ch-lim.muted.small');
        D.append(h('div.bv-ch', h('div.bv-ch-top', h('span.bv-ch-name', { text: this.store.label(ch) }), v, st), sp, lim));
        this.dv.ch.push({ ch, v, st, line: sp.querySelector('polyline'), lim });
      }
    }
    const rows = b.rows ? b.rows(x) : [];
    if (rows.length) {
      D.append(h('h4', { text: 'STATE' }));
      const box = h('div.bv-rows');
      for (const r of rows) {
        const k = h('span.k', { text: r[0] });
        const v = h('span.v');
        box.append(h('div.bv-row', k, v, h('span.src', { text: r[3], title: SRC[r[3]] })));
        this.dv.rows.push({ v });
      }
      D.append(box);
    }
    if ((b.faults || []).length) {
      D.append(h('h4', { text: 'FAULT BITS' }));
      const box = h('div.bv-rows');
      for (const f of b.faults) {
        const st = h('span.chip');
        const cnt = h('span.muted.small');
        box.append(h('div.bv-row.bv-fault', h('span.k', h('b', { text: icd.FAULT_NAME[f] + ' ' }), icd.FAULT_DESC[f]), h('span.v', st, ' ', cnt),
          h('span.src', { text: 'M', title: SRC.M })));
        this.dv.faults.push({ f, st, cnt });
      }
      D.append(box);
    }
    D.append(h('h4', { text: 'PARTS' }));
    D.append(h('div.bv-parts', ...main.map((f) => h('div.bv-part', h('b', { text: f[0] }), h('span', { text: ` ${f[8] || f[7]}` }), f[9] ? h('div.muted.small', { text: f[9] }) : null))));
    if (passives.length) D.append(h('p.muted.small', { text: `Also: ${passives.join(', ')}` }));
    if (b.nets.length) {
      D.append(h('h4', { text: 'COPPER (HIGHLIGHTED ON THE BOARD)' }));
      D.append(h('div.bv-nets', ...b.nets.map((n) => h('span.bv-net', { text: n }))));
    }
    D.append(this.legend());
  }

  legend() {
    return h('div.bv-src', h('h4', { text: 'SOURCE OF EACH VALUE' }),
      ...Object.entries(SRC).map(([k, t]) => h('div', h('span.src', { text: k }), ' ', t)),
      h('p.muted.small', { text: 'No hardware exists yet: everything shown comes from the SIL simulator or a recording until a board is connected.' }));
  }

  update() {
    const x = this.ctx();
    const statuses = new Map();
    for (const b of BLOCKS) {
      const st = blockStatus(b, x);
      statuses.set(b.id, st);
      const g = this.blkEls.get(b.id);
      const cls = 'blk st-' + st + (b.id === this.sel ? ' sel' : '');
      if (g && g.getAttribute('class') !== cls) g.setAttribute('class', cls);
      const n = this.synNodes.get(b.id);
      if (n) {
        const ncls = 'nd st-' + st + (b.id === this.sel ? ' sel' : '');
        if (n.g.getAttribute('class') !== ncls) n.g.setAttribute('class', ncls);
        if (n.rows.length) {
          mcuRows(x).forEach(([, v], i) => n.rows[i] && setText(n.rows[i], v));
        } else {
          const [v, sub] = nodeText(b.id, x);
          setText(n.val, v);
          setText(n.sub, (st === 'caution' || st === 'warning' ? this.reason(b, x) : '') || sub);
        }
      }
    }
    for (const l of SYN_LINKS) {
      const g = this.synLinks.get(l.id);
      const cls = `lk lk-${l.kind} ${this.linkState(l, x)}${g.classList.contains('hl') ? ' hl' : ''}`;
      if (g.getAttribute('class') !== cls) g.setAttribute('class', cls);
      const t = this.synLbls.get(l.id);
      if (t) setText(t, l.text(x));
    }
    for (const bus of BUSES) {
      const st = busState(bus, x);
      const g = this.busEls.get(bus.id);
      const cls = `bus bus-${bus.id} b-${st}`;
      if (g && g.getAttribute('class') !== cls) g.setAttribute('class', cls);
    }
    const L = ledStates(x);
    for (const [ref, e] of this.ledEls) {
      const cls = `fp led led-${LEDS[ref]} l-${L[ref] || 'off'}`;
      if (e.getAttribute('class') !== cls) e.setAttribute('class', cls);
    }
    for (const [k, ch] of this.kpis) setText(this.kpiEls[k], chv(x, ch, this.store.unit(ch)));
    setText(this.kpiEls.CPU, x.health ? (x.health.cpu_load_permille / 10).toFixed(1) + ' %' : dash);
    setText(this.kpiEls.LINK, x.tlm ? this.store.tlmRate().toFixed(0) + ' Hz' : dash);
    setText(this.kpiEls.LOG, x.health ? (x.health.log_fill_permille / 10).toFixed(1) + ' %' : dash);
    this.updateDetail(x, statuses);
  }

  /** Why a block is not nominal: its active fault bits, else its check. */
  reason(b, x) {
    const t = x.tlm;
    if (!t) return '';
    const active = (b.faults || []).filter((f) => bit(t.fault_mask, f)).map((f) => icd.FAULT_NAME[f]);
    return active.length ? active.join(' ') : checkOf(b, x).why;
  }

  summary(b, x, st) {
    if (st === 'nodata') return 'no telemetry yet';
    if (st === 'stale') return 'link lost';
    const why = st === 'caution' || st === 'warning' ? this.reason(b, x) : '';
    if (why) return why;
    if ((b.channels || []).length) {
      return b.channels.slice(0, 2).map((ch) => `${this.store.label(ch)} ${chv(x, ch, this.store.unit(ch))}`).join('  ');
    }
    if (b.rows) {
      const r = b.rows(x)[0];
      return r ? `${r[0].split(',')[0]}: ${r[1]}` : '';
    }
    return '';
  }

  updateDetail(x, statuses) {
    const dv = this.dv;
    if (!dv) return;
    if (!this.sel) {
      const n = { ok: 0, caution: 0, warning: 0, passive: 0, stale: 0, nodata: 0 };
      for (const s of statuses.values()) n[s]++;
      const order = ['warning', 'caution'];
      const attention = BLOCKS.filter((b) => order.includes(statuses.get(b.id)));
      const key = JSON.stringify([n, attention.map((b) => b.id + statuses.get(b.id))]);
      if (dv.ovKey !== key) {
        dv.ovKey = key;
        dv.overview.replaceChildren(
          h('div.bv-counts', ...['ok', 'caution', 'warning', 'passive', 'stale', 'nodata'].filter((s) => n[s]).map((s) =>
            h('span.bv-count', h('i.bv-dot.st-' + s), `${n[s]} ${STATUS_TEXT[s].toLowerCase()}`))),
          attention.length
            ? h('div.bv-att', ...attention.map((b) => h('button.bv-att-item', { type: 'button', onclick: () => this.select(b.id) },
              h('span.chip.' + STATUS_CHIP[statuses.get(b.id)].split(' ').join('.'), { text: STATUS_TEXT[statuses.get(b.id)] }), ' ', b.name, ': ', this.summary(b, x, statuses.get(b.id)))))
            : h('p.muted.small', { text: x.tlm ? 'Every monitored block is nominal.' : 'Waiting for telemetry: connect a source or start the demo replay.' }));
      }
      for (const r of dv.subs) {
        const st = statuses.get(r.b.id);
        const cls = 'bv-sub st-' + st;
        if (r.row.className !== cls) r.row.className = cls;
        const dcls = 'bv-dot st-' + st;
        if (r.dot.className !== dcls) r.dot.className = dcls;
        setText(r.sum, this.summary(r.b, x, st));
      }
      for (const { bus, chip } of dv.buses) {
        const st = busState(bus, x);
        setText(chip, BUS_TEXT[st]);
        const cls = 'chip ' + BUS_CHIP[st];
        if (chip.className !== cls) chip.className = cls;
      }
      return;
    }
    const st = statuses.get(this.sel);
    setText(dv.chip, STATUS_TEXT[st]);
    if (dv.chip.className !== 'chip ' + STATUS_CHIP[st]) dv.chip.className = 'chip ' + STATUS_CHIP[st];
    for (const c of dv.ch) {
      const t = x.tlm;
      const valid = t && !x.stale && bit(t.valid_mask, c.ch);
      setText(c.v, valid ? `${fmtNum(t.values[c.ch], c.ch)} ${this.store.unit(c.ch)}` : invalidReason(this.store, c.ch, x.stale));
      const s = !t || x.stale ? 'nodata' : bit(t.warning_mask, c.ch) ? 'warning' : bit(t.caution_mask, c.ch) ? 'caution' : valid ? 'ok' : 'caution';
      setText(c.st, s === 'nodata' ? 'NO DATA' : s === 'caution' && !valid ? 'INVALID' : STATUS_TEXT[s]);
      const cls = 'chip ' + STATUS_CHIP[s];
      if (c.st.className !== cls) c.st.className = cls;
      c.line.setAttribute('points', sparkPoints(this.store, c.ch));
      setText(c.lim, `${limitText(this.store.config[c.ch])}; last 30 s`);
    }
    const b = BLOCKS.find((k) => k.id === this.sel);
    if (b.rows) {
      const rows = b.rows(x);
      rows.forEach((r, i) => {
        const e = dv.rows[i];
        if (!e) return;
        setText(e.v, r[1]);
        const cls = 'v' + (r[2] ? ' ' + r[2] : '');
        if (e.v.className !== cls) e.v.className = cls;
      });
    }
    const sticky = x.health ? x.health.fault_sticky : 0;
    for (const f of dv.faults) {
      const on = x.tlm && bit(x.tlm.fault_mask, f.f);
      const was = bit(sticky, f.f);
      const txt = !x.tlm ? 'NO DATA' : on ? 'ACTIVE' : was ? 'STICKY' : 'CLEAR';
      setText(f.st, txt);
      const cls = 'chip ' + (on ? (icd.FAULT_CLASS[f.f] === 'WARNING' ? 'sev-warning' : 'sev-caution') : was ? 'outline sev-caution' : 'outline sev-info');
      if (f.st.className !== cls) f.st.className = cls;
      const n = this.store.faultStats[f.f].count;
      setText(f.cnt, n ? `${n}x` : '');
    }
  }
}
