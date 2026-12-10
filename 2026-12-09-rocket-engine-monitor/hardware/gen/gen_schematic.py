"""Generate the KiCad 7 hierarchical schematic from design.py.

Layout style: every symbol pin gets a short wire stub ending in a net label
(local label for single-sheet nets, global label for inter-sheet nets) or a
power symbol. Parts are packed per functional group inside titled frames.

The output is verified by checks.py: KiCad's own netlist export of this
schematic must equal the netlist in design.py.
"""
from __future__ import annotations

import math
import os
import uuid

import design
import kicadlib
from sexpr import QStr, dump, find, find_all

PROJECT = "REMS-DAQ-01"
OUT = os.path.join(os.path.dirname(__file__), "..", "kicad")
NS = uuid.UUID("6f1d3c2e-5b7a-4e7b-9c51-2a7f0e1d4b10")
GRID = 1.27
STUB = 2.54
FONT = 1.27
TITLE = "REMS-DAQ-01 Rocket Engine Monitoring System - Data Acquisition Board"
DATE = "2026-12-09"
REV = "A"

POWER_NETS = {"GND": "power:GND", "+3V3": "power:+3V3"}
POWER_RAIL_NETS = {"V5_SYS", "5V_A", "3V3_A", "5V_EXC", "VIN_BUS", "VBUS"}  # drawn with power:VCC graphic
PWR_FLAGS = ["GND", "V5_SYS", "VIN_BUS", "5V_A", "3V3_A"]

GROUP_TITLES = {
    "pwr_in": "INPUT: CONNECTOR, PTC, TVS, REVERSE-POLARITY FET",
    "pwr_mon": "INPUT POWER MONITOR (INA226, KELVIN SHUNT)",
    "buck": "5.3 V BUCK (AP63200)",
    "oring": "VIN / USB POWER OR-ING",
    "ldo": "3.3 V LDO",
    "analog_pwr": "ANALOG SUPPLY FILTERS",
    "exc": "SENSOR EXCITATION SWITCH (CURRENT LIMITED)",
    "hk": "HOUSEKEEPING DIVIDERS, POWER LED",
    "tp": "TEST POINTS",
    "flags": "ERC POWER FLAGS",
    "mcu": "STM32G474RET6",
    "mcu_dec": "MCU DECOUPLING",
    "reset": "RESET / BOOT0 (USB DFU)",
    "clock": "16 MHz HSE",
    "debug": "SWD + SWO DEBUG, UART CONSOLE",
    "usb": "USB-C (CDC TELEMETRY, DFU, BUS POWER)",
    "hmi": "ANNUNCIATORS, ACK BUTTON, BUZZER, HW REV",
    "adc": "ADS1220 24-BIT RATIOMETRIC ADC",
    "ain_exc": "EXCITATION BANK",
    "ain1": "AIN1 (PT-101)", "ain2": "AIN2 (PT-102)", "ain3": "AIN3 (AUX-1)", "ain4": "AIN4 (AUX-2)",
    "tc1": "TC1 TYPE K (MAX31856)", "tc2": "TC2 TYPE K (MAX31856)",
    "can": "CAN-FD (MCP2562FD), SPLIT TERMINATION",
    "flash": "16 MB DATA-LOG FLASH",
    "display": "DISPLAY HEADER, BACKLIGHT SWITCH",
    "i2c": "I2C EXPANSION (QWIIC)",
    "mech": "MECHANICAL",
}

SHEET_NOTES = {
    "power": [
        "Input 9-24 V DC nominal (bench supply). Bidirectional TVS + P-FET give reverse-polarity and transient protection.",
        "V5 is set to 5.31 V so that after the OR-ing Schottky V5_SYS ~ 5.0 V. USB-only operation gives V5_SYS ~ 4.6 V.",
        "Buck EN divider: turn-on 6.5 V / turn-off 6.1 V (EN 1.18 V rising, 1.10 V falling).",
        "INA226 at I2C 0x40 measures VIN_BUS and input current through R2 (Kelvin connected on PCB).",
    ],
    "mcu": [
        "PB8 is shared with BOOT0: kept free of any pull-up load. DFU: hold BOOT, press RESET.",
        "Clock: HSE 16 MHz -> PLL (M=4, N=80, R=2) = 160 MHz SYSCLK, Q=4 -> 80 MHz FDCAN. USB uses HSI48 + CRS.",
        "PB4/PB6 carry UCPD dead-battery pull-downs after reset: CAN STBY pull-up keeps the bus silent until firmware sets PWR_CR3.UCPD_DBDIS.",
    ],
    "afe": [
        "Ratiometric: ADS1220 REFP0 = filtered 5V_EXC, so transducer output / excitation is measured directly.",
        "Each AIN survives +-24 V continuous (4.7k + Schottky clamp + 1k) and has a 1M open-input pull-down.",
        "MAX31856 BIAS tied to T- (datasheet typical connection); 100 nF differential + 2 x 10 nF common-mode filter per datasheet.",
        "Thermocouple terminals placed next to the MAX31856 so the cold junction is at chip temperature.",
    ],
    "comms": [
        "SPI buses are separated by function: SPI1 precision sensors, SPI2 display (off-board), SPI3 log flash.",
        "CAN termination via 2-pole DIP switch so the split terminator is switched symmetrically.",
    ],
}


def uid(*parts) -> str:
    return str(uuid.uuid5(NS, "/".join(str(p) for p in parts)))


def snap(v: float) -> float:
    return round(round(v / GRID) * GRID, 4)


# ---------------------------------------------------------------- geometry
def rot(lx, ly, angle):
    """Library (y-up) point rotated CCW by angle -> schematic offset (y-down)."""
    a = math.radians(angle)
    rx = lx * math.cos(a) - ly * math.sin(a)
    ry = lx * math.sin(a) + ly * math.cos(a)
    return rx, -ry


def out_dir(pin_angle, sym_angle):
    a = math.radians((pin_angle + 180 + sym_angle) % 360)
    dx, dy = round(math.cos(a)), -round(math.sin(a))
    return dx, dy


def body_bbox(sym):
    xs, ys = [], []
    for sub in find_all(sym, "symbol"):
        for g in sub:
            if not isinstance(g, list):
                continue
            if g[0] == "rectangle":
                for k in ("start", "end"):
                    p = find(g, k)
                    xs.append(float(p[1])); ys.append(float(p[2]))
            elif g[0] == "polyline":
                for p in find_all(find(g, "pts"), "xy"):
                    xs.append(float(p[1])); ys.append(float(p[2]))
            elif g[0] == "circle":
                c = find(g, "center"); r = float(find(g, "radius")[1])
                xs += [float(c[1]) - r, float(c[1]) + r]; ys += [float(c[2]) - r, float(c[2]) + r]
            elif g[0] == "arc":
                for k in ("start", "mid", "end"):
                    p = find(g, k)
                    xs.append(float(p[1])); ys.append(float(p[2]))
            elif g[0] == "pin":
                at = find(g, "at")
                xs.append(float(at[1])); ys.append(float(at[2]))
    if not xs:
        return (-1.27, -1.27, 1.27, 1.27)
    return (min(xs), min(ys), max(xs), max(ys))


def term_kind(net, dx, dy):
    """GND symbol only pointing down, rail symbols only pointing up, otherwise a label."""
    if net == "GND" and (dx, dy) == (0, 1):
        return "gnd"
    if (net in POWER_NETS or net in POWER_RAIL_NETS) and net != "GND" and (dx, dy) == (0, -1):
        return "rail"
    return "label"


def label_len(text, glob=False):
    return len(text) * FONT * 0.82 + (3.2 if glob else 0.6)


# ---------------------------------------------------------------- library
LIB_CACHE: dict = {}


def custom_power(net: str):
    """Power symbol whose hidden power_in pin is named after the rail (KiCad 7 uses the pin name as net name)."""
    import copy
    s = copy.deepcopy(kicadlib.resolved_symbol("power", "VCC"))

    def walk(node):
        for i, x in enumerate(node):
            if isinstance(x, list):
                if x and x[0] == "symbol" and isinstance(x[1], str) and x[1].startswith("VCC_"):
                    x[1] = QStr(net + x[1][3:])
                if x and x[0] == "name" and len(x) > 1 and x[1] == "VCC":
                    x[1] = QStr(net)
                if x and x[0] == "property" and x[1] in ("Value",):
                    x[2] = QStr(net)
                if x and x[0] == "property" and x[1] == "Description":
                    x[2] = QStr(f"Power rail {net}")
                walk(x)
    walk(s)
    s[1] = QStr(net)
    return s


def write_project_lib(path):
    syms = [custom_power(n) for n in sorted(POWER_RAIL_NETS)]
    doc = ["kicad_symbol_lib", ["version", 20220914], ["generator", "rems_gen"]] + syms
    with open(path, "w", encoding="utf-8") as f:
        f.write(dump(doc) + "\n")
    with open(os.path.join(os.path.dirname(path), "sym-lib-table"), "w") as f:
        f.write('(sym_lib_table\n  (lib (name "REMS")(type "KiCad")(uri "${KIPRJMOD}/REMS.kicad_sym")(options "")(descr "REMS project power rails"))\n)\n')


def lib_symbol(lib_id: str):
    if lib_id.startswith("REMS:") and lib_id not in LIB_CACHE:
        s = custom_power(lib_id.split(":")[1])
        s[1] = QStr(lib_id)
        LIB_CACHE[lib_id] = s
    if lib_id not in LIB_CACHE:
        lib, name = lib_id.split(":")
        s = kicadlib.resolved_symbol(lib, name)
        s = list(s)
        s[1] = QStr(lib_id)
        LIB_CACHE[lib_id] = s
    return LIB_CACHE[lib_id]


def sym_pins(lib_id):
    if lib_id.startswith("REMS:"):
        return [dict(number="1", name=lib_id[5:], type="power_in", x=0, y=0, angle=90, length=0, unit=0, alternates=[], hidden=True)]
    lib, name = lib_id.split(":")
    return kicadlib.pins(lib, name)


# ---------------------------------------------------------------- placement
class Placed:
    def __init__(self, part, angle):
        self.part = part
        self.angle = angle
        self.pins = sym_pins(part.sym)
        bb = body_bbox(lib_symbol(part.sym))
        corners = [rot(bb[0], bb[1], angle), rot(bb[2], bb[3], angle), rot(bb[0], bb[3], angle), rot(bb[2], bb[1], angle)]
        self.bx0 = min(c[0] for c in corners); self.bx1 = max(c[0] for c in corners)
        self.by0 = min(c[1] for c in corners); self.by1 = max(c[1] for c in corners)
        # extents including labels
        x0, y0, x1, y1 = self.bx0, self.by0, self.bx1, self.by1
        for p in self.pins:
            ex, ey = rot(p["x"], p["y"], angle)
            dx, dy = out_dir(p["angle"], angle)
            net = part.pins.get(p["number"])
            if net is None:
                ln = 1.5
            else:
                k = term_kind(net, dx, dy)
                ln = STUB + (4.0 if k == "gnd" else 4.5 + label_len(net) if k == "rail" else label_len(net, True))
            x0 = min(x0, ex + dx * ln); x1 = max(x1, ex + dx * ln)
            y0 = min(y0, ey + dy * ln - (FONT if dx else 0)); y1 = max(y1, ey + dy * ln + (FONT if dx else 0))
        self.x0, self.y0, self.x1, self.y1 = x0 - 2, y0 - 4.5, x1 + 2, y1 + 4.5
        self.w = self.x1 - self.x0
        self.h = self.y1 - self.y0
        self.X = self.Y = 0.0


def choose_angle(part):
    pins = sym_pins(part.sym)
    if len(pins) == 2 and abs(pins[0]["x"] - pins[1]["x"]) < 0.01 and abs(pins[0]["angle"] - pins[1]["angle"]) == 180:
        return 90  # vertical 2-pin passive -> horizontal
    return 0


def layout_sheet(parts, page_w=420.0, page_h=297.0):
    """Shelf-pack groups (each group shelf-packs its parts) onto the page."""
    groups: dict[str, list] = {}
    for p in parts:
        groups.setdefault(p.group, []).append(p)
    boxes = []
    for gname, gparts in groups.items():
        placed = [Placed(p, choose_angle(p)) for p in gparts]
        maxw = 150 if gname == "mcu" else 125
        x = y = 0.0
        rowh = 0.0
        width = 0.0
        for pl in placed:
            if x > 0 and x + pl.w > maxw:
                x = 0; y += rowh; rowh = 0
            pl.X = x - pl.x0
            pl.Y = y - pl.y0 + 7.0  # room for frame title
            x += pl.w
            rowh = max(rowh, pl.h)
            width = max(width, x)
        boxes.append((gname, placed, width, y + rowh + 7.0))
    # bottom-left fill: each group goes to the lowest, then left-most, free spot
    margin_x, margin_y, gap = 12.0, 14.0, 4.0
    right = page_w - margin_x
    rects = []
    frames = []
    for gname, placed, w, h in boxes:
        xs = sorted({margin_x} | {r[2] + gap for r in rects})
        ys = sorted({margin_y} | {r[3] + gap for r in rects})
        best = None
        for y in ys:
            for x in xs:
                if x + w > right:
                    continue
                if any(not (x + w <= r[0] or x >= r[2] or y + h <= r[1] or y >= r[3]) for r in rects):
                    continue
                best = (x, y)
                break
            if best:
                break
        x, y = best
        rects.append((x - 1, y, x + w + 1, y + h))
        for pl in placed:
            pl.X = snap(pl.X + x); pl.Y = snap(pl.Y + y)
        frames.append((gname, x, y, w, h))
    bottom = max(r[3] for r in rects)
    return [pl for _, placed, _, _ in boxes for pl in placed], frames, bottom


def page_for(height, notes=3):
    for paper, (w, h) in (("A3", (420, 297)), ("A2", (594, 420)), ("A1", (841, 594))):
        if height + 8 + 3.0 * notes < h - 12:
            return paper, w, h
    return "A1", 841, 594


# ---------------------------------------------------------------- emitters
def effects(size=FONT, justify=None, hide=False):
    e = ["effects", ["font", ["size", size, size]]]
    if justify:
        e.append(["justify"] + justify.split())
    if hide:
        e.append("hide")
    return e


def prop(name, value, x, y, angle=0, justify=None, hide=False):
    return ["property", QStr(name), QStr(value), ["at", x, y, angle], effects(justify=justify, hide=hide)]


class SheetWriter:
    def __init__(self, sheet_key, root_uuid, sheet_uuid, page_num, global_nets):
        self.key = sheet_key
        self.root_uuid = root_uuid
        self.sheet_uuid = sheet_uuid
        self.page = page_num
        self.items = []
        self.libs = set()
        self.global_nets = global_nets
        self.pwr_count = 0

    def inst_path(self):
        return f"/{self.root_uuid}/{self.sheet_uuid}"

    def add_symbol(self, lib_id, ref, value, X, Y, angle, pin_numbers, fields=None, in_bom=True, on_board=True,
                   ref_at=None, val_at=None, key=None, hide_val=False, val_angle=None, val_just=None):
        self.libs.add(lib_id)
        u = uid(self.key, "sym", key or ref)
        rx, ry = ref_at or (X, Y - 3)
        vx, vy = val_at or (X, Y + 3)
        node = ["symbol", ["lib_id", QStr(lib_id)], ["at", X, Y, angle], ["unit", 1],
                ["in_bom", "yes" if in_bom else "no"], ["on_board", "yes" if on_board else "no"], ["dnp", "no"],
                ["uuid", u],
                prop("Reference", ref, rx, ry, angle, None, ref.startswith("#")),
                prop("Value", value, vx, vy, angle if val_angle is None else val_angle, val_just, hide_val)]
        for k, v in (fields or {}).items():
            node.append(prop(k, v, X, Y, angle, None, True))
        for n in pin_numbers:
            node.append(["pin", QStr(n), ["uuid", uid(self.key, "pin", key or ref, n)]])
        node.append(["instances", ["project", QStr(PROJECT),
                                   ["path", QStr(self.inst_path()), ["reference", QStr(ref)], ["unit", 1]]]])
        self.items.append(node)
        return u

    def wire(self, x1, y1, x2, y2):
        self.items.append(["wire", ["pts", ["xy", x1, y1], ["xy", x2, y2]], ["stroke", ["width", 0], ["type", "default"]],
                           ["uuid", uid(self.key, "w", x1, y1, x2, y2)]])

    def label(self, net, x, y, dx, dy):
        angle = {(1, 0): 0, (-1, 0): 180, (0, -1): 90, (0, 1): 270}[(dx, dy)]
        just = "left" if angle in (0, 90) else "right"
        if True:  # all nets use global labels: names are unique, and boxed labels never collide on 2.54 mm pitch
            self.items.append(["global_label", QStr(net), ["shape", "passive"], ["at", x, y, angle], ["fields_autoplaced"],
                               effects(justify=just), ["uuid", uid(self.key, "gl", net, x, y)],
                               ["property", QStr("Intersheetrefs"), QStr("${INTERSHEET_REFS}"), ["at", x, y, 0],
                                effects(justify=just, hide=True)]])
        else:
            self.items.append(["label", QStr(net), ["at", x, y, angle], ["fields_autoplaced"],
                               effects(justify=just + " bottom"), ["uuid", uid(self.key, "l", net, x, y)]])

    def terminal(self, net, x, y, dx, dy):
        k = term_kind(net, dx, dy)
        if k == "label":
            self.label(net, x, y, dx, dy)
            return
        lib_id = POWER_NETS.get(net, f"REMS:{net}")
        self.pwr_count += 1
        ref = f"#PWR{self.page:01d}{self.pwr_count:03d}"
        if k == "gnd":
            self.add_symbol(lib_id, ref, net, x, y, 0, ["1"], in_bom=False, ref_at=(x, y), val_at=(x, snap(y + 5)),
                            key=f"pwr{self.pwr_count}", hide_val=True)
        else:
            self.add_symbol(lib_id, ref, net, x, y, 0, ["1"], in_bom=False, ref_at=(x, y), val_at=(x, snap(y - 3.2)),
                            key=f"pwr{self.pwr_count}", val_angle=90, val_just="left")

    def no_connect(self, x, y):
        self.items.append(["no_connect", ["at", x, y], ["uuid", uid(self.key, "nc", x, y)]])

    def text(self, s, x, y, size=FONT, bold=False):
        eff = ["effects", ["font", ["size", size, size]] + ([["bold"]] if False else []), ["justify", "left", "bottom"]]
        if bold:
            eff[1].append("bold")
        self.items.append(["text", QStr(s), ["at", x, y, 0], eff, ["uuid", uid(self.key, "t", s, x, y)]])

    def rect(self, x0, y0, x1, y1):
        self.items.append(["rectangle", ["start", x0, y0], ["end", x1, y1],
                           ["stroke", ["width", 0.254], ["type", "dash"], ["color", 72, 72, 120, 1]],
                           ["fill", ["type", "none"]], ["uuid", uid(self.key, "r", x0, y0)]])

    def place_part(self, pl: "Placed"):
        p = pl.part
        X, Y = pl.X, pl.Y
        fields = {"Footprint": p.fp, "Datasheet": kicadlib.prop(*p.sym.split(":"), "Datasheet") or "~"}
        if p.mpn:
            fields["MPN"] = p.mpn
        if p.mfr:
            fields["Manufacturer"] = p.mfr
        if p.desc:
            fields["Description"] = p.desc
        is_two = len(pl.pins) == 2
        if is_two:
            ref_at = (X, snap(Y + pl.by0 - 1.6))
            val_at = (X, snap(Y + pl.by1 + 2.6))
        else:
            ref_at = (snap(X + pl.bx0), snap(Y + pl.by0 - 1.8))
            val_at = (snap(X + pl.bx0), snap(Y + pl.by1 + 2.6))
        # merge stacked pins
        endpoints: dict = {}
        for pin in pl.pins:
            ex, ey = rot(pin["x"], pin["y"], pl.angle)
            key = (snap(X + ex), snap(Y + ey))
            net = p.pins.get(pin["number"])
            d = out_dir(pin["angle"], pl.angle)
            if key in endpoints:
                prev = endpoints[key]
                if prev[0] != net:
                    raise ValueError(f"{p.ref}: stacked pins at {key} on different nets {prev[0]} / {net}")
                continue
            endpoints[key] = (net, d)
        self.add_symbol(p.sym, p.ref, p.value, X, Y, pl.angle, [pn["number"] for pn in pl.pins], fields,
                        ref_at=ref_at, val_at=val_at)
        for (ex, ey), (net, (dx, dy)) in endpoints.items():
            if net is None:
                self.no_connect(ex, ey)
                continue
            sx, sy = snap(ex + dx * STUB), snap(ey + dy * STUB)
            self.wire(ex, ey, sx, sy)
            self.terminal(net, sx, sy, dx, dy)

    def document(self, paper, sheet_title, page_num, total):
        return ["kicad_sch", ["version", 20230121], ["generator", "eeschema"], ["uuid", uid(self.key, "file")],
                ["paper", QStr(paper)],
                title_block(sheet_title, page_num, total),
                ["lib_symbols"] + [lib_symbol(l) for l in sorted(self.libs)]] + self.items


def title_block(sheet_title, page_num, total):
    return ["title_block", ["title", QStr(f"{TITLE}")], ["date", QStr(DATE)], ["rev", QStr(REV)],
            ["company", QStr("REMS project - electronics demonstrator (no propulsion hardware)")],
            ["comment", 1, QStr(sheet_title)],
            ["comment", 2, QStr("Generated from hardware/gen/design.py - do not hand-edit, regenerate")],
            ["comment", 3, QStr(f"Sheet {page_num} of {total}")]]


def main():
    os.makedirs(OUT, exist_ok=True)
    write_project_lib(os.path.join(OUT, "REMS.kicad_sym"))
    sheet_of_net: dict = {}
    for p in design.PARTS:
        for n in p.pins.values():
            if n:
                sheet_of_net.setdefault(n, set()).add(p.sheet)
    global_nets = {n for n, s in sheet_of_net.items() if len(s) > 1}

    root_uuid = uid("root")
    sheet_keys = list(design.SHEETS)
    total = len(sheet_keys) + 1
    sheet_uuids = {k: uid("sheet", k) for k in sheet_keys}
    pcb_paths = {}
    for i, key in enumerate(sheet_keys, start=2):
        parts = [p for p in design.PARTS if p.sheet == key]
        if key == "power":
            for net in PWR_FLAGS:
                parts.append(design.Part(f"#FLG_{net}", "power:PWR_FLAG", "PWR_FLAG", "", {"1": net}, key, "flags"))
        placed, frames, used_h = layout_sheet(parts)
        paper, pw, ph = page_for(used_h, len(SHEET_NOTES.get(key, [])))
        if paper != "A3":
            placed, frames, used_h = layout_sheet(parts, pw, ph)
        w = SheetWriter(key, root_uuid, sheet_uuids[key], i, global_nets)
        for gname, fx, fy, fw, fh in frames:
            w.rect(snap(fx - 1), snap(fy), snap(fx + fw + 1), snap(fy + fh))
            w.text(GROUP_TITLES.get(gname, gname.upper()), snap(fx + 0.5), snap(fy + 3.2), 1.5, bold=True)
        for pl in placed:
            if pl.part.ref.startswith("#FLG"):
                X, Y = pl.X, pl.Y
                w.add_symbol("power:PWR_FLAG", f"#FLG{i}{PWR_FLAGS.index(pl.part.pins['1']):02d}", "PWR_FLAG", X, Y, 0,
                             ["1"], in_bom=False, on_board=True, key=pl.part.ref)
                net = pl.part.pins["1"]
                w.wire(X, Y, X, snap(Y + STUB))
                w.terminal(net, X, snap(Y + STUB), 0, 1)
                continue
            w.place_part(pl)
            pcb_paths[pl.part.ref] = f"/{sheet_uuids[key]}/{uid(key, 'sym', pl.part.ref)}"
        ny = snap(used_h + 6)
        for k, line in enumerate(SHEET_NOTES.get(key, [])):
            w.text("NOTE " + str(k + 1) + ": " + line, 14.0, snap(ny + k * 3.0), 1.27)
        doc = w.document(paper, design.SHEETS[key], i, total)
        with open(os.path.join(OUT, f"{key}.kicad_sch"), "w", encoding="utf-8") as f:
            f.write(dump(doc) + "\n")

    # root sheet with sheet symbols + block notes
    items = []
    x0, y0 = 30.0, 40.0
    for i, key in enumerate(sheet_keys):
        x = x0 + (i % 2) * 190
        y = y0 + (i // 2) * 95
        u = sheet_uuids[key]
        items.append(["sheet", ["at", x, y], ["size", 150, 70], ["fields_autoplaced"],
                      ["stroke", ["width", 0.1524], ["type", "solid"]], ["fill", ["color", 0, 0, 0, 0.0]],
                      ["uuid", u],
                      ["property", QStr("Sheetname"), QStr(key.upper() + ": " + design.SHEETS[key]), ["at", x, y - 0.7, 0],
                       effects(justify="left bottom")],
                      ["property", QStr("Sheetfile"), QStr(f"{key}.kicad_sch"), ["at", x, y + 70.6, 0],
                       effects(justify="left top")],
                      ["instances", ["project", QStr(PROJECT), ["path", QStr(f"/{root_uuid}"), ["page", QStr(str(i + 2))]]]]])
    root = ["kicad_sch", ["version", 20230121], ["generator", "eeschema"], ["uuid", root_uuid], ["paper", QStr("A3")],
            title_block("Top level: hierarchy and system block diagram", 1, total), ["lib_symbols"]] + items + [
        ["text", QStr("REMS-DAQ-01: thermocouple, ratiometric pressure, bus voltage/current acquisition with CAN-FD, USB and "
                      "on-board logging.\nSafe bench demonstrator: low-voltage inputs and simulated sensor signals only."),
         ["at", 30, 230, 0], effects(1.8, "left bottom"), ["uuid", uid("root", "note")]],
        ["sheet_instances", ["path", QStr("/"), ["page", QStr("1")]]]]
    with open(os.path.join(OUT, f"{PROJECT}.kicad_sch"), "w", encoding="utf-8") as f:
        f.write(dump(root) + "\n")
    import json
    with open(os.path.join(OUT, "pcb_paths.json"), "w") as f:
        json.dump(pcb_paths, f, indent=1)
    print(f"wrote {len(sheet_keys) + 1} schematic files, {len(global_nets)} global nets")


if __name__ == "__main__":
    main()
