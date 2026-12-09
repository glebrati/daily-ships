"""Design checks (run in CI-like fashion, exit code != 0 on failure).

1. Schematic parity: KiCad's own netlist export of the generated schematic must
   contain exactly the connectivity defined in design.py (pin for pin).
2. ERC-style rules on design.py, mirroring KiCad's pin-type matrix:
   - no single-pin nets, every non-NC pin connected (enforced at build time),
   - every net with a power_in pin has a power source (power_out pin or PWR_FLAG),
   - no output/output or output/power_out conflicts, except documented waivers
     (tri-state SPI MISO outputs that are only enabled by chip select).
3. PCB parity (optional, --pcb): every pad net in the .kicad_pcb equals design.py.

KiCad 7's CLI has no ERC/DRC commands; DRC is run through the pcbnew API
(see gen_pcb.py). These checks replace ERC and are reported as such.
"""
from __future__ import annotations

import os
import subprocess
import sys
import tempfile

import design
import kicadlib
from sexpr import find, find_all, parse

HERE = os.path.dirname(os.path.abspath(__file__))
KICAD = os.path.join(HERE, "..", "kicad")

PWR_FLAG_NETS = {"GND", "V5_SYS", "VIN_BUS", "5V_A", "3V3_A"}
# Outputs that are tri-stated by chip-select (datasheet behaviour): documented waivers.
TRISTATE_WAIVERS = {("U7", "15"), ("U8", "11"), ("U9", "11"), ("U11", "2")}


def kicad_netlist():
    with tempfile.TemporaryDirectory() as td:
        out = os.path.join(td, "n.net")
        subprocess.run(["kicad-cli", "sch", "export", "netlist", "-o", out,
                        os.path.join(KICAD, "REMS-DAQ-01.kicad_sch")], check=True, capture_output=True)
        root = parse(open(out, encoding="utf-8").read())
    nets = {}
    for n in find_all(find(root, "nets"), "net"):
        name = str(find(n, "name")[1])
        nodes = frozenset((str(find(x, "ref")[1]), str(find(x, "pin")[1])) for x in find_all(n, "node"))
        nets[name] = nodes
    return nets


def norm(name: str) -> str:
    return name.rsplit("/", 1)[-1] if name.startswith("/") else name


def check_parity(errors, info):
    kn = kicad_netlist()
    dn = {k: frozenset(v) for k, v in design.nets().items()}
    kmap = {}
    for name, nodes in kn.items():
        if name.startswith("unconnected-") or name.startswith("Net-("):
            # only allowed for pins designed as NC
            for ref, pin in nodes:
                p = design.by_ref().get(ref)
                if p and p.pins.get(pin) is not None:
                    errors.append(f"parity: {ref}.{pin} unconnected in schematic but design net {p.pins[pin]}")
            continue
        kmap[norm(name)] = frozenset(x for x in nodes if not x[0].startswith("#"))
    for net, nodes in dn.items():
        if net not in kmap:
            errors.append(f"parity: net {net} missing in KiCad netlist")
        elif kmap[net] != nodes:
            errors.append(f"parity: net {net} differs: missing {sorted(nodes - kmap[net])} extra {sorted(kmap[net] - nodes)}")
    for net in kmap:
        if net not in dn:
            errors.append(f"parity: extra net {net} in KiCad netlist {sorted(kmap[net])[:6]}")
    info.append(f"schematic parity: {len(dn)} nets / {sum(len(v) for v in dn.values())} pin connections compared "
                f"against KiCad {subprocess.run(['kicad-cli', 'version'], capture_output=True, text=True).stdout.strip()} netlist export")


def check_erc(errors, warnings, info):
    ptype = {}
    for p in design.PARTS:
        if not p.pins:
            continue
        lib, name = p.sym.split(":")
        for pin in kicadlib.pins(lib, name):
            ptype[(p.ref, pin["number"])] = pin["type"]
    nets = design.nets()
    waived = []
    for net, nodes in nets.items():
        if len(nodes) < 2:
            errors.append(f"ERC: single-pin net {net} {nodes}")
        types = [ptype.get(n, "passive") for n in nodes]
        if "power_in" in types and "power_out" not in types and net not in PWR_FLAG_NETS:
            errors.append(f"ERC: power input not driven on {net}")
        outs = [n for n, t in zip(nodes, types) if t in ("output", "power_out")]
        real_outs = [n for n in outs if n not in TRISTATE_WAIVERS]
        if len(real_outs) > 1:
            errors.append(f"ERC: output conflict on {net}: {real_outs}")
        elif len(outs) > 1:
            waived.append(f"{net}: {sorted(outs)} (tri-state while CS high)")
        if all(t in ("input",) for t in types):
            warnings.append(f"ERC: net {net} has only inputs (no driver): {nodes}")
    nc = sum(1 for p in design.PARTS for v in p.pins.values() if v is None)
    info.append(f"ERC-style: {len(nets)} nets checked, {nc} explicit no-connects, {len(waived)} waived multi-driver nets")
    for w in waived:
        info.append("  waiver: " + w)


def check_pcb(errors, info, pcb_path):
    root = parse(open(pcb_path, encoding="utf-8").read())
    dn = design.nets()
    want = {}
    for net, nodes in dn.items():
        for ref, pin in nodes:
            want[(ref, pin)] = net
    got = {}
    for fp in find_all(root, "footprint"):
        ref = None
        for pr in find_all(fp, "property"):
            if pr[1] == "Reference":
                ref = str(pr[2])
        if ref is None:
            fr = find(fp, "fp_text")
            ref = str(fr[2])
        for pad in find_all(fp, "pad"):
            num = str(pad[1])
            netn = find(pad, "net")
            if num and netn:
                got[(ref, num)] = str(netn[2])
    bad = 0
    for key, net in want.items():
        if got.get(key) != net:
            bad += 1
            if bad < 20:
                errors.append(f"PCB parity: {key[0]}.{key[1]} design {net} pcb {got.get(key)}")
    info.append(f"PCB parity: {len(want)} pad nets compared, {bad} mismatches")


def check_refs(errors, info):
    """Reference designators must be unique: parity compares by (ref, pin),
    so a duplicate would silently merge two parts."""
    seen = {}
    for p in design.PARTS:
        seen[p.ref] = seen.get(p.ref, 0) + 1
    dups = sorted(r for r, n in seen.items() if n > 1)
    for r in dups:
        errors.append(f"duplicate reference designator {r}")
    info.append(f"References: {len(seen)} unique of {len(design.PARTS)} parts")


def main():
    errors, warnings, info = [], [], []
    check_refs(errors, info)
    check_erc(errors, warnings, info)
    check_parity(errors, info)
    if "--pcb" in sys.argv:
        check_pcb(errors, info, os.path.join(KICAD, "REMS-DAQ-01.kicad_pcb"))
    for line in info:
        print(line)
    for w in warnings:
        print("WARNING", w)
    for e in errors:
        print("ERROR", e)
    print("RESULT:", "PASS" if not errors else f"FAIL ({len(errors)} errors)")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
