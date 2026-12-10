"""Unit tests for analysis/calc.py.

Run from the repository root:  python3 -m unittest analysis/test_calc.py
"""
from __future__ import annotations

import math
import os
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)

import calc  # noqa: E402


class TestCheckRun(unittest.TestCase):
    def test_check_exits_zero(self):
        """calc.py --check must pass: no negative margin without a design finding."""
        r = subprocess.run([sys.executable, os.path.join(HERE, "calc.py"), "--check", "--no-write", "--quiet"],
                           cwd=ROOT, capture_output=True, text=True, timeout=300)
        self.assertEqual(r.returncode, 0, msg=r.stdout[-3000:]+r.stderr[-3000:])
        self.assertIn("CHECK PASSED", r.stdout)


class TestNumbers(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rep, cls.D, cls.M = calc.build()
        cls.checks = {c.cid: c for c in cls.rep.checks}

    def test_parse_value(self):
        self.assertAlmostEqual(calc.parse_value("4.7k"), 4700.0)
        self.assertAlmostEqual(calc.parse_value("6.8uH"), 6.8e-6)
        self.assertAlmostEqual(calc.parse_value("1M"), 1e6)
        self.assertAlmostEqual(calc.parse_value("0.05"), 0.05)
        self.assertAlmostEqual(calc.parse_value("27pF"), 27e-12)
        self.assertAlmostEqual(calc.parse_value("60.4"), 60.4)

    def test_buck_output(self):
        self.assertAlmostEqual(self.M.vout, 0.8*(1+169/30), places=4)
        self.assertAlmostEqual(self.M.vout, 5.3067, places=3)

    def test_uvlo(self):
        self.assertAlmostEqual(self.M.von, 1.18*(1+100/22)-1.5e-6*100e3, places=3)
        self.assertAlmostEqual(self.M.voff, 1.10*(1+100/22)-1.5e-6*100e3, places=3)

    def test_ina226(self):
        self.assertAlmostEqual(self.M.ina_cal, 2048.0, places=6)
        self.assertAlmostEqual(self.M.ina_fs, 1.6384, places=6)
        self.assertAlmostEqual(self.M.ina_rate, 113.6, places=1)

    def test_log(self):
        self.assertEqual(self.M.log_n, 522240)
        self.assertAlmostEqual(self.M.log_min, 87.04, places=2)

    def test_link(self):
        self.assertEqual(self.M.tlm_wire, 80)
        self.assertEqual(calc.wire_len(4+1+7*32), 241)

    def test_crystal(self):
        # X322516MLB4SI: ESR 50 Ohm, C0 3 pF max, 8.2 pF load caps + 5 pF stray
        g3 = 4*50*(2*math.pi*16e6)**2*(3e-12+(8.2e-12/2+5e-12))**2
        self.assertAlmostEqual(self.M.gm3, g3, places=9)
        self.assertLess(self.M.gm3, 0.5*1.5e-3)       # at least 2x margin
        self.assertLess(self.M.gm_cl20, 0.8*1.5e-3)   # holds even if CL were 20 pF

    def test_schottky_model(self):
        self.assertAlmostEqual(calc.schottky_vf(1.0), 0.380, places=6)
        self.assertLess(calc.schottky_vf(0.1), 0.31)

    def test_power_budget_sane(self):
        i_typ, i_max = self.M.i_v5
        self.assertGreater(i_typ, 0.05)
        self.assertLess(i_max, 0.5)
        self.assertGreater(i_max, i_typ)

    def test_every_check_has_requirement(self):
        for c in self.rep.checks:
            self.assertRegex(c.req, r"^(SYS|SAF|HW|FW|GSE|MECH|ENV)-\d{3}")

    def test_waivers_reference_findings(self):
        for cid, fid in calc.WAIVERS.items():
            self.assertIn(fid, calc.FINDINGS)
            self.assertIn(cid, self.checks, msg=f"waiver for unknown check {cid}")

    def test_no_unwaived_negative(self):
        bad = [c.cid for c in self.rep.checks if c.failed]
        self.assertEqual(bad, [])

    def test_markdown_style(self):
        md = self.rep.render_md(self.D.source, self.D.used)
        for ch in (chr(0x2014), chr(0x2013)):
            self.assertNotIn(ch, md)
        self.assertNotIn(" " + "-" + " ", md)

    def test_waivers_still_needed(self):
        for cid in calc.WAIVERS:
            self.assertEqual(self.checks[cid].status, "NEGATIVE", msg=f"waiver for {cid} is stale")

    def test_led_currents_in_gpio_limit(self):
        gpio = [d["imax"] for d in self.M.led.values() if d["src"] == "GPIO"]
        self.assertLessEqual(max(gpio), 8e-3)
        self.assertGreaterEqual(min(d["imin"] for d in self.M.led.values()), 0.2e-3)


class TestVerification(unittest.TestCase):
    """Requirements database (analysis/verification.py) against calc checks and docs/test_plan.md."""

    def test_consistent(self):
        import verification
        errs, _ = verification.validate()
        self.assertEqual(errs, [])

    def test_statuses_and_safety_text(self):
        import verification
        allowed = {"Verified by analysis", "Verified by inspection", "Verified by SIL", "Partly verified by SIL",
                   "Planned: SIL", "Pending hardware test"}
        self.assertTrue(all(r["status"] in allowed for r in verification.REQS))
        # no hardware exists: nothing may claim verification by hardware test
        self.assertFalse(any("test" in r["status"].lower() and r["status"] != "Pending hardware test"
                             for r in verification.REQS))
        # a SIL status may only sit on a requirement whose primary method is simulation
        self.assertTrue(all(r["method"] == "S" for r in verification.REQS if "SIL" in r["status"]))
        saf = [r for r in verification.REQS if r["id"] == "SAF-001"][0]
        self.assertIn("All testing must be performed using safe electrical inputs", saf["text"])

    def test_generated_docs_current(self):
        import verification
        with open(os.path.join(ROOT, "docs", "verification_matrix.csv"), encoding="utf-8") as fh:
            rows = fh.read().splitlines()
        self.assertEqual(len(rows), len(verification.REQS)+1, msg="run python3 analysis/verification.py")


if __name__ == "__main__":
    unittest.main()
