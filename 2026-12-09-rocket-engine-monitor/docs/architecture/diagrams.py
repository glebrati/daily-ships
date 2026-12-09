#!/usr/bin/env python3
"""Generate the REMS architecture diagrams as hand placed SVG.

    python3 docs/architecture/diagrams.py          write the four SVG files
    node docs/architecture/render_png.js           render PNG copies at 2x (Chromium, Playwright)

Every coordinate is placed by hand in this file (no automatic layout). Numbers
shown on the power tree, timing and firmware diagrams are taken from
analysis/calc.py so the drawings and the analysis cannot drift apart.
"""
from __future__ import annotations

import math
import os
import sys
from xml.sax.saxutils import escape

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(ROOT, "analysis"))
import calc  # noqa: E402

FONT = "Inter, 'Helvetica Neue', Arial, sans-serif"
INK, INK2, LINE, FRAME = "#1f2933", "#52606d", "#3e4c59", "#cbd2d9"
CAT = {  # fill, stroke (consistent across all diagrams)
    "field": ("#e3f6f3", "#0f766e"),
    "prot": ("#fff3e0", "#b45309"),
    "conv": ("#e7efff", "#1d4ed8"),
    "mcu": ("#efeaff", "#5b21b6"),
    "link": ("#e6f6ea", "#15803d"),
    "ground": ("#edf1f5", "#334e68"),
    "store": ("#fbeaf2", "#9d174d"),
    "power": ("#fdeaea", "#b91c1c"),
    "p5": ("#fff0e6", "#c2410c"),
    "p3": ("#e7efff", "#1d4ed8"),
    "pa": ("#e3f6f3", "#0f766e"),
    "usb": ("#e6f6ea", "#15803d"),
    "note": ("#f8fafc", "#9aa5b1"),
}
COLORS = {"ink": LINE, "red": "#b91c1c", "orange": "#c2410c", "green": "#15803d", "blue": "#1d4ed8",
          "teal": "#0f766e", "violet": "#5b21b6", "slate": "#334e68", "magenta": "#9d174d", "amber": "#b45309"}


class Svg:
    def __init__(self, w, h, title):
        self.w, self.h, self.title = w, h, title
        self.el = []

    def add(self, s):
        self.el.append(s)

    def rect(self, x, y, w, h, fill="#fff", stroke=FRAME, sw=1.2, rx=8, dash=None, opacity=None):
        d = f' stroke-dasharray="{dash}"' if dash else ""
        o = f' fill-opacity="{opacity}"' if opacity is not None else ""
        self.add(f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" fill="{fill}"{o} stroke="{stroke}" '
                 f'stroke-width="{sw}"{d}/>')

    def text(self, x, y, s, size=14, weight=400, color=INK, anchor="start", italic=False, mono=False):
        fam = "'JetBrains Mono', 'DejaVu Sans Mono', monospace" if mono else FONT
        st = ' font-style="italic"' if italic else ""
        self.add(f'<text x="{x}" y="{y}" font-family="{fam}" font-size="{size}" font-weight="{weight}" '
                 f'fill="{color}" text-anchor="{anchor}"{st}>{escape(s)}</text>')

    def lines(self, x, y, items, size=13.5, gap=None, color=INK, anchor="start", weight=400):
        gap = gap or size*1.38
        for i, s in enumerate(items):
            self.text(x, y+i*gap, s, size, weight, color, anchor)

    def box(self, x, y, w, h, cat, title, body=(), size=13.5, tsize=15.5, rx=9, center=False):
        fill, stroke = CAT[cat]
        self.rect(x, y, w, h, fill, stroke, 1.6, rx)
        self.add(f'<rect x="{x}" y="{y+8}" width="5" height="{h-16}" rx="2.5" fill="{stroke}"/>')
        if center:
            self.text(x+w/2+2, y+24, title, tsize, 700, stroke, "middle")
            self.lines(x+w/2+2, y+24+tsize*1.35, body, size, anchor="middle")
        else:
            self.text(x+16, y+24, title, tsize, 700, stroke)
            self.lines(x+16, y+24+tsize*1.35, body, size)

    def path(self, pts, color="ink", sw=1.8, dash=None, arrow=True, both=False, rounded=True):
        c = COLORS.get(color, color)
        d = "M " + " L ".join(f"{x:.1f} {y:.1f}" for x, y in pts)
        da = f' stroke-dasharray="{dash}"' if dash else ""
        me = f' marker-end="url(#ah-{color})"' if arrow else ""
        ms = f' marker-start="url(#as-{color})"' if both else ""
        lj = ' stroke-linejoin="round"' if rounded else ""
        self.add(f'<path d="{d}" fill="none" stroke="{c}" stroke-width="{sw}"{da}{me}{ms}{lj}/>')

    def label(self, x, y, s, color="ink", size=12, anchor="middle", bg=True, weight=500):
        c = COLORS.get(color, color)
        if bg:
            w = len(s)*size*0.56+8
            x0 = x-w/2 if anchor == "middle" else (x-w if anchor == "end" else x-4)
            self.add(f'<rect x="{x0:.1f}" y="{y-size+1:.1f}" width="{w:.1f}" height="{size+5:.1f}" rx="3" fill="#ffffff" '
                     f'fill-opacity="0.92"/>')
        self.text(x, y+1, s, size, weight, c, anchor)

    def header(self, title, subtitle, note=None):
        self.text(40, 50, title, 26, 700, INK)
        self.text(40, 78, subtitle, 15, 400, INK2)
        if note:
            self.text(self.w-40, 50, note, 12.5, 500, INK2, "end")
        self.add(f'<line x1="40" y1="94" x2="{self.w-40}" y2="94" stroke="{FRAME}" stroke-width="1.2"/>')

    def footer(self, s):
        self.add(f'<line x1="40" y1="{self.h-40}" x2="{self.w-40}" y2="{self.h-40}" stroke="{FRAME}" stroke-width="1"/>')
        self.text(40, self.h-18, s, 12, 400, INK2)
        self.text(self.w-40, self.h-18, "REMS-DAQ-01 rev A, docs/architecture", 12, 400, INK2, "end")

    def legend(self, x, y, items, size=12.5):
        cx = x
        for cat, name in items:
            fill, stroke = CAT[cat]
            self.rect(cx, y-11, 16, 14, fill, stroke, 1.4, 3)
            self.text(cx+22, y+1, name, size, 500, INK2)
            cx += 22+len(name)*size*0.56+22

    def render(self):
        markers = []
        for name, c in COLORS.items():
            markers.append(f'<marker id="ah-{name}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                           f'orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="{c}"/></marker>')
            markers.append(f'<marker id="as-{name}" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" '
                           f'orient="auto-start-reverse"><path d="M 0 0 L 10 5 L 0 10 z" fill="{c}"/></marker>')
        head = (f'<svg xmlns="http://www.w3.org/2000/svg" width="{self.w}" height="{self.h}" '
                f'viewBox="0 0 {self.w} {self.h}" font-family="{FONT}">\n<title>{escape(self.title)}</title>\n'
                f'<defs>{"".join(markers)}</defs>\n<rect width="{self.w}" height="{self.h}" fill="#ffffff"/>\n')
        return head + "\n".join(self.el) + "\n</svg>\n"


# ====================================================================== 1
def system_architecture(M):
    s = Svg(1500, 1060, "REMS-DAQ-01 system architecture")
    s.header("REMS-DAQ-01 rev A: system architecture",
             "Measurement and monitoring only. Bench use with low voltage power and simulated sensor signals.",
             "Signal flow left to right")
    s.legend(40, 122, [("field", "Bench stimuli"), ("prot", "Protection, conditioning"), ("conv", "Converters"),
                       ("mcu", "MCU"), ("link", "Links"), ("ground", "Ground segment"), ("store", "Storage, HMI"),
                       ("power", "Power")])
    cols = [(40, "BENCH STIMULI"), (300, "PROTECTION AND CONDITIONING"), (590, "CONVERTERS"), (850, "MCU"),
            (1130, "LINKS"), (1310, "GROUND SEGMENT")]
    for x, t in cols:
        s.text(x, 158, t, 12, 700, INK2)

    # column 1: bench stimuli
    s.box(40, 172, 220, 96, "field", "Thermocouples TC1, TC2",
          ["Type K, or a thermocouple", "simulator / mV source"])
    s.box(40, 288, 220, 112, "field", "Pressure P1, P2",
          ["MPX5100 class, 0..100 kPa", "ratiometric 0.2..4.7 V", "hand syringe only"])
    s.box(40, 420, 220, 96, "field", "AIN3, AIN4",
          ["10 kOhm potentiometers", "simulated sensors, 0..100 %"])
    s.box(40, 616, 220, 96, "power", "Bench supply",
          ["9..24 V DC on J1", "current limited (<= 0.25 A)"])

    # column 2: protection
    s.box(300, 172, 250, 96, "prot", "TC input network x2",
          ["100 nF differential", "2 x 10 nF C0G common mode", "24 V bidirectional TVS"])
    s.box(300, 288, 250, 228, "prot", "AIN input network x4",
          ["1 MOhm pull down", "24 V bidirectional TVS (ESD)", "4.7 kOhm 1206 series", "BAT54S clamp to 5V_A",
           "1 kOhm + 10 nF C0G", "anti alias fc 2.8 kHz", "survives +/-24 V miswire"])
    s.box(300, 530, 250, 72, "prot", "Excitation switch U3",
          ["TPS2051C, 5V_EXC, FLT flag"])
    s.box(300, 616, 250, 116, "prot", "Input protection",
          ["PTC 0.5 A, SMBJ24CA TVS", "P-FET reverse polarity", "50 mOhm Kelvin shunt R2", "buck UVLO 6.4 V on"])

    # column 3: converters
    s.box(590, 172, 220, 96, "conv", "MAX31856 x2",
          ["CJ compensation, 19 bit", "50 Hz rejection, 10 Hz", "SPI1"])
    s.box(590, 288, 220, 228, "conv", "ADS1220, 24 bit",
          ["REFP0 = 5V_EXC via", "100 Ohm / 1 uF", "(ratiometric)", "1000 SPS single shot", "round robin AIN1..4",
           "about 200 Hz per channel", "AVDD and REF monitors", "for BIT, SPI1"])
    s.box(590, 530, 220, 72, "conv", "MCU ADC (internal)",
          ["V5, VEXC, VDDA, die, 10 Hz"])
    s.box(590, 616, 220, 116, "conv", "INA226 (U4)",
          ["VBUS, IBUS, PBUS", f"{M.ina_rate:.0f} Hz, AVG 4", "50 uA, 1.25 mV LSB", "I2C2 at 0x40"])

    # column 4: MCU
    fill, stroke = CAT["mcu"]
    s.rect(850, 172, 240, 560, fill, stroke, 1.8, 10)
    s.add(f'<rect x="850" y="180" width="5" height="544" rx="2.5" fill="{stroke}"/>')
    s.text(970, 200, "STM32G474RET6", 17, 700, stroke, "middle")
    s.text(970, 220, "Cortex-M4F, 160 MHz", 13, 500, INK2, "middle")
    s.text(970, 237, "16 MHz HSE, PLL", 13, 500, INK2, "middle")
    blocks = [("Acquisition drivers", "SPI1, I2C2, ADC"), ("Filters, calibration", "median 3, IIR 10 Hz"),
              ("Faults and alarms", "ICD sections 5, 6"), ("Mode manager, BIT", "MONITOR, RECORD, CAL, SAFE"),
              ("Telemetry framing", "COBS + CRC-16, 100 Hz"), ("Logger", "32 B records, 100 Hz"),
              ("CAN, display, HMI", "10 Hz, 5 Hz, LEDs")]
    for i, (a, b) in enumerate(blocks):
        y = 254+i*66
        s.rect(870, y, 200, 56, "#ffffff", "#c4b5fd", 1.2, 7)
        s.text(970, y+23, a, 14, 700, INK, "middle")
        s.text(970, y+42, b, 12.5, 400, INK2, "middle")

    # column 5: links
    s.box(1130, 172, 150, 104, "link", "USB-C CDC", ["full speed", "primary link", "USBLC6 ESD"])
    s.box(1130, 292, 150, 104, "link", "UART J3", ["921600 8N1", "3.3 V TTL", "fallback"])
    s.box(1130, 412, 150, 124, "link", "CAN J5", ["MCP2562FD", "500 kbit/s", "split termination", "NUP2105L"])
    s.box(1130, 552, 150, 86, "link", "SWD J2", ["10 pin + SWO", "DFU via BOOT"])

    # column 6: ground
    s.box(1310, 172, 160, 104, "ground", "Bridge (Python)", ["serial, SIL or", "replay source", "records .rems"])
    s.box(1310, 292, 160, 124, "ground", "Dashboard", ["browser, 14 ch", "annunciator", "commands", "log dump"])
    s.box(1310, 432, 160, 104, "ground", "CAN bus", ["0x101..0x104", "10 Hz each", "analyser"])
    s.box(1310, 552, 160, 104, "ground", "SIL simulator", ["same firmware", "core, stdio", "byte stream"])

    # bottom row: power, storage, HMI
    s.box(300, 770, 510, 96, "power", "Power (see power_tree.svg)",
          [f"VIN 9..24 V, buck {M.vout:.2f} V, Schottky OR, V5_SYS {M.v5_nom:.2f} V",
           f"LDO 3.3 V, ferrite filtered 5V_A and 3V3_A, USB VBUS backup",
           f"input {M.pin_typ:.2f} W typ, {M.pin_max:.2f} W worst case (AN-03)"], size=13)
    s.box(850, 770, 240, 96, "store", "Log flash U11",
          ["W25Q128JV 16 MiB, SPI3", f"{M.log_n} records", f"{M.log_min:.1f} min at 100 Hz"], size=13)
    s.box(1130, 770, 340, 96, "store", "HMI",
          ["LEDs PWR, RUN, CAUTION, WARNING, LOG", "buzzer, ACK, RESET, BOOT buttons",
           "ST7789 display (SPI2), Qwiic I2C"], size=13)

    # arrows: signal
    for y in (220,):
        s.path([(260, y), (298, y)], "teal")
        s.path([(550, y), (588, y)], "amber")
        s.path([(810, y), (848, y)], "blue")
    for y in (344, 468):
        s.path([(260, y), (298, y)], "teal")
    s.path([(550, 400), (588, 400)], "amber")
    s.path([(810, 400), (848, 400)], "blue")
    s.path([(810, 566), (848, 566)], "blue")
    s.path([(810, 674), (848, 674)], "blue")
    s.path([(550, 674), (588, 674)], "amber")
    s.path([(260, 664), (298, 664)], "red")
    # excitation (dashed) from U3 to sensors and to ADC reference
    s.path([(300, 566), (280, 566), (280, 380), (262, 380)], "orange", 1.6, "6 4")
    s.path([(280, 500), (262, 500)], "orange", 1.6, "6 4")
    s.path([(550, 566), (570, 566), (570, 500), (588, 500)], "orange", 1.6, "6 4")
    s.label(240, 566, "5V_EXC", "orange", 11.5)
    s.label(570, 533, "REF", "orange", 11.5)
    # power to the power box
    s.path([(425, 732), (425, 768)], "red", 1.8)
    # MCU to links
    for y in (224, 344, 474):
        s.path([(1090, y), (1128, y)], "violet")
    s.path([(1090, 595), (1128, 595)], "violet", both=True)
    # links to ground
    s.path([(1280, 224), (1308, 224)], "green", both=True)
    s.path([(1280, 344), (1295, 344), (1295, 250), (1308, 250)], "green", 1.6, "6 4", both=True)
    s.path([(1390, 277), (1390, 291)], "slate", 2.2, arrow=False)
    s.path([(1280, 474), (1308, 474)], "green", both=True)
    s.path([(1390, 552), (1390, 544), (1484, 544), (1484, 256), (1472, 256)], "slate", 1.4, "4 4")
    s.label(1436, 544, "stdio", "slate", 11)
    # MCU to storage and HMI
    s.path([(970, 732), (970, 768)], "violet", both=True)
    s.path([(1090, 700), (1300, 700), (1300, 768)], "violet")

    # key figures
    s.rect(40, 890, 1430, 118, "#f8fafc", FRAME, 1.2, 9)
    s.text(60, 916, "Key figures (analysis/design_calculations.md)", 14, 700, INK)
    col1 = [f"TLM 100 Hz, {M.tlm_wire} B frames: {M.link_uart_pct:.1f} % of UART, {M.link_usb_pct:.1f} % of USB FS",
            f"CAN 4 frames at 10 Hz: {M.can_load:.2f} % bus load (worst case stuffing)",
            f"Log dump: {M.dump_usb_s/60:.1f} min over USB, {M.dump_uart_s/60:.1f} min over UART"]
    col2 = [f"Alarm latency: AIN {M.lat_ain:.0f} ms (limit 100), TC {M.lat_tc:.0f} ms (limit 350)",
            f"P channel accuracy {M.p_tot_wc:.2f} kPa worst case, sensor dominated",
            f"TC electronics {M.tc_res[300][0]:.2f} degC at 300 degC, total {M.tc_res[300][1]:.2f} degC (class 2)"]
    s.lines(60, 942, col1, 13)
    s.lines(760, 942, col2, 13)
    s.footer("Sources: hardware/gen/design.py (circuit), docs/ICD.md and firmware/include/rems_icd.h (links), "
             "analysis/calc.py (numbers)")
    return s


# ====================================================================== 2
def power_tree(M):
    s = Svg(1500, 1060, "REMS-DAQ-01 power tree")
    s.header("REMS-DAQ-01 rev A: power tree",
             "Voltages nominal; currents typ / max from the load budget (analysis AN-03); part numbers from design.py.",
             "Rails: VIN red, 5 V orange, 3.3 V blue, analog teal, USB green")
    rt = M.rail_tot
    i5t, i5m = M.i_v5
    # input chain
    y0 = 140
    chain = [
        (40, "power", "J1 bench supply", ["9..24 V DC, current", "limited, 26 V abs (F-03)"]),
        (246, "power", "F1 PTC", ["MF-MSMF050/60X-2", "0.5 A hold, 1 A trip"]),
        (452, "power", "D1 TVS", ["SMBJ24CA, 600 W", "VBR 26.7 V min"]),
        (658, "power", "Q1 reverse polarity", ["AO3401A P-FET", "D2 BZT52C10 clamp"]),
        (864, "power", "R2 + U4 monitor", ["50 mOhm Kelvin", "INA226, 1.64 A FS"]),
    ]
    for x, cat, t, b in chain:
        s.box(x, y0, 180, 92, cat, t, b, size=13)
    for x in (220, 426, 632, 838):
        s.path([(x+1, y0+46), (x+25, y0+46)], "red", 2.2)
    s.label(1086, y0+28, "VIN_BUS", "red", 11.5)
    s.label(1086, y0+66, "TP1", "red", 11.5)
    s.path([(1044, y0+46), (1128, y0+46)], "red", 2.2)
    s.box(1130, y0-6, 330, 104, "power", "U1 buck AP63200WU-7",
          ["500 kHz, L1 XAL4030-682 6.8 uH (Isat 3.6 A)", f"FB 169k/30k: {M.vout:.3f} V, C5 C6 2 x 22 uF",
           f"EN 100k/22k: on {M.von:.2f} V, off {M.voff:.2f} V"], size=13)
    s.rect(760, 262, 270, 84, "#f8fafc", FRAME, 1.2, 8)
    s.text(774, 283, "Input and buck (AN-03, AN-04)", 13, 700, INK)
    s.lines(774, 303, [f"Input {M.pin_typ:.2f} W typ, {M.pin_max:.2f} W max",
                       f"{M.iin_max_at(9)*1e3:.0f} mA at 9 V, max load",
                       f"Ripple {M.di24:.2f} A p-p at 24 V, peak {M.ipk_wc:.2f} A"], 12, 17)

    # buck output to D3, V5_SYS
    s.path([(1295, y0+98), (1295, 300), (1270, 300)], "orange", 2.2)
    s.label(1380, 290, f"V5_BUCK {M.vout:.2f} V", "orange", 12.5)
    s.box(1060, 268, 208, 72, "p5", "D3 OR-ing Schottky", ["PMEG4030ER, Vf 0.30 V"], size=13)
    # USB path
    s.box(40, 268, 200, 72, "usb", "J4 USB-C VBUS", ["4.75..5.25 V, Rd 5.1k"], size=13)
    s.box(270, 268, 200, 72, "usb", "F2 PTC", ["MF-NSMF050-2, 0.5 A"], size=13)
    s.box(500, 268, 200, 72, "usb", "D4 OR-ing Schottky", ["PMEG4030ER"], size=13)
    s.path([(240, 304), (268, 304)], "green", 2.2)
    s.path([(470, 304), (498, 304)], "green", 2.2)
    # V5_SYS bus
    fill, stroke = CAT["p5"]
    s.rect(40, 380, 1420, 58, fill, stroke, 2.0, 8)
    s.text(60, 405, "V5_SYS (TP2)", 16, 700, stroke)
    s.text(60, 426, f"{M.v5_nom:.2f} V from VIN (window {M.v5_lo:.2f}..{M.v5_hi:.2f} V worst case); "
                    f"{M.usb_range_typ[0]:.2f}..{M.usb_range_typ[1]:.2f} V on USB only (degraded, F-09)", 13, 500, INK)
    s.text(1440, 405, f"{i5t*1e3:.0f} mA typ / {i5m*1e3:.0f} mA max", 14, 700, stroke, "end")
    s.text(1440, 426, "C7 22 uF, C8 100 nF, R9/R10 monitor", 12.5, 500, INK2, "end")
    s.path([(700, 304), (730, 304), (730, 378)], "green", 2.2)
    s.path([(1160, 340), (1160, 378)], "orange", 2.2)

    # branches
    bx = [(40, 330), (400, 300), (730, 330), (1090, 370)]
    # 1 LDO and +3V3
    x, w = bx[0]
    s.path([(x+150, 438), (x+150, 476)], "orange", 2.2)
    s.box(x, 478, w, 80, "p3", "U2 LDO AP7361C-33E", [f"SOT-223, Pd {M.ldo_pd_t*1e3:.0f} / {M.ldo_pd_m*1e3:.0f} mW",
                                                   f"Tj {M.ldo_tj_t:.0f} / {M.ldo_tj_m:.0f} degC (110 degC/W)"], size=13)
    s.path([(x+150, 558), (x+150, 590)], "blue", 2.2)
    s.box(x, 592, w, 182, "p3", f"+3V3 (TP3): {rt['+3V3'][0]*1e3:.0f} / {rt['+3V3'][1]*1e3:.0f} mA",
          ["U5 STM32G474: 43 / 57 mA", "J6 display + backlight: 33 / 46 mA", "U11 W25Q128JV: 1 / 25 mA",
           "U8 U9 MAX31856 DVDD, U4 INA226", "U7 DVDD, U10 VIO, LEDs D5..D9", "Pull ups, HW_REV divider",
           "J7 Qwiic allowance: 0 / 10 mA", "C10 10 uF, C20..C25 decoupling"], size=13)
    s.path([(x+150, 774), (x+150, 806)], "teal", 2.2)
    s.box(x, 808, w, 84, "pa", "FB2 then 3V3_A", [f"MCU VDDA, VREF+ ({M.vdda_lo:.2f}..{M.vdda_hi:.2f} V)", "MAX31856 AVDD, C14 C15"], size=13)
    # 2 FB1 5V_A
    x, w = bx[1]
    s.path([(x+150, 438), (x+150, 476)], "orange", 2.2)
    s.box(x, 478, w, 80, "pa", "FB1 BLM18PG221", ["ferrite, 220 Ohm at 100 MHz", "C12 10 uF, C13 100 nF"], size=13)
    s.path([(x+150, 558), (x+150, 590)], "teal", 2.2)
    s.box(x, 592, w, 132, "pa", f"5V_A (TP5): {rt['5V_A'][0]*1e3:.1f} / {rt['5V_A'][1]*1e3:.1f} mA",
          ["U7 ADS1220 AVDD", "BAT54S clamp rail of the", "four AIN inputs (miswire", "current returns here, AN-15)"], size=13)
    # 3 TPS2051C 5V_EXC
    x, w = bx[2]
    s.path([(x+150, 438), (x+150, 476)], "orange", 2.2)
    s.box(x, 478, w, 80, "p5", "U3 TPS2051C", ["0.5 A switch, limit about 1 A", "EN default off (R8), FLT to PC3"], size=13)
    s.path([(x+150, 558), (x+150, 590)], "orange", 2.2)
    s.box(x, 592, w, 200, "p5", f"5V_EXC (TP4): {rt['5V_EXC'][0]*1e3:.0f} / {rt['5V_EXC'][1]*1e3:.0f} mA",
          [f"VEXC {M.vexc_nom:.2f} V, C17 10 uF, C44 100 nF", "P1, P2 MPX5100 class: 14 / 20 mA",
           "AIN3, AIN4 potentiometers: 1 mA", "R11/R12 VEXC monitor (PC1)", "R30 100 Ohm + C43 1 uF to REFP0",
           "allowance 50 mA total (HW-009)", "terminals unprotected (F-08)"], size=13)
    # 4 direct loads
    x, w = bx[3]
    s.path([(x+150, 438), (x+150, 476)], "orange", 2.2)
    s.box(x, 478, w, 186, "p5", f"Direct V5_SYS loads: {rt['V5_SYS'][0]*1e3:.0f} / {rt['V5_SYS'][1]*1e3:.0f} mA",
          ["U10 MCP2562FD VDD: 6 / 50 mA", "BZ1 buzzer via R28, Q2: 0 / 5.4 mA", "R9/R10 V5 monitor: 0.25 mA",
           "U2, U3 ground current", "C16 100 nF, C60 100 nF"], size=13)

    # notes
    s.rect(730, 820, 730, 160, "#f8fafc", FRAME, 1.2, 9)
    s.text(750, 846, "Protection and margins (analysis/design_calculations.md)", 14, 700, INK)
    notes = [f"Reverse polarity: Q1 off, VDS -24 V vs -30 V rating (AN-16); VGS clamped to -10 V by D2.",
             f"TVS D1 holds VIN_BUS below 35 V up to about 9 A surge; VBR min 26.7 V sets the abs max input.",
             f"F1 hold 0.5 A vs {M.iin_max_at(9)*1e3:.0f} mA worst case at 9 V; shunt 50 mW at 1 A (rated 250 mW).",
             f"USB only: V5_SYS {M.usb_vmin:.2f} V worst case keeps 3.3 V in regulation (LDO dropout 56 mV).",
             "Excitation short: TPS2051C limits at once, firmware drops EN within 22 ms (AN-08)."]
    s.lines(750, 872, notes, 12.5, 20)
    s.footer("Sources: hardware/gen/design.py, analysis/calc.py sections AN-01 to AN-08, AN-16, AN-24")
    return s


# ====================================================================== 3
def firmware_architecture(M):
    s = Svg(1500, 1060, "REMS firmware architecture")
    s.header("REMS firmware architecture: layers and the 100 Hz data flow",
             "Portable C11 above hal.h runs unchanged on the STM32G474 and in the SIL simulator.",
             "Left: static structure. Right: one 10 ms tick.")
    X0, W = 40, 860
    # ground segment strip
    s.rect(X0, 112, W, 74, "#ffffff", CAT["ground"][1], 1.4, 9, dash="6 4")
    s.text(X0+16, 136, "Ground segment", 15, 700, CAT["ground"][1])
    gs = [("Dashboard (browser)", 50, 190), ("bridge.py: SSE, POST /cmd", 290, 230), ("serial, SIL or replay", 570, 200)]
    for t, x, w in gs:
        s.rect(X0+x, 146, w, 30, CAT["ground"][0], CAT["ground"][1], 1.2, 6)
        s.text(X0+x+w/2, 166, t, 13, 600, INK, "middle")
    s.path([(X0+244, 161), (X0+286, 161)], "slate", 1.6, both=True)
    s.path([(X0+524, 161), (X0+566, 161)], "slate", 1.6, both=True)

    def layer(y, h, cat, name, path, items, cols=4, ih=50):
        fill, stroke = CAT[cat]
        s.rect(X0, y, W, h, fill, stroke, 1.6, 10)
        s.text(X0+16, y+24, name, 16, 700, stroke)
        s.text(X0+W-16, y+24, path, 12.5, 500, INK2, "end", mono=True)
        cw = (W-32-(cols-1)*10)/cols
        for i, (a, b) in enumerate(items):
            r, c = divmod(i, cols)
            x = X0+16+c*(cw+10)
            yy = y+38+r*(ih+8)
            s.rect(x, yy, cw, ih, "#ffffff", stroke, 1.0, 6)
            s.text(x+cw/2, yy+20, a, 13, 700, INK, "middle")
            s.text(x+cw/2, yy+38, b, 11.5, 400, INK2, "middle")

    layer(206, 156, "mcu", "APP", "app/app.c, app_acq.c, ui.c", [
        ("Super loop scheduler", "100 Hz tick, overrun count"), ("Mode manager", "6 modes, SAFE on BIT fail"),
        ("Command handler", "one ACK per command"), ("Built in test", "ADS, TC, INA, flash, rails"),
        ("Logger policy", "RECORD, pre erase, dump"), ("Annunciation", "LEDs, buzzer, ACK button"),
        ("UI 5 Hz", "dirty regions only (F-12)"), ("Health 1 Hz", "load, errors, rates")])
    layer(376, 156, "conv", "CORE (no HAL, no driver dependencies)", "core/", [
        ("Framing", "COBS, CRC-16/CCITT-FALSE"), ("ICD codec", "rems_icd.h, LE explicit"),
        ("Filters", "median 3, IIR 10 Hz, MA 4"), ("Calibration", "eng = gain*raw+offset"),
        ("Alarms", "limits, persist, hysteresis"), ("Faults", "debounce, EVENT on change"),
        ("Config store", "A/B slots, seq, CRC"), ("Log codec", "32 B record, CRC")])
    layer(546, 98, "prot", "DRIVERS", "drivers/", [
        ("ads1220", "ratiometric, single shot"), ("max31856", "type K, auto conv"), ("ina226", "CAL 2048, AVG 4"),
        ("w25q", "start + poll, no block"), ("st7789", "240 x 320, write only")], cols=5)
    fill, stroke = CAT["field"]
    s.rect(X0, 658, W, 92, fill, stroke, 1.6, 10)
    s.text(X0+16, 682, "HAL contract", 16, 700, stroke)
    s.text(X0+W-16, 682, "include/hal.h", 12.5, 500, INK2, "end", mono=True)
    s.lines(X0+16, 706, ["time (ms, us); SPI x3 (begin, xfer, end); I2C2; GPIO in/out (logical polarity); MCU ADC;",
                         "host link (non blocking, tx_free); CAN (classic, 500 kbit/s); watchdog, reset cause, UID, HW rev"],
            12.5, 20, INK)
    # bottom split
    s.box(X0, 770, 420, 120, "mcu", "BSP: STM32G474", ["bsp/stm32g474/hal_stm32.c, TinyUSB CDC", "HSE 16 MHz, PLL 160 MHz, FDCAN 80 MHz",
                                                     "USB CDC (HSI48 + CRS) or USART2 921600", "IWDG 250 ms"], size=12.5)
    s.box(X0+440, 770, 420, 120, "ground", "SIL: host process", ["sim/hal_sim.c, sim/*_model.c device models",
                                                                  "sim/sil_main.c, stdin and stdout byte stream",
                                                                  "scenario profiles (faults, ramps)", "same core, app, drivers"], size=12.5)
    s.path([(X0+210, 769), (X0+210, 752)], "violet", 1.8)
    s.path([(X0+650, 769), (X0+650, 752)], "slate", 1.8)
    s.text(X0+222, 764, "implements hal.h", 11, 500, INK2)
    s.text(X0+662, 764, "implements hal.h", 11, 500, INK2)
    s.rect(X0, 906, W, 70, "#f8fafc", FRAME, 1.2, 9)
    s.text(X0+16, 930, "One ICD for every implementation", 14, 700, INK)
    s.text(X0+16, 952, "firmware/include/rems_icd.h (layouts), docs/ICD.md (behaviour), tools/icd_ref.py and "
                       "docs/icd_vectors.json (golden vectors)", 12.5, 400, INK2)
    # layer arrows
    for y in (362, 532, 644):
        s.path([(X0+W+14, y+12), (X0+W+14, y-8)], "ink", 1.4, arrow=True)
    s.text(X0+W+22, 470, "calls", 11.5, 500, INK2)

    # right: pipeline
    RX, RW = 960, 500
    s.rect(RX, 112, RW, 864, "#ffffff", FRAME, 1.4, 10)
    s.text(RX+20, 140, "One 10 ms tick (100 Hz)", 16, 700, INK)
    s.text(RX+20, 160, f"CPU estimate: {M.cpu_avg:.0f} % average, {M.cpu_wc:.0f} % worst case tick (AN-23)", 12.5, 500, INK2)
    steps = [
        ("conv", "1  Acquire", "ADS1220 about 2 samples per channel, MAX31856 on DRDY,", "INA226 113 Hz, MCU ADC every 10th tick"),
        ("conv", "2  Filter and calibrate", "median 3, IIR fc 10 Hz (AIN), MA 4 (MCU ADC),", "eng = gain*raw+offset, ratiometric AIN"),
        ("conv", "3  Validity", "valid_mask, stale_ms per channel,", "NaN until first valid sample"),
        ("prot", "4  Faults", "26 fault bits, debounce set/clear,", "EVENT for every change"),
        ("prot", "5  Alarms and master", "persist 5, hysteresis, warning latch,", "master NORMAL, CAUTION, WARNING"),
        ("store", "6  Annunciate", "LED RUN, CAUTION, WARNING, LOG,", "buzzer on WARNING, ACK button"),
        ("link", "7  Telemetry", f"TLM 68 B payload, {M.tlm_wire} B on the wire,", "USB CDC or UART, never blocking"),
        ("store", "8  Record (RECORD mode)", "32 B record to RAM page buffer,", "page program every 8 ticks, pre erase"),
        ("link", "9  Slow outputs", "CAN 4 frames every 10th tick, display every", "20th, HEALTH every 100th"),
        ("mcu", "10  Kick watchdog", "IWDG 250 ms; overruns counted in HEALTH", ""),
    ]
    for i, (cat, t, a, b) in enumerate(steps):
        y = 178+i*78
        fill, stroke = CAT[cat]
        s.rect(RX+20, y, RW-40, 66, fill, stroke, 1.3, 8)
        s.text(RX+34, y+22, t, 14, 700, stroke)
        s.text(RX+34, y+41, a, 12.5, 400, INK)
        if b:
            s.text(RX+34, y+58, b, 12.5, 400, INK)
        if i < len(steps)-1:
            s.path([(RX+RW/2, y+66), (RX+RW/2, y+76)], "ink", 1.4)
    s.footer("Sources: firmware/include/hal.h, firmware/include/rems_icd.h, firmware/app/app.h, docs/ICD.md sections 4 to 8")
    return s


# ====================================================================== 4
def timing(M):
    s = Svg(1500, 1060, "REMS data flow and timing")
    s.header("REMS data flow and timing", "Rates from docs/ICD.md section 7; latencies from analysis AN-23. Example phases shown.",
             "100 ms window, 10 ticks")
    # data path ribbon
    path = [("field", "Sensors", "continuous"), ("conv", "Converters", "1 kSPS, 113 Hz, 10 Hz"),
            ("mcu", "Drivers", "DRDY, poll"), ("mcu", "Filters", "IIR 10 Hz"), ("prot", "Faults, alarms", "100 Hz"),
            ("link", "TLM, CAN", "100 Hz, 10 Hz"), ("store", "Log", "100 Hz, 32 B"), ("ground", "Dashboard", "render")]
    bw, gap = 160, 20
    for i, (cat, a, b) in enumerate(path):
        x = 40+i*(bw+gap)
        fill, stroke = CAT[cat]
        s.rect(x, 112, bw, 54, fill, stroke, 1.4, 8)
        s.text(x+bw/2, 134, a, 14, 700, stroke, "middle")
        s.text(x+bw/2, 154, b, 12, 500, INK2, "middle")
        if i < len(path)-1:
            s.path([(x+bw, 139), (x+bw+gap-2, 139)], "ink", 1.6)

    # timeline
    T0, T1, ms = 250, 1450, 100.0
    k = (T1-T0)/ms

    def tx(t):
        return T0+t*k
    top, lane_h = 200, 52
    lanes = ["100 Hz tick", "ADS1220 AIN1..4", "MAX31856 TC1", "MAX31856 TC2", "INA226", "MCU ADC",
             "CPU processing", "TLM (UART)", "Log flash", "CAN frames", "Display, HEALTH"]
    s.text(40, 190, "Schedule over 100 ms", 15, 700, INK)
    for i, name in enumerate(lanes):
        y = top+i*lane_h
        if i % 2 == 0:
            s.rect(40, y, T1-40+10, lane_h, "#f8fafc", "none", 0, 0)
        s.text(56, y+31, name, 13.5, 600, INK)
    ybot = top+len(lanes)*lane_h
    for t in range(0, 101, 10):
        x = tx(t)
        s.add(f'<line x1="{x:.1f}" y1="{top}" x2="{x:.1f}" y2="{ybot}" stroke="#d9e2ec" stroke-width="1"/>')
        s.text(x, ybot+18, f"{t} ms", 12, 500, INK2, "middle")
    # lane 0: ticks
    y = top
    for t in range(0, 100, 10):
        s.rect(tx(t)-2, y+12, 4, 28, CAT["mcu"][1], "none", 0, 1)
    # lane 1: ADS round robin
    y = top+lane_h
    cols = ["#1d4ed8", "#3b82f6", "#60a5fa", "#93c5fd"]
    t = 0.0
    i = 0
    while t+1.25 <= 100.0+1e-9:
        s.rect(tx(t)+0.5, y+14, 1.25*k-1, 24, cols[i % 4], "none", 0, 2)
        t += 1.25
        i += 1
    s.label(tx(5), y+8, "AIN1 AIN2 AIN3 AIN4: 1.25 ms each, about 200 Hz per channel", "blue", 11.5, "start", True, 600)
    # lanes 2, 3: TC conversions
    for j, (lane, ph) in enumerate(((2, 0.0), (3, 50.0))):
        y = top+lane*lane_h
        for start in (ph-100, ph):
            a, b = max(0, start), min(100, start+100)
            if b > a:
                s.rect(tx(a)+1, y+16, (b-a)*k-2, 20, CAT["conv"][0], CAT["conv"][1], 1.0, 3)
        drdy = (ph+100) % 100 if ph else 100
        x = tx(ph if ph else 99.5)
        s.rect(x-2, y+10, 4, 32, "#b45309", "none", 0, 1)
        s.label(x-6, y+13, "DRDY", "amber", 11, "end", True, 600)
    s.label(tx(2), top+2*lane_h+30, "auto conversion about 100 ms, 50 Hz rejection", "blue", 11.5, "start", False)
    # lane 4: INA226
    y = top+4*lane_h
    t = 0.0
    while t <= 100:
        s.rect(tx(t)-1.5, y+16, 3, 24, "#0f766e", "none", 0, 1)
        t += 8.8
    s.label(tx(55), y+8, "update every 8.8 ms (AVG 4 x 2.2 ms)", "teal", 11.5, "start", True, 600)
    # lane 5: MCU ADC
    y = top+5*lane_h
    s.rect(tx(0)+1, y+16, 0.4*k, 20, "#0f766e", "none", 0, 2)
    s.label(tx(2), y+31, "V5, VEXC, VDDA, die: every 100 ms, moving average 4", "teal", 11.5, "start", False)
    # lane 6: CPU busy
    y = top+6*lane_h
    for t in range(0, 100, 10):
        w = M.cpu_avg/100*10
        s.rect(tx(t)+1, y+16, max(w*k, 3), 24, CAT["mcu"][1], "none", 0, 2)
    s.label(tx(1.5), y+8, f"about {M.cpu_avg:.0f} % average busy, {M.cpu_wc:.0f} % worst tick", "violet", 11.5, "start", True, 600)
    # lane 7: TLM
    y = top+7*lane_h
    for t in range(0, 100, 10):
        s.rect(tx(t+0.8), y+16, 0.87*k, 24, CAT["link"][1], "none", 0, 2)
    s.label(tx(11.8), y+8, f"{M.tlm_wire} B frame, 0.87 ms at 921600 baud, {M.link_uart_pct:.1f} % of UART", "green", 11.5, "start", True, 600)
    # lane 8: log
    y = top+8*lane_h
    for t in range(0, 100, 10):
        s.rect(tx(t+0.9), y+16, 3, 20, CAT["store"][1], "none", 0, 1)
    s.rect(tx(80.9), y+16, 3.0*k, 22, CAT["store"][1], "none", 0, 2)
    s.rect(tx(20), y+40, 45*k, 6, "#f9a8d4", "none", 0, 2)
    s.label(tx(84), y+8, "page program, 8 records", "magenta", 11.5, "end", True, 600)
    s.label(tx(20.5), y+8, "record to RAM each tick; sector pre erase in background (45 ms typ)", "magenta", 11.5, "start", True, 500)
    # lane 9: CAN
    y = top+9*lane_h
    for j in range(4):
        s.rect(tx(1.0+j*0.3), y+14, 0.27*k, 24, CAT["link"][1], "none", 0, 1)
    s.label(tx(3.5), y+31, f"0x101..0x104, 270 us each, every 100 ms: {M.can_load:.2f} % bus load", "green", 11.5, "start", False)
    # lane 10: display, health
    y = top+10*lane_h
    s.rect(tx(2), y+14, 2.0*k, 24, CAT["store"][0], CAT["store"][1], 1.0, 2)
    s.label(tx(5), y+31, "display dirty regions every 200 ms (2 ms), HEALTH every 1 s, EVENT on change", "magenta", 11.5, "start", False)

    # latency chains
    yl = ybot+56
    s.text(40, yl, "Alarm latency budget (worst case, AN-23)", 15, 700, INK)
    L0, L1, lms = 250, 1450, 400.0
    kk = (L1-L0)/lms

    def lx(t):
        return L0+t*kk
    ain = [("sample", 5.0), ("conv", 1.25), ("median 3", 10.0), ("IIR", 15.0), ("persist 5 x 10 ms", 50.0),
           ("tick", 10.0), ("", 0.87)]
    tc = [("conversion in progress", 100.0), ("next full conversion", 100.0), ("read", 10.0),
          ("persist 5 x 10 ms", 50.0), ("tick", 10.0), ("", 0.87)]
    palette = ["#93c5fd", "#60a5fa", "#a78bfa", "#8b5cf6", "#f59e0b", "#34d399", "#15803d"]
    for row, (name, chain, limit, total) in enumerate((("AIN step", ain, 100.0, M.lat_ain), ("TC step", tc, 350.0, M.lat_tc))):
        y = yl+22+row*62
        s.text(56, y+24, name, 13.5, 600, INK)
        t = 0.0
        for i, (lab, d) in enumerate(chain):
            c = palette[i % len(palette)] if row == 0 else ["#93c5fd", "#60a5fa", "#a78bfa", "#f59e0b", "#34d399", "#15803d"][i]
            s.rect(lx(t), y+6, max(d*kk, 2), 26, c, "#ffffff", 0.8, 3)
            if d*kk > len(lab)*6.5:
                s.text(lx(t)+d*kk/2, y+24, lab, 11.5, 600, INK, "middle")
            t += d
        s.add(f'<line x1="{lx(limit):.1f}" y1="{y}" x2="{lx(limit):.1f}" y2="{y+38}" stroke="#b91c1c" stroke-width="2.2" stroke-dasharray="5 3"/>')
        s.text(lx(limit)+8, y+16, f"limit {limit:.0f} ms", 12, 700, "#b91c1c")
        s.text(lx(limit)+8, y+32, f"worst case {total:.0f} ms", 12, 700, INK)
        if row == 0:
            s.text(lx(0), y+50, "sample age 5, conversion 1.25, median 10, IIR 15, persist 50, tick 10, frame 0.9 (ms)",
                   11, 500, INK2)
    for t in range(0, 401, 50):
        s.text(lx(t), yl+22+2*62, f"{t} ms", 11.5, 500, INK2, "middle")
    s.footer("Sources: docs/ICD.md section 7 (rates), firmware/include/rems_icd.h (frames), analysis/calc.py AN-18 to AN-23")
    return s


def main():
    rep, D, M = calc.build()
    out = {
        "system_architecture.svg": system_architecture(M),
        "power_tree.svg": power_tree(M),
        "firmware_architecture.svg": firmware_architecture(M),
        "data_flow_timing.svg": timing(M),
    }
    for name, svg in out.items():
        with open(os.path.join(HERE, name), "w", encoding="utf-8") as fh:
            fh.write(svg.render())
        print("wrote", os.path.relpath(os.path.join(HERE, name), ROOT))


if __name__ == "__main__":
    main()
