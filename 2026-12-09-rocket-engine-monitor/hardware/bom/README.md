# REMS-DAQ-01 bill of materials

This folder holds the bill of materials for the REMS-DAQ-01 data acquisition board and its off board bench kit.
Everything here is generated from `hardware/gen/design.py` (the single source of truth for parts) plus the
component data in `parts_db.py`. Do not edit the generated files by hand: change the inputs and regenerate.

## Regenerate and test

From the repository root:

```
python3 hardware/bom/gen_bom.py
python3 -m unittest hardware/bom/test_bom.py
```

Requirements: Python 3 and `openpyxl` (`pip install openpyxl`). The generator imports `design.py` through
`sys.path` and reads the KiCad symbol library that `design.py` uses. It does not write bytecode into
`hardware/gen`. The tests regenerate everything into a temporary folder, check it, and also fail if the CSVs
in this folder are stale.

## Files

| File | What it is |
|------|------------|
| `gen_bom.py` | Generator. Groups the parts, joins them with `parts_db.py`, computes totals, writes all outputs. |
| `parts_db.py` | Hand curated component data: key specs, sources, verification status, prices, LCSC numbers, alternates, bench kit, PCB fab estimate, issues list. |
| `test_bom.py` | Unit tests (coverage, quantities, honesty columns, totals, links, assembly BOM, economy variant, bench kit, house style). |
| `REMS-DAQ-01_BOM.csv` | Full BOM, one row per line. |
| `REMS-DAQ-01_BOM.xlsx` | Same BOM, formatted. Sheets: BOM, Bench kit, Summary, Assembly (JLCPCB), Issues. |
| `REMS-DAQ-01_BOM.md` | Readable BOM with cost summary, caveats, purchase roll up by MPN and per line notes. |
| `REMS-DAQ-01_JLCPCB_BOM.csv` | Assembly BOM in the JLCPCB format (Comment, Designator, Footprint, LCSC Part #). Every line has an LCSC code; test pads are left out to match the CPL. |
| `REMS-DAQ-01_JLCPCB_BOM_eco.csv`, `REMS-DAQ-01_JLCPCB_CPL_eco.csv`, `REMS-DAQ-01_hand_solder_eco.csv` | Economy assembly variant: JLCPCB basic parts where one has the same value, package and ratings (`jlcpcb.BASIC_EQUIV`, 16 codes), and 12 parts left for hand soldering (`jlcpcb.ECO_HAND`: through hole connectors, U2 out of stock, optional Qwiic J7). Distinct extended parts drop from 60 to 37. Same positions as the full CPL; no design value changes. |
| `jlcpcb.py` | JLCPCB sourcing table (LCSC code per design MPN: exact, packaging variant or stock substitute, with the reason) and `python3 jlcpcb.py --check N`, a live stock check for N assembled boards. |
| `bench_kit.csv`, `bench_kit.md` | Off board bench kit: safe sensors, simulation parts, cables, mating plugs. |
| `ISSUES.md` | Findings for the design lead (I-01 and up), plus automatic checks. |

## Method

1. Load `design.PARTS`. Every placed item (184 at the time of writing) appears in exactly one BOM line.
2. Group identical parts by the key (MPN, value, footprint). Parts with the same MPN but a different value label
   (for example test points or the AIN connectors with different net labels) stay on separate lines so the
   references remain readable; the Markdown file adds a purchase roll up by MPN for ordering.
3. Join each line with its `parts_db.py` entry. A line whose MPN has no entry is flagged in the note column and
   in `ISSUES.md` instead of being filled with guesses.
4. Compute extended prices, per sheet and per category roll ups, and the build scenarios.
5. Run checks: duplicate reference designators, empty MPN on parts that are fitted, MPNs without data, DNP parts.

## Columns

The 20 required columns come first, in this order: Line, Qty, References, Value, Manufacturer, MPN,
Description, Key specs, Package/Footprint, Unit price USD (qty 10), Ext price, Price source/date, DigiKey link,
Mouser link, LCSC link, Selection reason, Alternates, DNP, Verified, Source/note.

Extra columns after them: Unit price USD (qty 100), Ext price (qty 100), Qty 100 price source, Category, Sheet,
Lifecycle, LCSC Part # (verified).

* Ext price is Qty times the qty 10 unit price, per board.
* Selection reason combines the rationale in `parts_db.py` with the design notes from `design.py`, keyed by
  reference when they differ.
* Distributor links are search links built from the MPN (URL encoded). They are not product page links and
  do not claim that a distributor stocks the part.

## Honesty policy

* No specification, price or part number is invented. Every key spec cell comes from a source seen while this
  BOM was prepared (the lead's datasheet extracts, a datasheet or distributor snippet found by web search), and
  the Source/note column says which.
* Verified = **Y**: the key specs were confirmed and the MPN as written was seen as a real listed part.
  **partial**: something is confirmed but an open point remains (ordering suffix, lifecycle, footprint, a spec
  taken from a sibling part); the note says what. **N**: nothing was confirmed in this session; the note says
  "not checked" or the line is flagged.
* LCSC part numbers appear only where the listing for that exact MPN was seen. A blank LCSC cell is deliberate.
  When a search showed only a sibling ordering code, the number is left blank and the note says so.
  The JLCPCB assembly BOM is different: it takes its codes from `jlcpcb.py`, which records for every line whether
  the code is the exact MPN, a packaging variant (tape and reel suffix) or a substitute chosen for stock, with the
  reason. Codes and stock were read from the JLCPCB parts API on 2026-12-09.
* Prices are indicative snapshots, never quotes. Each price cell names its basis: "lead snapshot" (DigiKey qty
  10, December 2026), "seen" (a search result snippet seen on 2026-12-09, capture date of the cached page
  unknown), or "estimate" (typical price for the part class). Price ranges were resolved to the upper value.
* Qty 100 prices are modelled unless a tier price was seen: qty 10 price times 0.75 for semiconductors and
  electromechanical parts, times 0.40 for chip passives. These factors are planning assumptions.
* Lifecycle and stock change quickly. Recheck every line on the distributor before ordering.

## Cost scenarios

* Per board: sum of the extended prices at qty 10 and at modelled qty 100.
* 5 board build: 5 times each line quantity, with a minimum buy of 10 pieces for each chip passive line, at
  qty 10 prices, plus the prototype PCB fab estimate.
* 100 board build: 100 times each line quantity at qty 100 prices, plus the volume PCB fab estimate.
* Bench kit: required and optional items are totalled separately.

PCB fab estimate for 4 layer FR4, 1.6 mm, 100 x 76 mm (method and figures in `parts_db.PCB_FAB`):

* 5 boards, about USD 40: a JLCPCB page seen on 2026-12-09 advertised 4 layer boards up to 10 x 10 cm from
  USD 7 for 5 pieces (promotion). About USD 20 shipping (estimate) and about 30 % contingency were added for a
  4 layer price adjustment announced in August 2026, whose figures were not seen.
* 100 boards, about USD 140: a JLCPCB 2024 example seen on 2026-12-09 priced 100 pieces of 100 x 100 mm 4 layer
  at USD 70.60 (USD 106.30 with shipping). It was not scaled down for the smaller outline (conservative), and
  about 30 % contingency was added.
* Excluded: assembly fees, stencil, setup and extended part fees, duties and taxes.

## Bench kit and safety

The bench kit holds only safe sensors and simulation parts: type K thermocouples, a low pressure ratiometric
sensor driven by a hand syringe through silicone tube, potentiometers, a bench supply, cables, the display
module, CAN termination and the mating plugs for the pluggable board connectors. Nothing in this folder is for
combustion, propellants, ignition, propulsion or pressure vessels.

## Text normalisation

House style forbids dash punctuation. `clean_text` in `gen_bom.py` turns a spaced hyphen used as a minus sign in
`design.py` rationale (the D4 and C30 notes do this) into the word "minus", so the BOM reads "5.28 V minus Vf".
It also replaces em and en dashes. The tests check every generated text file and this README for these
characters.
