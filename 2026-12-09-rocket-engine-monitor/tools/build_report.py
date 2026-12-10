#!/usr/bin/env python3
"""Build the REMS engineering report PDF from the project's own documents.

    python3 tools/build_report.py            # -> docs/REMS_Engineering_Report.pdf

The report is assembled, not rewritten: each chapter is a Markdown file that
also lives in the repository (so the PDF and the sources cannot disagree).
Markdown -> HTML (python-markdown) -> PDF (headless Chromium via Playwright,
A4, page numbers in the footer). Missing optional inputs are reported in the
build log and skipped, never invented.
"""
from __future__ import annotations

import datetime
import html
import json
import os
import re
import subprocess
import sys

import markdown

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
OUT_HTML = os.path.join(ROOT, "docs", "report", "REMS_Engineering_Report.html")
OUT_PDF = os.path.join(ROOT, "docs", "REMS_Engineering_Report.pdf")

# (chapter title, markdown file relative to ROOT, required)
CHAPTERS = [
    ("Executive summary", "docs/report/00_summary.md", True),
    ("Safety and test policy", "docs/safety_and_test_policy.md", True),
    ("Requirements", "docs/requirements.md", True),
    ("System architecture", "docs/report/02_architecture.md", True),
    ("Hardware design", "hardware/README.md", True),
    ("Design calculations", "analysis/design_calculations.md", True),
    ("PCB layout and manufacturing outputs", "hardware/fab/README.md", True),
    ("Bill of materials", "hardware/bom/README.md", True),
    ("Interface control document", "docs/ICD.md", True),
    ("Firmware", "docs/report/05_firmware.md", True),
    ("Ground station dashboard", "dashboard/README.md", True),
    ("Mechanical design", "mechanical/README.md", True),
    ("Assembly and bring up", "docs/assembly.md", True),
    ("Test and validation report", "docs/test_validation_report.md", True),
    ("Test plan for hardware", "docs/test_plan.md", False),
    ("Open issues and next steps", "docs/report/09_open_issues.md", True),
]

CSS = """
@page { size: A4; margin: 18mm 16mm 20mm 16mm; }
body { font-family: 'DejaVu Sans', Arial, sans-serif; font-size: 9.6pt; line-height: 1.42; color: #1b1f24; }
h1 { font-size: 19pt; color: #0b3d63; border-bottom: 2px solid #0b3d63; padding-bottom: 3px; margin-top: 0; }
h1.chapter { page-break-before: always; }
h2 { font-size: 13pt; color: #0b3d63; margin-top: 16px; }
h3 { font-size: 11pt; color: #23415a; }
table { border-collapse: collapse; width: 100%; margin: 6px 0 10px; font-size: 8.2pt; page-break-inside: auto; }
th, td { border: 1px solid #b8c2cc; padding: 2.5px 4px; vertical-align: top; text-align: left; }
th { background: #e8eef4; }
tr { page-break-inside: avoid; }
code { font-family: 'DejaVu Sans Mono', monospace; font-size: 8.4pt; background: #f2f4f6; padding: 0 2px; }
pre { background: #f2f4f6; padding: 6px; font-size: 7.8pt; white-space: pre-wrap; page-break-inside: avoid; }
img { max-width: 100%; max-height: 120mm; display: block; margin: 6px auto; page-break-inside: avoid; }
h2, h3 { page-break-after: avoid; break-after: avoid; }
.cover { height: 250mm; display: flex; flex-direction: column; justify-content: center; }
.cover h1 { font-size: 30pt; border: none; }
.cover .sub { font-size: 14pt; color: #23415a; }
.cover .status { margin-top: 30px; padding: 10px; border: 2px solid #b26a00; background: #fff7e6; font-size: 10pt; }
.toc li { margin: 2px 0; }
.note { color: #555; font-size: 8pt; }
"""


def rewrite_paths(md_text: str, base_dir: str) -> str:
    """Make relative links and images absolute file:// URLs."""
    def fix(m):
        alt, url = m.group(1), m.group(2)
        if re.match(r"^[a-z]+://", url) or url.startswith("#"):
            return m.group(0)
        p = os.path.normpath(os.path.join(base_dir, url))
        return f"{alt}(file://{p})"
    return re.sub(r"(!?\[[^\]]*\])\(([^)\s]+)\)", fix, md_text)


def build() -> int:
    md = markdown.Markdown(extensions=["tables", "fenced_code", "sane_lists", "toc"])
    parts, missing = [], []
    today = datetime.date.today().isoformat()
    parts.append(f"""<div class="cover"><h1>REMS<br>Rocket Engine Electronic Monitoring System</h1>
<div class="sub">Engineering report, electronics and instrumentation demonstrator<br>Board REMS-DAQ-01 rev A, firmware 1.0.0, ICD v1</div>
<p>{today}</p>
<div class="status"><b>Status of this document.</b> Design, generation, static checks and software in the loop
simulation are complete. No board has been fabricated and nothing in this report was measured on hardware.
Every claim is labelled as verified by analysis, by simulation, by inspection, or pending hardware test.</div>
<p class="note">Safety scope: the system only measures. It contains no combustion chamber, propellant system,
igniter, ignition circuit, propulsion mechanism or hazardous pressure system, and all testing uses safe
electrical inputs, low voltage power and simulated sensor signals.</p></div>""")
    toc = ["<h1 class='chapter'>Contents</h1><ol class='toc'>"]
    body = []
    for i, (title, rel, required) in enumerate(CHAPTERS, 1):
        path = os.path.join(ROOT, rel)
        if not os.path.exists(path):
            missing.append((rel, required))
            continue
        text = open(path, encoding="utf-8").read()
        text = re.sub(r"^# .*\n", "", text, count=1)  # chapter title comes from the list
        text = text.replace("\n## ", "\n### ").replace("\n# ", "\n## ")
        text = rewrite_paths(text, os.path.dirname(path))
        md.reset()
        anchor = f"ch{i}"
        toc.append(f"<li><a href='#{anchor}'>{html.escape(title)}</a> <span class='note'>({html.escape(rel)})</span></li>")
        body.append(f"<h1 class='chapter' id='{anchor}'>{i}. {html.escape(title)}</h1>")
        body.append(f"<p class='note'>Source: <code>{html.escape(rel)}</code></p>")
        body.append(md.convert(text))
    toc.append("</ol>")
    doc = f"<!doctype html><html><head><meta charset='utf-8'><style>{CSS}</style></head><body>" + \
        "".join(parts + toc + body) + "</body></html>"
    os.makedirs(os.path.dirname(OUT_HTML), exist_ok=True)
    open(OUT_HTML, "w", encoding="utf-8").write(doc)
    js = f"""
const {{ chromium }} = require('playwright');
(async () => {{
  const b = await chromium.launch();
  const p = await b.newPage();
  await p.goto('file://{OUT_HTML}', {{ waitUntil: 'load' }});
  await p.pdf({{ path: '{OUT_PDF}', format: 'A4', printBackground: true,
    displayHeaderFooter: true,
    headerTemplate: '<div style="font-size:7px;width:100%;text-align:right;padding-right:16mm;color:#777">REMS engineering report, rev A</div>',
    footerTemplate: '<div style="font-size:7px;width:100%;text-align:center;color:#777"><span class="pageNumber"></span> / <span class="totalPages"></span></div>',
    margin: {{ top: '18mm', bottom: '18mm', left: '16mm', right: '16mm' }} }});
  await b.close();
}})();"""
    r = subprocess.run(["node", "-e", js], capture_output=True, text=True, cwd="/tmp")
    if r.returncode != 0:
        print(r.stderr)
        return 1
    for rel, req in missing:
        print(("MISSING required: " if req else "missing optional: ") + rel)
    pages = subprocess.run(["pdfinfo", OUT_PDF], capture_output=True, text=True).stdout
    m = re.search(r"Pages:\s+(\d+)", pages)
    print(f"wrote {OUT_PDF} ({m.group(1) if m else '?'} pages)")
    return 1 if any(req for _, req in missing) else 0


if __name__ == "__main__":
    sys.exit(build())
