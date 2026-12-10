#!/usr/bin/env python3
"""Generate the REMS-DAQ-01 bill of materials.

Inputs (read only):
  hardware/gen/design.py   single source of truth (PARTS)
  hardware/bom/parts_db.py component data, prices, bench kit, issues

Outputs (hardware/bom/):
  REMS-DAQ-01_BOM.csv          full BOM, one line per (MPN, value, footprint)
  REMS-DAQ-01_BOM.xlsx         sheets: BOM, Bench kit, Summary, Assembly (JLCPCB), Issues
  REMS-DAQ-01_BOM.md           readable BOM with cost summary and line notes
  REMS-DAQ-01_JLCPCB_BOM.csv   assembly BOM: Comment, Designator, Footprint, LCSC Part #
  REMS-DAQ-01_JLCPCB_BOM_eco.csv, REMS-DAQ-01_JLCPCB_CPL_eco.csv, REMS-DAQ-01_hand_solder_eco.csv
                               economy assembly variant (jlcpcb.BASIC_EQUIV, jlcpcb.ECO_HAND)
  bench_kit.csv / bench_kit.md off-board demonstrator kit
  ISSUES.md                    issues for the lead (auto checks plus curated list)

Run from the repository root:  python3 hardware/bom/gen_bom.py
"""
from __future__ import annotations

import csv
import os
import re
import sys
from collections import Counter, OrderedDict, defaultdict

sys.dont_write_bytecode = True  # never write __pycache__ next to design.py

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
GEN_DIR = os.path.join(ROOT, "hardware", "gen")
for _p in (HERE, GEN_DIR):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import design  # noqa: E402  (hardware/gen/design.py, read only)
import jlcpcb  # noqa: E402  (JLCPCB sourcing snapshot)
import parts_db as db  # noqa: E402

BASENAME = "REMS-DAQ-01"
SHEET_ORDER = list(design.SHEETS.keys())

BOM_COLUMNS = [
    "Line", "Qty", "References", "Value", "Manufacturer", "MPN", "Description", "Key specs",
    "Package/Footprint", "Unit price USD (qty 10)", "Ext price", "Price source/date",
    "DigiKey link", "Mouser link", "LCSC link", "Selection reason", "Alternates", "DNP",
    "Verified", "Source/note",
    # extra columns (after the required set)
    "Unit price USD (qty 100)", "Ext price (qty 100)", "Qty 100 price source",
    "Category", "Sheet", "Lifecycle", "LCSC Part # (verified)",
]
JLC_COLUMNS = ["Comment", "Designator", "Footprint", "LCSC Part #"]
KIT_COLUMNS = [
    "Item", "Qty", "Description", "Example part / MPN", "Manufacturer", "Key specs",
    "Unit price USD", "Ext price", "Price source/date", "DigiKey link", "Mouser link", "LCSC link",
    "Mates with / used for", "Optional", "Verified", "Source/note",
]
VERIFIED_VALUES = ("Y", "partial", "N")


# --------------------------------------------------------------------------
# helpers
# --------------------------------------------------------------------------
def ref_key(ref: str):
    m = re.match(r"([A-Za-z_]+)(\d+)$", ref)
    return (m.group(1), int(m.group(2))) if m else (ref, 0)


def clean_text(s: str) -> str:
    """House style: no em/en dash; a spaced hyphen used as minus becomes 'minus'."""
    s = (s or "").replace("\u2014", ", ").replace("\u2013", "..")
    return s.replace(" - ", " minus ").strip()


def price_basis(src: str) -> str:
    s = (src or "").lower()
    if s.startswith("not purchased"):
        return "not purchased"
    if s.startswith("estimate"):
        return "estimate"
    if "lead snapshot" in s:
        return "lead snapshot"
    if "seen" in s:
        return "seen listing"
    return "other"


def fmt_money(x: float, nd: int = 2) -> str:
    return f"{x:,.{nd}f}"


# --------------------------------------------------------------------------
# BOM model
# --------------------------------------------------------------------------
def group_parts(parts):
    groups: "OrderedDict[tuple, list]" = OrderedDict()
    for p in parts:
        groups.setdefault((p.mpn, p.value, p.fp), []).append(p)
    return groups


def selection_reason(parts, entry) -> str:
    by_why: "OrderedDict[str, list]" = OrderedDict()
    for p in sorted(parts, key=lambda q: ref_key(q.ref)):
        w = clean_text(p.why)
        if w:
            by_why.setdefault(w, []).append(p.ref)
    base = clean_text(entry.get("why", ""))
    if not by_why:
        return base or f"Selected for: {entry['key_specs']} (no rationale recorded in design.py)."
    if len(by_why) == 1 and not base:
        (w, refs), = by_why.items()
        return w if len(refs) == len(parts) else f"{', '.join(refs)}: {w}"
    notes = "; ".join(f"{', '.join(refs)}: {w.rstrip('.')}" for w, refs in by_why.items()) + "."
    return f"{base} Design notes: {notes}" if base else f"Design notes: {notes}"


def build_lines(parts=None):
    parts = list(design.PARTS if parts is None else parts)
    lines = []
    for (mpn, value, fp), grp in group_parts(parts).items():
        grp = sorted(grp, key=lambda q: ref_key(q.ref))
        entry = db.lookup(mpn)
        unknown = entry is None
        if unknown:
            entry = dict(category="Unknown", package="?", key_specs="unknown", verified="N",
                         spec_src="FLAGGED: MPN not in parts_db; add an entry.", lifecycle="unknown",
                         p10=0.0, p10_src="estimate: none (MPN not in parts_db)", p100=0.0, p100_src="",
                         lcsc="", lcsc_src="", alternates="", why="")
        first = grp[0]
        qty = len(grp)
        p10 = float(entry["p10"])
        if entry.get("p100") is None:
            factor = db.MODEL_FACTOR_PASSIVE if entry["category"] in db.PASSIVE_CATEGORIES else db.MODEL_FACTOR_OTHER
            p100 = round(p10 * factor, 4)
            p100_src = f"model: qty 10 price x {factor:.2f} (assumed price break, not seen)"
        else:
            p100 = float(entry["p100"])
            p100_src = entry["p100_src"]
        links = db.search_links(mpn) if mpn else {"digikey": "", "mouser": "", "lcsc": ""}
        note = clean_text(entry["spec_src"])
        if entry.get("lcsc_src") and not entry.get("lcsc"):
            note += f" LCSC: {clean_text(entry['lcsc_src'])}."
        sheets = sorted({p.sheet for p in grp}, key=SHEET_ORDER.index)
        lines.append(dict(
            refs=[p.ref for p in grp], qty=qty, value=value, mfr=first.mfr, mpn=mpn,
            desc=clean_text(first.desc), key_specs=clean_text(entry["key_specs"]),
            package_fp=f"{entry['package']} / {fp}", fp=fp,
            p10=p10, ext10=round(qty * p10, 4), p10_src=clean_text(entry["p10_src"]),
            p100=p100, ext100=round(qty * p100, 4), p100_src=clean_text(p100_src),
            dk=links["digikey"], mouser=links["mouser"], lcsc_link=links["lcsc"],
            why=selection_reason(grp, entry), alternates=clean_text(entry.get("alternates", "")),
            dnp="Y" if any(p.dnp for p in grp) else "N",
            verified=entry["verified"], note=note,
            category=entry["category"], sheets=sheets, sheet_of={p.ref: p.sheet for p in grp},
            lifecycle=clean_text(entry.get("lifecycle", "")), lcsc=entry.get("lcsc", ""),
            unknown=unknown, pcb_feature=(mpn == ""),
        ))
    lines.sort(key=lambda ln: ref_key(ln["refs"][0]))
    for i, ln in enumerate(lines, start=1):
        ln["line"] = i
    return lines


def buy_qty_5(ln) -> int:
    if ln["pcb_feature"]:
        return 0
    n = 5 * ln["qty"]
    if ln["category"] in db.PASSIVE_CATEGORIES:
        n = max(n, db.MIN_BUY_PASSIVE)
    return n


def build_kit():
    rows = []
    for i, k in enumerate(db.BENCH_KIT, start=1):
        mpn = k["example_mpn"]
        is_mpn = bool(mpn) and " " not in mpn  # a real MPN token, not a product name
        links = db.search_links(mpn) if is_mpn else {"digikey": "", "mouser": "", "lcsc": ""}
        rows.append(dict(
            n=i, item=k["item"], qty=k["qty"], description=clean_text(k["description"]),
            mpn=mpn, mfr=k["mfr"], key_specs=clean_text(k["key_specs"]),
            unit=float(k["unit_price"]), ext=round(k["qty"] * float(k["unit_price"]), 2),
            price_src=clean_text(k["price_src"]), dk=links["digikey"], mouser=links["mouser"],
            lcsc_link=links["lcsc"], mates=clean_text(k["mates"]), optional="Y" if k["optional"] else "N",
            verified=k["verified"], note=clean_text(k["note"]),
        ))
    return rows


def summarize(lines, kit):
    parts_total = sum(ln["qty"] for ln in lines)
    per_board_10 = sum(ln["ext10"] for ln in lines)
    per_board_100 = sum(ln["ext100"] for ln in lines)
    build5_components = sum(buy_qty_5(ln) * ln["p10"] for ln in lines)
    build100_components = sum(100 * ln["qty"] * ln["p100"] for ln in lines)
    fab = db.PCB_FAB
    by_sheet = OrderedDict((s, {"parts": 0, "q10": 0.0, "q100": 0.0}) for s in SHEET_ORDER)
    by_cat: dict = defaultdict(lambda: {"parts": 0, "lines": 0, "q10": 0.0, "q100": 0.0})
    basis = defaultdict(float)
    for ln in lines:
        for ref in ln["refs"]:
            s = by_sheet[ln["sheet_of"][ref]]
            s["parts"] += 1
            s["q10"] += ln["p10"]
            s["q100"] += ln["p100"]
        c = by_cat[ln["category"]]
        c["parts"] += ln["qty"]
        c["lines"] += 1
        c["q10"] += ln["ext10"]
        c["q100"] += ln["ext100"]
        basis[price_basis(ln["p10_src"])] += ln["ext10"]
    vl = Counter(ln["verified"] for ln in lines)
    vp = Counter()
    for ln in lines:
        vp[ln["verified"]] += ln["qty"]
    purchased = [ln for ln in lines if not ln["pcb_feature"]]
    vl_purchased = Counter(ln["verified"] for ln in purchased)
    roll = OrderedDict()
    for ln in purchased:
        r = roll.setdefault(ln["mpn"], {"mpn": ln["mpn"], "mfr": ln["mfr"], "qty": 0, "refs": [], "p10": ln["p10"]})
        r["qty"] += ln["qty"]
        r["refs"] += ln["refs"]
    kit_req = sum(k["ext"] for k in kit if k["optional"] == "N")
    kit_opt = sum(k["ext"] for k in kit if k["optional"] == "Y")
    return dict(
        parts=parts_total, lines=len(lines), purchased_lines=len(purchased),
        unique_mpns=len(roll),
        per_board_q10=round(per_board_10, 2), per_board_q100=round(per_board_100, 2),
        build5_components=round(build5_components, 2), build5_pcb=fab["proto_total"],
        build5_total=round(build5_components + fab["proto_total"], 2),
        build5_per_board=round((build5_components + fab["proto_total"]) / fab["proto_qty"], 2),
        build100_components=round(build100_components, 2), build100_pcb=fab["volume_total"],
        build100_total=round(build100_components + fab["volume_total"], 2),
        build100_per_board=round((build100_components + fab["volume_total"]) / fab["volume_qty"], 2),
        kit_required=round(kit_req, 2), kit_optional=round(kit_opt, 2),
        by_sheet=by_sheet, by_cat=dict(sorted(by_cat.items(), key=lambda kv: -kv[1]["q10"])),
        basis=dict(basis), verified_lines=dict(vl), verified_parts=dict(vp),
        verified_purchased_lines=dict(vl_purchased),
        kit_verified=dict(Counter(k["verified"] for k in kit)),
        rollup=roll,
    )


def auto_issues(parts):
    out = []
    c = Counter(p.ref for p in parts)
    dups = sorted([r for r, n in c.items() if n > 1], key=ref_key)
    out.append(("Duplicate reference designators", ", ".join(dups) if dups else
                f"none ({len(parts)} parts, {len(c)} unique references)"))
    empty = sorted([p.ref for p in parts if not p.mpn and not p.dnp], key=ref_key)
    out.append(("Empty MPN on non DNP parts", ", ".join(empty) + " (PCB features, see I-02)" if empty else "none"))
    unknown = sorted({p.mpn for p in parts if p.mpn and db.lookup(p.mpn) is None})
    out.append(("MPNs without a parts_db entry", ", ".join(unknown) if unknown else "none"))
    dnp = sorted([p.ref for p in parts if p.dnp], key=ref_key)
    out.append(("DNP parts", ", ".join(dnp) if dnp else "none"))
    return out


def build_all():
    parts = list(design.PARTS)
    lines = build_lines(parts)
    kit = build_kit()
    summary = summarize(lines, kit)
    return dict(parts=parts, lines=lines, kit=kit, summary=summary, auto_issues=auto_issues(parts))


# --------------------------------------------------------------------------
# writers
# --------------------------------------------------------------------------
def bom_row(ln):
    return [
        ln["line"], ln["qty"], ", ".join(ln["refs"]), ln["value"], ln["mfr"], ln["mpn"], ln["desc"],
        ln["key_specs"], ln["package_fp"], f"{ln['p10']:.4f}", f"{ln['ext10']:.4f}", ln["p10_src"],
        ln["dk"], ln["mouser"], ln["lcsc_link"], ln["why"], ln["alternates"], ln["dnp"],
        ln["verified"], ln["note"],
        f"{ln['p100']:.4f}", f"{ln['ext100']:.4f}", ln["p100_src"], ln["category"],
        ", ".join(ln["sheets"]), ln["lifecycle"], ln["lcsc"],
    ]


def jlc_rows(lines):
    rows = []
    for ln in lines:
        if ln["pcb_feature"] or ln["dnp"] == "Y":
            continue
        if all(r.startswith("TP") for r in ln["refs"]):
            continue    # test points stay bare pads: not in the JLCPCB CPL either (fab.py jlc_cpl)
        fp = ln["fp"].split(":", 1)[-1]
        src = jlcpcb.SOURCING.get(ln["mpn"])
        comment = ln["value"] if not src or src["kind"] == "exact" else f"{ln['value']} ({src['mpn']})"
        rows.append([comment, ",".join(ln["refs"]), fp, src["lcsc"] if src else ln["lcsc"]])
    return rows


def jlc_rows_eco(lines):
    """Economy variant: basic equivalents where they exist, hand soldered parts left off."""
    rows = []
    for ln in lines:
        if ln["pcb_feature"] or ln["dnp"] == "Y":
            continue
        if all(r.startswith("TP") for r in ln["refs"]):
            continue
        refs = [r for r in ln["refs"] if r not in jlcpcb.ECO_HAND]
        if not refs:
            continue
        fp = ln["fp"].split(":", 1)[-1]
        src = jlcpcb.eco_source(ln["mpn"])
        comment = ln["value"] if not src or src["kind"] == "exact" else f"{ln['value']} ({src['mpn']})"
        rows.append([comment, ",".join(refs), fp, src["lcsc"] if src else ln["lcsc"]])
    return rows


def cpl_rows_eco(cpl_path, keep):
    with open(cpl_path, newline="", encoding="utf-8") as f:
        rd = csv.reader(f)
        header = next(rd)
        rows = [r for r in rd if r[0] in keep]
    return header, rows


HAND_COLUMNS = ["Designator", "Qty per board", "Value", "Manufacturer", "MPN", "LCSC Part #", "Why by hand"]


def hand_rows_eco(lines):
    rows = []
    for ln in lines:
        refs = [r for r in ln["refs"] if r in jlcpcb.ECO_HAND]
        if not refs:
            continue
        src = jlcpcb.SOURCING.get(ln["mpn"])
        rows.append([",".join(refs), len(refs), ln["value"], ln["mfr"], ln["mpn"],
                     src["lcsc"] if src else ln["lcsc"], jlcpcb.ECO_HAND[refs[0]]])
    return rows


def kit_row(k):
    return [k["item"], k["qty"], k["description"], k["mpn"], k["mfr"], k["key_specs"],
            f"{k['unit']:.2f}", f"{k['ext']:.2f}", k["price_src"], k["dk"], k["mouser"], k["lcsc_link"],
            k["mates"], k["optional"], k["verified"], k["note"]]


def write_csv(path, header, rows):
    with open(path, "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(header)
        w.writerows(rows)


def md_cell(s) -> str:
    return str(s).replace("|", "\\|").replace("\n", " ")


def md_table(header, rows) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(md_cell(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


CAVEATS = [
    "Prices are indicative snapshots, not quotes. Sources per line: lead snapshot (DigiKey qty 10, 2026-12), "
    "a search result snippet seen on 2026-12-09 (cached distributor pages, capture date unknown), or an estimate "
    "for the part class. Ranges were resolved to the upper value.",
    "Qty 100 prices are modelled (qty 10 price x 0.75 for semiconductors and electromechanical parts, x 0.40 for "
    "chip passives) unless a tier price was seen. They are planning numbers only.",
    "Verified = Y means the key specs were confirmed from the lead's datasheet extracts or a listing seen in this "
    "session AND the MPN as written exists. partial means an open point remains. N means nothing was confirmed "
    "in this session.",
    "LCSC part numbers are filled only when the listing for that exact MPN was seen; blanks are deliberate.",
    "PCB fabrication figures are estimates derived from published promotional and example prices (see basis); "
    "assembly, stencil, shipping of parts, duties and taxes are excluded.",
    "Lifecycle and stock change quickly. Recheck every line on the distributor before ordering.",
]


def write_md(path, data):
    lines, s = data["lines"], data["summary"]
    fab = db.PCB_FAB
    out = [
        f"# {BASENAME} rev A bill of materials",
        "",
        f"Generated by `hardware/bom/gen_bom.py` from `hardware/gen/design.py` and `hardware/bom/parts_db.py` "
        f"(data snapshot {db.SNAPSHOT_DATE}). Do not edit by hand; edit `parts_db.py` and regenerate.",
        "",
        f"{s['parts']} placed items on {s['lines']} BOM lines ({s['purchased_lines']} purchased lines, "
        f"{s['unique_mpns']} distinct MPNs). Grouping key: MPN + value + footprint.",
        "",
        "## Cost summary (indicative, USD)",
        "",
        md_table(["Scenario", "Components", "PCB fab (estimate)", "Total", "Per board"], [
            ["Board BOM, qty 10 unit prices", fmt_money(s["per_board_q10"]), "", "", fmt_money(s["per_board_q10"])],
            ["Board BOM, qty 100 unit prices", fmt_money(s["per_board_q100"]), "", "", fmt_money(s["per_board_q100"])],
            [f"Prototype build of {fab['proto_qty']} boards (qty 10 prices, passives min 10 per line)",
             fmt_money(s["build5_components"]), fmt_money(s["build5_pcb"]), fmt_money(s["build5_total"]),
             fmt_money(s["build5_per_board"])],
            [f"Build of {fab['volume_qty']} boards (qty 100 prices)", fmt_money(s["build100_components"]),
             fmt_money(s["build100_pcb"]), fmt_money(s["build100_total"]), fmt_money(s["build100_per_board"])],
            ["Bench kit, one set (required items)", fmt_money(s["kit_required"]), "", fmt_money(s["kit_required"]), ""],
            ["Bench kit, optional items", fmt_money(s["kit_optional"]), "", fmt_money(s["kit_optional"]), ""],
        ]),
        "",
        f"PCB fab: {fab['spec']}. Prototype basis: {fab['proto_basis']} Volume basis: {fab['volume_basis']} "
        f"Excluded: {fab['excluded']}",
        "",
        "Price basis of the per board cost (qty 10): " + ", ".join(
            f"{k} USD {fmt_money(v)}" for k, v in sorted(s["basis"].items(), key=lambda kv: -kv[1])) + ".",
        "",
        "Verified (lines): " + ", ".join(f"{k} = {s['verified_lines'].get(k, 0)}" for k in VERIFIED_VALUES)
        + f"; purchased lines only: " + ", ".join(
            f"{k} = {s['verified_purchased_lines'].get(k, 0)}" for k in VERIFIED_VALUES)
        + "; placed items: " + ", ".join(f"{k} = {s['verified_parts'].get(k, 0)}" for k in VERIFIED_VALUES) + ".",
        "",
        "### Cost by sheet (per board)",
        "",
        md_table(["Sheet", "Description", "Parts", "USD at qty 10", "USD at qty 100"], [
            [k, design.SHEETS[k], v["parts"], fmt_money(v["q10"]), fmt_money(v["q100"])]
            for k, v in s["by_sheet"].items()]),
        "",
        "### Cost by category (per board)",
        "",
        md_table(["Category", "Lines", "Parts", "USD at qty 10", "USD at qty 100"], [
            [k, v["lines"], v["parts"], fmt_money(v["q10"]), fmt_money(v["q100"])] for k, v in s["by_cat"].items()]),
        "",
        "## Caveats",
        "",
    ]
    out += [f"* {c}" for c in CAVEATS]
    out += [
        "",
        "## BOM",
        "",
        "Full columns (description, links, alternates, sources) are in the CSV and XLSX. Unit and extended prices "
        "are per board at qty 10 pricing.",
        "",
        md_table(["Line", "Qty", "References", "Value", "Manufacturer", "MPN", "Package", "Unit USD", "Ext USD",
                  "Verified"],
                 [[ln["line"], ln["qty"], ", ".join(ln["refs"]), ln["value"], ln["mfr"], ln["mpn"] or "(none)",
                   ln["package_fp"].split(" / ")[0], f"{ln['p10']:.4f}", f"{ln['ext10']:.2f}", ln["verified"]]
                  for ln in lines]
                 + [["", s["parts"], "TOTAL per board", "", "", "", "", "", fmt_money(s["per_board_q10"]), ""]]),
        "",
        "## Purchase roll-up by MPN (one board)",
        "",
        md_table(["MPN", "Manufacturer", "Qty", "References"],
                 [[r["mpn"], r["mfr"], r["qty"], ", ".join(sorted(r["refs"], key=ref_key))]
                  for r in sorted(s["rollup"].values(), key=lambda r: r["mpn"].lower())]),
        "",
        "## Line notes",
        "",
    ]
    for ln in lines:
        out += [
            f"**Line {ln['line']}: {ln['mpn'] or '(no MPN)'}** ({', '.join(ln['refs'])})",
            "",
            f"* Key specs: {ln['key_specs']}",
            f"* Selection reason: {ln['why']}",
            f"* Price qty 10: USD {ln['p10']:.4f}; source: {ln['p10_src']}",
            f"* Price qty 100: USD {ln['p100']:.4f}; source: {ln['p100_src']}",
            f"* Lifecycle: {ln['lifecycle']}",
        ]
        if ln["alternates"]:
            out.append(f"* Alternates: {ln['alternates']}")
        if ln["lcsc"]:
            out.append(f"* LCSC: {ln['lcsc']} (verified listing)")
        out += [f"* Verified: {ln['verified']}. Source/note: {ln['note']}", ""]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out).rstrip() + "\n")


def write_kit_md(path, data):
    kit, s = data["kit"], data["summary"]
    out = [
        f"# {BASENAME} bench kit (off board)",
        "",
        "Safe demonstrator parts only: thermocouples, a low pressure gauge sensor driven by a hand syringe, "
        "potentiometers as signal simulators, a display and low voltage supplies. Nothing for combustion, "
        "propellants, ignition, propulsion or pressure vessels.",
        "",
        f"Generated by `hardware/bom/gen_bom.py` from `parts_db.BENCH_KIT` (snapshot {db.SNAPSHOT_DATE}).",
        "",
        f"Required items total USD {fmt_money(s['kit_required'])}; optional items USD {fmt_money(s['kit_optional'])} "
        "(indicative; estimates are marked).",
        "",
        md_table(["#", "Item", "Qty", "Example part / MPN", "Unit USD", "Ext USD", "Mates with / used for",
                  "Optional", "Verified"],
                 [[k["n"], k["item"], k["qty"], k["mpn"] or "(generic)", f"{k['unit']:.2f}", f"{k['ext']:.2f}",
                   k["mates"], k["optional"], k["verified"]] for k in kit]),
        "",
        "## Item notes",
        "",
    ]
    for k in kit:
        out += [
            f"**{k['n']}. {k['item']}**",
            "",
            f"* Description: {k['description']}",
            f"* Key specs: {k['key_specs']}",
            f"* Price: USD {k['unit']:.2f} each; source: {k['price_src']}",
            f"* Verified: {k['verified']}. Note: {k['note']}",
            "",
        ]
    out += [
        "## Mating connector check",
        "",
        "| Board ref | Board header | Mating plug | Pitch | Qty per board |",
        "|---|---|---|---|---|",
        "| J1 | 1757242 MSTBA 2,5/2-G-5,08 | 1757019 MSTB 2,5/2-ST-5,08 | 5.08 mm | 1 |",
        "| J8, J9 | 1844210 MC 1,5/2-G-3,5 | 1840366 MC 1,5/2-ST-3,5 | 3.5 mm | 2 |",
        "| J5, J10..J13 | 1844223 MC 1,5/3-G-3,5 | 1840379 MC 1,5/3-ST-3,5 | 3.5 mm | 5 |",
        "| J2 | FTSH-105-01-F-DV-K (ARM 10 pin) | STDC14 to 10 pin cable | 1.27 mm | 1 |",
        "| J3 | TSW-103-07-G-S | USB to UART cable (optional) | 2.54 mm | 1 |",
        "| J4 | TYPE-C-31-M-12 | USB-C cable | | 1 |",
        "| J6 | TSW-108-07-G-S | 8 way jumper cable to display | 2.54 mm | 1 |",
        "| J7 | SM04B-SRSS-TB | Qwiic cable (optional) | 1.0 mm | 1 |",
        "",
        "1840366 and 1840379 are cable plugs with 3.5 mm pitch (MC ...-ST-3,5). A 3.81 mm plug (MC ...-ST-3,81) does "
        "not mate with the 3.5 mm headers on the board. 1840379 is not a header.",
    ]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out).rstrip() + "\n")


def write_issues_md(path, data):
    s = data["summary"]
    out = [
        f"# {BASENAME} BOM: issues for the lead",
        "",
        f"Generated by `hardware/bom/gen_bom.py` (snapshot {db.SNAPSHOT_DATE}). design.py was not modified; "
        "these are findings for the owner of design.py.",
        "",
        "## Automatic checks on design.py",
        "",
        md_table(["Check", "Result"], data["auto_issues"]),
        "",
        "## Findings",
        "",
        md_table(["ID", "Status", "Refs", "Finding"],
                 [[i["id"], i["status"], i["refs"], clean_text(i["text"])] for i in db.ISSUES]),
        "",
        "## Verification coverage",
        "",
        "Lines: " + ", ".join(f"{k} = {s['verified_lines'].get(k, 0)}" for k in VERIFIED_VALUES)
        + " (the PCB feature lines H and FID count as N: nothing to verify).",
        "",
        "Bench kit items: " + ", ".join(f"{k} = {s['kit_verified'].get(k, 0)}" for k in VERIFIED_VALUES) + ".",
    ]
    with open(path, "w", encoding="utf-8") as f:
        f.write("\n".join(out).rstrip() + "\n")


# --------------------------------------------------------------------------
# XLSX
# --------------------------------------------------------------------------
def write_xlsx(path, data):
    from openpyxl import Workbook
    from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
    from openpyxl.utils import get_column_letter

    lines, kit, s = data["lines"], data["kit"], data["summary"]
    wb = Workbook()
    head_font = Font(bold=True, color="FFFFFF")
    head_fill = PatternFill("solid", fgColor="1F4E78")
    bold = Font(bold=True)
    top = Border(top=Side(style="thin"))
    wrap_top = Alignment(wrap_text=True, vertical="top")
    money2 = '"$"#,##0.00'
    money4 = '"$"#,##0.0000'
    fills = {"Y": PatternFill("solid", fgColor="E2EFDA"), "partial": PatternFill("solid", fgColor="FFF2CC"),
             "N": PatternFill("solid", fgColor="FCE4D6")}

    def header(ws, cols, widths):
        ws.append(cols)
        for i, c in enumerate(cols, start=1):
            cell = ws.cell(row=1, column=i)
            cell.font, cell.fill = head_font, head_fill
            cell.alignment = Alignment(wrap_text=True, vertical="center")
            ws.column_dimensions[get_column_letter(i)].width = widths.get(c, 14)
        ws.row_dimensions[1].height = 32

    # ---- BOM
    ws = wb.active
    ws.title = "BOM"
    widths = {"Line": 6, "Qty": 6, "References": 22, "Value": 14, "Manufacturer": 18, "MPN": 22,
              "Description": 34, "Key specs": 44, "Package/Footprint": 34, "Unit price USD (qty 10)": 12,
              "Ext price": 11, "Price source/date": 36, "DigiKey link": 20, "Mouser link": 20, "LCSC link": 20,
              "Selection reason": 50, "Alternates": 36, "DNP": 6, "Verified": 9, "Source/note": 50,
              "Unit price USD (qty 100)": 12, "Ext price (qty 100)": 11, "Qty 100 price source": 30,
              "Category": 16, "Sheet": 14, "Lifecycle": 28, "LCSC Part # (verified)": 12}
    header(ws, BOM_COLUMNS, widths)
    col = {c: i + 1 for i, c in enumerate(BOM_COLUMNS)}
    for ln in lines:
        row = bom_row(ln)
        for c in ("Unit price USD (qty 10)", "Ext price", "Unit price USD (qty 100)", "Ext price (qty 100)"):
            row[col[c] - 1] = float(row[col[c] - 1])
        ws.append(row)
        r = ws.max_row
        for c in range(1, len(BOM_COLUMNS) + 1):
            ws.cell(row=r, column=c).alignment = wrap_top
        for c in ("Unit price USD (qty 10)", "Unit price USD (qty 100)"):
            ws.cell(row=r, column=col[c]).number_format = money4
        for c in ("Ext price", "Ext price (qty 100)"):
            ws.cell(row=r, column=col[c]).number_format = money2
        for c in ("DigiKey link", "Mouser link", "LCSC link"):
            cell = ws.cell(row=r, column=col[c])
            if cell.value:
                cell.hyperlink = cell.value
                cell.font = Font(color="0563C1", underline="single")
        ws.cell(row=r, column=col["Verified"]).fill = fills.get(ln["verified"], PatternFill())
    last = ws.max_row
    ws.auto_filter.ref = f"A1:{get_column_letter(len(BOM_COLUMNS))}{last}"
    ws.freeze_panes = "D2"
    tr = last + 2  # one blank row, then totals (an empty append does not move max_row)
    ws.cell(row=tr, column=col["Qty"], value=s["parts"])
    ws.cell(row=tr, column=col["References"], value="TOTAL per board (computed by gen_bom.py)")
    ws.cell(row=tr, column=col["Ext price"], value=s["per_board_q10"]).number_format = money2
    ws.cell(row=tr, column=col["Ext price (qty 100)"], value=s["per_board_q100"]).number_format = money2
    for c in range(1, len(BOM_COLUMNS) + 1):
        ws.cell(row=tr, column=c).font = bold
        ws.cell(row=tr, column=c).border = top

    # ---- Bench kit
    wk = wb.create_sheet("Bench kit")
    kw = {"Item": 30, "Qty": 6, "Description": 44, "Example part / MPN": 26, "Manufacturer": 20, "Key specs": 46,
          "Unit price USD": 11, "Ext price": 11, "Price source/date": 44, "DigiKey link": 20, "Mouser link": 20,
          "LCSC link": 20, "Mates with / used for": 34, "Optional": 9, "Verified": 9, "Source/note": 60}
    header(wk, KIT_COLUMNS, kw)
    kc = {c: i + 1 for i, c in enumerate(KIT_COLUMNS)}
    for k in kit:
        row = kit_row(k)
        row[kc["Unit price USD"] - 1] = k["unit"]
        row[kc["Ext price"] - 1] = k["ext"]
        wk.append(row)
        r = wk.max_row
        for c in range(1, len(KIT_COLUMNS) + 1):
            wk.cell(row=r, column=c).alignment = wrap_top
        wk.cell(row=r, column=kc["Unit price USD"]).number_format = money2
        wk.cell(row=r, column=kc["Ext price"]).number_format = money2
        for c in ("DigiKey link", "Mouser link", "LCSC link"):
            cell = wk.cell(row=r, column=kc[c])
            if cell.value:
                cell.hyperlink = cell.value
                cell.font = Font(color="0563C1", underline="single")
        wk.cell(row=r, column=kc["Verified"]).fill = fills.get(k["verified"], PatternFill())
    wk.auto_filter.ref = f"A1:{get_column_letter(len(KIT_COLUMNS))}{wk.max_row}"
    wk.freeze_panes = "B2"
    wk.append([])
    for label, val in (("TOTAL required items", s["kit_required"]), ("TOTAL optional items", s["kit_optional"])):
        wk.append([label])
        r = wk.max_row
        wk.cell(row=r, column=kc["Ext price"], value=val).number_format = money2
        for c in range(1, len(KIT_COLUMNS) + 1):
            wk.cell(row=r, column=c).font = bold

    # ---- Summary
    sm = wb.create_sheet("Summary")
    sm.column_dimensions["A"].width = 58
    for c in "BCDE":
        sm.column_dimensions[c].width = 18
    fab = db.PCB_FAB

    def title(text):
        sm.append([text])
        sm.cell(row=sm.max_row, column=1).font = Font(bold=True, size=12)

    def table(head, rows, money_cols=()):
        sm.append(head)
        r0 = sm.max_row
        for i in range(1, len(head) + 1):
            sm.cell(row=r0, column=i).font, sm.cell(row=r0, column=i).fill = head_font, head_fill
        for row in rows:
            sm.append(row)
            r = sm.max_row
            for i in money_cols:
                sm.cell(row=r, column=i).number_format = money2
        sm.append([])

    title(f"{BASENAME} rev A cost summary (indicative, USD, snapshot {db.SNAPSHOT_DATE})")
    sm.append([f"{s['parts']} placed items, {s['lines']} lines, {s['purchased_lines']} purchased lines, "
               f"{s['unique_mpns']} distinct MPNs. Values computed by gen_bom.py."])
    sm.append([])
    title("Build scenarios")
    table(["Scenario", "Components", "PCB fab (estimate)", "Total", "Per board"], [
        ["Board BOM at qty 10 unit prices", s["per_board_q10"], None, None, s["per_board_q10"]],
        ["Board BOM at qty 100 unit prices", s["per_board_q100"], None, None, s["per_board_q100"]],
        [f"Prototype build, {fab['proto_qty']} boards (qty 10 prices, passives min 10 per line)",
         s["build5_components"], s["build5_pcb"], s["build5_total"], s["build5_per_board"]],
        [f"Build of {fab['volume_qty']} boards (qty 100 prices)", s["build100_components"], s["build100_pcb"],
         s["build100_total"], s["build100_per_board"]],
        ["Bench kit, required items (one set)", s["kit_required"], None, s["kit_required"], None],
        ["Bench kit, optional items", s["kit_optional"], None, s["kit_optional"], None],
    ], money_cols=(2, 3, 4, 5))
    title("Cost by sheet (per board)")
    table(["Sheet", "Parts", "USD at qty 10", "USD at qty 100", "Description"],
          [[k, v["parts"], round(v["q10"], 2), round(v["q100"], 2), design.SHEETS[k]] for k, v in s["by_sheet"].items()],
          money_cols=(3, 4))
    title("Cost by category (per board)")
    table(["Category", "Lines", "Parts", "USD at qty 10", "USD at qty 100"],
          [[k, v["lines"], v["parts"], round(v["q10"], 2), round(v["q100"], 2)] for k, v in s["by_cat"].items()],
          money_cols=(4, 5))
    title("Price basis of the per board cost at qty 10")
    table(["Basis", "USD", "Share"],
          [[k, round(v, 2), f"{100 * v / s['per_board_q10']:.0f} %"]
           for k, v in sorted(s["basis"].items(), key=lambda kv: -kv[1])], money_cols=(2,))
    title("Verification coverage")
    table(["Verified", "BOM lines", "Purchased lines", "Placed items", "Bench kit items"],
          [[k, s["verified_lines"].get(k, 0), s["verified_purchased_lines"].get(k, 0), s["verified_parts"].get(k, 0),
            s["kit_verified"].get(k, 0)] for k in VERIFIED_VALUES])
    title("PCB fabrication estimate")
    for label, text in (("Spec", fab["spec"]), ("Prototype basis", fab["proto_basis"]),
                        ("Volume basis", fab["volume_basis"]), ("Excluded", fab["excluded"])):
        sm.append([f"{label}: {text}"])
        sm.cell(row=sm.max_row, column=1).alignment = Alignment(wrap_text=True, vertical="top")
        sm.row_dimensions[sm.max_row].height = 45
    sm.append([])
    title("Caveats")
    for c in CAVEATS:
        sm.append([c])
        sm.cell(row=sm.max_row, column=1).alignment = Alignment(wrap_text=True, vertical="top")
        sm.row_dimensions[sm.max_row].height = 45

    # ---- Assembly (JLCPCB)
    wj = wb.create_sheet("Assembly (JLCPCB)")
    header(wj, JLC_COLUMNS, {"Comment": 18, "Designator": 40, "Footprint": 50, "LCSC Part #": 14})
    for row in jlc_rows(lines):
        wj.append(row)
    wj.freeze_panes = "A2"
    wj.auto_filter.ref = f"A1:D{wj.max_row}"

    # ---- Issues
    wi = wb.create_sheet("Issues")
    header(wi, ["ID", "Status", "Refs", "Finding"], {"ID": 7, "Status": 22, "Refs": 26, "Finding": 120})
    for i in db.ISSUES:
        wi.append([i["id"], i["status"], i["refs"], clean_text(i["text"])])
        for c in range(1, 5):
            wi.cell(row=wi.max_row, column=c).alignment = wrap_top
    wi.freeze_panes = "A2"

    wb.properties.title = f"{BASENAME} BOM"
    wb.save(path)


def write_all(outdir=HERE, data=None):
    data = data or build_all()
    os.makedirs(outdir, exist_ok=True)
    p = lambda name: os.path.join(outdir, name)  # noqa: E731
    write_csv(p(f"{BASENAME}_BOM.csv"), BOM_COLUMNS, [bom_row(ln) for ln in data["lines"]])
    write_csv(p(f"{BASENAME}_JLCPCB_BOM.csv"), JLC_COLUMNS, jlc_rows(data["lines"]))
    eco = jlc_rows_eco(data["lines"])
    write_csv(p(f"{BASENAME}_JLCPCB_BOM_eco.csv"), JLC_COLUMNS, eco)
    keep = {r for row in eco for r in row[1].split(",")}
    cpl_head, cpl = cpl_rows_eco(os.path.join(ROOT, "hardware", "fab", "assembly", f"{BASENAME}_JLCPCB_CPL.csv"), keep)
    write_csv(p(f"{BASENAME}_JLCPCB_CPL_eco.csv"), cpl_head, cpl)
    write_csv(p(f"{BASENAME}_hand_solder_eco.csv"), HAND_COLUMNS, hand_rows_eco(data["lines"]))
    write_csv(p("bench_kit.csv"), KIT_COLUMNS, [kit_row(k) for k in data["kit"]])
    write_md(p(f"{BASENAME}_BOM.md"), data)
    write_kit_md(p("bench_kit.md"), data)
    write_issues_md(p("ISSUES.md"), data)
    write_xlsx(p(f"{BASENAME}_BOM.xlsx"), data)
    return data


def main():
    data = write_all()
    s = data["summary"]
    print(f"{BASENAME} BOM: {s['parts']} parts on {s['lines']} lines "
          f"({s['purchased_lines']} purchased, {s['unique_mpns']} distinct MPNs)")
    print("  Verified lines: " + ", ".join(f"{k}={s['verified_lines'].get(k, 0)}" for k in VERIFIED_VALUES))
    print(f"  Per board: USD {s['per_board_q10']:.2f} (qty 10 prices), USD {s['per_board_q100']:.2f} (qty 100 prices)")
    print(f"  5 board build: USD {s['build5_total']:.2f} incl. PCB estimate ({s['build5_per_board']:.2f}/board)")
    print(f"  100 board build: USD {s['build100_total']:.2f} incl. PCB estimate ({s['build100_per_board']:.2f}/board)")
    print(f"  Bench kit: USD {s['kit_required']:.2f} required, USD {s['kit_optional']:.2f} optional")
    for check, result in data["auto_issues"]:
        print(f"  check: {check}: {result}")
    print(f"  wrote CSV, XLSX, MD, JLCPCB CSV, bench kit and ISSUES.md to {os.path.relpath(HERE, os.getcwd())}")


if __name__ == "__main__":
    main()
