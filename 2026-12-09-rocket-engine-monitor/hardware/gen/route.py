"""Routing stage for REMS-DAQ-01 (called by gen_pcb.py route).

Flow
 1. net classes and design rules into the .kicad_pro, then reload the board
 2. In1.Cu solid GND plane (power layer type), exported to Specctra as a plane
 3. Kelvin protection of the INA226 shunt sense: U4 pins 8/9/10 are moved to
    temporary nets and their sense traces are drawn by hand, so the autorouter
    can never route load current through a sense trace (see KELVIN below)
 4. Specctra DSN export, Freerouting (headless, analytics off), SES import
 5. restore the Kelvin nets and close the last 0.3 mm into the shunt pads
 6. GND pours on F.Cu and B.Cu, stitching vias, zone fill, save
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import tempfile
import time

import pcbnew

from gen_pcb import KICAD, OX, OY, H, V, W, mm, tomm

JAVA = "/usr/lib/jvm/java-25-openjdk-amd64/bin/java"
FREEROUTING = os.environ.get(
    "FREEROUTING_JAR", os.path.expanduser("~/.cache/rems/freerouting-2.6.0-executable.jar"))
WORK = os.environ.get("ROUTE_WORK", os.path.join(tempfile.gettempdir(), "rems-route"))

NETCLASSES = [
    # name, track, clearance, via dia, via drill, nets
    ("Default", 0.20, 0.15, 0.60, 0.30, []),
    ("Power", 0.50, 0.20, 0.80, 0.40,
     ["VIN_RAW", "VIN_F", "VIN_PROT", "VIN_BUS", "BUCK_SW", "V5_BUCK", "V5_SYS", "VBUS_F"]),
    ("Supply", 0.30, 0.15, 0.60, 0.30,
     ["+3V3", "3V3_A", "5V_A", "5V_EXC", "VREF_EXC", "VBUS", "USB_SHLD", "GND"]),
]

# INA226 (U4) Kelvin connection to the 50 mOhm shunt R2:
#   U4.10 Vin+  -> R2.1 (VIN_PROT side)      sense only
#   U4.9  Vin-  -> R2.2 (VIN_BUS side)       sense only
#   U4.8  VBUS  -> tied to U4.9 at the IC     (bus voltage, same point)
KELVIN = {"U4": {"10": ("KELVIN_P", "VIN_PROT", ("R2", "1")),
                 "9": ("KELVIN_N", "VIN_BUS", ("R2", "2")),
                 "8": ("KELVIN_N", "VIN_BUS", None)}}
SENSE_W = 0.25


def write_project(pro_path):
    d = json.load(open(pro_path))
    classes = []
    patterns = []
    for name, tw, cl, vd, vdr, nets in NETCLASSES:
        classes.append({
            "bus_width": 12, "clearance": cl, "diff_pair_gap": 0.25, "diff_pair_via_gap": 0.25,
            "diff_pair_width": 0.2, "line_style": 0, "microvia_diameter": 0.3, "microvia_drill": 0.1,
            "name": name, "pcb_color": "rgba(0, 0, 0, 0.000)", "schematic_color": "rgba(0, 0, 0, 0.000)",
            "track_width": tw, "via_diameter": vd, "via_drill": vdr, "wire_width": 6})
        for n in nets:
            patterns.append({"netclass": name, "pattern": n})
    d["net_settings"]["classes"] = classes
    d["net_settings"]["netclass_patterns"] = patterns
    ds = d["board"]["design_settings"]
    r = ds.setdefault("rules", {})
    r.update({"min_clearance": 0.15, "min_track_width": 0.15, "min_via_diameter": 0.5,
              "min_via_annular_width": 0.13, "min_through_hole_diameter": 0.25,
              "min_hole_to_hole": 0.25, "min_copper_edge_clearance": 0.3,
              "min_silk_clearance": 0.0, "min_hole_clearance": 0.25})
    ds["track_widths"] = [0.0, 0.2, 0.25, 0.3, 0.5, 0.8]
    ds["via_dimensions"] = [{"diameter": 0.0, "drill": 0.0}, {"diameter": 0.6, "drill": 0.3},
                            {"diameter": 0.8, "drill": 0.4}]
    json.dump(d, open(pro_path, "w"), indent=2)


def add_zone(board, layer, netname, clearance=0.25, min_w=0.2, priority=0, thermal=True):
    z = pcbnew.ZONE(board)
    z.SetLayer(layer)
    z.SetNetCode(board.FindNet(netname).GetNetCode())
    z.SetLocalClearance(mm(clearance))
    z.SetMinThickness(mm(min_w))
    z.SetAssignedPriority(priority)
    z.SetPadConnection(pcbnew.ZONE_CONNECTION_THERMAL if thermal else pcbnew.ZONE_CONNECTION_FULL)
    z.SetThermalReliefGap(mm(0.3))
    z.SetThermalReliefSpokeWidth(mm(0.4))
    inset = 0.4
    pts = [(inset, inset), (W - inset, inset), (W - inset, H - inset), (inset, H - inset)]
    ol = z.Outline()
    ol.NewOutline()
    for x, y in pts:
        ol.Append(mm(OX + x), mm(OY + y))
    z.SetIsFilled(False)
    board.Add(z)
    return z


def fp_by_ref(board, ref):
    return board.FindFootprintByReference(ref)


def pad(board, ref, num):
    for p in fp_by_ref(board, ref).Pads():
        if p.GetNumber() == num:
            return p
    raise KeyError((ref, num))


def track(board, a, b, w, layer, netcode):
    t = pcbnew.PCB_TRACK(board)
    t.SetStart(a); t.SetEnd(b); t.SetWidth(mm(w)); t.SetLayer(layer); t.SetNetCode(netcode)
    t.SetLocked(True)
    board.Add(t)
    return t


def kelvin_prepare(board):
    """Move the sense pads to temporary nets and draw the sense traces up to a
    stop point outside the shunt pad (the autorouter keeps clearance to them)."""
    made = []
    for ref, pins in KELVIN.items():
        for num, (tmp, real, dest) in pins.items():
            ni = board.FindNet(tmp)
            if ni is None:
                ni = pcbnew.NETINFO_ITEM(board, tmp)
                board.Add(ni)
            p = pad(board, ref, num)
            p.SetNet(ni)
            if dest is None:
                continue
            dp = pad(board, *dest)
            a = p.GetPosition()
            c = dp.GetPosition()
            # stop where the trace would enter the shunt pad clearance
            bb = dp.GetBoundingBox()
            gap = mm(0.15 + SENSE_W / 2 + 0.02)
            stop_y = bb.GetTop() - gap if a.y < c.y else bb.GetBottom() + gap
            mid = pcbnew.VECTOR2I(c.x, stop_y)
            # dog leg: vertical from the IC pin, then straight down to the pad
            pb = p.GetBoundingBox()
            bend_y = pb.GetBottom() + gap if a.y < c.y else pb.GetTop() - gap
            if (stop_y - bend_y) * (1 if a.y < c.y else -1) < 0:
                raise SystemExit(f"Kelvin corridor too short between {ref}.{num} and {dest}")
            bend = pcbnew.VECTOR2I(a.x, bend_y)
            t1 = track(board, a, bend, SENSE_W, pcbnew.F_Cu, ni.GetNetCode())
            t2 = track(board, bend, mid, SENSE_W, pcbnew.F_Cu, ni.GetNetCode())
            made.append((ref, num, real, dest, [t1, t2], mid))
    # U4.8 to U4.9 tie (same net after restore), drawn between pad centres
    p8, p9 = pad(board, "U4", "8"), pad(board, "U4", "9")
    tie = track(board, p8.GetPosition(), p9.GetPosition(), SENSE_W, pcbnew.F_Cu, p9.GetNetCode())
    made.append(("U4", "8", "VIN_BUS", None, [tie], None))
    return made


def kelvin_finish(board, made):
    for ref, num, real, dest, tracks, mid in made:
        net = board.FindNet(real)
        pad(board, ref, num).SetNet(net)
        for t in tracks:
            t.SetNet(net)
        if dest is not None:
            dp = pad(board, *dest)
            track(board, mid, dp.GetPosition(), SENSE_W, pcbnew.F_Cu, net.GetNetCode())
    for ref, pins in KELVIN.items():
        for num, (tmp, real, dest) in pins.items():
            pad(board, ref, num).SetNet(board.FindNet(real))


DSN_MARGIN_UM = 25.0


def inflate_dsn_clearance(dsn, margin_um=DSN_MARGIN_UM):
    """Freerouting models round shapes as octagons, which can lose a few microns
    of clearance on diagonals (first run: 0.194 mm against a 0.200 mm rule).
    The router gets every net-class clearance plus a small margin; KiCad keeps the
    exact rule, so DRC judges the result against the real value."""
    text = open(dsn).read()
    def bump(m):
        return f"(clearance {float(m.group(1)) + margin_um:g}{m.group(2)}"
    text, n = re.subn(r"\(clearance ([\d.]+)(\)|\s+\(type default_smd\)\))", bump, text)
    open(dsn, "w").write(text)
    return n


def freeroute(dsn, ses, passes=40):
    cmd = [JAVA, "-Djava.awt.headless=true", "-jar", FREEROUTING, "-de", dsn, "-do", ses,
           "-mp", str(passes), "-mt", "3", "--gui.enabled=false",
           "--usage_and_diagnostic_data.disable_analytics=true", "--api_server.enabled=false",
           "--router.optimizer.enabled=" + ("true" if os.environ.get("FR_OPTIMIZE") == "1" else "false")]
    log = open(os.path.join(WORK, "freerouting.log"), "w")
    t0 = time.time()
    rc = subprocess.call(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=3000)
    print(f"freerouting exit {rc} in {time.time() - t0:.0f} s")
    if rc != 0 or not os.path.exists(ses):
        raise SystemExit("freerouting failed, see " + log.name)


def stitch_vias(board, pitch=5.0):
    """GND stitching vias on a grid wherever they fit (F/B pours to In1 plane)."""
    gnd = board.FindNet("GND")
    added = 0
    y = 3.0
    obstacles = []
    for t in board.GetTracks():
        obstacles.append(t.GetBoundingBox())
    for fp in board.GetFootprints():
        fp.BuildCourtyardCaches()
        obstacles.append(fp.GetBoundingBox(False, False))
    while y < H - 2.0:
        x = 3.0
        while x < W - 2.0:
            c = V(x, y)
            r = mm(0.3 + 0.25)
            box = pcbnew.BOX2I(pcbnew.VECTOR2I(c.x - r, c.y - r), pcbnew.VECTOR2I(2 * r, 2 * r))
            if not any(o.Intersects(box) for o in obstacles):
                v = pcbnew.PCB_VIA(board)
                v.SetPosition(c); v.SetWidth(mm(0.6)); v.SetDrill(mm(0.3))
                v.SetNetCode(gnd.GetNetCode()); v.SetViaType(pcbnew.VIATYPE_THROUGH)
                board.Add(v)
                added += 1
            x += pitch
        y += pitch
    return added


# ------------------------------------------------------------------ SES import
# KiCad 7 pcbnew.ImportSpecctraSES(filename) only acts on the board open in the
# GUI, so a headless flow has to read the Specctra session itself. Only the
# routes section is used: placement is ours and is never taken from the router.
def _sexpr(text):
    tokens = re.findall(r'"[^"]*"|[()]|[^\s()"]+', text)
    stack, cur = [], []
    for t in tokens:
        if t == "(":
            stack.append(cur); cur = []
        elif t == ")":
            done, cur = cur, stack.pop()
            cur.append(done)
        else:
            cur.append(t.strip('"'))
    return cur[0]


def _find(node, key):
    return [c for c in node if isinstance(c, list) and c and c[0] == key]


MIN_TRACK_NM = 150000
SES_LAYERS = {"F.Cu": pcbnew.F_Cu, "In1.Cu": pcbnew.In1_Cu, "In2.Cu": pcbnew.In2_Cu, "B.Cu": pcbnew.B_Cu}


def import_ses(board, ses_path, skip_nets=("KELVIN_P", "KELVIN_N")):
    """Add the router's wires and vias to the board. Returns (tracks, vias)."""
    root = _sexpr(open(ses_path).read())
    routes = _find(root, "routes")[0]
    res = _find(routes, "resolution")[0]
    unit, per = res[1], float(res[2])
    um = {"um": 1.0, "mm": 1000.0, "mil": 25.4, "inch": 25400.0}[unit]
    to_nm = lambda v: int(round(float(v) / per * um * 1000.0))
    stacks = {}
    for ps in _find(_find(routes, "library_out")[0], "padstack"):
        m = re.search(r"_(\d+):(\d+)_um", ps[1])
        stacks[ps[1]] = (int(m.group(1)) * 1000, int(m.group(2)) * 1000)
    nt = nv = 0
    for net in _find(_find(routes, "network_out")[0], "net"):
        name = net[1]
        if name in skip_nets:
            continue
        ni = board.FindNet(name)
        if ni is None:
            raise SystemExit("SES net not on board: " + name)
        for w in _find(net, "wire"):
            path = _find(w, "path")[0]
            # Freerouting necks traces down at some pin entries (0.10 mm seen);
            # the fab rule is 0.15 mm, so never import anything thinner
            layer, width = SES_LAYERS[path[1]], max(to_nm(path[2]), MIN_TRACK_NM)
            xy = path[3:]
            pts = [pcbnew.VECTOR2I(to_nm(xy[i]), -to_nm(xy[i + 1])) for i in range(0, len(xy) - 1, 2)]
            for a, b in zip(pts, pts[1:]):
                if a == b:
                    continue
                t = pcbnew.PCB_TRACK(board)
                t.SetStart(a); t.SetEnd(b); t.SetWidth(width); t.SetLayer(layer)
                t.SetNet(ni); board.Add(t); nt += 1
        for v in _find(net, "via"):
            dia, drill = stacks[v[1]]
            via = pcbnew.PCB_VIA(board)
            via.SetPosition(pcbnew.VECTOR2I(to_nm(v[2]), -to_nm(v[3])))
            via.SetWidth(dia); via.SetDrill(drill); via.SetViaType(pcbnew.VIATYPE_THROUGH)
            via.SetLayerPair(pcbnew.F_Cu, pcbnew.B_Cu)
            via.SetNet(ni); board.Add(via); nv += 1
    return nt, nv


def write_fp_lib_table(board, kicad_dir):
    """Project footprint table for the stock KiCad libraries the board uses, so
    DRC can compare every footprint against its library copy on any machine."""
    libs = sorted({fp.GetFPID().GetLibNickname().wx_str() for fp in board.GetFootprints()})
    rows = "".join(f'  (lib (name "{n}")(type "KiCad")(uri "${{KICAD7_FOOTPRINT_DIR}}/{n}.pretty")'
                   f'(options "")(descr "KiCad stock library"))\n' for n in libs)
    open(os.path.join(kicad_dir, "fp-lib-table"), "w").write("(fp_lib_table\n  (version 7)\n" + rows + ")\n")
    return libs


def fix_starved_thermals(board):
    """A thermal relief that can only place one spoke (neighbouring copper blocks
    the others) is flagged by DRC. Those pads are already tied to the In1 GND plane
    by the router, so the outer pour connection is made solid for them instead."""
    rpt = os.path.join(WORK, "thermal-check.rpt")
    pcbnew.WriteDRCReport(board, rpt, pcbnew.EDA_UNITS_MILLIMETRES, False)
    # Each violation is a block of lines; the zone and the pad can come in either order.
    hits = []
    for block in re.split(r"\n(?=\[)", open(rpt).read()):
        if block.startswith("[starved_thermal]"):
            hits += re.findall(r"(?:PTH pad|Pad) (\S+) \[[^\]]*\] of (\S+)", block)
    for num, ref in sorted(set(hits)):
        pad(board, ref, num).SetZoneConnection(pcbnew.ZONE_CONNECTION_FULL)
    return sorted(set(f"{r}.{n}" for n, r in hits))


def _box(item, grow=0):
    b = item.GetBoundingBox()
    return (b.GetLeft() - grow, b.GetTop() - grow, b.GetRight() + grow, b.GetBottom() + grow)


def _hit(a, b):
    return not (a[2] <= b[0] or b[2] <= a[0] or a[3] <= b[1] or b[3] <= a[1])


def place_silk(board):
    """Legalise silkscreen text: every visible reference (and the board title) is
    moved to the first candidate spot around its footprint that clears pads, other
    silk, other text and the board edge. A reference that fits nowhere is shrunk,
    then hidden (all references stay on the F.Fab assembly drawing)."""
    g, inset = mm(0.12), mm(0.4)
    edge = (mm(OX) + inset, mm(OY) + inset, mm(OX + W) - inset, mm(OY + H) - inset)
    inside = lambda b: b[0] >= edge[0] and b[1] >= edge[1] and b[2] <= edge[2] and b[3] <= edge[3]
    obst = []
    for fp in board.GetFootprints():
        for p in fp.Pads():
            obst.append(_box(p, g))
        for gi in fp.GraphicalItems():
            if gi.GetLayer() == pcbnew.F_SilkS and gi.GetClass() != "PCB_TEXT" and gi.GetClass() != "FP_TEXT":
                obst.append(_box(gi, g))
    for v in board.GetTracks():
        if v.GetClass() == "PCB_VIA":
            obst.append(_box(v, g))
    placed, moved, hidden = [], 0, []

    def try_spots(t, spots):
        for x, y, ang in spots:
            t.SetPosition(pcbnew.VECTOR2I(int(x), int(y)))
            t.SetTextAngle(pcbnew.EDA_ANGLE(ang, pcbnew.DEGREES_T))
            b = _box(t)
            if inside(b) and not any(_hit(b, o) for o in obst) and not any(_hit(b, o) for o in placed):
                placed.append(b)
                return True
        return False

    fps = sorted(board.GetFootprints(), key=lambda f: -f.GetArea())   # big parts choose first
    for fp in fps:
        t = fp.Reference()
        if not t.IsVisible() or t.GetLayer() != pcbnew.F_SilkS:
            continue
        fp.BuildCourtyardCaches()
        cy = fp.GetCourtyard(pcbnew.F_CrtYd)
        cb = cy.BBox() if cy.OutlineCount() else fp.GetBoundingBox(False, False)
        l, tp, r, bt = cb.GetLeft(), cb.GetTop(), cb.GetRight(), cb.GetBottom()
        cx, cyy = (l + r) // 2, (tp + bt) // 2
        ok = False
        size = 0.8                                  # board minimum text height
        t.SetTextSize(pcbnew.VECTOR2I(mm(size), mm(size))); t.SetTextThickness(mm(size * 0.15))
        t.SetKeepUpright(True)
        h = mm(size)
        # inside the body first (ICs, connectors), on a 0.5 mm grid around the centre
        spots = [(cx + mm(dx), cyy + mm(dy), 0) for dy in (0, -0.5, 0.5, -1.0, 1.0, -1.5, 1.5)
                 for dx in (0, -0.5, 0.5, -1.0, 1.0)]
        for d in (0.55, 1.1, 1.8, 2.6):
            spots += [(cx, tp - h * d, 0), (cx, bt + h * d, 0), (l - h * d, cyy, 90), (r + h * d, cyy, 90)]
            for f in (0.15, 0.85):
                spots += [(l + (r - l) * f, tp - h * d, 0), (l + (r - l) * f, bt + h * d, 0),
                          (l - h * d, tp + (bt - tp) * f, 90), (r + h * d, tp + (bt - tp) * f, 90)]
        ok = try_spots(t, spots)
        if ok:
            moved += 1
        else:
            t.SetVisible(False)
            hidden.append(fp.GetReference())
    for d in board.GetDrawings():                       # board title texts
        if d.GetClass() == "PCB_TEXT" and d.GetLayer() == pcbnew.F_SilkS:
            p0 = d.GetPosition()
            spots = [(p0.x + mm(dx), p0.y + mm(dy), 0) for dy in (0, -1.0, -2.0, -3.0) for dx in (0, -6, 6, -12, 12, -18, 18)]
            if not try_spots(d, spots):
                d.SetPosition(p0)
                hidden.append("title (left in place)")
    return moved, hidden


def run(board_file):
    os.makedirs(WORK, exist_ok=True)
    pro = board_file.replace(".kicad_pcb", ".kicad_pro")
    write_project(pro)
    board = pcbnew.LoadBoard(board_file)
    board.SynchronizeNetsAndNetClasses(True)
    add_zone(board, pcbnew.In1_Cu, "GND", clearance=0.25, thermal=False)
    made = kelvin_prepare(board)
    dsn = os.path.join(WORK, "REMS-DAQ-01.dsn")
    ses = os.path.join(WORK, "REMS-DAQ-01.ses")
    ok = pcbnew.ExportSpecctraDSN(board, dsn)
    print("DSN export", ok, dsn, "| clearances inflated:", inflate_dsn_clearance(dsn))
    if os.environ.get("FR_REUSE") == "1" and os.path.exists(ses):
        print("reusing", ses)   # same placement only: the importer does not check
    else:
        if os.path.exists(ses):
            os.remove(ses)
        freeroute(dsn, ses, passes=int(os.environ.get("FR_PASSES", "40")))
    nt, nv = import_ses(board, ses)
    print(f"SES import: {nt} track segments, {nv} vias")
    kelvin_finish(board, made)
    add_zone(board, pcbnew.F_Cu, "GND", clearance=0.3, priority=0)
    add_zone(board, pcbnew.B_Cu, "GND", clearance=0.3, priority=0)
    n = stitch_vias(board)
    print("stitching vias", n)
    filler = pcbnew.ZONE_FILLER(board)
    filler.Fill(board.Zones())
    for _ in range(3):  # a refill can starve a neighbour, so repeat until clean
        fixed = fix_starved_thermals(board)
        if not fixed:
            break
        print("solid pour connection (starved thermal):", ", ".join(fixed))
        filler.Fill(board.Zones())
    moved, hidden = place_silk(board)
    print(f"silk: {moved} references placed, not placeable (hidden, kept on F.Fab): {hidden}")
    print("fp-lib-table:", len(write_fp_lib_table(board, os.path.dirname(board_file))), "libraries")
    pcbnew.SaveBoard(board_file, board)
    print("saved", board_file)
