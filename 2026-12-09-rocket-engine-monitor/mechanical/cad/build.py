#!/usr/bin/env python3
"""Build every REMS enclosure output.

    python build.py                 # everything
    python build.py --mount din     # DIN rail variant of the base
    python build.py --board placeholder   # ignore KiCad data, use the brief

Outputs (mechanical/out/):
  step/<part>.step          printed and reference parts, assembly position
  stl/<part>.stl            printed parts, in PRINT orientation, on z = 0
  REMS-enclosure-assembly.step   full assembly incl. the board
  gltf/*.glb                scenes for the renders
  mass_report.json          volume and PETG mass per printed part
  interference_report.txt/.json   overlap and clearance check
  build_info.json           board source, derived dimensions, warnings
"""
from __future__ import annotations

import argparse
import json
import math
import sys
import time
import zipfile
from pathlib import Path

import cadquery as cq
from OCP.BRepAlgoAPI import BRepAlgoAPI_Common
from OCP.BRepExtrema import BRepExtrema_DistShapeShape
from OCP.GProp import GProp_GProps
from OCP.BRepGProp import BRepGProp

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import board as B          # noqa: E402
import enclosure as E      # noqa: E402

MECH = HERE.parent
OUT = MECH / "out"

# ---------------------------------------------------------------------------
# colours
# ---------------------------------------------------------------------------
C = dict(
    shell=(0.17, 0.18, 0.20), panel=(0.21, 0.22, 0.25), inlay=(0.95, 0.95, 0.93),
    plunger=(0.96, 0.62, 0.10), lightpipe=(0.92, 0.96, 1.0, 0.55), brass=(0.80, 0.62, 0.28),
    screw=(0.08, 0.08, 0.09), rubber=(0.04, 0.04, 0.04), pcb=(0.04, 0.33, 0.17),
    phoenix=(0.12, 0.52, 0.26), plug=(0.10, 0.45, 0.22), black=(0.07, 0.07, 0.08),
    silver=(0.74, 0.75, 0.78), lcd=(0.02, 0.02, 0.03), glass=(0.03, 0.05, 0.09),
    disp_pcb=(0.08, 0.22, 0.55), accessory=(0.85, 0.40, 0.10), accessory2=(0.17, 0.18, 0.20),
)
LED_COL = {"D5": (0.2, 0.95, 0.3), "D6": (0.2, 0.95, 0.3), "D7": (1.0, 0.62, 0.05),
           "D8": (1.0, 0.12, 0.10), "D9": (0.25, 0.45, 1.0)}


def comp_color(ref, name):
    if ref in LED_COL:
        return LED_COL[ref]
    n = name
    if "Phoenix" in n:
        return C["phoenix"]
    if "PinHeader" in n or "Buzzer" in n or n.startswith(("Package", "SOT", "TSSOP", "D_S")) or "SOT" in n:
        return C["black"]
    if "USB" in n or "CP_Elec" in n or "Crystal" in n or "TL3342" in n:
        return C["silver"]
    if "JST" in n:
        return (0.93, 0.91, 0.86)
    if "DIP" in n:
        return (0.75, 0.10, 0.10)
    if n.startswith("R_"):
        return (0.10, 0.10, 0.10)
    if n.startswith("C_") or n.startswith("L_0603"):
        return (0.62, 0.50, 0.33)
    if "TestPoint" in n:
        return (0.85, 0.70, 0.30)
    if n.startswith(("L_", "Fuse")):
        return (0.25, 0.25, 0.27)
    return (0.15, 0.15, 0.16)


def col(rgb):
    return cq.Color(*rgb) if len(rgb) == 4 else cq.Color(*rgb, 1.0)


# ---------------------------------------------------------------------------
# scene description: name -> (shape, colour, group)
# ---------------------------------------------------------------------------
def scene_items(e: E.Enclosure, with_board=True, with_cables=True):
    it = {}
    it["base"] = (e.base, C["shell"], "base")
    it["front_panel"] = (e.front_panel, C["panel"], "front")
    it["rear_panel"] = (e.rear_panel, C["panel"], "rear")
    it["lid"] = (e.lid, C["shell"], "lid")
    it["ack_plunger"] = (e.plunger, C["plunger"], "plunger")
    inl = e.inlays
    it["front_panel_labels"] = (inl["front_panel_labels"], C["inlay"], "front")
    it["rear_panel_labels"] = (inl["rear_panel_labels"], C["inlay"], "rear")
    it["lid_labels"] = (inl["lid_labels"], C["inlay"], "lid")
    for i, s in enumerate(e.light_pipes):
        it[f"light_pipe_{i + 1}"] = (s, C["lightpipe"], "lightpipe")
    for i, s in enumerate(e.standoffs):
        it[f"standoff_{i + 1}"] = (s, C["brass"], "standoff")
    for i, s in enumerate(e.inserts):
        it[f"insert_{i + 1}"] = (s, C["brass"], "insert")
    for i, s in enumerate(e.lid_screws):
        it[f"lid_screw_{i + 1}"] = (s, C["screw"], "screw")
    for i, s in enumerate(e.feet):
        it[f"foot_{i + 1}"] = (s, C["rubber"], "foot")
    dm = e.display_module
    it["display_pcb"] = (dm["display_pcb"], C["disp_pcb"], "display")
    it["display_lcm"] = (dm["display_lcm"], C["lcd"], "display")
    it["display_glass"] = (dm["display_glass"], C["glass"], "display")
    it["display_conn"] = (dm["display_conn"], C["black"], "display")
    it["display_parts"] = (dm["display_parts"], C["black"], "display")
    if e.P["mount"] == "din":
        clip = e.din_clip.rotate(cq.Vector(), cq.Vector(1, 0, 0), 180)
        clip = clip.rotate(cq.Vector(), cq.Vector(0, 0, 1), 90).translate(cq.Vector(e.board.W / 2, e.board.H / 2, 0))
        it["din_clip"] = (clip, C["panel"], "din")
    if with_board:
        b = e.board
        it["pcb"] = (b.pcb, C["pcb"], "board")
        for ref, s in b.all_parts().items():
            nm = b.fp[ref].name if ref in b.fp else ""
            it[b.part_name(ref)] = (s, comp_color(ref, nm), "board")
    if with_cables:
        for k, s in e.plugs.items():
            grp = "plug_front" if any(k.endswith(c["ref"]) for c in e.front_conn) else "plug_rear"
            colr = (0.08, 0.08, 0.09) if "J4" in k else C["plug"]
            it[k] = (s, colr, grp)
        if e.j6_jumper is not None:
            it["J6_jumper"] = (e.j6_jumper, C["black"], "board")
    return it


EXPLODE = {
    "lid": (0, 0, 55), "lid_labels": (0, 0, 55), "lightpipe": (0, 0, 75), "plunger": (0, 0, 85),
    "screw": (0, 0, 100), "display": (0, 0, 35), "front": (0, -40, 0), "rear": (0, 40, 0),
    "plug_front": (0, -70, 0), "plug_rear": (0, 70, 0), "board": (0, 0, 20), "standoff": (0, 0, 40),
    "insert": (0, 0, 6), "foot": (0, 0, -14), "base": (0, 0, 0), "din": (0, 0, -20),
}


def make_assembly(items, exploded=False, name="REMS_enclosure"):
    a = cq.Assembly(name=name)
    for k, (s, colr, grp) in items.items():
        if isinstance(s, list):
            s = cq.Compound.makeCompound(s)
        off = EXPLODE.get(grp, (0, 0, 0)) if exploded else (0, 0, 0)
        if grp == "lid" and k == "lid_labels":
            off = EXPLODE["lid"] if exploded else off
        a.add(s, name=k, color=col(colr), loc=cq.Location(cq.Vector(*off)))
    return a


# ---------------------------------------------------------------------------
# print orientation for STL
# ---------------------------------------------------------------------------
def print_orient(name, s: cq.Shape) -> cq.Shape:
    O = cq.Vector()
    if name in ("lid", "ack_plunger", "pot_box_lid"):
        s = s.rotate(O, cq.Vector(1, 0, 0), 180)
    elif name == "front_panel":
        s = s.rotate(O, cq.Vector(1, 0, 0), -90)
    elif name == "rear_panel":
        s = s.rotate(O, cq.Vector(1, 0, 0), 90)
    elif name == "din_clip":
        s = s.rotate(O, cq.Vector(0, 1, 0), 90)
    bb = s.BoundingBox()
    return s.translate(cq.Vector(-(bb.xmin + bb.xmax) / 2, -(bb.ymin + bb.ymax) / 2, -bb.zmin))


PRINT_NOTES = {
    "base": "upright, floor on the bed; no supports (bridges only over vents, slots, feet recesses)",
    "lid": "upside down, top face on the bed (smooth display face, engraved labels 2 layers deep)",
    "front_panel": "flat, outer face UP (labels crisp, strain relief shelf grows vertically)",
    "rear_panel": "flat, outer face UP",
    "ack_plunger": "cap down; the 45 deg cone under the flange needs no support",
    "din_clip": "on its side (profile on the bed), tongue and hooks are vertical extrusions",
    "pressure_bracket": "base plate on the bed; tube clip prints as a vertical C",
    "tc_clamp_base": "flat, bottom (nut traps) on the bed",
    "tc_clamp_cap": "flat, label up; small 1.6 mm radius channel on the bed side",
    "pot_box": "upright, floor on the bed",
    "pot_box_lid": "upside down, top face on the bed",
}


# ---------------------------------------------------------------------------
# geometry checks
# ---------------------------------------------------------------------------
def common_volume(a: cq.Shape, b: cq.Shape) -> float:
    op = BRepAlgoAPI_Common(a.wrapped, b.wrapped)
    op.SetFuzzyValue(1e-5)
    op.Build()
    if not op.IsDone():
        return float("nan")
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(op.Shape(), props)
    return abs(props.Mass())


def min_dist(a: cq.Shape, b: cq.Shape) -> float:
    d = BRepExtrema_DistShapeShape(a.wrapped, b.wrapped)
    d.Perform()
    return d.Value() if d.IsDone() else float("nan")


def bb_overlap(a, b, tol=0.0):
    return not (a.xmax < b.xmin - tol or b.xmax < a.xmin - tol or a.ymax < b.ymin - tol or
                b.ymax < a.ymin - tol or a.zmax < b.zmin - tol or b.zmax < a.zmin - tol)


def solid_of(s):
    if isinstance(s, list):
        return cq.Compound.makeCompound(s)
    return s


def interference(e: E.Enclosure, items, log=print):
    t0 = time.time()
    checked = {k: (solid_of(v[0]), v[2]) for k, v in items.items() if not k.endswith("_labels")}
    bbs = {k: v[0].BoundingBox() for k, v in checked.items()}
    mech_groups = {"base", "front", "rear", "lid", "plunger", "lightpipe", "standoff", "insert", "screw",
                   "foot", "display", "plug_front", "plug_rear", "din"}
    # pairs that touch by design (mated): volume must still be ~0, reported as contact
    names = list(checked)
    overlaps, n_pairs = [], 0
    for i, a in enumerate(names):
        for bname in names[i + 1:]:
            ga, gb = checked[a][1], checked[bname][1]
            if ga not in mech_groups and gb not in mech_groups:
                continue    # board vs board components: not ours
            if ga == gb and ga in ("standoff", "insert", "screw", "foot", "lightpipe", "display",
                                   "plug_front", "plug_rear"):
                continue
            if not bb_overlap(bbs[a], bbs[bname], 0.01):
                continue
            n_pairs += 1
            v = common_volume(checked[a][0], checked[bname][0])
            if v > 1e-3:
                overlaps.append((a, bname, round(v, 4)))
    # targeted clearances
    cl = []
    def add(label, a, b, expect=None, note=""):
        d = min_dist(solid_of(a), solid_of(b))
        ok = None if expect is None else (d >= expect - 1e-6)
        cl.append(dict(check=label, min_dist_mm=round(d, 3), required_mm=expect, ok=ok, note=note))

    P, bd = e.P, e.board
    for c in e.front_conn:
        add(f"plug {c['ref']} ({c['label']}) to front panel cutout", e.plugs[f"plug_{c['ref']}"],
            e.front_panel, P["cut_clr"] - 0.05, "envelope assumed, see README")
        add(f"header {c['ref']} body to front panel", bd.shape(c["ref"]), e.front_panel, 0.3)
    for c in e.rear_conn:
        add(f"plug {c['ref']} ({c['label']}) to rear panel cutout", e.plugs[f"plug_{c['ref']}"],
            e.rear_panel, P["cut_clr"] - 0.05, "envelope assumed, see README")
        add(f"connector {c['ref']} body to rear panel", bd.shape(c["ref"]), e.rear_panel, 0.3)
    if "plug_J4" in e.plugs and "plug_J5" in e.plugs:
        add("USB-C overmold (11 x 6.5) to CAN plug", e.plugs["plug_J4"], e.plugs["plug_J5"], 0.0,
            "board layout: receptacle and CAN header are 1.4 mm apart")
    add("PCB to base (bosses touch, walls clear)", bd.pcb, e.base, 0.0, "0 = seated on bosses")
    add("PCB to front panel", bd.pcb, e.front_panel, 1.0)
    add("PCB to rear panel", bd.pcb, e.rear_panel, 1.0)
    add("PCB to lid", bd.pcb, e.lid, 1.0)
    comps = bd.all_parts()
    allc = cq.Compound.makeCompound(list(comps.values()))
    add("all board parts to lid", allc, e.lid, 0.5)
    add("all board parts to base", allc, e.base, 0.3, "THT leads above the floor and ribs")
    add("all board parts to display module", allc,
        cq.Compound.makeCompound(list(e.display_module.values())), 1.0)
    for i, (l, lp) in enumerate(zip(e.lid_layout["leds"], e.light_pipes)):
        add(f"LED {l['ref']} ({l['label']}) to light pipe", bd.shape(l["ref"]), lp, P["lp_gap"] - 0.01)
    add("SW3 (ACK) to plunger stem", bd.shape(B.ACK_SWITCH), e.plunger, 0.0, "0 = resting on the actuator")
    for ph in e.lid_layout["pinholes"]:
        add(f"{ph['ref']} ({ph['label']}) to pinhole guide tube", bd.shape(ph["ref"]), e.lid, 0.5)
    if e.j6_jumper is not None:
        add("J6 jumper housing to display module", e.j6_jumper,
            cq.Compound.makeCompound(list(e.display_module.values())), 1.0)
        add("J6 jumper housing to lid", e.j6_jumper, e.lid, 1.0)
    so = cq.Compound.makeCompound(e.standoffs)
    others = cq.Compound.makeCompound([s for r, s in comps.items()])
    add("standoffs to board parts", so, others, 0.3)
    # analytic clearances from the derived dimensions
    xs0 = min(bb.xmin for bb in e.top_bbs.values())
    xs1 = max(bb.xmax for bb in e.top_bbs.values())
    analytic = dict(
        board_edge_to_left_wall=round(0 - e.inner_x0, 3),
        board_edge_to_right_wall=round(e.inner_x1 - bd.W, 3),
        widest_part_to_side_walls=(round(xs0 - e.inner_x0, 3), round(e.inner_x1 - xs1, 3)),
        board_front_edge_to_front_panel=round(0 - e.y_pi_f, 3),
        board_rear_edge_to_rear_panel=round(e.y_pi_r - bd.H, 3),
        tallest_part_to_lid_underside=round(e.z_top - max(bb.zmax for bb in e.top_bbs.values()), 3),
        floor_to_board_bottom=round(e.zb - P["floor_t"], 3),
    )
    fails = [c for c in cl if c["ok"] is False]
    rep = dict(board_source=bd.source, placeholders=getattr(bd, "placeholder_info", {}),
               pairs_checked=n_pairs, overlaps=overlaps, clearances=cl,
               analytic=analytic, verdict="PASS" if not overlaps and not fails else "FAIL",
               seconds=round(time.time() - t0, 1))
    return rep


def format_report(rep, e):
    L = []
    L.append("REMS enclosure rev A: assembly interference and clearance check")
    L.append(f"board geometry source: {rep['board_source']}")
    if rep.get("placeholders"):
        L.append("placeholder bodies (not in the board STEP; plan from the KiCad fab layer, HEIGHT ASSUMED):")
        for r, d in rep["placeholders"].items():
            L.append(f"   {r + '_placeholder':18s} {d['footprint']:52s} {d['plan_mm'][0]} x {d['plan_mm'][1]} x {d['height_mm_assumed']} mm")
    L.append(f"pairs with overlapping bounding boxes checked by boolean intersection: {rep['pairs_checked']}")
    L.append("")
    L.append("1. Solid overlaps (volume > 0.001 mm3)")
    if rep["overlaps"]:
        for a, b, v in rep["overlaps"]:
            L.append(f"   OVERLAP  {a:28s} x {b:28s} {v:10.4f} mm3")
    else:
        L.append("   none")
    L.append("")
    L.append("2. Targeted clearances (exact minimum distance between solids)")
    for c in rep["clearances"]:
        st = "  -  " if c["ok"] is None else (" ok  " if c["ok"] else " FAIL")
        req = "" if c["required_mm"] is None else f"(min {c['required_mm']:.2f})"
        L.append(f"  {st} {c['check']:58s} {c['min_dist_mm']:8.3f} mm {req:12s} {c['note']}")
    L.append("")
    L.append("3. Clearances from the derived dimensions")
    for k, v in rep["analytic"].items():
        L.append(f"   {k:40s} {v}")
    L.append("")
    L.append(f"VERDICT: {rep['verdict']}  ({rep['seconds']} s)")
    return "\n".join(L)


def mass_report(e, parts):
    rho = e.P["density"]
    out = {}
    for k, s in parts.items():
        bb = s.BoundingBox()
        v = s.Volume()
        out[k] = dict(volume_mm3=round(v, 1), mass_g_solid=round(v * rho / 1000, 1),
                      bbox_mm=[round(bb.xlen, 2), round(bb.ylen, 2), round(bb.zlen, 2)],
                      print_orientation=PRINT_NOTES.get(k, ""))
    enc = ["base", "lid", "front_panel", "rear_panel", "ack_plunger"]
    tot = sum(out[k]["mass_g_solid"] for k in enc if k in out)
    return dict(material="PETG", density_g_cm3=rho,
                note=("solid model mass; walls are 3 mm so a print with 4 perimeters and 30 % infill "
                      "lands at roughly 80 to 95 % of these values"),
                parts=out, enclosure_set_g=round(tot, 1))


# ---------------------------------------------------------------------------
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mount", choices=["tabs", "din", "none"], default=None)
    ap.add_argument("--board", choices=["auto", "placeholder"], default="auto")
    ap.add_argument("--skip-check", action="store_true")
    ap.add_argument("--skip-gltf", action="store_true")
    a = ap.parse_args()
    t0 = time.time()
    params = {}
    if a.mount:
        params["mount"] = a.mount
    bd = B.Board(zb=E.PARAMS["floor_t"] + E.PARAMS["boss_h"],
                 prefer="placeholder" if a.board == "placeholder" else None)
    e = E.Enclosure(params, board=bd)
    print(f"[{time.time()-t0:6.1f}s] board: {bd.source}  W x H = {bd.W} x {bd.H}")
    for w in e.warnings:
        print("  warning:", w)
    for d in ("step", "stl", "gltf"):
        (OUT / d).mkdir(parents=True, exist_ok=True)
    parts = e.printed_parts
    for k, s in parts.items():
        assert s.isValid(), k
        cq.exporters.export(s, str(OUT / "step" / f"{k}.step"))
        cq.exporters.export(print_orient(k, s), str(OUT / "stl" / f"{k}.stl"),
                            tolerance=0.02, angularTolerance=0.1)
    ref = dict(display_module=cq.Compound.makeCompound(list(e.display_module.values())),
               standoff_M3x25=e.standoffs[0], light_pipe=e.light_pipes[0] if e.light_pipes else None)
    for k, s in ref.items():
        if s is not None:
            cq.exporters.export(s, str(OUT / "step" / f"ref_{k}.step"))
    print(f"[{time.time()-t0:6.1f}s] part STEP + STL written ({len(parts)} printed parts)")
    mr = mass_report(e, parts)
    (OUT / "mass_report.json").write_text(json.dumps(mr, indent=1))
    items = scene_items(e)
    assy = make_assembly(items)
    make_assembly({k: v for k, v in items.items() if not k.endswith("_labels")}).export(
        str(OUT / "REMS-enclosure-assembly.step"))
    # The raw assembly STEP is about 46 MB (mostly board models) and stays out of
    # git; a deflated copy (about 7 MB) is the file that is committed.
    with zipfile.ZipFile(OUT / "REMS-enclosure-assembly.step.zip", "w", zipfile.ZIP_DEFLATED,
                         compresslevel=9) as z:
        z.write(OUT / "REMS-enclosure-assembly.step", "REMS-enclosure-assembly.step")
    print(f"[{time.time()-t0:6.1f}s] assembly STEP written (and zipped)")
    if not a.skip_gltf:
        assy.export(str(OUT / "gltf" / "assembly.glb"), tolerance=0.05, angularTolerance=0.2)
        make_assembly(items, exploded=True).export(str(OUT / "gltf" / "exploded.glb"),
                                                   tolerance=0.05, angularTolerance=0.2)
        acc = cq.Assembly(name="accessories")
        tc = e.tc_clamp
        pb = e.pot_box
        acc.add(e.pressure_bracket, name="pressure_bracket", color=col(C["accessory"]))
        acc.add(tc["tc_clamp_base"], name="tc_clamp_base", color=col(C["accessory"]),
                loc=cq.Location(cq.Vector(75, 0, 0)))
        acc.add(tc["tc_clamp_cap"], name="tc_clamp_cap", color=col(C["accessory2"]),
                loc=cq.Location(cq.Vector(75, 0, 6.0)))
        acc.add(pb["pot_box"], name="pot_box", color=col(C["accessory2"]), loc=cq.Location(cq.Vector(0, 70, 0)))
        acc.add(pb["pot_box_lid"], name="pot_box_lid", color=col(C["accessory"]),
                loc=cq.Location(cq.Vector(0, 70, 0)))
        acc.add(e.din_clip, name="din_clip", color=col(C["panel"]), loc=cq.Location(cq.Vector(90, 70, 0)))
        rf = e.accessory_refs
        acc.add(rf["ref_sensor_pcb"], name="ref_sensor_pcb", color=col(C["disp_pcb"]))
        acc.add(rf["ref_sensor"], name="ref_sensor", color=col((0.12, 0.12, 0.13)))
        acc.add(rf["ref_tube"], name="ref_tube_light_pipe", color=col((0.9, 0.93, 0.95, 0.6)))
        acc.add(rf["ref_tc_probe"], name="ref_tc_probe", color=col(C["silver"]),
                loc=cq.Location(cq.Vector(75, 0, 0)))
        acc.add(rf["ref_pot_knobs"], name="ref_pot_knobs", color=col(C["black"]),
                loc=cq.Location(cq.Vector(0, 70, 0)))
        acc.export(str(OUT / "gltf" / "accessories.glb"), tolerance=0.05, angularTolerance=0.2)
        print(f"[{time.time()-t0:6.1f}s] glTF scenes written")
    info = dict(board_source=bd.source, board_notes=bd.notes, board_W=bd.W, board_H=bd.H,
                placeholders=getattr(bd, "placeholder_info", {}),
                warnings=e.warnings, summary=e.summary(), params=e.P,
                front_connectors=[{k: (round(v, 3) if isinstance(v, float) else v) for k, v in c.items()}
                                  for c in e.front_conn],
                rear_connectors=[{k: (round(v, 3) if isinstance(v, float) else v) for k, v in c.items()}
                                 for c in e.rear_conn],
                lid_layout=e.lid_layout, display=e.disp_geom)
    (OUT / "build_info.json").write_text(json.dumps(info, indent=1, default=str))
    if not a.skip_check:
        rep = interference(e, items)
        txt = format_report(rep, e)
        print(txt)
        (OUT / "interference_report.txt").write_text(txt + "\n")
        (OUT / "interference_report.json").write_text(json.dumps(rep, indent=1))
    print(f"[{time.time()-t0:6.1f}s] done")


if __name__ == "__main__":
    main()
