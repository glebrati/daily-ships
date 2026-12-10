#!/usr/bin/env python3
"""Dimensioned drawings (A3 landscape SVG) for the REMS enclosure, rev A.

Views are exact hidden line projections (OCCT HLR, the same engine CadQuery's
SVG exporter uses) written into our own SVG sheets so that dimensions can be
placed from model coordinates. Every dimension value is read from the model
or from the derived design values, never typed by hand.

    python drawings.py           # writes ../drawings/*.svg
    node render/svg2pdf.mjs      # combines them into one PDF
"""
from __future__ import annotations

import math
import sys
from pathlib import Path

import cadquery as cq
from OCP.BRepAdaptor import BRepAdaptor_Curve
from OCP.BRepLib import BRepLib
from OCP.GCPnts import GCPnts_QuasiUniformDeflection
from OCP.GeomAbs import GeomAbs_Line
from OCP.HLRAlgo import HLRAlgo_Projector
from OCP.HLRBRep import HLRBRep_Algo, HLRBRep_HLRToShape
from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import board as B        # noqa: E402
import enclosure as E    # noqa: E402

OUT = HERE.parent / "drawings"
DATE = "2026-12-09"
SHEET_W, SHEET_H = 420.0, 297.0
BOARD_SRC_TXT = "Board data from the KiCad layout."   # set in main() from the board source
BOARD_NOTE = "Board outline, holes and connector positions from hardware/kicad/REMS-DAQ-01.kicad_pcb."
FONT = "DejaVu Sans, Arial, Helvetica, sans-serif"

S3 = 1 / math.sqrt(3)
VIEWS = {
    "front": ((0, -1, 0), (1, 0, 0)),
    "rear": ((0, 1, 0), (-1, 0, 0)),
    "top": ((0, 0, 1), (1, 0, 0)),
    "bottom": ((0, 0, -1), (1, 0, 0)),
    "right": ((1, 0, 0), (0, 1, 0)),
    "left": ((-1, 0, 0), (0, -1, 0)),
    "iso": ((S3, -S3, S3), (1 / math.sqrt(2), 1 / math.sqrt(2), 0)),
    "iso_rear": ((-S3, S3, S3), (-1 / math.sqrt(2), -1 / math.sqrt(2), 0)),
}


def cross(a, b):
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def dot(a, b):
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def fmt(v):
    v = abs(v)
    if abs(v - round(v)) < 0.005:
        return f"{round(v):d}"
    if abs(v * 10 - round(v * 10)) < 0.05:
        return f"{v:.1f}"
    return f"{v:.2f}"


def _polylines(compound, defl=0.02):
    out = []
    if compound is None or compound.IsNull():
        return out
    BRepLib.BuildCurves3d_s(compound)
    for e in cq.Shape.cast(compound).Edges():
        try:
            c = BRepAdaptor_Curve(e.wrapped)
            if c.GetType() == GeomAbs_Line:
                p0, p1 = c.Value(c.FirstParameter()), c.Value(c.LastParameter())
                out.append([(p0.X(), p0.Y()), (p1.X(), p1.Y())])
                continue
            d = GCPnts_QuasiUniformDeflection(c, defl)
            pts = [c.Value(d.Parameter(i)) for i in range(1, d.NbPoints() + 1)]
            out.append([(p.X(), p.Y()) for p in pts])
        except Exception:
            continue
    return out


def hlr(shape: cq.Shape, kind, hidden=False):
    vdir, xdir = VIEWS[kind]
    algo = HLRBRep_Algo()
    algo.Add(shape.wrapped)
    algo.Projector(HLRAlgo_Projector(gp_Ax2(gp_Pnt(0, 0, 0), gp_Dir(*vdir), gp_Dir(*xdir))))
    algo.Update()
    algo.Hide()
    h = HLRBRep_HLRToShape(algo)
    vis = _polylines(h.VCompound()) + _polylines(h.OutLineVCompound())
    hid = (_polylines(h.HCompound()) + _polylines(h.OutLineHCompound())) if hidden else []
    return vis, hid


# ===========================================================================
class View:
    def __init__(self, sheet, shape, kind, scale, cx, cy, hidden=False, label=None, style="vis",
                 label_dy=7.0, label_above=None):
        self.sheet, self.kind, self.s = sheet, kind, scale
        vdir, xdir = VIEWS[kind]
        self.xdir, self.ydir = xdir, cross(vdir, xdir)
        self.vis, self.hid = hlr(shape, kind, hidden)
        pts = [p for pl in self.vis for p in pl] or [(0, 0)]
        self.u0, self.u1 = min(p[0] for p in pts), max(p[0] for p in pts)
        self.v0, self.v1 = min(p[1] for p in pts), max(p[1] for p in pts)
        self.um, self.vm = (self.u0 + self.u1) / 2, (self.v0 + self.v1) / 2
        self.cx, self.cy = cx, cy
        cls = {"vis": "vis", "thin": "thin", "phantom": "ph"}[style]
        sheet.paths.append((cls, [[self.uv2s(*p) for p in pl] for pl in self.vis]))
        if self.hid:
            sheet.paths.append(("hid", [[self.uv2s(*p) for p in pl] for pl in self.hid]))
        if label:
            ly = (self.top - label_above) if label_above is not None else (self.bottom + label_dy)
            sheet.text(cx, ly, label, 3.2, anchor="middle", weight="bold")

    def overlay(self, shape, style="ph"):
        vis, _ = hlr(shape, self.kind)
        self.sheet.paths.append((style, [[self.uv2s(*p) for p in pl] for pl in vis]))

    # model point -> view (u, v) -> sheet
    def uv(self, p):
        return dot(p, self.xdir), dot(p, self.ydir)

    def uv2s(self, u, v):
        return (self.cx + (u - self.um) * self.s, self.cy - (v - self.vm) * self.s)

    def p2s(self, p):
        return self.uv2s(*self.uv(p))

    @property
    def top(self):
        return self.cy - (self.v1 - self.vm) * self.s

    @property
    def bottom(self):
        return self.cy + (self.vm - self.v0) * self.s

    @property
    def left(self):
        return self.cx - (self.um - self.u0) * self.s

    @property
    def right(self):
        return self.cx + (self.u1 - self.um) * self.s


# ===========================================================================
class Sheet:
    def __init__(self, title, dwg, material, scale_txt, notes=(), sheet_no=1, n_sheets=6, subtitle=""):
        self.title, self.dwg, self.material, self.scale_txt = title, dwg, material, scale_txt
        self.subtitle = subtitle
        self.notes = list(notes)
        self.sheet_no, self.n_sheets = sheet_no, n_sheets
        self.paths = []
        self.items = []

    # -- primitives -------------------------------------------------------
    def line(self, x0, y0, x1, y1, cls="dim"):
        self.items.append(f'<line class="{cls}" x1="{x0:.3f}" y1="{y0:.3f}" x2="{x1:.3f}" y2="{y1:.3f}"/>')

    def text(self, x, y, t, size=3.0, anchor="middle", rot=0, weight="normal", cls="t"):
        t = t.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
        tr = f' transform="rotate({rot:.1f} {x:.3f} {y:.3f})"' if rot else ""
        self.items.append(f'<text class="{cls}" x="{x:.3f}" y="{y:.3f}" font-size="{size}" '
                          f'text-anchor="{anchor}" font-weight="{weight}"{tr}>{t}</text>')

    def arrow(self, x, y, dx, dy, size=2.5):
        n = math.hypot(dx, dy) or 1
        ux, uy = dx / n, dy / n
        px, py = -uy, ux
        w = size * 0.32
        pts = [(x, y), (x - ux * size + px * w, y - uy * size + py * w), (x - ux * size - px * w, y - uy * size - py * w)]
        self.items.append('<polygon class="arr" points="' + " ".join(f"{a:.3f},{b:.3f}" for a, b in pts) + '"/>')

    # -- dimensions --------------------------------------------------------
    def dim_h(self, v: View, p1, p2, y=None, off=-8.0, text=None, prefix="", suffix=""):
        """Horizontal dimension between model points p1, p2 (measured along
        the view's horizontal axis). y: absolute sheet y of the dim line, or
        off: relative to the upper (off < 0) / lower (off > 0) point."""
        a, b = v.p2s(p1), v.p2s(p2)
        val = abs(v.uv(p2)[0] - v.uv(p1)[0])
        if y is None:
            y = (min(a[1], b[1]) + off) if off < 0 else (max(a[1], b[1]) + off)
        for q in (a, b):
            sgn = 1 if y > q[1] else -1
            self.line(q[0], q[1] + sgn * 1.0, q[0], y + sgn * 1.5, "ext")
        x0, x1 = sorted((a[0], b[0]))
        self.line(x0, y, x1, y)
        t = text or f"{prefix}{fmt(val)}{suffix}"
        if x1 - x0 > 7.0:
            self.arrow(x0, y, -1, 0)
            self.arrow(x1, y, 1, 0)
            self.text((x0 + x1) / 2, y - 1.0, t, 2.8)
        else:   # arrows outside, text beside
            self.arrow(x0, y, 1, 0)
            self.arrow(x1, y, -1, 0)
            self.line(x0 - 4, y, x0, y)
            self.line(x1, y, x1 + 4, y)
            self.text(x1 + 4.5, y + 1.0, t, 2.8, anchor="start")
        return val

    def dim_v(self, v: View, p1, p2, x=None, off=-8.0, text=None, prefix="", suffix=""):
        a, b = v.p2s(p1), v.p2s(p2)
        val = abs(v.uv(p2)[1] - v.uv(p1)[1])
        if x is None:
            x = (min(a[0], b[0]) + off) if off < 0 else (max(a[0], b[0]) + off)
        for q in (a, b):
            sgn = 1 if x > q[0] else -1
            self.line(q[0] + sgn * 1.0, q[1], x + sgn * 1.5, q[1], "ext")
        y0, y1 = sorted((a[1], b[1]))
        self.line(x, y0, x, y1)
        t = text or f"{prefix}{fmt(val)}{suffix}"
        if y1 - y0 > 7.0:
            self.arrow(x, y0, 0, -1)
            self.arrow(x, y1, 0, 1)
            self.text(x - 1.0, (y0 + y1) / 2, t, 2.8, rot=-90)
        else:
            self.arrow(x, y0, 0, 1)
            self.arrow(x, y1, 0, -1)
            self.line(x, y0 - 4, x, y0)
            self.line(x, y1, x, y1 + 4)
            self.text(x - 1.0, y0 - 5.0, t, 2.8, rot=-90, anchor="start")
        return val

    def leader(self, v: View, p, dx, dy, text, size=2.8):
        x, y = v.p2s(p) if v is not None else p
        x1, y1 = x + dx, y + dy
        self.line(x1, y1, x, y)
        self.arrow(x, y, x - x1, y - y1, 2.2)
        tl = 1.9 * size * 0.6 * len(text) / 1.9
        x2 = x1 + (tl if dx >= 0 else -tl)
        self.line(x1, y1, x2, y1)
        self.text(x1 + (0.5 if dx >= 0 else -0.5), y1 - 0.8, text, size, anchor="start" if dx >= 0 else "end")

    def centermark(self, v: View, p, r=2.0):
        x, y = v.p2s(p)
        self.line(x - r, y, x + r, y, "ctr")
        self.line(x, y - r, x, y + r, "ctr")

    def note_block(self, x, y, lines, size=2.6, width=None):
        for i, ln in enumerate(lines):
            self.text(x, y + i * (size * 1.45), ln, size, anchor="start")

    # -- frame and title block ----------------------------------------------
    def _frame(self):
        o = []
        o.append(f'<rect class="frame" x="10" y="10" width="{SHEET_W - 20}" height="{SHEET_H - 20}"/>')
        o.append(f'<rect class="thin" x="5" y="5" width="{SHEET_W - 10}" height="{SHEET_H - 10}"/>')
        # zone marks
        for i in range(1, 8):
            x = 10 + i * (SHEET_W - 20) / 8
            o.append(f'<line class="thin" x1="{x:.1f}" y1="5" x2="{x:.1f}" y2="10"/>')
            o.append(f'<line class="thin" x1="{x:.1f}" y1="{SHEET_H - 10}" x2="{x:.1f}" y2="{SHEET_H - 5}"/>')
        # title block 180 x 44 at bottom right
        X0, Y0, w, h = SHEET_W - 10 - 180, SHEET_H - 10 - 44, 180, 44
        o.append(f'<rect class="frame" x="{X0}" y="{Y0}" width="{w}" height="{h}"/>')
        rows = [Y0 + 11, Y0 + 22, Y0 + 33]
        for r in rows:
            o.append(f'<line class="thin" x1="{X0}" y1="{r}" x2="{X0 + w}" y2="{r}"/>')
        for xx, y0, y1 in ((X0 + 110, Y0, Y0 + 11), (X0 + 60, Y0 + 22, Y0 + 44), (X0 + 105, Y0 + 22, Y0 + 44),
                           (X0 + 140, Y0 + 22, Y0 + 44), (X0 + 90, Y0 + 11, Y0 + 22)):
            o.append(f'<line class="thin" x1="{xx}" y1="{y0}" x2="{xx}" y2="{y1}"/>')

        def lab(x, y, t):
            o.append(f'<text class="t" x="{x}" y="{y}" font-size="1.9" fill="#555">{t}</text>')

        def val(x, y, t, s=3.4, wgt="bold"):
            t = t.replace("&", "&amp;")
            o.append(f'<text class="t" x="{x}" y="{y}" font-size="{s}" font-weight="{wgt}">{t}</text>')
        lab(X0 + 2, Y0 + 3, "TITLE")
        val(X0 + 2, Y0 + 9, self.title, 4.2)
        lab(X0 + 112, Y0 + 3, "DRAWING NO.")
        val(X0 + 112, Y0 + 9, self.dwg, 3.6)
        lab(X0 + 2, Y0 + 14, "PROJECT")
        val(X0 + 2, Y0 + 20, "REMS bench DAQ unit (REMS-DAQ-01)", 2.8, "normal")
        lab(X0 + 92, Y0 + 14, "MATERIAL")
        val(X0 + 92, Y0 + 20, self.material, 2.8, "normal")
        lab(X0 + 2, Y0 + 25, "UNITS / TOLERANCE")
        val(X0 + 2, Y0 + 31, "mm, general +/-0.2 (FDM)", 2.6, "normal")
        lab(X0 + 62, Y0 + 25, "SCALE")
        val(X0 + 62, Y0 + 31, self.scale_txt, 3.2)
        lab(X0 + 107, Y0 + 25, "REV")
        val(X0 + 107, Y0 + 31, "A", 3.6)
        lab(X0 + 142, Y0 + 25, "SHEET")
        val(X0 + 142, Y0 + 31, f"{self.sheet_no} of {self.n_sheets}", 3.0, "normal")
        lab(X0 + 2, Y0 + 36, "DRAWN BY")
        val(X0 + 2, Y0 + 42, "REMS project", 2.8, "normal")
        lab(X0 + 62, Y0 + 36, "DATE")
        val(X0 + 62, Y0 + 42, DATE, 2.8, "normal")
        lab(X0 + 107, Y0 + 36, "PROJECTION")
        val(X0 + 107, Y0 + 42, "third angle", 2.6, "normal")
        # third angle symbol
        sx, sy = X0 + 160, Y0 + 39
        o.append(f'<circle class="thin" cx="{sx + 10}" cy="{sy}" r="3"/><circle class="thin" cx="{sx + 10}" cy="{sy}" r="1.4"/>')
        o.append(f'<polygon class="thinp" points="{sx},{sy - 1.6} {sx + 5},{sy - 3} {sx + 5},{sy + 3} {sx},{sy + 1.6}"/>')
        lab(X0 + 142, Y0 + 36, "STATUS")
        # status banner
        o.append(f'<text class="t" x="{X0}" y="{Y0 - 2.5}" font-size="2.2" fill="#a33">'
                 f'DESIGN DATA, NOT YET PRINTED OR FITTED. {BOARD_SRC_TXT} '
                 'Plug, display and placeholder sizes assumed (README).</text>')
        return o

    def svg(self):
        style = """
  .vis { fill: none; stroke: #111; stroke-width: 0.35; stroke-linecap: round; stroke-linejoin: round; }
  .thin, .ctr, .ext, .dim { fill: none; stroke: #222; stroke-width: 0.18; }
  .thinp { fill: none; stroke: #222; stroke-width: 0.18; }
  .ctr { stroke-dasharray: 4 1 0.6 1; stroke: #555; }
  .hid { fill: none; stroke: #666; stroke-width: 0.18; stroke-dasharray: 1.2 0.8; }
  .ph { fill: none; stroke: #2a6db3; stroke-width: 0.2; stroke-dasharray: 3 1 0.6 1; }
  .frame { fill: none; stroke: #111; stroke-width: 0.6; }
  .arr { fill: #222; stroke: none; }
  .t { font-family: %s; fill: #111; }
""" % FONT
        o = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{SHEET_W}mm" height="{SHEET_H}mm" '
             f'viewBox="0 0 {SHEET_W} {SHEET_H}">',
             f"<style>{style}</style>", f'<rect x="0" y="0" width="{SHEET_W}" height="{SHEET_H}" fill="#fff"/>']
        for cls, pls in self.paths:
            d = " ".join("M" + " L".join(f"{x:.3f},{y:.3f}" for x, y in pl) for pl in pls if len(pl) > 1)
            o.append(f'<path class="{cls}" d="{d}"/>')
        o += self.items
        o += self._frame()
        if self.subtitle:
            o.append(f'<text class="t" x="16" y="19" font-size="5" font-weight="bold">{self.dwg}  {self.title}</text>')
            o.append(f'<text class="t" x="16" y="25" font-size="2.8">{self.subtitle}</text>')
        if self.notes:
            nx, ny = 16, SHEET_H - 12 - 3.4 * len(self.notes)
            o.append(f'<text class="t" x="{nx}" y="{ny - 4.5}" font-size="3" font-weight="bold">NOTES</text>')
            for i, n in enumerate(self.notes):
                o.append(f'<text class="t" x="{nx}" y="{ny + i * 3.4:.2f}" font-size="2.45">{i + 1}. '
                         + n.replace("&", "&amp;").replace("<", "&lt;") + '</text>')
        o.append("</svg>")
        return "\n".join(o)


# ===========================================================================
def compound(*shapes):
    flat = []
    for s in shapes:
        if isinstance(s, (list, tuple)):
            flat += list(s)
        elif s is not None:
            flat.append(s)
    return cq.Compound.makeCompound(flat)


GEN_NOTES = [
    "Print in PETG, 0.4 mm nozzle, 0.2 mm layers, 4 perimeters, 30 % gyroid infill. Orientation per README.",
    "Sliding fits use 0.2 mm clearance per side; connector cutouts 0.4 mm per side around the plug envelope.",
]


def sheet_assembly(e: E.Enclosure, n):
    sh = Sheet("Overall assembly", "REMS-MECH-001", "PETG parts, see BOM", "1:1", sheet_no=1, n_sheets=n,
               subtitle="Enclosure with REMS-DAQ-01 rev A, mated plugs shown as phantom lines (envelopes assumed)",
               notes=GEN_NOTES + [
                   "Plug envelopes (MC 1,5 and MSTB 2,5, USB-C overmold 11 x 6.5) are assumptions, not vendor data.",
                   BOARD_NOTE,
                   "Assembly fasteners: 4x M3x5.7 heat set insert, 4x M3x25 M-F hex standoff, 4x M3x8 ISO 7380.",
               ])
    enc = compound(e.base, e.lid, e.front_panel, e.rear_panel, e.plunger, e.feet, e.lid_screws)
    plugs = compound(list(e.plugs.values()))
    s = 1.0
    top = View(sh, enc, "top", s, 120, 104, label="TOP VIEW", label_dy=12)
    front = View(sh, enc, "front", s, 120, 200, label="FRONT VIEW", label_dy=30)
    right = View(sh, enc, "right", s, 300, 184, label="RIGHT VIEW", label_dy=30)
    for v in (top, front, right):
        v.overlay(plugs)
    iso = View(sh, enc, "iso", 0.75, 330, 88, label="ISOMETRIC (0.75:1)")
    zf = -e.P["foot_h"] + e.P["foot_recess"]
    X0, X1 = e.outer_x0, e.outer_x1
    tabs = e.P["mount"] == "tabs"
    # front view: widths and heights
    sh.dim_h(front, (X0, e.y_front, 0), (X1, e.y_front, 0), y=front.bottom + 14)
    if tabs:
        sh.dim_h(front, (X0 - e.P["tab_len"], e.y_front, 0), (X1 + e.P["tab_len"], e.y_front, 0), y=front.bottom + 22)
    sh.dim_v(front, (X0, 0, 0), (X0, 0, e.z_lid), x=front.left - 10)
    sh.dim_v(front, (X0, 0, zf), (X0, 0, e.z_lid + e.P["plunger_protrude"]), x=front.left - 18,
             suffix=" incl. feet and ACK cap")
    # right view: depth, shelf and plug protrusion
    pf = min(bb.ymin for bb in [s_.BoundingBox() for s_ in e.plugs.values()])
    pr = max(bb.ymax for bb in [s_.BoundingBox() for s_ in e.plugs.values()])
    sh.dim_h(right, (0, e.y_front, 0), (0, e.y_rear, 0), y=right.bottom + 14)
    sh.dim_h(right, (0, e.y_po_f - e.P["shelf_depth"], 0), (0, e.y_front, 0), y=right.bottom + 22,
             suffix=" shelf")
    sh.dim_h(right, (0, e.y_rear, 0), (0, pr, 0), y=right.top - 6, suffix=" USB cable")
    sh.dim_h(right, (0, pf, 0), (0, e.y_front, 0), y=right.top - 6, suffix=" plugs")
    # top view: screw pattern and display window
    hs = e.board.holes
    xs, ys = sorted({h[0] for h in hs}), sorted({h[1] for h in hs})
    sh.dim_h(top, (xs[0], ys[-1], e.z_lid), (xs[-1], ys[-1], e.z_lid), y=top.top - 6, suffix=" screw pitch")
    sh.dim_v(top, (xs[-1], ys[0], e.z_lid), (xs[-1], ys[-1], e.z_lid), x=top.right + 8)
    sh.leader(top, (xs[-1], ys[0], e.z_lid), 16, 8, "4x M3x8 ISO 7380 into M3x25 standoffs")
    return sh


def sheet_base(e: E.Enclosure, n):
    P = e.P
    sh = Sheet("Base tray", "REMS-MECH-002", "PETG, dark grey", "1:1", sheet_no=2, n_sheets=n,
               subtitle="Print upright, floor on the bed, no supports",
               notes=GEN_NOTES + [
                   f"4x heat set insert M3 x 5.7 (OD about 4.6) into the {fmt(P['insert_hole_d'])} mm pockets, "
                   f"{fmt(P['insert_depth'])} deep; press with a 250 C iron tip.",
                   "Boss positions are the board mounting holes H1..H4 (KiCad). Ribs under the board edges avoid THT leads.",
                   f"Rubber feet {fmt(P['foot_d'])} x {fmt(P['foot_h'])} self adhesive in the recesses; omit them when the tabs are bolted down.",
               ])
    base = e.base
    s = 1.0
    top = View(sh, base, "top", s, 105, 96, label="TOP VIEW", label_dy=22)
    front = View(sh, base, "front", s, 105, 196, label="FRONT VIEW", label_dy=16)
    right = View(sh, base, "right", s, 335, 178, label="RIGHT VIEW", label_dy=16)
    bottom = View(sh, base, "bottom", 0.75, 330, 86, label="BOTTOM VIEW (0.75:1)")
    # partial section A-A through the left front boss (floor, wall, boss, pocket)
    hy = sorted({h[1] for h in e.board.holes})[0]
    xcut = sorted({h[0] for h in e.board.holes})[0] + 8.0
    half = cq.Solid.makeBox(xcut + 150, 400, 200, cq.Vector(-150, hy, -50))
    sec = base.intersect(half)
    secv = View(sh, sec, "front", 1.5, 222, 196, label=f"PARTIAL SECTION A-A (1.5:1), Y = {fmt(hy)}",
                label_dy=12)
    X0, X1, Y0, Y1 = e.outer_x0, e.outer_x1, e.y_front, e.y_rear
    zt = e.z_top
    sh.dim_h(top, (X0, Y1, zt), (X1, Y1, zt), y=top.top - 6)
    sh.dim_h(top, (e.inner_x0, Y1, zt), (e.inner_x1, Y1, zt), y=top.top - 13, suffix=" inner")
    sh.dim_v(top, (X1, Y0, zt), (X1, Y1, zt), x=top.right + 8)
    hs = e.board.holes
    xs, ys = sorted({h[0] for h in hs}), sorted({h[1] for h in hs})
    sh.dim_h(top, (xs[0], ys[0], zt), (xs[-1], ys[0], zt), y=top.bottom + 8)
    sh.dim_v(top, (xs[0], ys[0], zt), (xs[0], ys[-1], zt), x=top.left - 8)
    sh.dim_h(top, (X0, ys[0], zt), (xs[0], ys[0], zt), y=top.bottom + 15)
    sh.dim_v(top, (X0, Y0, zt), (X0, ys[0], zt), x=top.left - 15)
    for h in hs:
        sh.centermark(top, (h[0], h[1], zt))
    sh.leader(top, (xs[-1] + P["insert_hole_d"] / 2 * 0.7, ys[-1] + P["insert_hole_d"] / 2 * 0.7, zt), 14, -14,
              f"4x Ø{fmt(P['insert_hole_d'])} x {fmt(P['insert_depth'])} insert pocket, boss Ø{fmt(P['boss_d'])}")
    # front view heights
    sh.dim_v(front, (X0, 0, 0), (X0, 0, zt), x=front.left - 8)
    if P["mount"] == "tabs":
        sh.dim_h(front, (X0 - P["tab_len"], 0, 0), (X1 + P["tab_len"], 0, 0), y=front.bottom + 8)
        sh.dim_v(front, (X1 + P["tab_len"], 0, 0), (X1 + P["tab_len"], 0, P["tab_t"]), x=front.right + 6)
    # section: floor, boss, pocket
    x0h = xs[0]
    sh.dim_v(secv, (x0h, hy, P["floor_t"]), (x0h, hy, e.zb), x=secv.left - 6, suffix="")
    sh.dim_v(secv, (X0, hy, 0), (X0, hy, P["floor_t"]), x=secv.left - 14)
    sh.dim_h(secv, (X0, hy, zt), (X0 + P["wall_t"], hy, zt), y=secv.top - 5)
    sh.leader(secv, (xs[0] + P["insert_hole_d"] / 2, hy, e.zb - 2.0), 12, -12,
              f"pocket Ø{fmt(P['insert_hole_d'])} x {fmt(P['insert_depth'])}")
    # right view: frame, groove
    sh.dim_h(right, (0, e.y_po_f, zt), (0, e.y_pi_f, zt), y=right.top - 6, suffix=" panel")
    sh.dim_h(right, (0, Y0, 0), (0, Y1, 0), y=right.bottom + 8)
    # bottom view: feet
    fx = sorted({f[0] for f in e.feet_xy})
    fy = sorted({f[1] for f in e.feet_xy})
    sh.dim_h(bottom, (fx[0], fy[0], 0), (fx[-1], fy[0], 0), y=bottom.top - 5, suffix=" feet")
    sh.leader(bottom, (fx[-1], fy[-1], 0), 12, 8, f"4x Ø{fmt(P['foot_recess_d'])} x {fmt(P['foot_recess'])} recess")
    return sh


def sheet_lid(e: E.Enclosure, n):
    P, L, g = e.P, e.lid_layout, e.disp_geom
    sh = Sheet("Lid", "REMS-MECH-003", "PETG, dark grey (labels: colour swap)", "1:1", sheet_no=3, n_sheets=n,
               subtitle="Print upside down, top face on the bed; engraved labels 0.4 mm (2 layers)",
               notes=GEN_NOTES + [
                   f"Light pipes Ø{fmt(L['lp_d'])} press fit ({fmt(L['lp_d'] + 2 * P['lp_hole_clr'])} bore), "
                   f"bottom {fmt(P['lp_gap'])} mm above the LED. LED pitch from KiCad: {fmt(L['led_pitch'])}.",
                   "Display window and recess sized for an ASSUMED 2.0 in ST7789V module (active 40.8 x 30.6, LCM 46.6 x 34.6).",
                   "Display module: 4x M2 x 4 thread forming screws into the Ø1.6 pilots. Optional colour swap at z = 0.4 mm.",
               ])
    lid = e.lid
    top = View(sh, lid, "top", 1.0, 120, 100, label="TOP VIEW")
    front = View(sh, lid, "front", 1.0, 120, 192, label="FRONT VIEW")
    bot = View(sh, lid, "bottom", 0.75, 315, 100, label="BOTTOM VIEW (0.75:1)")
    right = View(sh, lid, "right", 1.0, 305, 192, label="RIGHT VIEW")
    zl = e.z_lid
    X0, Y0 = e.outer_x0, e.y_front
    wx0, wx1, wy0, wy1 = g["window"]
    sh.dim_h(top, (wx0, wy1, zl), (wx1, wy1, zl), y=top.top - 6, suffix=" window")
    sh.dim_v(top, (wx1, wy0, zl), (wx1, wy1, zl), x=top.right + 8)
    sh.dim_h(top, (X0, Y0, zl), (wx0, Y0, zl), y=top.bottom + 8)
    sh.dim_v(top, (X0, Y0, zl), (X0, wy0, zl), x=top.left - 8)
    sh.dim_h(top, (X0, Y0, zl), (e.outer_x1, Y0, zl), y=top.bottom + 15)
    sh.dim_v(top, (e.outer_x1, Y0, zl), (e.outer_x1, e.y_rear, zl), x=top.right + 16)
    if L["leds"]:
        l0, l1 = L["leds"][0], L["leds"][-1]
        sh.dim_v(top, (X0, Y0, zl), (l0["x"], l0["y"], zl), x=top.left - 16, suffix=" PWR")
        sh.dim_h(top, (X0, l1["y"], zl), (l1["x"], l1["y"], zl), y=top.top - 13)
        sh.leader(top, (l1["x"], l1["y"], zl), -10, -18,
                  f"5x Ø{fmt(L['lp_d'] + 2 * P['lp_hole_clr'])} light pipe, pitch {fmt(L['led_pitch'])}")
    a = L["ack"]
    sh.leader(top, (a["x"] + P["plunger_cap_d"] / 2 * 0.7, a["y"] - P["plunger_cap_d"] / 2 * 0.7, zl), 30, 30,
              f"ACK Ø{fmt(P['plunger_cap_d'] + 2 * P['clr'])}, 45 deg seat below")
    for ph in L["pinholes"]:
        sh.leader(top, (ph["x"], ph["y"], zl), -16, -6, f"Ø{fmt(P['pinhole_d'])} {ph['label']}")
    hs = e.board.holes
    xs, ys = sorted({h[0] for h in hs}), sorted({h[1] for h in hs})
    sh.leader(top, (xs[-1], ys[-1], zl), 10, -12, "4x Ø3.4 thru")
    sh.dim_v(front, (X0, 0, e.z_top), (X0, 0, zl), x=front.left - 8)
    sh.dim_v(front, (e.outer_x1, 0, e.z_top - P["plunger_tube_l"]), (e.outer_x1, 0, e.z_top), x=front.right + 8,
             suffix=" tube")
    return sh


def _panel_sheet(e: E.Enclosure, n, front: bool):
    P = e.P
    conns = e.front_conn if front else e.rear_conn
    kind = "front" if front else "rear"
    panel = e.front_panel if front else e.rear_panel
    title = "Front panel (sensor inputs)" if front else "Rear panel (power, USB, CAN)"
    dwg = "REMS-MECH-004" if front else "REMS-MECH-005"
    notes = GEN_NOTES + [
        "Print flat, outer face up. Labels engraved 0.5 mm, fill with white acrylic paint and wipe.",
        "Cutouts: header body width from the KiCad 3D model plus 0.4 per side; plug height envelope ASSUMED "
        f"{fmt(P['plug_h'])} mm above the board (MC 1,5){'' if front else ', MSTB 2,5: ' + fmt(P['mstb_plug_h'])}.",
    ]
    if front:
        notes.append("Strain relief shelf: one 2.5 mm zip tie per sensor cable through each slot pair.")
    else:
        notes.append("USB-C opening fits overmolds up to 11 x 6.5 mm; it merges with the CAN opening (board spacing 1.4 mm).")
    sh = Sheet(title, dwg, "PETG, dark grey", "1.5:1", sheet_no=4 if front else 5, n_sheets=n,
               subtitle="Slides into the base grooves from above; held by the lid", notes=notes)
    s = 1.5
    fv = View(sh, panel, kind, s, 150, 112, label=("FRONT VIEW (outer face)" if front else "REAR VIEW (outer face)"),
              label_above=30)
    tv = View(sh, panel, "top", s, 150, 212 if front else 200, label="TOP VIEW")
    sv = View(sh, panel, "right" if front else "left", s, 330, 110, label="SIDE VIEW")
    y = e.y_po_f if front else e.y_po_r
    px0, px1 = e.panel_x0, e.panel_x1
    edge = px0 if front else px1      # left edge as seen on the outer face
    z0, z1 = e.panel_z0, e.panel_z1
    sh.dim_h(fv, (px0, y, z1), (px1, y, z1), y=fv.top - 22)
    sh.dim_v(fv, (edge, y, z0), (edge, y, z1), x=fv.left - 10)
    cs = sorted(conns, key=lambda c: fv.uv((c["x0"], y, 0))[0])
    yb = fv.bottom + 8
    for i, c in enumerate(cs):
        xa, xb = (c["x0"], c["x1"]) if front else (c["x1"], c["x0"])
        sh.dim_h(fv, (edge, y, z0), (xa, y, c["z0"]), y=yb + 7 * i)
        sh.dim_h(fv, (xa, y, c["z1"]), (xb, y, c["z1"]), y=fv.top - 8 - (5 if i % 2 else 0))
    c0 = cs[0]
    xa = c0["x0"] if front else c0["x1"]
    sh.dim_v(fv, (xa, y, z0), (xa, y, c0["z0"]), x=fv.left - 18)
    sh.dim_v(fv, (xa, y, c0["z0"]), (xa, y, c0["z1"]), x=fv.left - 26)
    for c in conns:
        if c.get("kind") == "usb":
            sh.leader(fv, (c["x0"], y, (c["z0"] + c["z1"]) / 2), 14, -14,
                      f"USB-C: {fmt(c['x1'] - c['x0'])} x {fmt(c['z1'] - c['z0'])}")
    yy0, yy1 = (e.y_po_f, e.y_pi_f) if front else (e.y_pi_r, e.y_po_r)
    if front and P["shelf"]:
        sh.dim_v(tv, (px1, yy0 - P["shelf_depth"], 0), (px1, yy0, 0), x=tv.right + 10, suffix=" shelf")
        sh.dim_v(tv, (px1, yy0, 0), (px1, yy1, 0), x=tv.right + 22)
        ty = e.shelf_tie_y if hasattr(e, "shelf_tie_y") else None
        if ty is not None:
            c = sorted(conns, key=lambda c: c["xc"])[0]
            sh.leader(tv, (c["xc"] - 4.0, ty, 0), -12, 14, f"zip tie slots {fmt(P['ziptie_t'])} x {fmt(P['ziptie_w'])}")
    else:
        sh.dim_v(tv, (px1, yy0, 0), (px1, yy1, 0), x=tv.right + 10)
    return sh


def sheet_bracket(e: E.Enclosure, n):
    sh = Sheet("Pressure sensor bracket", "REMS-MECH-006", "PETG, any colour", "2:1", sheet_no=6, n_sheets=n,
               subtitle="For a generic board mount ratiometric sensor (0 to 100 kPa) driven by a hand syringe",
               notes=GEN_NOTES + [
                   "Breakout ASSUMED 25.4 x 20.3 mm with M2.5 holes on 20.3 x 15.2; 4x M2.5 x 6 thread forming screws.",
                   "Port axis 26 mm above the bench. The C clip holds 6 mm OD silicone tube in line with the barb.",
                   "Bench mounting: 2x M4 through the slots, or self adhesive pads.",
               ])
    br = e.pressure_bracket
    s = 2.0
    fv = View(sh, br, "front", s, 110, 176, label="FRONT VIEW", label_dy=18)
    tv = View(sh, br, "top", s, 110, 78, label="TOP VIEW")
    rv = View(sh, br, "right", s, 252, 176, label="RIGHT VIEW", label_dy=18)
    iso = View(sh, br, "iso", 1.2, 345, 88, label="ISOMETRIC (1.2:1)")
    bb = br.BoundingBox()
    sh.dim_h(fv, (bb.xmin, 0, 0), (bb.xmax, 0, 0), y=fv.bottom + 10)
    sh.dim_v(fv, (bb.xmin, 0, 0), (bb.xmin, 0, bb.zmax), x=fv.left - 10)
    sh.dim_v(fv, (bb.xmax, 0, 0), (bb.xmax, 0, 26.0), x=fv.right + 10, suffix=" port axis")
    sh.dim_h(tv, (-21.0, 0, 4), (21.0, 0, 4), y=tv.top - 8, suffix=" slots")
    sh.dim_v(tv, (bb.xmax, bb.ymin, 0), (bb.xmax, bb.ymax, 0), x=tv.right + 10)
    sh.dim_h(rv, (0, bb.ymin, 0), (0, bb.ymax, 0), y=rv.bottom + 10)
    sh.dim_h(fv, (-20.3 / 2, 0, 26 + 7.6), (20.3 / 2, 0, 26 + 7.6), y=fv.top - 8, suffix=" holes")
    sh.dim_v(fv, (20.3 / 2, 0, 26 - 7.6), (20.3 / 2, 0, 26 + 7.6), x=fv.right + 22)
    sh.leader(tv, (-21.0, -2.0, 4), -18, 16, "2x slot 4.5 for M4")
    return sh


def main():
    OUT.mkdir(parents=True, exist_ok=True)
    global BOARD_SRC_TXT, BOARD_NOTE
    e = E.Enclosure()
    _ = e.front_panel   # sets shelf_tie_y
    if e.board.source == "official_step":
        BOARD_SRC_TXT = "Board: hardware/fab/3d/REMS-DAQ-01.step."
        BOARD_NOTE = ("Board solid and parts from hardware/fab/3d/REMS-DAQ-01.step, footprint positions from the "
                      ".kicad_pcb; J4, J7, BZ1, F1, U11, TP1..8 are placeholders.")
    elif e.board.source == "placeholder":
        BOARD_SRC_TXT = "PLACEHOLDER board from the brief data."
        BOARD_NOTE = "PLACEHOLDER board built from the brief data (no kicad_pcb and no STEP found)."
    print("board source:", e.board.source)
    sheets = [sheet_assembly, sheet_base, sheet_lid,
              lambda e, n: _panel_sheet(e, n, True), lambda e, n: _panel_sheet(e, n, False), sheet_bracket]
    names = ["REMS-MECH-001_assembly", "REMS-MECH-002_base", "REMS-MECH-003_lid",
             "REMS-MECH-004_front_panel", "REMS-MECH-005_rear_panel", "REMS-MECH-006_pressure_bracket"]
    for f, nm in zip(sheets, names):
        sh = f(e, len(sheets))
        (OUT / f"{nm}.svg").write_text(sh.svg())
        print("wrote", nm)


if __name__ == "__main__":
    main()
