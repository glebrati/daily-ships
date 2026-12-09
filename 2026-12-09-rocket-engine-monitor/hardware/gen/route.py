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
    if os.path.exists(ses):
        os.remove(ses)
    ok = pcbnew.ExportSpecctraDSN(board, dsn)
    print("DSN export", ok, dsn)
    freeroute(dsn, ses, passes=int(os.environ.get("FR_PASSES", "40")))
    ok = pcbnew.ImportSpecctraSES(board, ses)
    print("SES import", ok)
    kelvin_finish(board, made)
    add_zone(board, pcbnew.F_Cu, "GND", clearance=0.3, priority=0)
    add_zone(board, pcbnew.B_Cu, "GND", clearance=0.3, priority=0)
    n = stitch_vias(board)
    print("stitching vias", n)
    filler = pcbnew.ZONE_FILLER(board)
    filler.Fill(board.Zones())
    pcbnew.SaveBoard(board_file, board)
    print("saved", board_file)
