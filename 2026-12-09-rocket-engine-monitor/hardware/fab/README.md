# PCB layout and manufacturing outputs

Everything in this folder is generated. Do not edit it by hand: change
`hardware/gen/design.py` (circuit), `hardware/gen/gen_pcb.py` (placement) or
`hardware/gen/route.py` (routing rules), then run the flow below.

```
cd hardware/gen
/usr/bin/python3 gen_schematic.py          # schematic from design.py
/usr/bin/python3 checks.py                 # ERC style checks + schematic parity
/usr/bin/python3 gen_pcb.py route          # placement, autorouting, pours, silk (about 5 min)
/usr/bin/python3 fab.py                    # DRC, Gerber, drill, CPL, STEP, PDFs, renders, zip
```

`FR_REUSE=1` reuses the last Specctra session file when only non geometric data
changed (values, MPNs); placement is deterministic, so the routes still fit.
The importer does not check this, so rerun the router after any footprint or
placement change.

## Board

| Item | Value |
|---|---|
| Size | 100.0 x 76.0 mm, 2 mm corner radius, 4 x M3 holes at 4 mm from the edges |
| Stackup | 4 layers, 1.6 mm FR4: F.Cu signal + GND pour, In1.Cu solid GND plane, In2.Cu signal, B.Cu signal + GND pour |
| Finish | ENIG recommended (0.5 mm pitch LQFP64 and MSOP-10), green mask, white silk |
| Design rules | track 0.15 mm min (0.20 default, 0.30 supply, 0.50 power), clearance 0.15 mm (0.20 for power nets), copper to edge 0.3 mm |
| Vias | 293 in total: 0.6/0.3 mm (286, of which 25 GND stitching), 0.8/0.4 mm on power nets (7), all through, tented |
| Drill sizes | PTH 0.3, 0.4, 0.5, 0.6, 1.0, 1.2, 1.4, 3.2 mm; NPTH 0.65 mm (USB-C pegs) |
| Parts | 184 footprints, 580 pads: 170 SMD (3 of them fiducials), 10 through hole, 4 mounting holes; single sided assembly |
| Copper | 1493 track segments, 3.62 m of track (F.Cu 1.35 m, In2.Cu 1.61 m, B.Cu 0.66 m) |

All these numbers are read back from the routed board, not estimated.

## Renders

Rendered by KiCad from the routed board (copper, mask and silk layers as
fabricated). The 3D view of the assembled board is in `3d/REMS-DAQ-01.step`.

![Top side: F.Cu, mask and silk](renders/REMS-DAQ-01-top.png)

![Bottom side: B.Cu](renders/REMS-DAQ-01-bottom.png)

![Inner layer In2.Cu (signals); In1.Cu is a solid GND plane](renders/REMS-DAQ-01-in2.png)

## How the board was laid out

**Placement** is explicit for everything that touches the outside world or matters
electrically (`ANCHORS` in `gen_pcb.py`): sensor connectors on the front edge,
power, USB-C and CAN on the rear edge, LEDs and the acknowledge button on the right
edge, display and Qwiic connectors on the left edge, the MCU in the middle, the
analog front end (ADS1220, two MAX31856) in the upper half away from the buck
converter (U1, L1), which sits with its input protection in the right half, about 20 mm from the ADS1220.
Decoupling capacitors and the per channel input networks are placed by rule
(`HINTS`, `AIN_TEMPLATE`) next to the pin they serve; the remaining passives are
packed by a spiral placer that respects courtyards plus 0.2 mm.

**Routing** is done by Freerouting 2.6.0 run headless (40 passes, optimizer off,
analytics off) on a Specctra export, then read back by a small session parser in
`route.py` (KiCad 7 cannot import a session file from a script). Before routing:

* In1.Cu is a solid GND plane, exported as a plane, so every GND pin gets a short
  via to it and every signal on F.Cu or In2.Cu has an unbroken return path.
* The INA226 shunt sense lines are drawn by hand as Kelvin connections to the two
  pads of R2, on temporary nets so the router can never use them for load current.
  They are closed onto the shunt pads after routing.
* Every net class clearance is given to the router with a 25 um margin, because
  Freerouting approximates round shapes with octagons and lost 6 um on one
  diagonal in the first run. KiCad keeps the exact rule, so DRC judges the real
  value.
* Freerouting necked a few traces down to 0.10 mm at pin entries; the importer
  never writes anything thinner than the 0.15 mm fab rule.

After routing: GND pours on F.Cu and B.Cu, 25 stitching vias on a 5 mm grid where
they fit, zone fill. Pads whose thermal relief could only place one spoke get a
solid connection instead (they are already tied to In1 by the router). A silk pass
then moves every visible reference to the first spot that clears pads, vias, other
silk and the board edge. Q2, TP2 and TP8 have no legal spot and are hidden on
silk. References of small passives are not printed on silk by design; all 184
references remain on the assembly drawing (F.Fab).

**What an autorouter does not know.** The router met every rule, but it does not
reason about analog quality. Reviewed by eye on the layer renders: thermocouple
pairs leave J8/J9 on In2.Cu between two ground references, the buck switching node
stays local to U1 and L1, and the In1 plane is not split.
Not reviewed in a field solver and not measured: crosstalk between the long SPI
runs on In2.Cu and the AIN lines, and the buck switching noise at the ADC input.
Both are listed as bench checks in `docs/test_plan.md`. A hand route of the AFE
area is the first improvement for a rev B.

## Verification results

| Check | Result | File |
|---|---|---|
| DRC errors | 0 | `drc/REMS-DAQ-01-drc.rpt`, `drc/drc_summary.json` |
| Unconnected pads | 0 | same |
| DRC warnings | 28, all silk, all waived with a reason (below) | same |
| Footprints against the KiCad 7.0.11 libraries | 184 of 184 match | DRC `lib_footprint_issues`: none |
| Schematic to PCB parity | 525 pad nets compared, 0 mismatch | `drc/parity.txt` |

Waivers (regex and reason are stored in `fab.py` and copied into `drc_summary.json`):

* 22 `silk_edge_clearance`: the body outlines of J1, J4, J5 and J8 to J13 cross the
  board edge because these connectors overhang it to reach the enclosure wall. The
  fab clips silk at the routed edge.
* 6 `silk_overlap`: two outline lines inside the same stock connector footprint
  (J8, J9) touch. Library artwork, no text involved.

DRC was run by the KiCad 7.0.11 engine through `pcbnew.WriteDRCReport`. No board
has been manufactured or assembled yet: these results say the files are consistent
and meet the stated rules, not that the hardware works.

## Files

| Path | Content |
|---|---|
| `REMS-DAQ-01-fab-rev-A.zip` | Gerber + drill set to upload to a PCB fab |
| `gerbers/*.gtl .g2 .g3 .gbl` | Copper F, In1, In2, B (RS-274X with X2 attributes) |
| `gerbers/*.gts .gbs .gto .gbo .gtp .gbp` | Mask, silk, paste, both sides |
| `gerbers/*.gm1` | Board outline |
| `gerbers/*-PTH.drl, *-NPTH.drl` | Excellon drill, plated and non plated separate, plus PDF drill maps |
| `gerbers/*-job.gbrjob` | Gerber job file (stackup, layer list) |
| `assembly/REMS-DAQ-01-pos-top.csv` | KiCad placement file, origin at the bottom left board corner, Y up |
| `assembly/REMS-DAQ-01_JLCPCB_CPL.csv` | Same data in the JLCPCB CPL layout (Designator, Mid X, Mid Y, Layer, Rotation) |
| `assembly/REMS-DAQ-01-assembly-top.pdf` | Assembly drawing (F.Fab: outlines, values, all references) |
| `3d/REMS-DAQ-01.step` | Board STEP for the enclosure design |
| `schematic/REMS-DAQ-01-schematic.pdf` | Five sheet schematic |
| `renders/*.png, *.svg` | Layer renders: top, In1 GND, In2, bottom (mirrored), assembly |

The BOM lives in `hardware/bom/` (`REMS-DAQ-01_JLCPCB_BOM.csv` pairs with the CPL file).

## Ordering notes

* Gerber, drill and placement files share one origin (bottom left corner), so a fab
  sees the board at X 0 to 100 mm, Y 0 to 76 mm.
* KiCad and JLCPCB do not always agree on the zero rotation of a package. The CPL
  rotations are passed through unchanged. Check every part in the JLCPCB placement
  preview before paying, especially the SOT-23, SOT-23-6, the LQFP64, the USB-C
  receptacle and the polarised parts (D2, D3, D4, C1, LEDs). D1 is bidirectional.
* Through hole connectors (J1, J3, J5, J6, J8 to J13) are in the CPL; most
  assembly services charge extra for them, and hand soldering them is easy.
* Test pads TP1 to TP8, holes and fiducials are excluded from the CPL, and the
  test pads are also left out of the JLCPCB BOM so the two files match.
* Stock changes daily. Run `python3 hardware/bom/jlcpcb.py --check N` (N boards
  to assemble) on the order day: it reads the live JLCPCB parts list, adds the
  attrition JLCPCB charges, and exits non zero if a line is short. Substitutes
  forced by stock on 2026-12-09 (U5 STM32G474RBT6 among them) and the reason for
  each are in `hardware/bom/jlcpcb.py` and BOM issue I-21.
* A French step by step ordering and build guide is in `GUIDE_CONSTRUCTION.md`
  at the project root.

## 3D model coverage

The STEP export uses the stock KiCad 7.0.11 3D library. It has no model for 13
parts, which are therefore missing from `3d/REMS-DAQ-01.step`: J4 (USB-C, HRO
TYPE-C-31-M-12), J7 (JST SH 4 pin), BZ1, F1 (1812 PTC), U11 (SOIC-8 5.3 mm) and
the eight test pads. The enclosure model adds placeholder bodies for the parts
that matter for fit (see `mechanical/README.md`).
