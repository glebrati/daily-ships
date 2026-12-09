"""REMS-DAQ-01 rev A board model for the enclosure work package.

Three sources, in order of preference:

1. ``hardware/fab/3d/REMS-DAQ-01.step``: the official board STEP from the
   hardware package (imported as is).
2. ``hardware/kicad/REMS-DAQ-01.kicad_pcb``: if the official STEP is not there
   yet, the board is exported locally with ``kicad-cli pcb export step`` into a
   cache directory outside the repository (never into hardware/).
3. A parametric placeholder built from the brief (board outline, holes and the
   KiCad library 3D models of the connectors placed at the brief positions).

Whatever the source, footprint positions are read from the .kicad_pcb when it
exists (reference, position, rotation, courtyard), and parts that have no 3D
model in the KiCad library (USB-C HRO, JST SH, buzzer) get an envelope box
whose size comes from the footprint fabrication layer plus an assumed height.

Coordinate frames
-----------------
Board frame: KiCad convention as given in the brief. Origin at the board
corner shown top left in the PCB editor, x to the right, y toward the REAR
(y = 0 is the front edge with the sensor connectors).

World frame (enclosure CAD): right handed, Z up, the front panel faces -Y.
World X = W - x, world Y = y. This is the only rotation (180 deg about Z) that
maps the KiCad STEP frame (X = x, Y = -y) onto "front faces -Y" without a
mirror. Consequence: seen from the front, board x increases to the LEFT, so
TC1 (J8, small x) is at the right hand end of the front panel.
"""
from __future__ import annotations

import math
import os
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import cadquery as cq

HERE = Path(__file__).resolve().parent
MECH = HERE.parent
ROOT = MECH.parent
OFFICIAL_STEP = ROOT / "hardware" / "fab" / "3d" / "REMS-DAQ-01.step"
KICAD_PCB = ROOT / "hardware" / "kicad" / "REMS-DAQ-01.kicad_pcb"
CACHE = Path(os.environ.get("REMS_CAD_CACHE", "/tmp/rems_cad_cache"))


def _refkey(ref):
    m = re.match(r"([A-Z]+)(\d+)", ref)
    return (m.group(1), int(m.group(2))) if m else (ref, 0)


def _rel(p: Path) -> str:
    try:
        return str(Path(p).resolve().relative_to(ROOT.resolve()))
    except ValueError:
        return Path(p).name
KICAD_3D = Path(os.environ.get("KICAD7_3DMODEL_DIR", "/usr/share/kicad/3dmodels"))

# ---------------------------------------------------------------------------
# Brief data (fallback only). Board coordinates, mm.
# ---------------------------------------------------------------------------
BRIEF = {
    "W": 100.0, "H": 76.0, "T": 1.6, "R": 2.0,
    "holes": [(4.0, 4.0), (96.0, 4.0), (4.0, 72.0), (96.0, 72.0)],
    "fp": {
        # ref: (footprint name, x, y, rot)
        "J8": ("PhoenixContact_MC_1,5_2-G-3.5_1x02_P3.50mm_Horizontal", 15.0, 8.0, 180),
        "J9": ("PhoenixContact_MC_1,5_2-G-3.5_1x02_P3.50mm_Horizontal", 24.8, 8.0, 180),
        "J10": ("PhoenixContact_MC_1,5_3-G-3.5_1x03_P3.50mm_Horizontal", 38.1, 8.0, 180),
        "J11": ("PhoenixContact_MC_1,5_3-G-3.5_1x03_P3.50mm_Horizontal", 51.4, 8.0, 180),
        "J12": ("PhoenixContact_MC_1,5_3-G-3.5_1x03_P3.50mm_Horizontal", 64.7, 8.0, 180),
        "J13": ("PhoenixContact_MC_1,5_3-G-3.5_1x03_P3.50mm_Horizontal", 78.0, 8.0, 180),
        "J1": ("PhoenixContact_MSTBA_2,5_2-G-5,08_1x02_P5.08mm_Horizontal", 82.0, 66.0, 0),
        "J5": ("PhoenixContact_MC_1,5_3-G-3.5_1x03_P3.50mm_Horizontal", 12.0, 68.0, 0),
        "J4": ("USB_C_Receptacle_HRO_TYPE-C-31-M-12", 50.0, 72.35, 0),
        "J6": ("PinHeader_1x08_P2.54mm_Vertical", 3.5, 29.6, 0),
        "J7": ("JST_SH_SM04B-SRSS-TB_1x04-1MP_P1.00mm_Horizontal", 3.6, 58.0, -90),
        "D5": ("LED_0603_1608Metric", 85.0, 10.0, 90),
        "D6": ("LED_0603_1608Metric", 85.0, 13.0, 90),
        "D7": ("LED_0603_1608Metric", 85.0, 16.0, 90),
        "D8": ("LED_0603_1608Metric", 85.0, 19.0, 90),
        "D9": ("LED_0603_1608Metric", 85.0, 22.0, 90),
        "SW3": ("SW_SPST_TL3342", 92.0, 16.0, 0),
        "C1": ("CP_Elec_6.3x7.7", 88.0, 50.0, 0),
    },
}

# Library folders for the footprints we may need to place ourselves.
LIB_DIR = {
    "PhoenixContact_MC": "Connector_Phoenix_MC",
    "PhoenixContact_MSTBA": "Connector_Phoenix_MSTB",
    "PinHeader_1x": "Connector_PinHeader_2.54mm",
    "LED_0603": "LED_SMD",
    "SW_SPST_TL3342": "Button_Switch_SMD",
    "CP_Elec": "Capacitor_SMD",
}

# PLACEHOLDER bodies for footprints that have no 3D model in the installed
# KiCad 7 library, so they are absent from the board STEP. Footprint local
# coords (x0, x1, y0, y1) in the KiCad editor frame, z0..z1 above the board
# top. The plan outline comes from the footprint F.Fab layer (KiCad data);
# every HEIGHT below is an ASSUMPTION, not checked against a vendor drawing.
ENVELOPES = {
    # J4 HRO TYPE-C-31-M-12. Plan 8.94 x 7.30 = fab outline, mouth flush with
    # the board edge. Height 3.26 is the figure quoted by the lead (not
    # verified). The footprint is SMD with no board slot, so the shell sits on
    # top of the board (a mid mount variant would need a PCB cutout).
    "USB_C_Receptacle_HRO_TYPE-C-31-M-12": ((-4.47, 4.47, -3.65, 3.65), (0.0, 3.26)),
    # J7 JST SM04B-SRSS-TB: plan from the fab layer (6.0 x 4.25), height 2.95
    # assumed. Mouth at local +y.
    "JST_SH_SM04B-SRSS-TB_1x04-1MP_P1.00mm_Horizontal": ((-3.0, 3.0, -1.675, 2.575), (0.0, 2.95)),
    # BZ1 CUI CPT-9019S-SMT: plan 9.0 x 9.0 from the fab layer, height 1.9
    # assumed (about 9 x 9 x 1.9 per the lead, not verified).
    "Buzzer_CUI_CPT-9019S-SMT": ((-4.5, 4.5, -4.5, 4.5), (0.0, 1.9)),
    # F1 1812 PTC: plan 4.5 x 3.2 from the fab layer, height 2.0 assumed.
    "Fuse_1812_4532Metric": ((-2.25, 2.25, -1.6, 1.6), (0.0, 2.0)),
    # U11 SOIC-8 208 mil: body 5.23 x 5.23 plus leads (8.0 span), height
    # 2.16 assumed (typical maximum for the 208 mil package).
    "SOIC-8_5.23x5.23mm_P1.27mm": ((-4.0, 4.0, -2.615, 2.615), (0.0, 2.16)),
    # TP1..TP8 Keystone 5015 SMT test points: plan 3.4 x 1.8, height 2.0
    # assumed.
    "TestPoint_Keystone_5015_Micro-Minature": ((-1.7, 1.7, -0.9, 0.9), (0.0, 2.0)),
}
DEFAULT_ENVELOPE_H = 1.2   # any other model-less SMD part: fab outline, ASSUMED height

# Front and rear connector roles (refs fixed by the schematic in design.py).
FRONT_CONNECTORS = [
    # ref, panel label, pin markers (pin 1 first)
    ("J8", "TC1", ["+", "-"]),
    ("J9", "TC2", ["+", "-"]),
    ("J10", "AIN1", ["E", "S", "G"]),
    ("J11", "AIN2", ["E", "S", "G"]),
    ("J12", "AIN3", ["E", "S", "G"]),
    ("J13", "AIN4", ["E", "S", "G"]),
]
REAR_CONNECTORS = [
    ("J1", "9-24V", ["+", "-"]),
    ("J4", "USB", []),
    ("J5", "CAN", ["H", "L", "G"]),
]
LEDS = [("D5", "PWR"), ("D6", "RUN"), ("D7", "CAUT"), ("D8", "WARN"), ("D9", "LOG")]
ACK_SWITCH = "SW3"
DISPLAY_HEADER = "J6"
QWIIC = "J7"


# ---------------------------------------------------------------------------
# Minimal s-expression reader for .kicad_pcb
# ---------------------------------------------------------------------------
_TOK = re.compile(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+')


def parse_sexpr(text: str):
    stack, cur = [], []
    for m in _TOK.finditer(text):
        t = m.group(0)
        if t == "(":
            stack.append(cur)
            cur = []
        elif t == ")":
            done = cur
            cur = stack.pop()
            cur.append(done)
        elif t.startswith('"'):
            cur.append(t[1:-1])
        else:
            cur.append(t)
    return cur[0]


def _find(node, key):
    return [c for c in node if isinstance(c, list) and c and c[0] == key]


def _first(node, key):
    r = _find(node, key)
    return r[0] if r else None


@dataclass
class Footprint:
    ref: str
    lib: str
    name: str
    x: float
    y: float
    rot: float
    layer: str
    fab: tuple | None = None      # local bbox (x0, x1, y0, y1)
    crtyd: tuple | None = None
    pads: list = field(default_factory=list)  # (num, lx, ly, kind)

    def local_to_board(self, lx, ly):
        a = math.radians(self.rot)
        return (self.x + lx * math.cos(a) + ly * math.sin(a),
                self.y - lx * math.sin(a) + ly * math.cos(a))


def read_kicad_pcb(path: Path):
    tree = parse_sexpr(path.read_text())
    # Board outline from Edge.Cuts
    xs, ys = [], []
    for kind in ("gr_line", "gr_arc", "gr_rect"):
        for g in _find(tree, kind):
            lay = _first(g, "layer")
            if not lay or lay[1] != "Edge.Cuts":
                continue
            for k in ("start", "end", "mid"):
                p = _first(g, k)
                if p:
                    xs.append(float(p[1]))
                    ys.append(float(p[2]))
    px0, py0, px1, py1 = min(xs), min(ys), max(xs), max(ys)
    fps = {}
    for f in _find(tree, "footprint"):
        lib, _, name = f[1].partition(":")
        at = _first(f, "at")
        layer = _first(f, "layer")[1]
        ref = None
        for t in _find(f, "fp_text"):
            if t[1] == "reference":
                ref = t[2]
        for t in _find(f, "property"):
            if t[1] == "Reference":
                ref = t[2]
        if not ref:
            continue
        boxes = {"F.Fab": [], "F.CrtYd": [], "B.Fab": [], "B.CrtYd": []}
        for kind in ("fp_line", "fp_rect", "fp_circle", "fp_arc", "fp_poly"):
            for g in _find(f, kind):
                lay = _first(g, "layer")
                if not lay or lay[1] not in boxes:
                    continue
                pts = []
                for k in ("start", "end", "mid", "center"):
                    p = _first(g, k)
                    if p:
                        pts.append((float(p[1]), float(p[2])))
                if kind == "fp_circle":
                    c = _first(g, "center")
                    e = _first(g, "end")
                    cx, cy, ex, ey = float(c[1]), float(c[2]), float(e[1]), float(e[2])
                    r = math.hypot(ex - cx, ey - cy)
                    pts = [(cx - r, cy - r), (cx + r, cy + r)]
                pl = _first(g, "pts")
                if pl:
                    pts += [(float(q[1]), float(q[2])) for q in pl[1:] if isinstance(q, list)]
                boxes[lay[1]] += pts
        def bb(p):
            if not p:
                return None
            return (min(q[0] for q in p), max(q[0] for q in p), min(q[1] for q in p), max(q[1] for q in p))
        side = "F" if layer.startswith("F") else "B"
        pads = []
        for pd in _find(f, "pad"):
            pat = _first(pd, "at")
            pads.append((pd[1], float(pat[1]), float(pat[2]), pd[2]))
        fps[ref] = Footprint(ref, lib, name, float(at[1]) - px0, float(at[2]) - py0,
                             float(at[3]) if len(at) > 3 else 0.0, layer,
                             bb(boxes[f"{side}.Fab"]), bb(boxes[f"{side}.CrtYd"]), pads)
    return dict(px0=px0, py0=py0, W=px1 - px0, H=py1 - py0), fps


# ---------------------------------------------------------------------------
# STEP reading with names (XCAF)
# ---------------------------------------------------------------------------
def read_step_components(path: Path):
    """Return (pcb_shape, {ref: shape}) in the STEP frame."""
    from OCP.STEPCAFControl import STEPCAFControl_Reader
    from OCP.TDocStd import TDocStd_Document
    from OCP.XCAFDoc import XCAFDoc_DocumentTool
    from OCP.TDF import TDF_LabelSequence
    from OCP.TCollection import TCollection_ExtendedString
    from OCP.TDataStd import TDataStd_Name

    doc = TDocStd_Document(TCollection_ExtendedString("rems"))
    rd = STEPCAFControl_Reader()
    rd.SetNameMode(True)
    rd.SetColorMode(True)
    if rd.ReadFile(str(path)) != 1:
        raise RuntimeError(f"cannot read {path}")
    rd.Transfer(doc)
    st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())
    free = TDF_LabelSequence()
    st.GetFreeShapes(free)

    def name(lab):
        n = TDataStd_Name()
        if lab.FindAttribute(TDataStd_Name.GetID_s(), n):
            return n.Get().ToExtString()
        return ""

    comps, others = {}, []
    for i in range(1, free.Length() + 1):
        root = free.Value(i)
        seq = TDF_LabelSequence()
        st.GetComponents_s(root, seq, False)
        if seq.Length() == 0:
            others.append(cq.Shape.cast(st.GetShape_s(root)))
        for j in range(1, seq.Length() + 1):
            c = seq.Value(j)
            shp = cq.Shape.cast(st.GetShape_s(c))
            nm = name(c)
            if re.match(r"^[A-Z]+\d+$", nm):
                comps[nm] = shp
            else:
                others.append(shp)
    # the PCB is the flat body about W x H x 1.6
    pcb = None
    best = 0
    for s in others:
        bb = s.BoundingBox()
        if bb.zlen < 2.5 and bb.xlen * bb.ylen > best:
            best, pcb = bb.xlen * bb.ylen, s
    return pcb, comps, doc


# ---------------------------------------------------------------------------
# Board
# ---------------------------------------------------------------------------
class Board:
    """Board geometry in the WORLD frame. zb = world Z of the board bottom."""

    def __init__(self, zb: float, prefer: str | None = None, log=print):
        self.zb = zb
        self.log = log
        self.notes = []
        self.doc = None
        pcbinfo, self.fp = (None, {})
        if KICAD_PCB.exists():
            # the hardware generator may be rewriting the file: retry briefly
            for attempt in range(6):
                try:
                    pcbinfo, self.fp = read_kicad_pcb(KICAD_PCB)
                    break
                except (ValueError, IndexError, KeyError):
                    if attempt == 5:
                        raise
                    time.sleep(5.0)
        step = None
        self.source = "placeholder"
        if prefer != "placeholder" and OFFICIAL_STEP.exists():
            step, self.source = OFFICIAL_STEP, "official_step"
        elif prefer != "placeholder" and KICAD_PCB.exists():
            step = self._export_from_kicad_pcb()
            if step:
                self.source = "kicad_pcb_export"
        if pcbinfo:
            self.W, self.H = pcbinfo["W"], pcbinfo["H"]
        else:
            self.W, self.H = BRIEF["W"], BRIEF["H"]
        self.T = BRIEF["T"]
        self.comps: dict[str, cq.Shape] = {}
        self.extras: dict[str, cq.Shape] = {}   # envelope boxes we add
        if step is not None:
            self._load_step(step)
        else:
            self._build_placeholder()
        self._add_envelopes()
        self.holes = [self.to_world(*self.fp_xy(h)) for h in ("H1", "H2", "H3", "H4")] \
            if all(h in self.fp for h in ("H1", "H2", "H3", "H4")) else \
            [self.to_world(x, y) for x, y in BRIEF["holes"]]
        self.zt = self.zb + self.T

    # -- frames ------------------------------------------------------------
    def to_world(self, x, y):
        return (self.W - x, y)

    def fp_xy(self, ref):
        f = self.fp[ref]
        return (f.x, f.y)

    def world_loc(self):
        """Location mapping the board frame on STEP axes (X=x, Y=-y, board
        bottom at z=0) to the world frame."""
        return cq.Location(cq.Vector(self.W, 0, self.zb)) * cq.Location(cq.Vector(), cq.Vector(0, 0, 1), 180)

    # -- sources -----------------------------------------------------------
    def _export_from_kicad_pcb(self):
        CACHE.mkdir(parents=True, exist_ok=True)
        out = CACHE / "REMS-DAQ-01_from_kicad_pcb.step"
        if out.exists() and out.stat().st_mtime > KICAD_PCB.stat().st_mtime:
            return out
        try:
            subprocess.run(["kicad-cli", "pcb", "export", "step", "--subst-models", "-f",
                            "-o", str(out), str(KICAD_PCB)], check=True,
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=600)
            return out
        except Exception as e:  # pragma: no cover
            self.log(f"kicad-cli export failed: {e}")
            return None

    def _load_step(self, step: Path):
        pcb, comps, self.doc = read_step_components(step)
        bb = pcb.BoundingBox()
        if not KICAD_PCB.exists():
            # outline drawn with a 0.1 mm line: the STEP bbox is 0.1 larger
            self.W, self.H = round(bb.xlen - 0.1, 2), round(bb.ylen - 0.1, 2)
        # STEP frame -> board on STEP axes (X = x, Y = -y, bottom at z = 0).
        # Centre based, so the outline line width does not shift anything.
        cx, cy = (bb.xmin + bb.xmax) / 2, (bb.ymin + bb.ymax) / 2
        to_local = cq.Location(cq.Vector(self.W / 2 - cx, -self.H / 2 - cy, -bb.zmin))
        self.step_to_world = self.world_loc() * to_local
        self.step_bb = bb
        self.pcb = pcb.moved(self.step_to_world)
        for ref, s in comps.items():
            self.comps[ref] = s.moved(self.step_to_world)
        self.notes.append(f"board geometry from {_rel(step)}")

    def _build_placeholder(self):
        W, H, T, R = BRIEF["W"], BRIEF["H"], BRIEF["T"], BRIEF["R"]
        # board frame (y toward rear) on STEP axes means Y = -y: X 0..W, Y -H..0
        pcb = (cq.Workplane("XY").box(W, H, T, centered=False).translate((0, -H, 0))
               .edges("|Z").fillet(R))
        for x, y in BRIEF["holes"]:
            pcb = pcb.cut(cq.Workplane("XY").cylinder(T * 3, 1.6).translate((x, -y, 0)))
        self.pcb = pcb.val().moved(self.world_loc())
        for ref, (name, x, y, rot) in BRIEF["fp"].items():
            self.fp.setdefault(ref, Footprint(ref, "", name, x, y, rot, "F.Cu"))
            mdl = None
            for k, d in LIB_DIR.items():
                if name.startswith(k):
                    mdl = KICAD_3D / f"{d}.3dshapes" / f"{name}.step"
            if mdl and mdl.exists():
                s = cq.importers.importStep(str(mdl)).val()
                loc = cq.Location(cq.Vector(x, -y, T)) * cq.Location(cq.Vector(), cq.Vector(0, 0, 1), rot)
                self.comps[ref] = s.moved(self.world_loc() * loc)
        self.notes.append("placeholder board from the brief data (no kicad_pcb, no STEP)")

    def _add_envelopes(self):
        """PLACEHOLDER boxes for parts without a 3D model (USB-C, JST SH,
        buzzer, fuse, flash, test points). Plan from the fab layer, height
        assumed (see ENVELOPES)."""
        self.placeholder_info = {}
        for ref, f in self.fp.items():
            if ref in self.comps or f.layer != "F.Cu" or ref.startswith(("H", "FID")):
                continue
            if f.name in ENVELOPES:
                (x0, x1, y0, y1), (z0, z1) = ENVELOPES[f.name]
            elif f.fab:
                x0, x1, y0, y1 = f.fab
                z0, z1 = 0.0, DEFAULT_ENVELOPE_H
            else:
                continue
            box = cq.Solid.makeBox(x1 - x0, y1 - y0, z1 - z0, cq.Vector(x0, -y1, z0))
            loc = cq.Location(cq.Vector(f.x, -f.y, self.T)) * cq.Location(cq.Vector(), cq.Vector(0, 0, 1), f.rot)
            self.extras[ref] = box.moved(self.world_loc() * loc)
            self.placeholder_info[ref] = dict(footprint=f.name, plan_mm=[round(x1 - x0, 2), round(y1 - y0, 2)],
                                              height_mm_assumed=z1)
        self.placeholder_info = {k: self.placeholder_info[k] for k in sorted(self.placeholder_info, key=_refkey)}
        if self.placeholder_info:
            self.notes.append("placeholder bodies (no KiCad 3D model; plan from fab layer, height assumed): "
                              + ", ".join(sorted(self.placeholder_info, key=_refkey)))

    def part_name(self, ref):
        """Scene / STEP name: placeholders are labelled as such."""
        return f"{ref}_placeholder" if ref in self.extras else ref

    # -- queries -----------------------------------------------------------
    def shape(self, ref):
        return self.comps.get(ref) or self.extras.get(ref)

    def bbox(self, ref):
        s = self.shape(ref)
        return s.BoundingBox() if s is not None else None

    def body_bbox(self, ref):
        """Bounding box of the part above the board top (ignores THT leads)."""
        s = self.shape(ref)
        if s is None:
            return None
        cut = cq.Solid.makeBox(400, 400, 100, cq.Vector(-150, -150, self.zb + self.T - 0.01))
        try:
            body = s.intersect(cut)
            return body.BoundingBox()
        except Exception:
            return s.BoundingBox()

    def world_xy(self, ref):
        f = self.fp[ref]
        return self.to_world(f.x, f.y)

    def pin_world(self, ref, pad_num):
        f = self.fp[ref]
        for num, lx, ly, _kind in f.pads:
            if num == str(pad_num):
                return self.to_world(*f.local_to_board(lx, ly))
        return None

    def tht_pads_world(self):
        """World XY of every through hole pad (leads protrude under the board)."""
        out = []
        for f in self.fp.values():
            for num, lx, ly, kind in f.pads:
                if kind in ("thru_hole", "np_thru_hole") and not f.ref.startswith("H"):
                    out.append((f.ref, *self.to_world(*f.local_to_board(lx, ly))))
        return out

    def all_parts(self):
        d = dict(self.comps)
        d.update(self.extras)
        return d
