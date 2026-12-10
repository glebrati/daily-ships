"""REMS (Rocket Engine Monitoring System) bench DAQ unit: enclosure CAD, rev A.

Fully parametric CadQuery model driven by the PARAMS dict below. Every
connector cutout, light pipe, plunger and standoff position is derived from
the board model (board.py), which itself reads the KiCad placement, so a board
change flows through to the plastic parts on the next build.

Scope (safety): electronics enclosure, its mounting, bench sensor brackets
(syringe driven pressure sensor, thermocouple clamp, potentiometer box),
cable management and connector panels only.

World frame: Z up, front panel faces -Y, board bottom at Z = floor_t + boss_h.
World X = 100 - board x, world Y = board y (see board.py for the reasoning).

Parts (all FDM PETG unless noted):
  base, lid, front_panel, rear_panel, ack_plunger, din_clip (mount = "din"),
  pressure_bracket, tc_clamp_base, tc_clamp_cap, pot_box, pot_box_lid
Purchased: M3 heat set inserts, M3 x 25 M-F hex standoffs, M3 x 8 button
head screws, 3 mm light pipes, rubber feet, zip ties (see README BOM).
"""
from __future__ import annotations

import math
from functools import cached_property

import cadquery as cq

import board as boardmod

FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"

PARAMS: dict = dict(
    # ---- FDM / general -------------------------------------------------
    clr=0.2,               # sliding clearance per side (PETG, 0.4 mm nozzle)
    # ---- base tray -----------------------------------------------------
    floor_t=2.0,
    wall_t=3.0,
    corner_r=3.0,          # outer vertical corner radius
    bottom_chamfer=0.5,    # elephant foot relief on the bed edge
    boss_h=6.0,            # floor top to board bottom (THT leads protrude <= 3 mm)
    boss_d=7.0,
    boss_top_d=6.0,        # contact ring, stays inside the 6 mm hole pad
    boss_top_h=1.2,
    insert_hole_d=4.0,     # pocket for M3 x 5.7 heat set insert (OD about 4.6)
    insert_depth=6.2,
    side_gap=1.0,          # board edge to inner side wall
    panel_gap=0.6,         # connector body to inner panel face (minimum)
    support_ribs=True,     # ribs under the front and rear board edges
    rib_land=1.2,          # width of the support rib top
    # ---- vertical stack --------------------------------------------------
    clear_h=25.0,          # board top to lid underside = M3 x 25 M-F standoff
    lid_t=3.0,
    # ---- connector panels -----------------------------------------------
    panel_t=3.0,
    frame_t=1.6,           # outer frame lip in front of the panel
    rib_t=1.2,             # inner retaining rib behind the panel
    rib_w=2.0,             # how far frame posts and ribs stand in from the wall
    groove_depth=1.5,      # panel edge engagement into the side wall
    cut_clr=0.4,           # connector or plug to cutout edge, per side
    cut_r=0.4,             # = cut_clr, so a square plug corner keeps the full clearance
    min_web=1.6,           # thinner webs between cutouts get merged
    plug_len=15.0,         # MC 1,5 plug beyond the header face (assumption)
    plug_z0=0.6,           # plug underside above board top (assumption)
    plug_h=12.0,           # plug top incl. screws above board top (assumption)
    mstb_plug_len=18.0,    # MSTB 2,5 plug (assumption)
    mstb_plug_h=13.5,
    usb_overmold=(11.0, 6.5),   # largest USB-C cable overmold that fits (w, h)
    label_h=3.5, pin_label_h=2.2, engrave=0.5,
    shelf=True,            # strain relief shelf with zip tie slots (front)
    shelf_depth=22.0, shelf_t=3.5,
    ziptie_w=2.6, ziptie_t=1.6,    # slot for 2.5 mm wide ties
    # ---- lid ---------------------------------------------------------------
    lid_rib_h=2.0, lid_rib_t=1.2,
    lid_label_h=2.8, lid_engrave=0.4,       # 2 layers: colour swap trick
    lp_d=3.0, lp_hole_clr=0.05, lp_gap=0.6, lp_wall=1.2, lp_block_gap=1.4,
    plunger_cap_d=6.0, plunger_flange_d=8.0, plunger_stem_d=3.5,
    plunger_protrude=1.5, plunger_seat_gap=0.3, plunger_tube_l=6.0,
    pinholes=True, pinhole_d=2.0, pinhole_tube_od=4.4,
    buzzer_grille=True, grille_hole_d=1.5,
    title="REMS  DAQ-01",
    # ---- display module (ASSUMPTIONS, 2.0 in ST7789V 240x320 IPS) --------
    disp_center=(50.0, 40.0),          # world X, Y of the module PCB centre
    disp_pcb=(60.0, 37.0, 1.6),
    disp_holes=(54.0, 31.0), disp_pilot_d=1.6, disp_boss_d=5.0,
    disp_lcm=(46.6, 34.6, 2.5),
    disp_active=(40.8, 30.6), disp_active_off=-1.5,
    disp_recess=1.2, disp_window_margin=0.5, disp_bezel=1.2,
    # ---- mounting ----------------------------------------------------------
    mount="tabs",          # "tabs" (bench screws), "din" (TS35 clip), "none"
    tab_len=12.0, tab_w=26.0, tab_t=3.5, tab_slot_d=4.5, tab_slot_l=6.0,
    din_hole_pitch=25.0,
    feet=True, foot_d=10.0, foot_recess_d=10.6, foot_recess=1.0, foot_h=3.0,
    # ---- ventilation / extras -----------------------------------------------
    vents=True,
    qwiic_slot=True,
    # ---- material -----------------------------------------------------------
    density=1.27,          # PETG g/cm3
)


# ===========================================================================
# helpers
# ===========================================================================
def box(x0, x1, y0, y1, z0, z1):
    return cq.Workplane("XY").box(x1 - x0, y1 - y0, z1 - z0, centered=False).translate((x0, y0, z0))


def cyl(d, z0, z1, x, y):
    return cq.Workplane("XY").circle(d / 2).extrude(z1 - z0).translate((x, y, z0))


def rrect_through(plane: cq.Plane, w, h, r, depth, cx=0.0, cy=0.0):
    """Rounded rectangle prism, centred at (cx, cy) on plane, extruded
    `depth` along the plane normal in both directions (through cut)."""
    r = min(r, w / 2 - 0.01, h / 2 - 0.01)
    sk = cq.Sketch().rect(w, h).vertices().fillet(r) if r > 0.05 else cq.Sketch().rect(w, h)
    return (cq.Workplane(plane).center(cx, cy).placeSketch(sk)
            .extrude(depth, both=True))


def text_solid(txt, size, depth, plane: cq.Plane, halign="center", valign="center"):
    """Text extruded from the plane INTO the material (against the normal)."""
    return (cq.Workplane(plane)
            .text(txt, size, -depth, kind="bold", halign=halign, valign=valign,
                  fontPath=FONT, combine=False))


def plane_front(x, z, y):   # face looking toward -Y, text reads from the front
    return cq.Plane(origin=(x, y, z), xDir=(1, 0, 0), normal=(0, -1, 0))


def plane_rear(x, z, y):    # face looking toward +Y, text reads from the rear
    return cq.Plane(origin=(x, y, z), xDir=(-1, 0, 0), normal=(0, 1, 0))


def plane_top(x, y, z):
    return cq.Plane(origin=(x, y, z), xDir=(1, 0, 0), normal=(0, 0, 1))


def merge_intervals(iv, min_gap):
    """iv: list of [x0, x1, payload]; merge when the gap < min_gap."""
    iv = sorted(iv, key=lambda t: t[0])
    out = []
    for a in iv:
        if out and a[0] - out[-1][1] < min_gap:
            out[-1][1] = max(out[-1][1], a[1])
            out[-1][2] = out[-1][2] + a[2]
        else:
            out.append([a[0], a[1], list(a[2])])
    return out


# ===========================================================================
# enclosure
# ===========================================================================
class Enclosure:
    def __init__(self, params: dict | None = None, board: boardmod.Board | None = None, log=print):
        self.P = dict(PARAMS)
        if params:
            self.P.update(params)
        P = self.P
        self.log = log
        self.board = board or boardmod.Board(zb=P["floor_t"] + P["boss_h"], log=log)
        self.warnings: list[str] = []
        self._derive()

    # ------------------------------------------------------------------
    def _derive(self):
        P, b = self.P, self.board
        self.zb = b.zb
        self.zt = b.zt
        self.z_top = self.zt + P["clear_h"]            # lid underside, wall top
        self.z_lid = self.z_top + P["lid_t"]
        parts = b.all_parts()
        top_bbs = {r: b.body_bbox(r) for r in parts}
        self.top_bbs = top_bbs
        xs0 = min([0.0] + [bb.xmin for bb in top_bbs.values()])
        xs1 = max([b.W] + [bb.xmax for bb in top_bbs.values()])
        self.inner_x0 = xs0 - P["side_gap"]
        self.inner_x1 = xs1 + P["side_gap"]
        self.outer_x0 = self.inner_x0 - P["wall_t"]
        self.outer_x1 = self.inner_x1 + P["wall_t"]
        fmin = min([0.0] + [bb.ymin for bb in top_bbs.values()])
        rmax = max([b.H] + [bb.ymax for bb in top_bbs.values()])
        need = P["clr"] + P["rib_t"] + 0.3          # inner rib must clear the board
        self.y_pi_f = min(fmin - P["panel_gap"], -need)
        self.y_po_f = self.y_pi_f - P["panel_t"]
        self.y_front = self.y_po_f - P["clr"] - P["frame_t"]
        self.y_pi_r = max(rmax + P["panel_gap"], b.H + need)
        self.y_po_r = self.y_pi_r + P["panel_t"]
        self.y_rear = self.y_po_r + P["clr"] + P["frame_t"]
        self.cx = (self.outer_x0 + self.outer_x1) / 2
        self.cy = (self.y_front + self.y_rear) / 2
        self.outer = dict(
            x=self.outer_x1 - self.outer_x0, y=self.y_rear - self.y_front, z=self.z_lid)
        # panel outline (slides into the grooves)
        self.panel_x0 = self.inner_x0 - P["groove_depth"] + P["clr"]
        self.panel_x1 = self.inner_x1 + P["groove_depth"] - P["clr"]
        self.panel_z0 = P["floor_t"]
        self.panel_z1 = self.z_top - 0.1
        self._derive_cutouts()

    # ------------------------------------------------------------------
    def _conn_cut(self, ref, kind):
        """Cutout rectangle (x0, x1, z0, z1) in world X/Z for a connector."""
        P, b = self.P, self.board
        bb = self.top_bbs[ref]
        c = P["cut_clr"]
        if kind == "usb":
            w, h = P["usb_overmold"]
            xc = (bb.xmin + bb.xmax) / 2
            zc = (bb.zmin + bb.zmax) / 2
            return (xc - w / 2 - c, xc + w / 2 + c, zc - h / 2 - c, zc + h / 2 + c)
        ph = P["mstb_plug_h"] if kind == "mstb" else P["plug_h"]
        return (bb.xmin - c, bb.xmax + c, self.zt + P["plug_z0"] - c, self.zt + ph + c)

    def _derive_cutouts(self):
        P, b = self.P, self.board
        self.front_conn = []
        for ref, label, pins in boardmod.FRONT_CONNECTORS:
            if ref not in self.top_bbs:
                self.warnings.append(f"front connector {ref} missing on the board")
                continue
            x0, x1, z0, z1 = self._conn_cut(ref, "mc")
            pin_x = [b.pin_world(ref, i + 1)[0] for i in range(len(pins))]
            self.front_conn.append(dict(ref=ref, label=label, pins=pins, pin_x=pin_x,
                                        x0=x0, x1=x1, z0=z0, z1=z1,
                                        xc=(x0 + x1) / 2))
        self.rear_conn = []
        for ref, label, pins in boardmod.REAR_CONNECTORS:
            if ref not in self.top_bbs:
                self.warnings.append(f"rear connector {ref} missing on the board")
                continue
            f = b.fp[ref]
            kind = "usb" if "USB" in f.name else ("mstb" if "MSTB" in f.name else "mc")
            x0, x1, z0, z1 = self._conn_cut(ref, kind)
            pin_x = [b.pin_world(ref, i + 1)[0] for i in range(len(pins))] if pins else []
            self.rear_conn.append(dict(ref=ref, label=label, pins=pins, pin_x=pin_x, kind=kind,
                                       x0=x0, x1=x1, z0=z0, z1=z1, xc=(x0 + x1) / 2))
        # window groups (merge when the web would be thinner than min_web)
        self.front_windows = merge_intervals(
            [[c["x0"], c["x1"], [c]] for c in self.front_conn], P["min_web"])
        self.rear_windows = merge_intervals(
            [[c["x0"], c["x1"], [c]] for c in self.rear_conn], P["min_web"])
        for grp, side in ((self.front_windows, "front"), (self.rear_windows, "rear")):
            for g in grp:
                if len(g[2]) > 1:
                    self.warnings.append(
                        f"{side} panel: cutouts for {'+'.join(c['ref'] for c in g[2])} merged "
                        f"(web below {P['min_web']} mm)")
        lo = self.inner_x0 + P["rib_w"] + 1.0
        hi = self.inner_x1 - P["rib_w"] - 1.0
        for c in self.front_conn + self.rear_conn:
            if c["x0"] < lo or c["x1"] > hi:
                self.warnings.append(f"cutout for {c['ref']} runs into the frame posts")

    # ==================================================================
    # BASE
    # ==================================================================
    @cached_property
    def base(self):
        P = self.P
        ft, zt_w = P["floor_t"], self.z_top
        X0, X1, Y0, Y1 = self.outer_x0, self.outer_x1, self.y_front, self.y_rear
        ix0, ix1 = self.inner_x0, self.inner_x1
        s = box(X0, X1, Y0, Y1, 0, zt_w).edges("|Z").fillet(P["corner_r"])
        top = zt_w + 1
        cuts = []
        rib_in_f = self.y_pi_f + P["clr"] + P["rib_t"]
        rib_in_r = self.y_pi_r - P["clr"] - P["rib_t"]
        # main cavity
        cuts.append(box(ix0, ix1, rib_in_f, rib_in_r, ft, top))
        for sgn in (1, -1):
            if sgn == 1:   # front
                rib = (self.y_pi_f + P["clr"], rib_in_f)
                groove = (self.y_po_f - P["clr"], self.y_pi_f + P["clr"])
                frame = (Y0 - 1, self.y_po_f - P["clr"])
            else:
                rib = (rib_in_r, self.y_pi_r - P["clr"])
                groove = (self.y_pi_r - P["clr"], self.y_po_r + P["clr"])
                frame = (self.y_po_r + P["clr"], Y1 + 1)
            cuts.append(box(ix0 + P["rib_w"], ix1 - P["rib_w"], rib[0], rib[1], ft + P["rib_w"], top))
            cuts.append(box(ix0 - P["groove_depth"], ix1 + P["groove_depth"], groove[0], groove[1], ft, top))
            cuts.append(box(ix0 + P["rib_w"], ix1 - P["rib_w"], frame[0], frame[1], ft + P["rib_w"], top))
        for c in cuts:
            s = s.cut(c)
        # board bosses with insert pockets
        for (x, y) in self.board.holes:
            boss = (cyl(P["boss_d"], ft - 0.01, self.zb - P["boss_top_h"], x, y)
                    .union(cyl(P["boss_top_d"], self.zb - P["boss_top_h"] - 0.01, self.zb, x, y))
                    .union(cq.Workplane("XY").add(cq.Solid.makeCone(
                        P["boss_d"] / 2 + 1.5, P["boss_d"] / 2, 1.5, cq.Vector(x, y, ft - 0.01)))))
            s = s.union(boss)
            pocket = cyl(P["insert_hole_d"], self.zb - P["insert_depth"], self.zb + 1, x, y)
            mouth = cq.Workplane("XY").add(cq.Solid.makeCone(
                P["insert_hole_d"] / 2, P["insert_hole_d"] / 2 + 0.5, 0.5,
                cq.Vector(x, y, self.zb - 0.5)))
            s = s.cut(pocket).cut(mouth)
        # support ribs under the front and rear board edges (avoid THT leads)
        if P["support_ribs"]:
            s = s.union(self._support_ribs())
        # floor vents
        if P["vents"]:
            s = s.cut(self._floor_vents()).cut(self._wall_vents())
        # rubber feet recesses
        if P["feet"]:
            for (x, y) in self.feet_xy:
                s = s.cut(cyl(P["foot_recess_d"], -1, P["foot_recess"], x, y))
        # Qwiic side slot
        if P["qwiic_slot"] and boardmod.QWIIC in self.top_bbs:
            s = s.cut(self._qwiic_slot())
        # mounting
        if P["mount"] == "tabs":
            s = s.union(self._tabs())
        elif P["mount"] == "din":
            for x, y in self.din_xy:
                s = s.cut(cyl(3.4, -1, ft + 1, x, y))
        # elephant foot chamfer on the bed edge
        try:
            s = s.faces("<Z").edges().chamfer(P["bottom_chamfer"]) if P["bottom_chamfer"] > 0 and P["mount"] != "tabs" else s
        except Exception:
            pass
        return s.val()

    @cached_property
    def feet_xy(self):
        h = self.board.holes
        xs = sorted({round(x, 3) for x, _ in h})
        ys = sorted({round(y, 3) for _, y in h})
        # diagonally inward from each board hole, clear of the insert pocket
        return [(xs[0] + 8, ys[0] + 8), (xs[-1] - 8, ys[0] + 8),
                (xs[0] + 8, ys[-1] - 8), (xs[-1] - 8, ys[-1] - 8)]

    @cached_property
    def din_xy(self):
        bx = self.board.W / 2
        by = self.board.H / 2
        p = self.P["din_hole_pitch"] / 2
        return [(bx - p, by), (bx + p, by)]

    def _support_ribs(self):
        P, b = self.P, self.board
        tht = b.tht_pads_world()
        out = cq.Workplane("XY")
        for y0, y1 in ((0.4, 0.4 + P["rib_land"]), (b.H - 0.4 - P["rib_land"], b.H - 0.4)):
            blocked = []
            for ref, x, y in tht:
                if y0 - 1.6 < y < y1 + 1.6:
                    blocked.append((x - 1.6, x + 1.6))
            for (hx, hy) in b.holes:
                blocked.append((hx - P["boss_d"] / 2 - 0.5, hx + P["boss_d"] / 2 + 0.5))
            segs, x = [], 1.5
            for bx0, bx1 in sorted(blocked) + [(b.W - 1.5, b.W + 10)]:
                if bx0 - x >= 4.0:
                    segs.append((x, bx0))
                x = max(x, bx1)
            for sx0, sx1 in segs:
                out = out.union(box(sx0, sx1, y0, y1, P["floor_t"] - 0.01, self.zb))
        return out

    def _floor_vents(self):
        b = self.board
        out = cq.Workplane("XY")
        rows = (b.H * 0.25, b.H * 0.75)
        x = b.W * 0.25
        while x <= b.W * 0.75 + 0.01:
            for yc in rows:
                out = out.union(cq.Workplane("XY").slot2D(12.0, 2.2, 90).extrude(10)
                                .translate((x, yc, -5)))
            x += 5.0
        return out

    def _wall_vents(self):
        P = self.P
        out = cq.Workplane("XY")
        z0, z1 = self.zt + 8.0, self.z_top - 4.0
        h = z1 - z0
        qy = None
        if P["qwiic_slot"] and boardmod.QWIIC in self.top_bbs:
            bb = self.top_bbs[boardmod.QWIIC]
            qy = (bb.ymin + bb.ymax) / 2
        y = 14.0
        while y <= self.board.H - 14.0 + 0.01:
            for side, xw in (("L", self.outer_x0), ("R", self.inner_x1)):
                if side == "R" and qy is not None and abs(y - qy) < 8:
                    continue
                out = out.union(cq.Workplane("YZ").slot2D(h, 2.0, 90).extrude(P["wall_t"] + 2)
                                .translate((xw - 1, y, (z0 + z1) / 2)))
            y += 5.0
        return out

    def _qwiic_slot(self):
        bb = self.top_bbs[boardmod.QWIIC]
        yc = (bb.ymin + bb.ymax) / 2
        zc = self.zt + 1.6
        pl = cq.Plane(origin=(self.inner_x1, yc, zc), xDir=(0, 1, 0), normal=(1, 0, 0))
        return rrect_through(pl, 8.0, 4.8, 1.0, self.P["wall_t"] + 2)

    def _tabs(self):
        P = self.P
        out = cq.Workplane("XY")
        for sgn, xw in ((-1, self.outer_x0), (1, self.outer_x1)):
            xa = xw + sgn * P["tab_len"]
            x0, x1 = min(xw, xa), max(xw, xa)
            t = box(x0 - (1 if sgn > 0 else 0), x1 + (1 if sgn < 0 else 0),
                    self.cy - P["tab_w"] / 2, self.cy + P["tab_w"] / 2, 0, P["tab_t"])
            t = t.edges("|Z").fillet(3.0)
            xs = xw + sgn * (P["tab_len"] / 2 + 0.5)
            slot = cq.Workplane("XY").slot2D(P["tab_slot_l"] + P["tab_slot_d"], P["tab_slot_d"], 0) \
                .extrude(P["tab_t"] + 2).translate((xs, self.cy, -1))
            t = t.cut(slot)
            # 45 deg gussets
            for yg in (self.cy - P["tab_w"] / 2 + 1.5, self.cy + P["tab_w"] / 2 - 3.0):
                g = (cq.Workplane("XZ", origin=(0, yg + 1.5, 0))
                     .polyline([(xw, P["tab_t"]), (xw + sgn * 5.0, P["tab_t"]), (xw, P["tab_t"] + 5.0)])
                     .close().extrude(1.5))
                t = t.union(g)
            out = out.union(t)
        return out

    # ==================================================================
    # PANELS
    # ==================================================================
    def _panel_blank(self, front: bool):
        P = self.P
        y0, y1 = (self.y_po_f, self.y_pi_f) if front else (self.y_pi_r, self.y_po_r)
        s = box(self.panel_x0, self.panel_x1, y0, y1, self.panel_z0, self.panel_z1)
        s = s.edges("|Y").fillet(0.6)
        return s

    def _panel_labels(self, conns, front: bool, windows):
        """Return (cut solids, inlay solids) for the engraved labels."""
        P = self.P
        cuts = []
        yface = self.y_po_f if front else self.y_po_r
        mk = plane_front if front else plane_rear
        zref = max(c["z1"] for c in conns)      # one common baseline per panel
        for c in conns:
            zl = zref + 1.0 + P["pin_label_h"] + 1.1 + P["label_h"] / 2
            cuts.append(text_solid(c["label"], P["label_h"], P["engrave"], mk(c["xc"], zl, yface)))
            zp = zref + 0.9 + P["pin_label_h"] / 2
            for px, t in zip(c["pin_x"], c["pins"]):
                cuts.append(text_solid(t, P["pin_label_h"], P["engrave"], mk(px, zp, yface)))
        # separator ticks between neighbouring connectors
        cs = sorted(conns, key=lambda c: c["xc"])
        for a, bnext in zip(cs, cs[1:]):
            if bnext["x0"] - a["x1"] > 8.0:     # far apart: the gap itself separates the groups
                continue
            xm = (a["x1"] + bnext["x0"]) / 2
            z0 = zref + 0.8
            z1 = z0 + P["pin_label_h"] + 1.0 + P["label_h"] + 0.6
            dy = P["engrave"]
            ys = (yface, yface + dy) if front else (yface - dy, yface)
            cuts.append(box(xm - 0.3, xm + 0.3, ys[0], ys[1], z0, z1))
        return cuts

    def _engrave(self, solid, cuts):
        for c in cuts:
            solid = solid.cut(c)
        return solid

    @cached_property
    def _front_label_cuts(self):
        return self._panel_labels(self.front_conn, True, self.front_windows)

    @cached_property
    def _rear_label_cuts(self):
        return self._panel_labels(self.rear_conn, False, self.rear_windows)

    @cached_property
    def front_panel(self):
        P = self.P
        s = self._panel_blank(True)
        for x0, x1, conns in self.front_windows:
            z0 = min(c["z0"] for c in conns)
            z1 = max(c["z1"] for c in conns)
            s = s.cut(rrect_through(cq.Plane(origin=((x0 + x1) / 2, self.y_po_f, (z0 + z1) / 2),
                                             xDir=(1, 0, 0), normal=(0, -1, 0)),
                                    x1 - x0, z1 - z0, P["cut_r"], P["panel_t"] + 2))
        if P["shelf"]:
            s = s.union(self._shelf())
        s = self._engrave(s, self._front_label_cuts)
        return s.val()

    def _shelf(self):
        P = self.P
        xs0 = min(c["x0"] for c in self.front_conn) - 3.0
        xs1 = max(c["x1"] for c in self.front_conn) + 3.0
        ztop = min(c["z0"] for c in self.front_conn)
        y0 = self.y_po_f - P["shelf_depth"]
        sh = box(xs0, xs1, y0, self.y_po_f + 0.01, ztop - P["shelf_t"], ztop)
        sh = sh.edges("|Z and <Y").fillet(2.0)
        # zip tie slot pairs, one pair per connector, behind the plug ends
        ys = -P["plug_len"] - 4.0
        ys = max(ys, y0 + 3.0)
        cs = sorted(self.front_conn, key=lambda c: c["xc"])
        for i, c in enumerate(cs):
            pitch = min([abs(c["xc"] - o["xc"]) for o in cs if o is not c] or [20])
            off = min(4.0, (pitch - P["ziptie_t"] - 1.6) / 2)
            for sx in (c["xc"] - off, c["xc"] + off):
                sh = sh.cut(box(sx - P["ziptie_t"] / 2, sx + P["ziptie_t"] / 2,
                                ys - P["ziptie_w"] / 2, ys + P["ziptie_w"] / 2,
                                ztop - P["shelf_t"] - 1, ztop + 1))
        self.shelf_tie_y = ys
        # gussets at both ends, on top of the shelf (outside the plug zone)
        for gx in (xs0, xs1 - 3.0):
            g = (cq.Workplane("YZ", origin=(gx, 0, 0))
                 .polyline([(self.y_po_f + 0.01, ztop - 0.01), (self.y_po_f - 12.0, ztop - 0.01),
                            (self.y_po_f + 0.01, ztop + 8.0)]).close().extrude(3.0))
            sh = sh.union(g)
        return sh

    @cached_property
    def rear_panel(self):
        P = self.P
        s = self._panel_blank(False)
        for x0, x1, conns in self.rear_windows:
            for c in conns:   # each connector its own outline, merged if touching
                r = 2.5 if c["kind"] == "usb" else P["cut_r"]
                w = c["x1"] - c["x0"]
                h = c["z1"] - c["z0"]
                s = s.cut(rrect_through(cq.Plane(origin=(c["xc"], self.y_po_r, (c["z0"] + c["z1"]) / 2),
                                                 xDir=(-1, 0, 0), normal=(0, 1, 0)),
                                        w, h, r, P["panel_t"] + 2))
            if len(conns) > 1:   # remove slivers between merged cutouts
                cs = sorted(conns, key=lambda c: c["x0"])
                for a, bnext in zip(cs, cs[1:]):
                    zz0 = max(a["z0"], bnext["z0"])
                    zz1 = min(a["z1"], bnext["z1"])
                    s = s.cut(box(a["x1"] - 1.0, bnext["x0"] + 1.0, self.y_pi_r - 1, self.y_po_r + 1, zz0, zz1))
        s = self._engrave(s, self._rear_label_cuts)
        return s.val()

    # ==================================================================
    # LID
    # ==================================================================
    @cached_property
    def lid_layout(self):
        """Positions of everything on the lid, world XY."""
        P, b = self.P, self.board
        L = {}
        L["leds"] = []
        for ref, lab in boardmod.LEDS:
            if ref in b.fp:
                bb = self.top_bbs[ref]
                L["leds"].append(dict(ref=ref, label=lab, x=(bb.xmin + bb.xmax) / 2,
                                      y=(bb.ymin + bb.ymax) / 2, ztop=bb.zmax))
        if len(L["leds"]) >= 2:
            pts = sorted(((l["x"], l["y"]) for l in L["leds"]))
            pitch = min(math.dist(p, q) for i, p in enumerate(pts) for q in pts[i + 1:])
        else:
            pitch = 10
        L["led_pitch"] = pitch
        # 3 mm pipes need >= 4 mm pitch (0.9 mm web between bores), else 2 mm
        L["lp_d"] = P["lp_d"] if pitch >= P["lp_d"] + 1.0 - 0.01 else 2.0
        sw = boardmod.ACK_SWITCH
        bb = self.top_bbs[sw]
        L["ack"] = dict(x=(bb.xmin + bb.xmax) / 2, y=(bb.ymin + bb.ymax) / 2, ztop=bb.zmax)
        L["pinholes"] = []
        if P["pinholes"]:
            for ref, lab in (("SW1", "RST"), ("SW2", "BOOT")):
                if ref in self.top_bbs:
                    bb = self.top_bbs[ref]
                    L["pinholes"].append(dict(ref=ref, label=lab, x=(bb.xmin + bb.xmax) / 2,
                                              y=(bb.ymin + bb.ymax) / 2, ztop=bb.zmax))
        if P["buzzer_grille"] and "BZ1" in self.top_bbs:
            bb = self.top_bbs["BZ1"]
            L["buzzer"] = dict(x=(bb.xmin + bb.xmax) / 2, y=(bb.ymin + bb.ymax) / 2)
        dx, dy = P["disp_center"]
        L["disp"] = dict(x=dx, y=dy)
        return L

    def _lid_text_items(self):
        """(text, size, x, y, halign) for every lid label, world XY."""
        P, L = self.P, self.lid_layout
        items = []
        lpd = L["lp_d"]
        h = min(P["lid_label_h"], L["led_pitch"] * 0.72)
        for l in L["leds"]:
            items.append((l["label"], h, l["x"] + lpd / 2 + 1.6, l["y"], "left"))
        a = L["ack"]
        items.append(("ACK", P["lid_label_h"], a["x"] + P["plunger_cap_d"] / 2 + 1.6, a["y"], "left"))
        for ph in L["pinholes"]:
            items.append((ph["label"], P["lid_label_h"] * 0.85, ph["x"] + P["pinhole_tube_od"] / 2 + 0.8,
                          ph["y"], "left"))
        if P["title"]:
            items.append((P["title"], 4.5, self.board.W * 0.72, self.board.H * 0.92 + 1.5, "center"))
        return items

    @cached_property
    def _lid_label_cuts(self):
        P = self.P
        out = []
        for txt, h, x, y, ha in self._lid_text_items():
            out.append(text_solid(txt, h, P["lid_engrave"], plane_top(x, y, self.z_lid), halign=ha))
        return out

    @cached_property
    def disp_geom(self):
        P = self.P
        x, y = P["disp_center"]
        lw, lh, lt = P["disp_lcm"]
        aw, ah = P["disp_active"]
        g = dict(x=x, y=y)
        g["lcm"] = (x - lw / 2, x + lw / 2, y - lh / 2, y + lh / 2)
        g["lcm_z"] = (self.z_top + P["disp_recess"] - lt, self.z_top + P["disp_recess"])
        ax = x + P["disp_active_off"]
        m = P["disp_window_margin"]
        g["window"] = (ax - aw / 2 - m, ax + aw / 2 + m, y - ah / 2 - m, y + ah / 2 + m)
        g["active"] = (ax - aw / 2, ax + aw / 2, y - ah / 2, y + ah / 2)
        pw, ph, pt = P["disp_pcb"]
        g["pcb"] = (x - pw / 2, x + pw / 2, y - ph / 2, y + ph / 2)
        g["pcb_z"] = (g["lcm_z"][0] - pt, g["lcm_z"][0])
        hx, hy = P["disp_holes"]
        g["holes"] = [(x + sx * hx / 2, y + sy * hy / 2) for sx in (-1, 1) for sy in (-1, 1)]
        return g

    @cached_property
    def lid(self):
        P, L = self.P, self.lid_layout
        zt, zl = self.z_top, self.z_lid
        s = box(self.outer_x0, self.outer_x1, self.y_front, self.y_rear, zt, zl)
        s = s.edges("|Z").fillet(P["corner_r"]).faces(">Z").edges().fillet(1.0)
        c = P["clr"]
        # locating ribs inside the side walls
        y0 = self.y_pi_f + c + P["rib_t"] + c
        y1 = self.y_pi_r - c - P["rib_t"] - c
        for xa, xb in ((self.inner_x0 + c, self.inner_x0 + c + P["lid_rib_t"]),
                       (self.inner_x1 - c - P["lid_rib_t"], self.inner_x1 - c)):
            s = s.union(box(xa, xb, y0, y1, zt - P["lid_rib_h"], zt + 0.01))
        # panel keepers behind the panel tops
        for ya, yb in ((self.y_pi_f + c, self.y_pi_f + c + P["lid_rib_t"]),
                       (self.y_pi_r - c - P["lid_rib_t"], self.y_pi_r - c)):
            s = s.union(box(self.inner_x0 + P["rib_w"] + c, self.inner_x1 - P["rib_w"] - c,
                            ya, yb, zt - P["lid_rib_h"], zt + 0.01))
        # light pipe block
        lpd = L["lp_d"]
        if L["leds"]:
            xs = [l["x"] for l in L["leds"]]
            ys = [l["y"] for l in L["leds"]]
            m = lpd / 2 + P["lp_wall"]
            zbot = max(l["ztop"] for l in L["leds"]) + P["lp_block_gap"]
            blk = box(min(xs) - m, max(xs) + m, min(ys) - m, max(ys) + m, zbot, zt + 0.01)
            blk = blk.edges("|Z").fillet(min(m - 0.1, 2.0))
            s = s.union(blk)
        # plunger guide tube
        a = L["ack"]
        tid = P["plunger_flange_d"] + 2 * c
        s = s.union(cyl(tid + 3.2, zt - P["plunger_tube_l"], zt + 0.01, a["x"], a["y"]))
        # pinhole guide tubes
        for ph in L["pinholes"]:
            s = s.union(cyl(P["pinhole_tube_od"], ph["ztop"] + 1.0, zt + 0.01, ph["x"], ph["y"]))
        # display bosses
        g = self.disp_geom
        bz = g["pcb_z"][1]
        for hx, hy in g["holes"]:
            s = s.union(cyl(P["disp_boss_d"], bz, zt + 0.01, hx, hy))
        # ---- cuts ----
        for (x, y) in self.board.holes:
            s = s.cut(cyl(3.4, zt - 5, zl + 1, x, y))
        # display window with 45 deg bezel chamfer on top, LCM recess below
        wx0, wx1, wy0, wy1 = g["window"]
        s = s.cut(box(wx0, wx1, wy0, wy1, zt - 1, zl + 1))
        bz_ = P["disp_bezel"]
        bevel = (cq.Workplane("XY").workplane(offset=zl - bz_)
                 .center((wx0 + wx1) / 2, (wy0 + wy1) / 2).rect(wx1 - wx0, wy1 - wy0)
                 .workplane(offset=bz_ + 0.01).rect(wx1 - wx0 + 2 * bz_ + 0.02, wy1 - wy0 + 2 * bz_ + 0.02)
                 .loft())
        s = s.cut(bevel)
        lx0, lx1, ly0, ly1 = g["lcm"]
        s = s.cut(box(lx0 - c, lx1 + c, ly0 - c, ly1 + c, zt - 5, zt + P["disp_recess"]))
        for hx, hy in g["holes"]:
            s = s.cut(cyl(P["disp_pilot_d"], bz - 1, zt + P["disp_recess"] + 1.6, hx, hy))
        # light pipe holes
        for l in L["leds"]:
            s = s.cut(cyl(lpd + 2 * P["lp_hole_clr"], zt - 40, zl + 1, l["x"], l["y"]))
        # plunger hole and 45 deg seat
        cap = P["plunger_cap_d"] + 2 * c
        s = s.cut(cyl(cap, zt - 1, zl + 1, a["x"], a["y"]))
        seat = cq.Workplane("XY").add(cq.Solid.makeCone(tid / 2, cap / 2, (tid - cap) / 2,
                                                         cq.Vector(a["x"], a["y"], zt)))
        s = s.cut(seat).cut(cyl(tid, zt - P["plunger_tube_l"] - 1, zt + 0.001, a["x"], a["y"]))
        for ph in L["pinholes"]:
            s = s.cut(cyl(P["pinhole_d"], ph["ztop"], zl + 1, ph["x"], ph["y"]))
        if "buzzer" in L:
            bx, by = L["buzzer"]["x"], L["buzzer"]["y"]
            for i in range(-2, 3):
                for j in range(-2, 3):
                    hx = bx + (i + (0.5 if j % 2 else 0)) * 2.6
                    hy = by + j * 2.25
                    if math.hypot(hx - bx, hy - by) <= 3.9:
                        s = s.cut(cyl(P["grille_hole_d"], zt - 1, zl + 1, hx, hy))
        for cut in self._lid_label_cuts:
            s = s.cut(cut)
        return s.val()

    # ==================================================================
    # PLUNGER (printed, contrasting colour)
    # ==================================================================
    @cached_property
    def plunger(self):
        P, a = self.P, self.lid_layout["ack"]
        zt, zl = self.z_top, self.z_lid
        sg = P["plunger_seat_gap"]
        cd, fd, sd = P["plunger_cap_d"], P["plunger_flange_d"], P["plunger_stem_d"]
        cone_h = (fd - cd) / 2
        z_cone0 = zt - sg
        z_fl0 = z_cone0 - 3.0
        z_sw = a["ztop"]
        cap = cyl(cd, z_cone0 + cone_h - 0.01, zl + P["plunger_protrude"], a["x"], a["y"])
        cap = cap.faces(">Z").edges().chamfer(0.5)
        cone = cq.Workplane("XY").add(cq.Solid.makeCone(fd / 2, cd / 2, cone_h, cq.Vector(a["x"], a["y"], z_cone0)))
        fl = cyl(fd, z_fl0, z_cone0 + 0.01, a["x"], a["y"])
        stem = cyl(sd, z_sw, z_fl0 + 0.01, a["x"], a["y"]).faces("<Z").edges().fillet(0.5)
        return cap.union(cone).union(fl).union(stem).val()

    # ==================================================================
    # DIN rail clip (mount = "din"), TS35 x 7.5
    # ==================================================================
    @cached_property
    def din_clip(self):
        """Clip in its own frame: X along the rail, u across (Y), v away from
        the enclosure floor (-Z). Assembled under the base by the caller."""
        L, W = 45.0, 50.0
        t = 6.0
        s = box(-L / 2, L / 2, -W / 2, W / 2, 0, t)
        fl = 1.0          # rail flange thickness
        c = 0.2
        # fixed hook (u > 17.5)
        s = s.union(box(-L / 2, L / 2, 17.5 + c, 17.5 + c + 3.0, t - 0.01, t + fl + c + 1.8))
        s = s.union(box(-L / 2, L / 2, 16.0, 17.5 + c + 0.01, t + fl + c, t + fl + c + 1.8))
        # latch tongue (u < -17.5), flexes in u, free end at -X
        slot_u = (-17.6, -16.8)
        s = s.cut(box(-L / 2 - 1, L / 2 - 8.0, slot_u[0], slot_u[1], -1, t + 1))
        s = s.cut(box(-L / 2 - 1, L / 2 - 8.0, -W / 2 - 1, -21.0, -1, t + 1))   # thin the tongue
        hook = box(-L / 2, L / 2 - 14.0, -19.7, slot_u[0] + 0.01, t - 0.01, t + fl + c + 1.8)
        lip = box(-L / 2, L / 2 - 14.0, -17.61, -16.0, t + fl + c, t + fl + c + 1.8)
        s = s.union(hook).union(lip)
        # pull tab at the free end
        s = s.union(box(-L / 2, -L / 2 + 6.0, -27.0, -20.99, 0, 3.0))
        # lead in chamfers on the lips
        # insert pockets for the screws from inside the base
        for x in (-self.P["din_hole_pitch"] / 2, self.P["din_hole_pitch"] / 2):
            s = s.cut(cyl(4.0, -1, 5.2, x, 4.0))
        return s.val()

    # ==================================================================
    # PURCHASED / REFERENCE PARTS (assembly and checks)
    # ==================================================================
    @cached_property
    def standoffs(self):
        P = self.P
        out = []
        for (x, y) in self.board.holes:
            hexs = (cq.Workplane("XY").polygon(6, 5.5 / math.cos(math.pi / 6))
                    .extrude(P["clear_h"]).translate((x, y, self.zt)))
            hexs = hexs.cut(cyl(3.0, self.z_top - 6, self.z_top + 1, x, y))
            thread = cyl(2.9, self.zt - 6.0, self.zt + 0.01, x, y)
            out.append(hexs.union(thread).val())
        return out

    @cached_property
    def inserts(self):
        P = self.P
        out = []
        for (x, y) in self.board.holes:
            t = cyl(P["insert_hole_d"], self.zb - 5.9, self.zb - 0.2, x, y).cut(
                cyl(3.0, self.zb - 7, self.zb, x, y))
            out.append(t.val())
        return out

    @cached_property
    def lid_screws(self):
        out = []
        for (x, y) in self.board.holes:
            h = cyl(5.7, self.z_lid, self.z_lid + 1.65, x, y).faces(">Z").edges().fillet(0.8)
            h = h.cut(cq.Workplane("XY").polygon(6, 2.0 / math.cos(math.pi / 6)).extrude(2)
                      .translate((x, y, self.z_lid + 0.8)))
            sh = cyl(2.5, self.z_lid - 8.0, self.z_lid + 0.01, x, y)
            out.append(h.union(sh).val())
        return out

    @cached_property
    def feet(self):
        P = self.P
        return [cyl(P["foot_d"], P["foot_recess"] - P["foot_h"], P["foot_recess"], x, y)
                .edges("<Z").fillet(1.0).val() for x, y in self.feet_xy] if P["feet"] else []

    @cached_property
    def light_pipes(self):
        P, L = self.P, self.lid_layout
        lpd = L["lp_d"]
        return [cyl(lpd, l["ztop"] + P["lp_gap"], self.z_lid, l["x"], l["y"]).val() for l in L["leds"]]

    @cached_property
    def display_module(self):
        """Reference model of the assumed 2.0 in module (not printed)."""
        P, g = self.P, self.disp_geom
        out = {}
        x0, x1, y0, y1 = g["pcb"]
        pz0, pz1 = g["pcb_z"]
        pcb = box(x0, x1, y0, y1, pz0, pz1)
        for hx, hy in g["holes"]:
            pcb = pcb.cut(cyl(2.2, pz0 - 1, pz1 + 1, hx, hy))
        out["display_pcb"] = pcb.val()
        lx0, lx1, ly0, ly1 = g["lcm"]
        lz0, lz1 = g["lcm_z"]
        out["display_lcm"] = box(lx0, lx1, ly0, ly1, lz0, lz1 - 0.15).val()
        ax0, ax1, ay0, ay1 = g["active"]
        out["display_glass"] = box(lx0, lx1, ly0, ly1, lz1 - 0.15, lz1).val()
        # right angle 1x8 header at the +X end, pins toward +X, with a jumper housing
        hx = x1 - 2.0
        out["display_conn"] = box(hx - 1.0, hx + 13.0, g["y"] - 10.2, g["y"] + 10.2, pz0 - 2.6, pz0).val()
        out["display_parts"] = box(x0 + 6, x0 + 30, y0 + 6, y1 - 6, pz0 - 1.5, pz0 + 0.01).val()
        return out

    @cached_property
    def j6_jumper(self):
        """Female jumper housing on the display header J6 (assumed 14 mm)."""
        bb = self.top_bbs.get(boardmod.DISPLAY_HEADER)
        if bb is None:
            return None
        return box(bb.xmin, bb.xmax, bb.ymin, bb.ymax, self.zt + 2.55, self.zt + 2.55 + 14.0).val()

    @cached_property
    def plugs(self):
        """Mated cable plugs and the USB-C cable plug (envelopes, assumptions)."""
        P, b = self.P, self.board
        out = {}
        for c in self.front_conn:
            bb = self.top_bbs[c["ref"]]
            out[f"plug_{c['ref']}"] = self._mc_plug(bb.xmin, bb.xmax, bb.ymin, -1, P["plug_len"], P["plug_h"], c["pin_x"])
        for c in self.rear_conn:
            bb = self.top_bbs[c["ref"]]
            if c["kind"] == "usb":
                w, h = P["usb_overmold"]
                zc = (bb.zmin + bb.zmax) / 2
                om = (cq.Workplane("XZ", origin=(0, bb.ymax, 0)).center(c["xc"], zc)
                      .rect(w, h).extrude(-22.0).edges("|Y").fillet(h / 2 - 0.3))
                cable = cq.Workplane("XZ", origin=(0, bb.ymax + 22.0, 0)).center(c["xc"], zc).circle(2.0).extrude(-8)
                out[f"plug_{c['ref']}"] = om.union(cable).val()
            elif c["kind"] == "mstb":
                out[f"plug_{c['ref']}"] = self._mc_plug(bb.xmin, bb.xmax, bb.ymax, 1, P["mstb_plug_len"], P["mstb_plug_h"], c["pin_x"])
            else:
                out[f"plug_{c['ref']}"] = self._mc_plug(bb.xmin, bb.xmax, bb.ymax, 1, P["plug_len"], P["plug_h"], c["pin_x"])
        return out

    def _mc_plug(self, x0, x1, yface, sgn, length, h, pin_x):
        P = self.P
        z0 = self.zt + P["plug_z0"]
        zb_top = self.zt + h - 1.6
        ya, yb = sorted((yface, yface + sgn * length))
        body = box(x0, x1, ya, yb, z0, zb_top)
        # screw heads on top, wire entries on the far face
        ys = yface + sgn * length * 0.55
        for px in pin_x:
            body = body.union(cyl(2.6, zb_top - 0.01, self.zt + h, px, ys))
            body = body.cut(box(px - 0.9, px + 0.9, (yb - 0.01 if sgn > 0 else ya - 1), (yb + 1 if sgn > 0 else ya + 3),
                                z0 + 1.5, z0 + 4.0))
        return body.val()

    # ==================================================================
    # SENSOR MOUNTS (separate printed parts, own local frames)
    # ==================================================================
    @cached_property
    def pressure_bracket(self):
        """Bracket for a generic board mount ratiometric pressure sensor on a
        small breakout (ASSUMED 25.4 x 20.3 mm, M2.5 holes 20.3 x 15.2), port
        normal to the breakout. Port axis along -Y at height 26 mm.
        The syringe tube is held by a C clip in line with the port."""
        bw, bd, bt = 56.0, 34.0, 4.0
        s = box(-bw / 2, bw / 2, -bd / 2, bd / 2, 0, bt).edges("|Z").fillet(4.0)
        # bench screw slots (M4) or adhesive pads
        for sx in (-21.0, 21.0):
            s = s.cut(cq.Workplane("XY").slot2D(9.0, 4.5, 90).extrude(bt + 2).translate((sx, 0, -1)))
        # upright plate at the rear edge
        uw, ut, uh = 36.0, 4.0, 42.0
        yu = bd / 2 - ut
        up = box(-uw / 2, uw / 2, yu, yu + ut, bt - 0.01, uh).edges("|Y and >Z").fillet(4.0)
        s = s.union(up)
        # gussets
        for gx in (-uw / 2, uw / 2 - 3.0):
            g = (cq.Workplane("YZ", origin=(gx, 0, 0))
                 .polyline([(yu + 0.01, bt - 0.01), (yu - 12.0, bt - 0.01), (yu + 0.01, bt + 16.0)])
                 .close().extrude(3.0))
            s = s.union(g)
        # breakout standoffs (front face of the upright), port at z = 26
        zc = 26.0
        hx, hz = 20.3 / 2, 15.2 / 2
        for sx in (-hx, hx):
            for sz in (-hz, hz):
                st = (cq.Workplane("XZ", origin=(0, yu + 0.01, 0)).center(sx, zc + sz)
                      .circle(3.0).extrude(4.0))
                s = s.union(st)
                s = s.cut(cq.Workplane("XZ", origin=(0, yu + 3.0, 0)).center(sx, zc + sz)
                          .circle(1.1).extrude(7.0))
        # clearance pocket behind the breakout for its THT pins
        s = s.cut(box(-8.0, 8.0, yu - 0.01, yu + 1.6, zc - 5.0, zc + 5.0))
        # tube clip on a post, 22 mm in front of the port
        yc = -bd / 2 + 4.0              # near the front edge of the base plate
        tube_od = 6.0
        rid = tube_od / 2 - 0.2          # slight squeeze on 6 mm OD silicone tube
        post = box(-3.0, 3.0, yc - 3.0, yc + 3.0, bt - 0.01, zc - rid - 0.5)
        ring = (cq.Workplane("XZ", origin=(0, yc + 3.0, 0)).center(0, zc).circle(rid + 2.0).extrude(6.0))
        ring = ring.cut(cq.Workplane("XZ", origin=(0, yc + 4.0, 0)).center(0, zc).circle(rid).extrude(8.0))
        ring = ring.cut(box(-2.1, 2.1, yc - 4, yc + 4, zc + rid * 0.55, zc + rid + 3))   # snap opening
        s = s.union(post).union(ring)
        # cable tie anchor for the sensor cable (EXC SIG GND) on the base plate
        for sx in (-6.0, 6.0):
            s = s.cut(box(sx - 0.8, sx + 0.8, yu - 9.0 - 1.3, yu - 9.0 + 1.3, -1, bt + 1))
        s = s.cut(text_solid("PRESSURE", 3.2, 0.5, plane_top(0, -bd / 2 + 11.0, bt)))
        return s.val()

    @cached_property
    def tc_clamp(self):
        """Thermocouple clamp and strain relief: base + cap, M3 screw and nut.
        Channel for a 3 mm sheathed probe or a flat duplex TC wire, serpentine
        strain relief posts and a zip tie anchor for the extension cable."""
        L, W, hb, hc = 40.0, 20.0, 6.0, 5.0
        ch = 3.2      # channel diameter
        base = box(-L / 2, L / 2, -W / 2, W / 2, 0, hb).edges("|Z").fillet(3.0)
        base = base.cut(cq.Workplane("YZ", origin=(-L / 2 - 1, 0, 0)).center(0, hb).circle(ch / 2).extrude(L + 2))
        for sx in (-13.0, 13.0):
            base = base.cut(cyl(3.4, -1, hb + 1, sx, 0))
            base = base.cut(cq.Workplane("XY").polygon(6, 5.7 / math.cos(math.pi / 6)).extrude(2.6)
                            .translate((sx, 0, -0.01)))     # M3 nut trap from below
        # strain relief tail with alternating posts
        tail = box(L / 2 - 0.01, L / 2 + 30.0, -W / 2, W / 2, 0, 3.0).edges("|Z and >X").fillet(3.0)
        for i, (px, py) in enumerate(((L / 2 + 7, 3.0), (L / 2 + 15, -3.0), (L / 2 + 23, 3.0))):
            tail = tail.union(cyl(4.0, 2.99, 9.0, px, py))
        for py in (-6.5, 6.5):
            tail = tail.cut(box(L / 2 + 26.0, L / 2 + 27.6, py - 1.3, py + 1.3, -1, 4))
        base = base.union(tail)
        # mounting ear with a 4.5 mm hole
        ear = box(-L / 2 - 12.0, -L / 2 + 0.01, -7.0, 7.0, 0, 3.0).edges("|Z and <X").fillet(5.0)
        ear = ear.cut(cyl(4.5, -1, 4, -L / 2 - 6.0, 0))
        base = base.union(ear)
        cap = box(-L / 2, L / 2, -W / 2, W / 2, 0, hc).edges("|Z").fillet(3.0)
        cap = cap.cut(cq.Workplane("YZ", origin=(-L / 2 - 1, 0, 0)).circle(ch / 2).extrude(L + 2))
        for sx in (-13.0, 13.0):
            cap = cap.cut(cyl(3.4, -1, hc + 1, sx, 0))
            cap = cap.cut(cyl(6.2, hc - 1.0, hc + 1, sx, 0))
        cap = cap.cut(text_solid("TC", 4.0, 0.5, plane_top(0, 0, hc)))
        return dict(tc_clamp_base=base.val(), tc_clamp_cap=cap.val())

    @cached_property
    def pot_box(self):
        """Box for the two simulated analog input potentiometers (ASSUMED
        16 mm panel pots, M7 bushing, anti rotation tab at 7.8 mm)."""
        Lx, Ly, H, wt, ft = 76.0, 44.0, 30.0, 2.4, 2.0
        lid_t = 2.5
        r = 4.0
        base = box(-Lx / 2, Lx / 2, -Ly / 2, Ly / 2, 0, H - lid_t).edges("|Z").fillet(r)
        base = base.cut(box(-Lx / 2 + wt, Lx / 2 - wt, -Ly / 2 + wt, Ly / 2 - wt, ft, H)
                        .edges("|Z").fillet(r - wt))
        posts = [(sx * (Lx / 2 - 5.2), sy * (Ly / 2 - 5.2)) for sx in (-1, 1) for sy in (-1, 1)]
        for px, py in posts:
            base = base.union(cyl(7.0, ft - 0.01, H - lid_t, px, py))
            base = base.cut(cyl(4.0, H - lid_t - 6.2, H, px, py))
        # cable exits on the rear wall, two 3 core cables, plus a tie bar inside
        for cx in (-12.0, 12.0):
            base = base.cut(cq.Workplane("XZ", origin=(0, Ly / 2 + 1, 0)).center(cx, 9.0).circle(2.6).extrude(wt + 2))
            bar = box(cx - 5.0, cx + 5.0, Ly / 2 - wt - 9.0, Ly / 2 - wt - 6.0, ft - 0.01, ft + 5.0)
            bar = bar.cut(box(cx - 3.0, cx + 3.0, Ly / 2 - wt - 10.0, Ly / 2 - wt - 5.0, ft + 0.01, ft + 3.0))
            base = base.union(bar)
        for fx in (-Lx / 2 + 9, Lx / 2 - 9):
            for fy in (-Ly / 2 + 9, Ly / 2 - 9):
                base = base.cut(cyl(10.6, -1, 0.8, fx, fy))
        lid = box(-Lx / 2, Lx / 2, -Ly / 2, Ly / 2, H - lid_t, H).edges("|Z").fillet(r)
        lid = lid.faces(">Z").edges().fillet(1.0)
        lid = lid.union(box(-Lx / 2 + wt + 0.2, Lx / 2 - wt - 0.2, -Ly / 2 + wt + 0.2, Ly / 2 - wt - 0.2,
                            H - lid_t - 1.5, H - lid_t + 0.01).edges("|Z").fillet(1.5)
                        .cut(box(-Lx / 2 + wt + 1.4, Lx / 2 - wt - 1.4, -Ly / 2 + wt + 1.4, Ly / 2 - wt - 1.4,
                                 H - lid_t - 2, H - lid_t + 0.02)))
        for px, py in posts:
            lid = lid.cut(cyl(3.4, H - 5, H + 1, px, py))
            lid = lid.cut(box(px - 4.0, px + 4.0, py - 4.0, py + 4.0, H - lid_t - 2, H - lid_t + 0.02)
                          .intersect(cyl(7.6, H - lid_t - 2, H - lid_t + 0.02, px, py)))
        for i, cx in enumerate((-17.0, 17.0)):
            lid = lid.cut(cyl(7.4, H - 5, H + 1, cx, -2.0))
            lid = lid.cut(cyl(3.2, H - 5, H + 1, cx + 7.8, -2.0))
            for k in range(11):
                a = math.radians(225 - k * 27)
                r0, r1 = 11.0, 13.0 if k % 5 else 14.0
                ln = (cq.Workplane("XY").rect(r1 - r0, 0.6).extrude(0.6)
                      .translate(((r0 + r1) / 2, 0, -0.6))
                      .rotate((0, 0, 0), (0, 0, 1), math.degrees(a))
                      .translate((cx, -2.0, H)))
                lid = lid.cut(ln)
            lid = lid.cut(text_solid(f"POT {i + 1}", 3.2, 0.5, plane_top(cx, 15.0, H)))
        lid = lid.cut(text_solid("REMS AIN SIM", 2.6, 0.5, plane_top(0, -17.5, H)))
        return dict(pot_box=base.val(), pot_box_lid=lid.val())

    @cached_property
    def accessory_refs(self):
        """Reference (not printed) parts shown with the sensor mounts:
        breakout + sensor + syringe tube, thermocouple probe, pot knobs.
        Each in the frame of its printed part."""
        yu = 34.0 / 2 - 4.0
        zc = 26.0
        yp = yu - 4.0
        pcb = box(-12.7, 12.7, yp - 1.6, yp, zc - 10.15, zc + 10.15)
        sensor = box(-5.0, 5.0, yp - 1.6 - 5.5, yp - 1.6 + 0.01, zc - 5.0, zc + 5.0)
        barb = (cq.Workplane("XZ", origin=(0, yp - 7.1 + 0.01, 0)).center(0, zc).circle(1.6).extrude(7.0))
        tube = (cq.Workplane("XZ", origin=(0, yp - 7.1 - 3.0, 0)).center(0, zc).circle(3.0)
                .circle(2.0).extrude(40.0))
        probe = cq.Workplane("YZ", origin=(-45.0, 0, 6.0)).circle(1.5).extrude(70.0)
        knobs = cq.Workplane("XY")
        for cx in (-17.0, 17.0):
            knobs = knobs.union(cyl(14.0, 30.0 + 2.0, 30.0 + 14.0, cx, -2.0)
                                .faces(">Z").edges().fillet(1.5))
        return dict(ref_sensor_pcb=pcb.val(), ref_sensor=sensor.union(barb).val(),
                    ref_tube=tube.val(), ref_tc_probe=probe.val(), ref_pot_knobs=knobs.val())

    # ==================================================================
    # inlays (render only: white paint fill in engraved labels)
    # ==================================================================
    @cached_property
    def inlays(self):
        out = {}
        out["front_panel_labels"] = [v for c in self._front_label_cuts for v in
                                     (c.vals() if isinstance(c, cq.Workplane) else [c])]
        out["rear_panel_labels"] = [v for c in self._rear_label_cuts for v in
                                    (c.vals() if isinstance(c, cq.Workplane) else [c])]
        out["lid_labels"] = [v for c in self._lid_label_cuts for v in c.vals()]
        shifts = {"front_panel_labels": (0, 0.05, 0), "rear_panel_labels": (0, -0.05, 0),
                  "lid_labels": (0, 0, -0.05)}
        res = {}
        for k, vs in out.items():
            sh = cq.Vector(*shifts[k])
            solids = []
            for v in vs:
                solids += v.Solids() if hasattr(v, "Solids") else [v]
            res[k] = cq.Compound.makeCompound([s.translate(sh) for s in solids])
        return res

    # ==================================================================
    @property
    def printed_parts(self):
        d = dict(base=self.base, lid=self.lid, front_panel=self.front_panel,
                 rear_panel=self.rear_panel, ack_plunger=self.plunger,
                 pressure_bracket=self.pressure_bracket)
        d.update(self.tc_clamp)
        d.update(self.pot_box)
        d["din_clip"] = self.din_clip
        return d

    def summary(self):
        P = self.P
        return dict(
            outer_mm=dict(x=round(self.outer["x"], 2), y=round(self.y_rear - self.y_front, 2),
                          z=round(self.z_lid, 2)),
            board_bottom_z=self.zb, board_top_z=self.zt, lid_underside_z=self.z_top,
            lid_top_z=self.z_lid, inner_x=(self.inner_x0, self.inner_x1),
            front_panel_y=(self.y_po_f, self.y_pi_f), rear_panel_y=(self.y_pi_r, self.y_po_r),
            base_y=(self.y_front, self.y_rear), mount=P["mount"],
            light_pipe_d=self.lid_layout["lp_d"], led_pitch=self.lid_layout["led_pitch"],
        )
