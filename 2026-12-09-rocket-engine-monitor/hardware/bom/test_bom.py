"""Tests for the REMS-DAQ-01 BOM generator.

Run from the repository root:
    python3 -m unittest hardware/bom/test_bom.py
"""
from __future__ import annotations

import csv
import os
import re
import shutil
import sys
import tempfile
import unittest
from collections import Counter
from urllib.parse import parse_qs, quote, unquote, urlparse

sys.dont_write_bytecode = True
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
for _p in (HERE, os.path.join(ROOT, "hardware", "gen")):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import design  # noqa: E402
import gen_bom  # noqa: E402
import parts_db as db  # noqa: E402

BOM_CSV = f"{gen_bom.BASENAME}_BOM.csv"
JLC_CSV = f"{gen_bom.BASENAME}_JLCPCB_BOM.csv"
ECO_BOM = f"{gen_bom.BASENAME}_JLCPCB_BOM_eco.csv"
ECO_CPL = f"{gen_bom.BASENAME}_JLCPCB_CPL_eco.csv"
ECO_HAND = f"{gen_bom.BASENAME}_hand_solder_eco.csv"
FORBIDDEN = ("\u2014", "\u2013", " - ")


def read_csv(path):
    with open(path, newline="", encoding="utf-8") as f:
        return list(csv.DictReader(f))


class BomTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="rems_bom_test_")
        cls.data = gen_bom.write_all(cls.tmp)
        cls.rows = read_csv(os.path.join(cls.tmp, BOM_CSV))
        cls.jlc = read_csv(os.path.join(cls.tmp, JLC_CSV))
        cls.kit = read_csv(os.path.join(cls.tmp, "bench_kit.csv"))
        cls.parts = list(design.PARTS)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(cls.tmp, ignore_errors=True)

    # ---- coverage -----------------------------------------------------
    def test_columns_present_in_order(self):
        with open(os.path.join(self.tmp, BOM_CSV), newline="", encoding="utf-8") as f:
            header = next(csv.reader(f))
        required = ["Line", "Qty", "References", "Value", "Manufacturer", "MPN", "Description", "Key specs",
                    "Package/Footprint", "Unit price USD (qty 10)", "Ext price", "Price source/date",
                    "DigiKey link", "Mouser link", "LCSC link", "Selection reason", "Alternates", "DNP",
                    "Verified", "Source/note"]
        self.assertEqual(header[:len(required)], required)

    def test_every_part_appears_exactly_once(self):
        bom_refs = [r.strip() for row in self.rows for r in row["References"].split(",")]
        counts = Counter(bom_refs)
        dup = [r for r, n in counts.items() if n > 1]
        self.assertEqual(dup, [], f"references listed more than once: {dup}")
        self.assertEqual(sorted(bom_refs), sorted(p.ref for p in self.parts))

    def test_design_refs_unique(self):
        c = Counter(p.ref for p in self.parts)
        self.assertEqual([r for r, n in c.items() if n > 1], [], "duplicate reference designators in design.py")

    def test_quantities_sum_to_part_count(self):
        self.assertEqual(sum(int(r["Qty"]) for r in self.rows), len(self.parts))
        for r in self.rows:
            self.assertEqual(int(r["Qty"]), len(r["References"].split(",")), r["Line"])

    def test_lines_match_grouping_key(self):
        by_ref = {p.ref: p for p in self.parts}
        keys = set()
        for r in self.rows:
            refs = [x.strip() for x in r["References"].split(",")]
            grp = {(by_ref[x].mpn, by_ref[x].value, by_ref[x].fp) for x in refs}
            self.assertEqual(len(grp), 1, f"line {r['Line']} mixes parts")
            key = grp.pop()
            self.assertNotIn(key, keys, f"line {r['Line']} duplicates another line")
            keys.add(key)
            self.assertEqual(r["MPN"], key[0])
            self.assertEqual(r["Value"], key[1])
            self.assertTrue(r["Package/Footprint"].endswith(key[2]))
        self.assertEqual(len(keys), len(gen_bom.group_parts(self.parts)))

    def test_line_numbers_sequential(self):
        self.assertEqual([int(r["Line"]) for r in self.rows], list(range(1, len(self.rows) + 1)))

    # ---- honesty columns -------------------------------------------------
    def test_no_empty_mpn_unless_flagged(self):
        for r in self.rows:
            if not r["MPN"] and r["DNP"] != "Y":
                self.assertIn("FLAGGED", r["Source/note"], f"line {r['Line']} has empty MPN without a flag")

    def test_every_mpn_has_db_entry(self):
        for r in self.rows:
            self.assertNotIn("not in parts_db", r["Source/note"], r["MPN"])

    def test_every_line_has_verified_and_source(self):
        for r in self.rows:
            self.assertIn(r["Verified"], gen_bom.VERIFIED_VALUES, r["Line"])
            self.assertTrue(r["Source/note"].strip(), r["Line"])
            self.assertTrue(r["Key specs"].strip(), r["Line"])
            self.assertTrue(r["Selection reason"].strip(), r["Line"])
        for k in self.kit:
            self.assertIn(k["Verified"], gen_bom.VERIFIED_VALUES, k["Item"])
            self.assertTrue(k["Source/note"].strip(), k["Item"])

    def test_unverified_specs_are_marked(self):
        """A line marked N must not read as confirmed: it says so in the note."""
        for r in self.rows:
            if r["Verified"] == "N":
                note = r["Source/note"].lower()
                self.assertTrue("not checked" in note or "flagged" in note, r["Line"])

    def test_price_sources_labelled(self):
        ok = ("lead snapshot", "seen", "estimate", "not purchased")
        for r in self.rows:
            src = r["Price source/date"].lower()
            self.assertTrue(any(k in src for k in ok), f"line {r['Line']}: {src}")
            self.assertTrue(r["Qty 100 price source"].strip(), r["Line"])
            if float(r["Unit price USD (qty 10)"]) == 0:
                self.assertTrue(src.startswith("not purchased"), r["Line"])
        for k in self.kit:
            src = k["Price source/date"].lower()
            self.assertTrue(any(x in src for x in ok), k["Item"])

    def test_lcsc_numbers_only_from_verified_db(self):
        for r in self.rows:
            pn = r["LCSC Part # (verified)"]
            if pn:
                self.assertRegex(pn, r"^C\d+$")
                self.assertEqual(pn, db.lookup(r["MPN"])["lcsc"])
                self.assertTrue(db.lookup(r["MPN"])["lcsc_src"], r["MPN"])

    # ---- totals ----------------------------------------------------------------
    def test_extended_prices(self):
        for r in self.rows:
            q, u, e = int(r["Qty"]), float(r["Unit price USD (qty 10)"]), float(r["Ext price"])
            self.assertAlmostEqual(q * u, e, places=3, msg=r["Line"])
            u100, e100 = float(r["Unit price USD (qty 100)"]), float(r["Ext price (qty 100)"])
            self.assertAlmostEqual(q * u100, e100, places=3, msg=r["Line"])

    def test_totals_add_up(self):
        s = self.data["summary"]
        self.assertAlmostEqual(sum(float(r["Ext price"]) for r in self.rows), s["per_board_q10"], delta=0.01)
        self.assertAlmostEqual(sum(float(r["Ext price (qty 100)"]) for r in self.rows), s["per_board_q100"], delta=0.01)
        self.assertAlmostEqual(sum(v["q10"] for v in s["by_sheet"].values()), s["per_board_q10"], delta=0.01)
        self.assertAlmostEqual(sum(v["q10"] for v in s["by_cat"].values()), s["per_board_q10"], delta=0.01)
        self.assertEqual(sum(v["parts"] for v in s["by_sheet"].values()), len(self.parts))
        self.assertAlmostEqual(sum(s["basis"].values()), s["per_board_q10"], delta=0.01)
        self.assertAlmostEqual(s["build5_total"], s["build5_components"] + s["build5_pcb"], delta=0.01)
        self.assertAlmostEqual(s["build100_total"], s["build100_components"] + s["build100_pcb"], delta=0.01)
        b100 = sum(100 * int(r["Qty"]) * float(r["Unit price USD (qty 100)"]) for r in self.rows)
        self.assertAlmostEqual(b100, s["build100_components"], delta=0.05)
        # the 5 board build buys at least 5x the board quantity of every purchased line
        self.assertGreaterEqual(s["build5_components"] + 1e-6, 5 * s["per_board_q10"])
        kit_req = sum(float(k["Ext price"]) for k in self.kit if k["Optional"] == "N")
        self.assertAlmostEqual(kit_req, s["kit_required"], delta=0.01)
        for k in self.kit:
            self.assertAlmostEqual(int(k["Qty"]) * float(k["Unit price USD"]), float(k["Ext price"]), delta=0.006)
        counts = Counter(r["Verified"] for r in self.rows)
        self.assertEqual(dict(counts), {k: v for k, v in s["verified_lines"].items() if v})

    # ---- links -----------------------------------------------------------------
    def _check_link(self, url, host, param, mpn):
        self.assertNotIn(" ", url)
        u = urlparse(url)
        self.assertEqual(u.scheme, "https")
        self.assertEqual(u.netloc, host)
        qs = parse_qs(u.query)
        self.assertIn(param, qs, url)
        self.assertEqual(qs[param][0], mpn)
        self.assertIn(quote(mpn, safe=""), url)
        self.assertEqual(unquote(url.split(f"{param}=", 1)[1]), mpn)

    def test_links_well_formed(self):
        for r in self.rows:
            mpn = r["MPN"]
            if not mpn:
                self.assertEqual((r["DigiKey link"], r["Mouser link"], r["LCSC link"]), ("", "", ""))
                continue
            self._check_link(r["DigiKey link"], "www.digikey.com", "keywords", mpn)
            self.assertTrue(r["DigiKey link"].startswith("https://www.digikey.com/en/products/result?"))
            self._check_link(r["Mouser link"], "www.mouser.com", "q", mpn)
            self._check_link(r["LCSC link"], "www.lcsc.com", "q", mpn)
        for k in self.kit:
            if k["DigiKey link"]:
                self._check_link(k["DigiKey link"], "www.digikey.com", "keywords", k["Example part / MPN"])

    # ---- assembly BOM ----------------------------------------------------------
    def test_jlc_bom(self):
        placed = {p.ref for p in self.parts if p.mpn and not p.dnp and not p.ref.startswith("TP")}
        refs = [x for row in self.jlc for x in row["Designator"].split(",")]
        self.assertEqual(sorted(refs), sorted(placed))
        for row in self.jlc:
            self.assertTrue(row["Comment"])
            self.assertNotIn(":", row["Footprint"])
            if row["LCSC Part #"]:
                self.assertRegex(row["LCSC Part #"], r"^C\d+$")

    def test_jlc_sourcing_complete(self):
        """Every placed part has a JLCPCB code, and substitutes say why."""
        import jlcpcb
        for row in self.jlc:
            self.assertRegex(row["LCSC Part #"], r"^C\d+$", row["Designator"])
        for p in self.parts:
            if p.mpn and not p.dnp:
                self.assertIn(p.mpn, jlcpcb.SOURCING, p.ref)
        # the assembly BOM and the JLCPCB CPL name the same parts
        cpl = os.path.join(HERE, "..", "fab", "assembly", "REMS-DAQ-01_JLCPCB_CPL.csv")
        with open(cpl, encoding="utf-8") as f:
            cpl_refs = {r["Designator"] for r in csv.DictReader(f)}
        bom_refs = {x for row in self.jlc for x in row["Designator"].split(",")}
        self.assertEqual(bom_refs, cpl_refs)
        for mpn, e in jlcpcb.SOURCING.items():
            self.assertIn(e["kind"], ("exact", "packaging", "substitute"), mpn)
            if e["kind"] != "exact":
                self.assertTrue(e["mpn"] and e["note"], mpn)

    def test_eco_variant(self):
        """Economy files: same parts and positions, basic equivalents only where ratings match, rest by hand."""
        import jlcpcb
        eco = read_csv(os.path.join(self.tmp, ECO_BOM))
        hand = read_csv(os.path.join(self.tmp, ECO_HAND))
        eco_refs = [x for row in eco for x in row["Designator"].split(",")]
        hand_refs = [x for row in hand for x in row["Designator"].split(",")]
        full_refs = [x for row in self.jlc for x in row["Designator"].split(",")]
        self.assertEqual(len(eco_refs), len(set(eco_refs)))
        self.assertEqual(set(hand_refs), set(jlcpcb.ECO_HAND))
        self.assertFalse(set(eco_refs) & set(hand_refs))
        self.assertEqual(sorted(eco_refs + hand_refs), sorted(full_refs))
        # the CPL keeps exactly the eco parts, with the positions of the full CPL
        full_cpl = os.path.join(HERE, "..", "fab", "assembly", "REMS-DAQ-01_JLCPCB_CPL.csv")
        full_pos = {r["Designator"]: r for r in read_csv(full_cpl)}
        eco_cpl = read_csv(os.path.join(self.tmp, ECO_CPL))
        self.assertEqual({r["Designator"] for r in eco_cpl}, set(eco_refs))
        for r in eco_cpl:
            self.assertEqual(r, full_pos[r["Designator"]])
        # each basic equivalent replaces a sourced design part, is basic and says why
        for mpn, e in jlcpcb.BASIC_EQUIV.items():
            self.assertIn(mpn, jlcpcb.SOURCING, mpn)
            self.assertEqual((e["kind"], e["lib"]), ("substitute", "basic"), mpn)
            self.assertTrue(e["mpn"] and e["mfr"] and e["note"], mpn)
            self.assertRegex(e["lcsc"], r"^C\d+$")
        # same footprint on every line, and the swap is the only code change
        full_by_ref = {x: row for row in self.jlc for x in row["Designator"].split(",")}
        swapped = {jlcpcb.SOURCING[m]["lcsc"]: e["lcsc"] for m, e in jlcpcb.BASIC_EQUIV.items()}
        for row in eco:
            ref = row["Designator"].split(",")[0]
            old = full_by_ref[ref]
            self.assertEqual(row["Footprint"], old["Footprint"], ref)
            self.assertEqual(row["LCSC Part #"], swapped.get(old["LCSC Part #"], old["LCSC Part #"]), ref)
        # fewer distinct extended parts than the full assembly
        basic = {e["lcsc"] for e in list(jlcpcb.SOURCING.values()) + list(jlcpcb.BASIC_EQUIV.values())
                 if e["lib"] == "basic"}
        n_full = len({r["LCSC Part #"] for r in self.jlc} - basic)
        n_eco = len({r["LCSC Part #"] for r in eco} - basic)
        self.assertLessEqual(n_eco, n_full - 20)

    # ---- bench kit -------------------------------------------------------------
    def test_bench_kit_mates_every_pluggable_connector(self):
        kit_mpns = Counter()
        for k in self.kit:
            kit_mpns[k["Example part / MPN"]] += int(k["Qty"])
        need = Counter()
        for p in self.parts:
            if p.mpn in db.MATING_REQUIRED:
                need[db.MATING_REQUIRED[p.mpn]] += 1
        for plug, n in need.items():
            self.assertGreaterEqual(kit_mpns[plug], n, f"bench kit needs {n} x {plug}")

    def test_bench_kit_required_items(self):
        text = " ".join((k["Item"] + " " + k["Description"]).lower() for k in self.kit)
        for word in ("thermocouple", "pressure sensor", "syringe", "silicone tube", "potentiometer", "st7789",
                     "12 v", "usb-c cable", "swd", "can", "120 ohm", "light pipe", "m3", "rubber feet"):
            self.assertIn(word, text, word)
        tc = [k for k in self.kit if k["Item"].lower().startswith("thermocouple")]
        self.assertEqual(int(tc[0]["Qty"]), 2)

    # ---- outputs ---------------------------------------------------------------
    def test_all_outputs_written_and_xlsx_opens(self):
        for name in (BOM_CSV, JLC_CSV, f"{gen_bom.BASENAME}_BOM.md", f"{gen_bom.BASENAME}_BOM.xlsx",
                     "bench_kit.csv", "bench_kit.md", "ISSUES.md"):
            self.assertTrue(os.path.getsize(os.path.join(self.tmp, name)) > 0, name)
        from openpyxl import load_workbook
        wb = load_workbook(os.path.join(self.tmp, f"{gen_bom.BASENAME}_BOM.xlsx"))
        self.assertEqual(wb.sheetnames[:3], ["BOM", "Bench kit", "Summary"])
        ws = wb["BOM"]
        self.assertEqual(ws.freeze_panes, "D2")
        self.assertTrue(ws.auto_filter.ref)
        self.assertEqual(ws.max_row, len(self.rows) + 3)  # header, lines, blank, totals
        self.assertAlmostEqual(ws.cell(row=ws.max_row, column=11).value, self.data["summary"]["per_board_q10"])

    def test_house_style_no_dashes(self):
        names = [BOM_CSV, JLC_CSV, ECO_BOM, ECO_CPL, ECO_HAND, f"{gen_bom.BASENAME}_BOM.md", "bench_kit.csv",
                 "bench_kit.md", "ISSUES.md"]
        for name in names:
            with open(os.path.join(self.tmp, name), encoding="utf-8") as f:
                text = f.read()
            for bad in FORBIDDEN:
                self.assertNotIn(bad, text, f"{name} contains {bad!r}")
        readme = os.path.join(HERE, "README.md")
        if os.path.exists(readme):
            with open(readme, encoding="utf-8") as f:
                text = f.read()
            for bad in ("\u2014", "\u2013"):
                self.assertNotIn(bad, text)
            self.assertIsNone(re.search(r"[^\s|] - [^\s|]", text), "README uses ' - ' as punctuation")

    def test_committed_outputs_up_to_date(self):
        """The CSVs in hardware/bom must match a fresh run. If this fails, run gen_bom.py."""
        for name in (BOM_CSV, JLC_CSV, ECO_BOM, ECO_CPL, ECO_HAND, "bench_kit.csv"):
            committed = os.path.join(HERE, name)
            self.assertTrue(os.path.exists(committed), f"{name} missing: run python3 hardware/bom/gen_bom.py")
            with open(committed, encoding="utf-8") as a, open(os.path.join(self.tmp, name), encoding="utf-8") as b:
                self.assertEqual(a.read(), b.read(), f"{name} is stale: run python3 hardware/bom/gen_bom.py")


if __name__ == "__main__":
    unittest.main()
