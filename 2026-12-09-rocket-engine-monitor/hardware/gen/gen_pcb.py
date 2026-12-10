#!/usr/bin/env python3
"""Generate the REMS-DAQ-01 PCB from design.py (run with KiCad's python).

    /usr/bin/python3 hardware/gen/gen_pcb.py place     # board, nets, placement
    /usr/bin/python3 hardware/gen/gen_pcb.py route     # + DSN, Freerouting, SES, zones

Same single source of truth as the schematic: every footprint, value and pad
net comes from design.py, every footprint path from pcb_paths.json written by
gen_schematic.py, so the board and the schematic cannot drift apart.

Board frame (mm): origin at the top left corner seen from the component side,
x to the right, y toward the REAR. y = 0 is the FRONT edge (sensor inputs),
y = 76 the rear edge (power, USB, CAN). KiCad coordinates are offset by
(OX, OY) to keep everything on the sheet.
"""
from __future__ import annotations

import json
import math
import os
import sys

import pcbnew

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import design  # noqa: E402

KICAD = os.path.join(HERE, "..", "kicad")
BOARD_FILE = os.path.join(KICAD, "REMS-DAQ-01.kicad_pcb")
FPDIR = "/usr/share/kicad/footprints"
OX, OY = 50.0, 40.0
W, H = 100.0, 76.0
MARGIN = 0.20          # extra clearance between courtyards for auto placement

mm = pcbnew.FromMM


def V(x, y):
    return pcbnew.VECTOR2I(mm(OX + x), mm(OY + y))


def tomm(v):
    return (pcbnew.ToMM(v.x) - OX, pcbnew.ToMM(v.y) - OY)


# ------------------------------------------------------------------ placement
# Explicit anchors: (x, y, rotation degrees). Rotation for connectors keeps the
# mating face on the board edge; for ICs it points the pins at their partners.
FRONT_ROW_Y = 8.0
ANCHORS = {
    # mounting holes and fiducials
    "H1": (4, 4, 0), "H2": (96, 4, 0), "H3": (4, 72, 0), "H4": (96, 72, 0),
    "FID1": (8.5, 13.5, 0), "FID2": (98.0, 9.0, 0), "FID3": (40.0, 73.0, 0),
    # front edge: sensor inputs, mating face toward -y (rotated 180)
    "J8": (14.45, FRONT_ROW_Y, 180), "J9": (25.45, FRONT_ROW_Y, 180),
    "J10": (40.45, FRONT_ROW_Y, 180), "J11": (54.95, FRONT_ROW_Y, 180),
    "J12": (69.45, FRONT_ROW_Y, 180), "J13": (83.95, FRONT_ROW_Y, 180),
    # rear edge: CAN, USB, power, mating face toward +y
    "J5": (11.0, 68.0, 0), "J4": (26.5, 72.35, 0), "J1": (82.5, 66.0, 0),
    # left edge: display header, Qwiic
    "J6": (2.8, 24.0, 0),
    # AFE
    "U8": (12.9, 21.0, None), "U9": (23.9, 21.0, None), "U7": (60.0, 31.0, None),
    # MCU and friends
    "U5": (42.0, 50.0, 180), "Y1": (52.2, 51.5, 90),
    "J2": (37.0, 63.0, 0), "J3": (52.0, 39.5, 0),
    "U11": (50.5, 66.0, None), "SW1": (60.0, 72.6, 0), "SW2": (60.0, 64.6, 0),
    # CAN
    "U10": (19.0, 57.5, None), "SW4": (8.6, 60.0, 0), "R52": (12.08, 54.98, 0), "C62": (1.795, 57.095, 90), "R51": (1.795, 60.445, 90),
    # HMI column (light pipes through the lid)
    "D5": (97.0, 12.0, 90), "D6": (97.0, 16.0, 90), "D7": (97.0, 20.0, 90),
    "D8": (97.0, 24.0, 90), "D9": (97.0, 28.0, 90), "SW3": (93.6, 35.6, 90),
    "BZ1": (93.0, 46.2, 0),
    # power
    "F1": (86.6, 60.4, 0), "D1": (94.0, 59.6, 90), "R2": (82.0, 55.2, 180),
    "U4": (82.0, 49.4, None), "C1": (73.5, 57.2, 180), "U1": (72.6, 48.4, 0),
    "L1": (77.6, 44.2, 0), "U2": (70.6, 70.2, None), "U3": (68.6, 39.2, None),
}

# Pins that must face a direction: ref -> (pads, direction). Used when the
# anchor rotation is None: the rotation whose pad centroid lies furthest in
# that direction wins. Directions: "-y" front, "+y" rear, "-x" left, "+x" right.
FACE = {
    "U8": (["2", "3", "4"], "-y"), "U9": (["2", "3", "4"], "-y"),
    "U7": (["6", "7", "10", "11"], "-y"),
    "U4": (["9", "10"], "+y"),
    "U11": (["1", "2", "5", "6"], "-y"),
    "U10": (["6", "7"], "+y"),
    "U2": (["3"], "-x"),
    "U3": (["1"], "-x"),
    "J7": (["MP"], "-x"),
}

# Explicit hints for auto placed parts: ref -> (anchor ref, anchor pad).
HINTS = {
    # MCU decoupling, one per supply pin
    "C20": ("U5", "16"), "C21": ("U5", "32"), "C22": ("U5", "48"), "C23": ("U5", "64"),
    "C24": ("U5", "48"), "C25": ("U5", "1"), "C26": ("U5", "28"), "C27": ("U5", "29"),
    "C28": ("U5", "28"), "C29": ("U5", "7"),
    # thermocouple front ends: TVS at the connector, filter at the IC
    "D31": ("J8", "1"), "D32": ("J8", "2"), "C55": ("U8", "4"), "C57": ("U8", "4"),
    "C58": ("U8", "2"), "C51": ("U8", "5"), "C52": ("U8", "8"),
    "D33": ("J9", "1"), "D34": ("J9", "2"), "C56": ("U9", "4"), "C59": ("U9", "4"),
    "C60": ("U9", "2"), "C53": ("U9", "5"), "C54": ("U9", "8"),
    # ADC: last RC of each input at the ADC pin, decoupling and reference
    "R33": ("U7", "11"), "C45": ("U7", "11"), "R37": ("U7", "10"), "C46": ("U7", "10"),
    "R41": ("U7", "7"), "C47": ("U7", "7"), "R45": ("U7", "6"), "C48": ("U7", "6"),
    "C41": ("U7", "12"), "C42": ("U7", "13"), "R30": ("U7", "9"), "C43": ("U7", "9"),
    "FB1": ("U7", "12"), "C12": ("U7", "12"), "C13": ("U7", "12"),
    "C44": ("U3", "1"), "C16": ("U3", "5"), "C17": ("U3", "1"),
    # power
    "C2": ("U1", "3"), "C3": ("U1", "3"), "C4": ("U1", "6"), "R5": ("U1", "1"),
    "R6": ("U1", "1"), "C34": ("U1", "1"), "R3": ("U1", "2"), "R4": ("U1", "2"),
    "C5": ("L1", "2"), "C6": ("L1", "2"), "D3": ("L1", "2"),
    "C9": ("U2", "1"), "C10": ("U2", "3"), "C11": ("U2", "3"),
    "C40": ("U4", "6"), "Q1": ("F1", "2"), "D2": ("Q1", "1"), "R1": ("Q1", "1"),
    "TP1": ("C1", "1"), "TP2": ("U2", "1"), "TP3": ("U2", "3"), "TP4": ("U3", "1"),
    "TP5": ("FB1", "2"), "TP6": ("J1", "2"),
    "F2": ("J4", "A4"), "D4": ("J4", "A4"), "C7": ("D4", "1"), "C8": ("D4", "1"),
    "FB2": ("U5", "28"), "C14": ("U5", "28"), "C15": ("U8", "5"),
    # CAN
    "C64": ("U10", "3"), "C61": ("U10", "5"), "D40": ("J5", "1"),
    # flash
    "C63": ("U11", "8"),
    # HMI: LED resistors beside their LED
    "R13": ("D5", "2"), "R23": ("D6", "2"), "R24": ("D7", "2"), "R25": ("D8", "2"),
    "R26": ("D9", "2"),
}

# AIN front end template, relative to the SIG pin (pad 2) of the connector:
# TVS straight under the pin, 1M pull down beside it, then 4.7k and the
# BAT54S clamp in a column flowing toward the ADC.
AIN_TEMPLATE = [  # (part offset in the channel list, dx, dy, rot)
    ("tvs", 0.0, 4.6, 90), ("r1m", -2.3, 4.6, 90), ("r47k", 0.0, 8.75, 90), ("clamp", 0.3, 13.1, 0),
]
AIN_CHANNELS = {  # channel -> (connector, r1m, tvs, r4k7, clamp)
    1: ("J10", "R31", "D11", "R32", "D21"),
    2: ("J11", "R35", "D12", "R36", "D22"),
    3: ("J12", "R39", "D13", "R40", "D23"),
    4: ("J13", "R43", "D14", "R44", "D24"),
}

GLOBAL_NETS = {"GND", "+3V3", "V5_SYS", "5V_A", "3V3_A", "5V_EXC", "VIN_BUS"}


# ------------------------------------------------------------------ helpers
class Geo:
    """Courtyard rectangle and pad offsets of a footprint per rotation."""

    def __init__(self, fp):
        self.fp = fp
        self.cache = {}

    def at(self, rot):
        if rot not in self.cache:
            self.fp.SetPosition(V(0, 0))
            self.fp.SetOrientationDegrees(rot)
            self.fp.BuildCourtyardCaches()
            cy = self.fp.GetCourtyard(pcbnew.F_CrtYd)
            bb = cy.BBox() if cy.OutlineCount() else self.fp.GetBoundingBox(False, False)
            x0, y0 = tomm(pcbnew.VECTOR2I(bb.GetLeft(), bb.GetTop()))
            x1, y1 = tomm(pcbnew.VECTOR2I(bb.GetRight(), bb.GetBottom()))
            pads = {}
            for pd in self.fp.Pads():
                pads.setdefault(pd.GetNumber(), []).append(tomm(pd.GetPosition()))
            self.cache[rot] = ((x0, y0, x1, y1), pads)
        return self.cache[rot]


def overlaps(a, b, m=0.0):
    return not (a[2] + m <= b[0] or b[2] + m <= a[0] or a[3] + m <= b[1] or b[3] + m <= a[1])


def load_footprint(fpid):
    lib, name = fpid.split(":")
    fp = pcbnew.FootprintLoad(os.path.join(FPDIR, lib + ".pretty"), name)
    if fp is None:
        raise SystemExit(f"footprint not found: {fpid}")
    fp.SetFPID(pcbnew.LIB_ID(lib, name))
    return fp


def outline(board):
    r = 2.0
    pts = [(r, 0, W - r, 0), (W, r, W, H - r), (W - r, H, r, H), (0, H - r, 0, r)]
    for x0, y0, x1, y1 in pts:
        s = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_SEGMENT)
        s.SetStart(V(x0, y0)); s.SetEnd(V(x1, y1))
        s.SetLayer(pcbnew.Edge_Cuts); s.SetWidth(mm(0.1)); board.Add(s)
    # corner arcs by start, mid and end point: these are the exact segment ends,
    # so the outline is closed by construction (no angle sign convention involved)
    k = r * (1 - 0.5 ** 0.5)
    for (sx, sy), (mx, my), (ex, ey) in [((0, r), (k, k), (r, 0)),
                                         ((W - r, 0), (W - k, k), (W, r)),
                                         ((W, H - r), (W - k, H - k), (W - r, H)),
                                         ((r, H), (k, H - k), (0, H - r))]:
        s = pcbnew.PCB_SHAPE(board, pcbnew.SHAPE_T_ARC)
        s.SetArcGeometry(V(sx, sy), V(mx, my), V(ex, ey))
        s.SetLayer(pcbnew.Edge_Cuts); s.SetWidth(mm(0.1)); board.Add(s)


def text(board, s, x, y, size, layer, bold=False, mirror=False):
    t = pcbnew.PCB_TEXT(board)
    t.SetText(s); t.SetPosition(V(x, y)); t.SetLayer(layer)
    t.SetTextSize(pcbnew.VECTOR2I(mm(size), mm(size))); t.SetTextThickness(mm(size * 0.15))
    t.SetBold(bold); t.SetMirrored(mirror)
    board.Add(t)


# ------------------------------------------------------------------ build
def build():
    paths = json.load(open(os.path.join(KICAD, "pcb_paths.json")))
    board = pcbnew.NewBoard(BOARD_FILE)
    board.SetCopperLayerCount(4)
    board.SetLayerName(pcbnew.In1_Cu, "In1.Cu")
    board.SetLayerType(pcbnew.In1_Cu, pcbnew.LT_POWER)
    board.SetLayerType(pcbnew.In2_Cu, pcbnew.LT_MIXED)
    outline(board)
    # drill/place origin at the bottom left corner: Gerber, drill and placement files all
    # use it, so the CPL reads 0..100 x 0..76 mm with Y up, as assembly houses expect
    board.GetDesignSettings().SetAuxOrigin(V(0, H))
    board.GetDesignSettings().SetGridOrigin(V(0, H))

    nets = {}
    for name in sorted(design.nets()):
        ni = pcbnew.NETINFO_ITEM(board, name)
        board.Add(ni)
        nets[name] = ni

    fps, geo = {}, {}
    for p in design.PARTS:
        fp = load_footprint(p.fp)
        fp.SetReference(p.ref)
        fp.SetValue(p.value)
        fp.SetPath(pcbnew.KIID_PATH(paths[p.ref]))
        for k, v in (("MPN", p.mpn), ("Manufacturer", p.mfr)):
            if v:
                fp.SetProperty(k, v)
        if p.dnp:
            fp.SetAttributes(fp.GetAttributes() | pcbnew.FP_EXCLUDE_FROM_BOM | pcbnew.FP_EXCLUDE_FROM_POS_FILES)
        board.Add(fp)
        for pad in fp.Pads():
            n = p.pins.get(pad.GetNumber())
            if n:
                pad.SetNet(nets[n])
        fps[p.ref] = fp
        geo[p.ref] = Geo(fp)
    return board, fps, geo


def face_rotation(g, pads, direction):
    best, best_rot = -1e9, 0
    for rot in (0, 90, 180, 270):
        _, pd = g.at(rot)
        pts = [xy for n in pads for xy in pd.get(n, [])]
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)
        score = {"-y": -cy, "+y": cy, "-x": -cx, "+x": cx}[direction]
        if score > best + 1e-6:
            best, best_rot = score, rot
    return best_rot


def place(board, fps, geo):
    parts = {p.ref: p for p in design.PARTS}
    rects = {}
    placed_pad = {}

    def commit(ref, x, y, rot):
        fp = fps[ref]
        fp.SetOrientationDegrees(rot)
        fp.SetPosition(V(x, y))
        r, pd = geo[ref].at(rot)
        rects[ref] = (r[0] + x, r[1] + y, r[2] + x, r[3] + y)
        placed_pad[ref] = {n: [(px + x, py + y) for px, py in v] for n, v in pd.items()}
        fp.SetOrientationDegrees(rot)
        fp.SetPosition(V(x, y))

    for ref, (x, y, rot) in ANCHORS.items():
        if rot is None:
            rot = face_rotation(geo[ref], *FACE[ref])
        commit(ref, x, y, rot)

    # Qwiic on the left edge, mating face out of the board
    rot = face_rotation(geo["J7"], *FACE["J7"])
    r, _ = geo["J7"].at(rot)
    commit("J7", 0.3 - r[0], 50.0, rot)

    # AIN templates
    for ch, (j, r1m, tvs, r47, clamp) in AIN_CHANNELS.items():
        sx, sy = placed_pad[j]["2"][0]
        names = {"tvs": tvs, "r1m": r1m, "r47k": r47, "clamp": clamp}
        for key, dx, dy, rot in AIN_TEMPLATE:
            commit(names[key], sx + dx, sy + dy, rot)

    def free(rect):
        if rect[0] < 0.4 or rect[1] < 0.4 or rect[2] > W - 0.4 or rect[3] > H - 0.4:
            return False
        return not any(overlaps(rect, o, MARGIN) for o in rects.values())

    def auto(ref):
        p = parts[ref]
        target = None
        own_pad = None
        if ref in HINTS:
            aref, apad = HINTS[ref]
            target = placed_pad[aref][apad][0]
            anet = parts[aref].pins.get(apad)
            own_pad = next((n for n, net in p.pins.items() if net == anet), None)
        else:
            # most specific shared net with an already placed part
            best = None
            for n, net in p.pins.items():
                if not net or net in GLOBAL_NETS:
                    continue
                for oref, opads in placed_pad.items():
                    for on, onet in parts[oref].pins.items():
                        if onet == net and on in opads:
                            size = len(design.nets()[net])
                            if best is None or size < best[0]:
                                best = (size, opads[on][0], n)
            if best:
                _, target, own_pad = best
        if target is None:
            target = (50.0, 38.0)
        cands = []
        for rot in (0, 90, 180, 270):
            r, pd = geo[ref].at(rot)
            off = pd[own_pad][0] if own_pad in pd else (0.0, 0.0)
            # put the connected pad next to the target pad, not on top of it
            cands.append((rot, r, target[0] - off[0], target[1] - off[1]))
        step = 0.25
        for ring in range(0, 120):
            best = None
            for rot, r, bx, by in cands:
                pts = set()
                for i in range(-ring, ring + 1):
                    for dx, dy in ((i, -ring), (i, ring), (-ring, i), (ring, i)):
                        pts.add((dx, dy))
                for dx, dy in pts:
                    x, y = bx + dx * step, by + dy * step
                    rect = (r[0] + x, r[1] + y, r[2] + x, r[3] + y)
                    if free(rect):
                        d = math.hypot(dx, dy) + (0.3 if rot in (180, 270) else 0.0)
                        if best is None or d < best[0]:
                            best = (d, x, y, rot)
            if best:
                _, x, y, rot = best
                commit(ref, round(x, 3), round(y, 3), rot)
                return
        raise SystemExit(f"no room for {ref}")

    order = [p.ref for p in design.PARTS if p.ref not in rects]
    # hinted parts first (decoupling, filters), then the rest in design order
    for ref in [r for r in order if r in HINTS] + [r for r in order if r not in HINTS]:
        if ref not in rects:
            auto(ref)
    return rects


def finish_text(board, fps):
    small = {"Resistor_SMD", "Capacitor_SMD", "Inductor_SMD", "Diode_SMD", "LED_SMD"}
    for p in design.PARTS:
        fp = fps[p.ref]
        ref = fp.Reference()
        ref.SetTextSize(pcbnew.VECTOR2I(mm(0.8), mm(0.8)))
        ref.SetTextThickness(mm(0.12))
        lib = p.fp.split(":")[0]
        if lib in small or p.ref.startswith(("FID", "H")):
            ref.SetVisible(False)   # refs of small passives live on the assembly drawing (F.Fab)
        fp.Value().SetVisible(False)
    text(board, "REMS-DAQ-01 rev A", 50.0, 74.6, 1.0, pcbnew.F_SilkS, bold=True)
    text(board, "REMS-DAQ-01 rev A  4L 1.6mm  ENIG", 50.0, 70.0, 1.0, pcbnew.B_SilkS, mirror=True)
    labels = [("TC1", "J8"), ("TC2", "J9"), ("AIN1", "J10"), ("AIN2", "J11"), ("AIN3", "J12"), ("AIN4", "J13")]
    for lab, j in labels:
        pass  # connector labels go on the enclosure front panel (silk is under the plug)


def main():
    stage = sys.argv[1] if len(sys.argv) > 1 else "place"
    board, fps, geo = build()
    place(board, fps, geo)
    finish_text(board, fps)
    pcbnew.SaveBoard(BOARD_FILE, board)
    placement = {r: dict(x=round(tomm(fps[r].GetPosition())[0], 3), y=round(tomm(fps[r].GetPosition())[1], 3),
                         rot=fps[r].GetOrientationDegrees()) for r in fps}
    json.dump(placement, open(os.path.join(KICAD, "placement.json"), "w"), indent=1, sort_keys=True)
    print(f"placed {len(fps)} footprints, {len(design.nets())} nets -> {BOARD_FILE}")
    if stage == "route":
        import route
        route.run(BOARD_FILE)


if __name__ == "__main__":
    main()
