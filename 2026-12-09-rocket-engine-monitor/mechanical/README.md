# REMS mechanical: enclosure and bench sensor mounts, rev A

Status: **design data only. Nothing has been printed or fitted.** Every check
below is a model level check (CAD booleans and distances), not a physical one.

Scope: the electronics enclosure for the REMS-DAQ-01 bench data acquisition
board, its mounting, connector panels, cable management and brackets for the
bench demo sensors (a small ratiometric pressure sensor driven by a hand
syringe, a thermocouple clamp, a box for the two simulated analog input
potentiometers). Nothing in this folder is, or is meant to attach to, a
combustion chamber, propellant system, igniter or pressure vessel.

![assembly](renders/assembly_iso.png)

![exploded view](renders/exploded.png)

![interior with the lid off, built around the board STEP](renders/interior_lid_off.png)

## Contents

| Path | What |
|---|---|
| `cad/enclosure.py` | Parametric CadQuery model. All sizes live in the `PARAMS` dict at the top. |
| `cad/board.py` | Loads the board: official STEP, else a `kicad-cli` export of the `.kicad_pcb`, else a placeholder from the brief. Reads footprint positions from the `.kicad_pcb`. |
| `cad/build.py` | Writes STEP, STL, glTF, mass report and the interference report. |
| `cad/drawings.py` | Dimensioned A3 drawings (SVG) from exact hidden line projections. |
| `cad/render/` | three.js viewer (three.js r170 vendored under `vendor/three`, MIT licence), Playwright render script, SVG to PDF script. |
| `out/step/` | One STEP per printed part, plus reference parts (display module, standoff, light pipe). |
| `out/REMS-enclosure-assembly.step.zip` | Full assembly with the board, plugs and purchased parts, zipped (7 MB; the 46 MB raw STEP, mostly board models, and the `out/gltf/` render scenes are rebuilt by `build.py` and not committed). |
| `out/stl/` | One STL per printed part, already in print orientation. |
| `out/mass_report.json` | Volume, solid mass, bounding box and print orientation per part. |
| `out/interference_report.txt` / `.json` | Interference and clearance check (see Verification). |
| `out/build_info.json` | Board source, derived dimensions, cutout table, lid layout, warnings. |
| `drawings/*.svg`, `drawings/REMS-MECH_drawings_revA.pdf` | Sheets 001 to 006: assembly, base, lid, front panel, rear panel, pressure bracket. |
| `renders/*.png` | Assembly iso (front and rear), exploded, front panel, rear panel, lid top, interior, sensor mounts. |

## Rebuild

```
pip install cadquery==2.8.0          # Python 3.10 or newer
cd mechanical/cad
python build.py                      # about 2 min; --mount din|tabs|none, --board placeholder, --skip-check
python drawings.py                   # drawings/*.svg
cd render
node render.mjs                      # renders/*.png (needs the playwright package and Chromium)
node svg2pdf.mjs                     # drawings/REMS-MECH_drawings_revA.pdf
```

`board.py` picks the board in this order: `hardware/fab/3d/REMS-DAQ-01.step`,
then a STEP exported from `hardware/kicad/REMS-DAQ-01.kicad_pcb` with
`kicad-cli` (cached in `$REMS_CAD_CACHE`, default `/tmp/rems_cad_cache`), then a
placeholder. The source used is printed and written to `build_info.json` and to
the interference report. The current outputs were built from the official
board STEP (`board_source: official_step`).

## Where each dimension comes from

**From the PCB data (KiCad layout and board STEP):**

* Board outline 100 x 76 x 1.6 mm and the four M3 holes H1..H4 at (4, 4), (96, 4), (4, 72), (96, 72).
* Position, rotation and 3D body of every connector with a KiCad model: front J8..J13 (Phoenix MC 1,5/x-G-3,5, 3.50 mm pitch), rear J1 (MSTBA 2,5/2-G-5,08) and J5 (MC 1,5/3), header J6, DIP switch SW4.
* LED positions D5..D9 (x 97, y 12 to 28, pitch 4.0) and their heights, ACK switch SW3 (TL3342) and its actuator height, SW1 RESET and SW2 BOOT positions, buzzer BZ1 position, Qwiic J7 position and mouth direction.
* Through hole pad positions (the support ribs under the board edges avoid them).
* The tallest part on the board (to lid clearance) and the widest parts (to side wall clearance).

**Placeholders (no 3D model in the installed KiCad 7 library, so absent from
the board STEP).** Plan outline from the footprint fab layer; the height is an
assumption in every case. They are named `<ref>_placeholder` in the assembly
STEP and glTF.

| Ref | Part | Plan (mm) | Height used (mm) | Note |
|---|---|---|---|---|
| J4 | HRO TYPE-C-31-M-12 USB-C | 8.94 x 7.30 | 3.26 | Height as quoted by the lead, not checked against the HRO drawing. The footprint is SMD with no board slot, so the model treats the shell as sitting on top of the board. A mid mount variant would need a PCB cutout that REMS-DAQ-01 does not have. |
| J7 | JST SM04B-SRSS-TB (Qwiic) | 6.0 x 4.25 | 2.95 | |
| BZ1 | CUI CPT-9019S-SMT | 9.0 x 9.0 | 1.9 | |
| F1 | 1812 PTC fuse | 4.5 x 3.2 | 2.0 | |
| U11 | SOIC-8 208 mil flash | 8.0 x 5.23 incl. leads | 2.16 | |
| TP1..TP8 | Keystone 5015 test point | 3.4 x 1.8 | 2.0 | |

**Other assumptions (not from the PCB data):**

* Mating plugs. MC 1,5/x-ST-3,5: 15 mm long beyond the header face, top 12 mm above the board, underside 0.6 mm above the board. MSTB 2,5 plug: 18 mm and 13.5 mm. These envelopes size the panel cutouts and were not taken from vendor drawings.
* USB-C cable overmold up to 11.0 x 6.5 mm (see open issues).
* Display: a generic 2.0 in ST7789V 240 x 320 IPS module. PCB 60 x 37 x 1.6 with M2 holes on 54 x 31, LCM 46.6 x 34.6 x 2.5, active area 40.8 x 30.6 offset 1.5 mm. Its centre is placed at world (50, 40). It connects to J6 with an 8 way female jumper harness (housing envelope 14 mm tall assumed).
* Light pipes: 3 mm acrylic rod or standard 3 mm light pipe.
* Pressure sensor breakout 25.4 x 20.3 mm with M2.5 holes on 20.3 x 15.2, port on a barb for 6 mm OD silicone tube; thermocouple probe or duplex wire up to 3.2 mm; potentiometers 16 mm with M7 bushing and an anti rotation tab at 7.8 mm.
* Heat set inserts M3 x 5.7 (OD about 4.6) in 4.0 mm pockets, as recommended by common insert vendors.

## Design rationale

**Frame of reference.** Z up, front panel toward -Y. World X equals 100 minus board x,
world Y = board y: the board sits component side up with its y = 0 edge at the
front. A consequence worth knowing: seen from the front, board x runs right to
left, so **the front panel reads AIN4 AIN3 AIN2 AIN1 TC2 TC1 from left to
right** (TC1 is at the right end), the LEDs and ACK button are at the front left
of the lid, and the J6 display header and Qwiic J7 sit on the right side. The
panel labels follow the board, so nothing is mislabelled, but documentation
photos and firmware help text should use the same order.

**Stack.** The board rests on four Ø7 bosses (6 mm above a 2 mm floor), which
leaves room under the board for THT leads. M3 x 25 male to female hex
standoffs screw through the board holes into heat set inserts in the bosses
and clamp the board; the lid screws into the top of the same standoffs with
M3 x 8 button heads. One set of four fasteners holds everything, there are no
corner pillars competing with board space, and the 25 mm clear height above the
board top fits the display, the jumper harness and the light pipes.

**Walls and panels.** 3 mm walls, 2 mm floor, 3 mm vertical corner radius. The
front and rear connector panels are separate flat parts that slide into
grooves in the base side walls and are captured from above by keepers on the
lid. Printing them flat gives crisp engraved labels, and a board revision only
means reprinting a panel. Cutouts are generated from the connector bodies plus
the assumed plug envelope with 0.4 mm clearance per side; the cutout corner
radius equals that clearance so a square plug corner keeps the full 0.4 mm.
Labels (TC1, TC2, AIN1..AIN4, pin markers E S G and + -, 9-24V, USB, CAN with
H L G) are engraved 0.5 mm on a common baseline per panel.

**Cable management.** The front panel carries a 22 mm strain relief shelf
under the plugs with a pair of zip tie slots under each sensor cable, so a
tugged sensor lead loads the shelf and not the board header.

**Lid.** Display window with a 45 degree bezel and a recess for the module,
four M2 pilot bosses for thread forming screws. Five 3 mm light pipes sit in a
block above D5..D9 (bottom 0.6 mm above each LED) with engraved PWR RUN CAUT WARN
LOG labels. The ACK plunger runs in a 6 mm guide tube with a 45 degree seat
(prints without support) and rests on SW3. Two Ø2 pin holes with guide tubes
reach RST (SW1) and BOOT (SW2) with a paper clip. A hole grille sits over the
buzzer. Lid labels are 0.4 mm deep (two layers), so a filament colour swap at
z = 0.4 gives filled labels without paint.

**Venting and access.** Slots in the floor and side walls; a slot in the right
wall for the Qwiic J7 cable.

**Mounting.** `mount = "tabs"` (default): two bench tabs with 4.5 mm slots for
M4 screws, and four 10 x 3 rubber foot recesses. `mount = "din"`: a separate
TS35 clip screwed to the floor with two M3 screws into heat set inserts in the
clip. `mount = "none"`: feet only.

**Sensor mounts (separate parts).** Pressure bracket: base plate with M4
slots, an upright with four standoffs for the breakout so the port axis sits
26 mm above the bench, and a C clip that holds the syringe tube in line with
the barb. Thermocouple clamp: base and cap with a 3.2 mm channel, M3 screws
into nut traps, serpentine strain relief posts and a zip tie anchor. Pot box:
76 x 44 x 30 box with a screwed lid, two pot holes with anti rotation tab holes
and tick scales, cable exits and a tie bar.

## Printing

All parts PETG, 0.4 mm nozzle, 0.2 mm layers, 4 perimeters, 30 % gyroid infill,
nozzle 230 to 245 C, bed 70 to 85 C, part cooling 30 to 50 %. Sliding fits
use 0.2 mm clearance per side. No part needs support. The STL files are
exported already in these orientations.

| Part | Orientation | Solid mass (g) |
|---|---|---|
| Base tray (`base`) | Upright, floor on the bed; no supports (bridges only over vents, slots, feet recesses) | 48.8 |
| Lid (`lid`) | Upside down, top face on the bed (smooth display face, engraved labels 2 layers deep) | 34.6 |
| Front panel (`front_panel`) | Flat, outer face UP (labels crisp, strain relief shelf grows vertically) | 18.1 |
| Rear panel (`rear_panel`) | Flat, outer face UP | 11.4 |
| ACK plunger (`ack_plunger`) | Cap down; the 45 deg cone under the flange needs no support | 0.6 |
| Pressure sensor bracket (`pressure_bracket`) | Base plate on the bed; tube clip prints as a vertical C | 18.0 |
| TC clamp base (`tc_clamp_base`) | Flat, bottom (nut traps) on the bed | 8.7 |
| TC clamp cap (`tc_clamp_cap`) | Flat, label up; small 1.6 mm radius channel on the bed side | 4.7 |
| Pot box (`pot_box`) | Upright, floor on the bed | 29.8 |
| Pot box lid (`pot_box_lid`) | Upside down, top face on the bed | 10.4 |
| DIN clip (option) (`din_clip`) | On its side (profile on the bed), tongue and hooks are vertical extrusions | 16.8 |
| Enclosure set (base, lid, panels, plunger) | | 113.5 |

Solid mass assumes 100 % fill at 1.27 g/cm3; with the settings above expect
roughly 80 to 95 % of these figures because the walls are mostly perimeters.

## Bill of materials (mechanical hardware)

| Item | Qty | Used for |
|---|---|---|
| M3 heat set insert, M3 x 5.7, OD about 4.6 | 4 | base bosses |
| M3 x 25 hex standoff, male to female, 5.5 mm AF | 4 | board clamp and lid support |
| M3 x 8 button head screw, ISO 7380 | 4 | lid to standoffs |
| 3 mm light pipe or 3 mm clear PMMA rod, 26.2 mm long | 5 | LED light pipes |
| Rubber foot, Ø10 x 3, self adhesive | 4 | base recesses |
| Zip tie, 2.5 mm wide, 100 mm | 8 | front shelf (6), pressure bracket (1), TC clamp (1) |
| 2.0 in ST7789V display module (assumed type) | 1 | lid |
| M2 x 4 thread forming screw | 4 | display module to lid |
| 8 way female to female jumper harness, 2.54 mm, about 100 mm | 1 | J6 to display |
| M4 screw and washer (bench) | 2 | mounting tabs |
| Pressure bracket: M2.5 x 6 thread forming screw | 4 | breakout to standoffs |
| Pressure bracket: M4 screw or adhesive pad | 2 | bench |
| TC clamp: M3 x 10 socket or button head screw, M3 hex nut | 2 + 2 | cap to base |
| Pot box: M3 x 5.7 heat set insert, M3 x 8 screw | 4 + 4 | lid |
| Pot box: 16 mm panel potentiometer with M7 bushing, knob | 2 + 2 | simulated AIN inputs |
| DIN option only: printed TS35 clip, M3 x 5.7 insert, M3 x 8 screw | 1 + 2 + 2 | rail mounting |

## Assembly order

1. Press the four inserts into the base bosses with a soldering iron at about 250 C; let them cool flush.
2. Fit the rubber feet (or keep the tabs free for screws, or fit the DIN clip from inside with two M3 x 8).
3. Lay the board on the bosses and screw the four M3 x 25 standoffs through the board holes into the inserts. Finger tight plus a quarter turn; the board is clamped by the standoff shoulders.
4. Slide the front panel and the rear panel down into their grooves.
5. Lid sub assembly: press the five light pipes into their bores from the top, drop the ACK plunger into its guide tube from below, mount the display with four M2 x 4 screws, plug the harness onto the display.
6. Plug the harness onto J6, lower the lid (the keepers capture both panels and the plunger rests on SW3), fit four M3 x 8 screws.
7. Plug the sensor connectors, then zip tie each sensor cable through its slot pair on the shelf.

## Verification status

Model checks run by `build.py` against the official board STEP
(`out/interference_report.txt`):

* Verdict **PASS**: 0 solid overlaps among 297 part pairs with touching bounding boxes (every enclosure part, purchased part and plug against every board part and each other), 0 failed clearances out of 37.
* Mated plug envelopes to panel cutouts: 0.40 to 0.40 mm (target 0.4). Connector bodies to panels: 1.70 mm minimum.
* Board: seated on the bosses (0.00), 1.70 mm to the front panel, 1.70 mm to the rear panel, 1.0 / 1.0 mm to the side walls, 6.0 mm floor to board bottom.
* All board parts (STEP bodies and placeholders) to the lid and its guide tubes 1.00 mm, to the base 1.60 mm, to the display module 12.01 mm; tallest part to lid underside 16.35 mm.
* LEDs to light pipes 0.60 mm (design 0.6); ACK plunger resting on SW3 (0.00); RST and BOOT switches to pin hole guide tubes 1.00 mm; standoffs to nearest board part 1.20 mm.
* USB-C overmold (assumed 11 x 6.5) to the CAN plug 0.55 mm. Build warning: the J4 and J5 rear cutouts are merged (web below 1.6 mm).

Not verified, because nothing has been printed: print tolerances, insert pull
out, panel slide fit, light pipe brightness, plunger travel and feel, plug
fit against real MC 1,5 and MSTB plugs, USB-C cable fit, display module fit.

## Open issues

1. **USB-C to CAN spacing.** On the board the USB-C receptacle J4 and the CAN header J5 are 1.4 mm apart, so their panel cutouts merge into one opening. With the assumed 11 x 6.5 mm overmold the USB plug clears the CAN plug by 0.55 mm; a common 12 mm wide overmold would touch it. Use a slim USB-C cable, or move J4 at least 4 mm away from J5 in a board revision.
2. **Front order.** TC1 is at the right end of the front panel as seen by the user (see Frame of reference). Fine as long as everyone knows; mirroring it would need a board change.
3. **Placeholder heights** for J4, J7, BZ1, F1, U11 and TP1..TP8 are assumptions. J4 is modelled as top mount from the footprint; confirm against the HRO drawing and the purchased part.
4. **Plug envelopes and display module** are assumptions; measure the actual plugs and display before printing panels and lid.
5. **Buzzer sound path.** The lid grille sits 25 mm above BZ1 with free air between; loudness through the enclosure is untested.
6. **SW4 DIP switch** is reachable only with the lid off (by design here; say if it needs a door).
