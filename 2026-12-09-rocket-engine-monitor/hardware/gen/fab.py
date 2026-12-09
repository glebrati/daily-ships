#!/usr/bin/env python3
"""DRC and manufacturing outputs for REMS-DAQ-01 (run with KiCad's python).

    /usr/bin/python3 hardware/gen/fab.py

Writes hardware/fab/: DRC report (+ JSON summary), Gerbers (X2), Excellon
drill + map, pick and place, board STEP, schematic PDF, assembly drawing PDF,
layer renders, and a zip for the board house. Exits non zero if the DRC has
errors that are not on the documented waiver list.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import zipfile

os.environ.setdefault("KICAD7_FOOTPRINT_DIR", "/usr/share/kicad/footprints")
os.environ.setdefault("KICAD7_3DMODEL_DIR", "/usr/share/kicad/3dmodels")
os.environ.setdefault("KICAD6_3DMODEL_DIR", "/usr/share/kicad/3dmodels")  # older stock footprints still use the v6 alias
import pcbnew  # noqa: E402  (KiCad reads the library paths at import)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, ".."))
KICAD = os.path.join(ROOT, "kicad")
FAB = os.path.join(ROOT, "fab")
PCB = os.path.join(KICAD, "REMS-DAQ-01.kicad_pcb")
SCH = os.path.join(KICAD, "REMS-DAQ-01.kicad_sch")

# DRC items accepted on purpose, matched on the report text. Each needs a reason.
WAIVERS = [
    # (regex on the violation block, reason)
    (r"^\[silk_edge_clearance\][\s\S]*Line on F\.Silkscreen",
     "Connector body outlines (J1, J4, J5, J8 to J13) cross the board edge on purpose: these parts overhang "
     "the edge to reach the enclosure wall. The fab clips silk at the routed edge."),
    (r"^\[silk_overlap\][^\n]*\n\s+Rule[^\n]*\n\s+@[^\n]*Line on F\.Silkscreen\n\s+@[^\n]*Line on F\.Silkscreen\s*$",
     "Two outline lines inside the same stock KiCad connector footprint (J8, J9) touch each other. "
     "Library artwork, no text involved, no effect on the print."),
]


def sh(*args):
    r = subprocess.run(args, capture_output=True, text=True)
    if r.returncode != 0:
        print(r.stdout, r.stderr)
        raise SystemExit(f"failed: {' '.join(args)}")
    return r.stdout


def drc():
    board = pcbnew.LoadBoard(PCB)
    rpt = os.path.join(FAB, "drc", "REMS-DAQ-01-drc.rpt")
    os.makedirs(os.path.dirname(rpt), exist_ok=True)
    pcbnew.WriteDRCReport(board, rpt, pcbnew.EDA_UNITS_MILLIMETRES, True)
    text = open(rpt).read()
    blocks = re.split(r"\n(?=\[)", text)
    counts, unwaived, waived = {}, [], []
    for b in blocks:
        m = re.match(r"\[(\w+)\]", b)
        if not m:
            continue
        kind = m.group(1)
        ms = re.search(r"Severity: (\w+)", b)
        sev = ms.group(1) if ms else "other"
        counts[(kind, sev)] = counts.get((kind, sev), 0) + 1
        if any(re.search(rx, b) for rx, _ in WAIVERS):
            waived.append(kind)
        elif sev == "error":
            unwaived.append(b.strip())
    unconnected = re.search(r"\*\* Found (\d+) unconnected pads", text)
    summary = {
        "violations": {f"{k}:{s}": n for (k, s), n in sorted(counts.items())},
        "unconnected_pads": int(unconnected.group(1)) if unconnected else None,
        "unwaived_errors": len(unwaived),
        "waived": len(waived),
        "waiver_rules": [{"match": rx, "reason": why} for rx, why in WAIVERS],
    }
    json.dump(summary, open(os.path.join(FAB, "drc", "drc_summary.json"), "w"), indent=1)
    print("DRC:", json.dumps(summary["violations"]), "unconnected:", summary["unconnected_pads"])
    for b in unwaived[:15]:
        print("  " + b.replace("\n", " | ")[:220])
    return summary


def jlc_cpl(pos_csv, out_csv):
    """JLCPCB placement file (Designator, Mid X, Mid Y, Layer, Rotation) from the KiCad
    position file. KiCad and JLCPCB do not always agree on the zero rotation of a
    package: rotations are passed through unchanged and must be checked in the JLCPCB
    placement preview before ordering (see hardware/fab/README.md)."""
    import csv
    rows = list(csv.DictReader(open(pos_csv)))
    with open(out_csv, "w", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["Designator", "Mid X", "Mid Y", "Layer", "Rotation"])
        for r in rows:
            if r["Ref"].startswith(("FID", "H", "TP")):
                continue        # PCB features and bare test pads are not placed
            w.writerow([r["Ref"], f'{float(r["PosX"]):.4f}mm', f'{float(r["PosY"]):.4f}mm',
                        "Top" if r["Side"] == "top" else "Bottom", f'{float(r["Rot"]):.0f}'])
    return len(rows)


def outputs():
    g = os.path.join(FAB, "gerbers")
    shutil.rmtree(g, ignore_errors=True)
    os.makedirs(g)
    layers = "F.Cu,In1.Cu,In2.Cu,B.Cu,F.Paste,B.Paste,F.Silkscreen,B.Silkscreen,F.Mask,B.Mask,Edge.Cuts"
    sh("kicad-cli", "pcb", "export", "gerbers", "-l", layers, "--subtract-soldermask", "--use-drill-file-origin", "-o", g + "/", PCB)
    sh("kicad-cli", "pcb", "export", "drill", "--format", "excellon", "--excellon-separate-th",
       "--generate-map", "--map-format", "pdf", "--drill-origin", "plot", "-o", g + "/", PCB)
    asm = os.path.join(FAB, "assembly")
    os.makedirs(asm, exist_ok=True)
    sh("kicad-cli", "pcb", "export", "pos", "--side", "front", "--format", "csv", "--units", "mm",
       "--use-drill-file-origin", "-o", os.path.join(asm, "REMS-DAQ-01-pos-top.csv"), PCB)
    jlc_cpl(os.path.join(asm, "REMS-DAQ-01-pos-top.csv"), os.path.join(asm, "REMS-DAQ-01_JLCPCB_CPL.csv"))
    sh("kicad-cli", "pcb", "export", "pdf", "-l", "F.Fab,Edge.Cuts,F.Courtyard", "--ibt",
       "-o", os.path.join(asm, "REMS-DAQ-01-assembly-top.pdf"), PCB)
    d3 = os.path.join(FAB, "3d")
    os.makedirs(d3, exist_ok=True)
    env = dict(os.environ, KICAD7_3DMODEL_DIR="/usr/share/kicad/3dmodels",
               KICAD6_3DMODEL_DIR="/usr/share/kicad/3dmodels")
    r = subprocess.run(["kicad-cli", "pcb", "export", "step", "--subst-models", "--force",
                        "-o", os.path.join(d3, "REMS-DAQ-01.step"), PCB], capture_output=True, text=True, env=env)
    open(os.path.join(d3, "step_export.log"), "w").write(r.stdout + r.stderr)
    print("STEP export rc", r.returncode, "missing models:", r.stdout.count("Could not add 3D model"))
    sch = os.path.join(FAB, "schematic")
    os.makedirs(sch, exist_ok=True)
    sh("kicad-cli", "sch", "export", "pdf", "-o", os.path.join(sch, "REMS-DAQ-01-schematic.pdf"), SCH)
    # layer renders for the docs
    rd = os.path.join(FAB, "renders")
    os.makedirs(rd, exist_ok=True)
    for name, ls in [("top", "F.Cu,F.Silkscreen,F.Mask,Edge.Cuts"), ("in1_gnd", "In1.Cu,Edge.Cuts"),
                     ("in2", "In2.Cu,Edge.Cuts"), ("bottom", "B.Cu,B.Silkscreen,Edge.Cuts"),
                     ("assembly", "F.Fab,F.Courtyard,Edge.Cuts")]:
        svg = os.path.join(rd, f"REMS-DAQ-01-{name}.svg")
        extra = ["--mirror"] if name == "bottom" else []
        sh("kicad-cli", "pcb", "export", "svg", "-l", ls, "--page-size-mode", "2",
           "--exclude-drawing-sheet", *extra, "-o", svg, PCB)
        subprocess.run(["rsvg-convert", "-w", "2400", "-b", "white", svg, "-o", svg[:-4] + ".png"])
    z = os.path.join(FAB, "REMS-DAQ-01-fab-rev-A.zip")
    with zipfile.ZipFile(z, "w", zipfile.ZIP_DEFLATED) as zf:
        for f in sorted(os.listdir(g)):
            zf.write(os.path.join(g, f), f)
    print("fab zip", z, len(os.listdir(g)), "files")


def main():
    os.makedirs(FAB, exist_ok=True)
    s = drc()
    outputs()
    r = subprocess.run([sys.executable, os.path.join(HERE, "checks.py"), "--pcb"], capture_output=True, text=True)
    print(r.stdout.strip().splitlines()[-1] if r.stdout else r.stderr)
    open(os.path.join(FAB, "drc", "parity.txt"), "w").write(r.stdout + r.stderr)
    bad = s["unwaived_errors"] > 0 or (s["unconnected_pads"] or 0) > 0 or r.returncode != 0
    print("FAB RESULT:", "FAIL" if bad else "PASS")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
