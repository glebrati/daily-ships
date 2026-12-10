# Test and validation report

## 1. What this report claims, and what it does not

No REMS-DAQ-01 board has been manufactured, assembled, powered or measured.
No enclosure part has been printed. Every result below comes from one of
four methods, and each line says which:

| Method | Meaning here |
|---|---|
| **Analysis** | A calculation in `analysis/calc.py`, from component values in `hardware/gen/design.py` and datasheet figures listed as assumptions |
| **Inspection** | An automated check of design files (DRC, netlist parity, pin map, BOM rules, CAD interference) |
| **Simulation (SIL)** | The real firmware sources compiled for the host and run against register level models of the devices, in simulated time |
| **Hardware test** | Measurement on a real board. **None has been done.** The procedures are written in `docs/test_plan.md` |

A simulation result shows that the code does what its author intended against
models written from the same datasheet reading. It does not show that the
board, the timing on silicon or the real devices behave the same way.

Every command in this report was run on 2026-12-09 on the committed sources,
and every number was copied from its output.

## 2. Summary

| Area | Check | Method | Result |
|---|---|---|---|
| Schematic | ERC style rule check | Inspection | 106 nets, 6 explicit no connects, 1 waived multi driver net (SPI1_MISO, tri state while CS high) |
| Schematic | Generated schematic against the KiCad 7.0.11 netlist export | Inspection | 106 nets, 525 pin connections, 0 differences |
| PCB | KiCad 7.0.11 DRC | Inspection | 0 errors, 0 unconnected pads, 28 warnings (all silkscreen, each waived with a reason) |
| PCB | Board pads against the schematic | Inspection | 525 pad nets, 0 mismatches |
| PCB | Footprints against the KiCad libraries | Inspection | 184 of 184 match |
| Firmware to board | `tools/check_pinmap.py`: every `board.h` pin against the schematic net and the MCU symbol | Inspection | PASS, 43 pin defines and 7 reset state pins |
| Firmware to MCU | Alternate function numbers against a CubeMX derived STM32G474RE table | Inspection | 14 of 14 match |
| BOM | `hardware/bom/test_bom.py` | Inspection | 23 tests OK (including JLCPCB sourcing complete, BOM matching the CPL, and the economy variant keeping every part and position) |
| Design calculations | `analysis/calc.py --check` | Analysis | 90 checks: 66 OK, 20 tight, 4 negative and each waived by a finding |
| Requirements | `analysis/verification.py --check` | Inspection | 72 requirements consistent with calculations and test plan |
| Firmware | `make -C firmware test sil`, 15 executables with sanitizers | Simulation | 5317 checks, 0 failed |
| Firmware target | STM32G474 build, `make verify` | Inspection | 0 warnings; flash 39 252 B (30.0 % of 128 KiB), RAM 18 312 B (14.0 %); register constants match the ST headers; release image identical to a fresh build |
| ICD | 12 golden vectors decoded and encoded by the C core, the Python reference, the JavaScript console and the bridge | Simulation | All match |
| Dashboard | `node --test dashboard/test/` | Simulation | 155 tests pass |
| Bridge | `python3 -m unittest` on `dashboard/bridge` | Simulation | 16 tests OK |
| Dashboard end to end | `node dashboard/tools/sil_smoke.mjs` against the SIL | Simulation | 12 of 12 host commands acknowledged, LOG_DUMP 200 records, 823 frames, 0 errors, 0 lost |
| Dashboard rendering | Two screenshot tours, synthetic and SIL recordings | Simulation | No console errors |
| Enclosure | `mechanical/cad/build.py` interference and clearance check on the board STEP | Inspection | PASS: 297 solid pairs without overlap, 37 clearances within limits |

## 3. Hardware design checks

**Netlist.** `hardware/gen/design.py` is the single source of the design.
It generates the KiCad schematic and the board. The schematic is exported
again by KiCad's own netlister, and the result is compared with the design
data pin by pin: 106 nets and 525 pin connections, no difference. The board
pads are compared the same way: 525 pad nets, 0 mismatches. The report is in
`hardware/fab/drc/parity.txt`.

**DRC.** It was run by the KiCad 7.0.11 engine on the routed board with these
rules: track 0.15 mm minimum, clearance 0.15 mm (0.20 mm on power nets), 0.3 mm
copper to edge. Result: 0 errors and 0 unconnected pads. The 28 warnings are
waived, and each waiver is stored as a regular expression with a reason:

* 22 `silk_edge_clearance`: connector body outlines overhang the board edge
  on purpose, because those connectors reach the enclosure wall.
* 6 `silk_overlap`: two outline lines inside a stock KiCad connector
  footprint touch.

During integration the DRC found real errors, and all were fixed in the
generator rather than waived:

* a malformed board outline;
* starved thermal reliefs;
* a 0.10 mm neck in a track;
* a courtyard overlap;
* a 0.194 mm clearance;
* 184 footprints out of sync with the library;
* a footprint (SW4) drawn for the wrong switch series.

**Pin map.** `tools/check_pinmap.py` reads `firmware/bsp/stm32g474/board.h`,
the design data and the KiCad STM32G474RETx symbol. It checks that every pin
the firmware drives is wired to the net the firmware expects, and that the
pin offers the peripheral function the firmware uses. Result: PASS for 43
pin defines and 7 pins left in their reset state. In addition, the 14
alternate function numbers were compared with the STM32G474RE table of the
open source stm32-data project, which is generated from ST's CubeMX database:
14 of 14 match. That table is a second source, not the ST datasheet.

**BOM.** The BOM generator rejects:

* a part without a database entry;
* duplicate references;
* a part whose footprint disagrees with its package.

Its 21 unit tests pass. Twenty findings were raised against the design during
BOM work (`hardware/bom/ISSUES.md`); the ones that affect the board were
closed by a design change. The rest are listed in the open issues chapter.

## 4. Design calculations

`analysis/calc.py` recomputes every electrical margin from the component
values in `design.py`. It writes `analysis/design_calculations.md` and fails
`--check` if a margin is negative without a documented finding. Its own 19
unit tests pass.

Main results (worst case unless stated):

| Quantity | Result |
|---|---|
| V5_SYS regulation | 5.00 V nominal, 4.75 to 5.24 V worst case |
| Input power | 0.74 W typical, 1.89 W maximum (0.21 A at 9 V) |
| LDO junction temperature | 83 degC worst case |
| Pressure channel error | 2.72 kPa worst case |
| Thermocouple electronics error | 1.65 degC at 300 degC |
| Log capacity | 522 240 records, 87.0 min at 100 Hz |
| Link use | TLM uses 9.3 % of the 921 600 baud UART |
| Alarm latency | AIN 92 ms (limit 100 ms), thermocouple 271 ms (limit 350 ms) |
| Worst tick busy time | 4.0 ms of 10 ms, estimate |
| Enclosure internal air rise | 7.4 K, estimate |

The checks that are tight or negative are each tied to a finding (F-01 to
F-13) or an open item (OI-01 to OI-13). Four checks are negative and waived
by a finding; none is negative without one.

## 5. Firmware

`make -C firmware test sil` builds every test with AddressSanitizer and
UndefinedBehaviorSanitizer, `-Werror`, `-Wpedantic` and
`-Wdouble-promotion`, then runs them:

| Executable | Checks | What it covers |
|---|---|---|
| test_core_fault_alarm | 143 | Fault debouncers, alarm persistence, hysteresis, latching, master state |
| test_core_filter | 32 | Median of 3, IIR at 10 Hz against the sampled RC response, moving average |
| test_core_framing | 501 | COBS and CRC-16 against reference values, random round trips, malformed frames |
| test_core_proto | 109 | Every message codec against the golden vectors |
| test_core_storage | 3416 | Config A/B slots with corruption and power loss; logger page assembly, pre erase, boot search, full log, recovery after an interrupted write |
| test_drv_ads1220 | 118 | Driver against its register model: configuration, conversions, timeouts, SPI errors |
| test_drv_ina226 | 48 | Same, INA226 |
| test_drv_max31856 | 82 | Same, MAX31856, including fault flags |
| test_drv_sim | 173 | The device models themselves |
| test_drv_st7789 | 69 | Display driver command sequences and windows |
| test_drv_w25q | 362 | Flash driver: program, erase, busy timing, error paths |
| test_sil_faults | 70 | Whole application, fault profile: fault bits, alarms and EVENT timeline |
| test_sil_nominal | 74 | Boot, BIT, MONITOR, TLM and HEALTH streams, config save |
| test_sil_record | 63 | All commands, malformed frames counted, RECORD then LOG_DUMP round trip, erase |
| test_sil_ui | 57 | Display pages, annunciator colours, invalid values, worst case redraw |
| **Total** | **5317** | **0 failed** |

Figures reported by the SIL runs, in simulated time:

* Nominal run: 5972 TLM frames with a maximum gap of 10 ms, 59 HEALTH frames.
  Each AIN channel is sampled at 199 Hz and each thermocouple at 10.2 Hz. The
  largest gap between two watchdog kicks is 3.4 ms.
* Fault run (90 s): 5972 TLM records and 20 events. The largest gap between
  two watchdog kicks is 191 ms, during the blocking display initialisation at
  boot. The watchdog period is 250 ms.
* Worst display redraw: 6786 bytes of SPI traffic, 2.71 ms at 20 MHz.

**Target build.** `firmware/bsp/stm32g474` builds the same core, drivers and
application for the STM32G474 with `arm-none-eabi-gcc`, linked for 128 KiB of
flash so the same image runs on the RBT6 fitted by JLCPCB and on the RET6. The
build has 0 warnings. Flash use is 39 252 bytes (30.0 %), static RAM 18 312
bytes (14.0 %).
`make verify` checks every register constant copied into the BSP against the
ST headers and passes. **The image has never run on a chip.**

## 6. Interface conformance

The interface control document (`docs/ICD.md`) has four independent
implementations:

* the C core (`firmware/core/proto.c`);
* a Python reference (`tools/icd_ref.py`);
* the JavaScript console (`dashboard/js/icd.js`);
* the Python bridge.

`docs/icd_vectors.json` holds 12 golden frames written by the Python
reference. The C tests, the dashboard tests and the bridge tests all encode
and decode them and get identical bytes. The dashboard also checks its
channel, fault and limit tables against the tables in `docs/ICD.md`, so a
limit changed in one place and not the other fails the build. This happened
once during integration, with the VBUS warning limit, and the test caught it.

## 7. Dashboard and bridge

* `node --test dashboard/test/`: 155 tests pass. They cover framing, ICD
  vectors, ICD tables, link handling, console logic, the command policy and
  the BOARD page (geometry matches the KiCad file, every part in one block,
  all 26 fault bits and 14 channels placed, LED rules of `app_io.c`, synoptic
  layout with no overlap and every line orthogonal and connected).
* Bridge unit tests: 16 OK.
* Screenshot tours on the synthetic recording and on the real SIL capture:
  no console errors.
* End to end against the simulator (`sil_smoke.mjs`):
  * The bridge starts the SIL in real time and the console runs in headless
    Chromium.
  * Every one of the 12 host commands is sent from the user interface and
    acknowledged.
  * A LOG_DUMP brings back 200 records as CSV.
  * The live link carried 823 frames with 0 errors and 0 sequence losses.

## 8. Enclosure

The CAD build loads the official board STEP exported by KiCad. It then checks
every pair of solids for overlap and measures the clearances that matter:

* the board to the walls, the bosses and the lid;
* each connector and plug envelope to its panel cutout;
* the LEDs to the light pipes;
* the ACK plunger to the switch.

Result: **PASS**. 297 solid pairs have no overlap, and all 37 targeted
clearances are within limits. The smallest values:

* 0.40 mm from plug envelope to cutout, on all 9 connectors;
* 0.55 mm from the USB overmold to the CAN plug;
* 0.60 mm from the LEDs to the light pipes;
* 1.0 mm from the board to the side walls.

Thirteen board parts have no 3D model in KiCad 7.0.11 and are modelled as
placeholders with assumed heights. Nothing has been printed.

## 9. Requirements status

`docs/verification_matrix.csv` gives, for each of the 72 requirements, the
verification method, the status, the evidence and the test cases. A status
can only be "verified" through the method declared for that requirement,
and `analysis/verification.py --check` enforces this.

| Group | Requirements | Analysis | Inspection | Verified by SIL | Partly verified by SIL | Planned: SIL | Pending hardware test |
|---|---|---|---|---|---|---|---|
| SAF Safety | 8 | 2 | 5 | 0 | 1 | 0 | 0 |
| SYS System | 12 | 2 | 1 | 2 | 6 | 0 | 1 |
| HW Hardware | 26 | 14 | 3 | 0 | 0 | 0 | 9 |
| FW Firmware | 12 | 1 | 1 | 3 | 6 | 0 | 1 |
| GSE Ground segment | 5 | 0 | 2 | 0 | 2 | 1 | 0 |
| MECH Mechanical | 4 | 0 | 0 | 0 | 0 | 0 | 4 |
| ENV Environment | 5 | 3 | 1 | 0 | 0 | 0 | 1 |
| **Total** | **72** | **22** | **13** | **5** | **15** | **1** | **16** |

"Verified by SIL" means an executed test covers the whole acceptance
criterion in simulated time: SYS-009, SYS-011, FW-003, FW-006 and FW-009.
"Partly verified by SIL" means the notes of the matrix name what is still
open, most often timing on silicon (TLM jitter, alarm latency from a step) or
a path no test drives yet, such as BIT failure to SAFE. Writing these
statuses showed that the dashboard marked the link stale after 1.0 s instead
of the required 0.5 s. The code was corrected; no automated test checks the
threshold yet, so GSE-005 stays "Planned: SIL".

Hardware requirements verified by analysis are verified as designs, with
the component values and datasheet figures stated in the calculations. Each
one also has a hardware confirmation test in the test plan.

## 10. Not verified

The following can only be closed on hardware, and none of it has been done:

* power supply behaviour;
* the real accuracy of each channel;
* noise and crosstalk on the autorouted board;
* timing on silicon;
* USB enumeration;
* thermal behaviour;
* the fit of the printed enclosure.

`docs/test_plan.md` gives a procedure and an acceptance criterion for each of
these, and the open issues chapter lists what must happen before ordering
boards.

## 11. Reproducing the results

```
make -C firmware test sil
make -C firmware/bsp/stm32g474 && make -C firmware/bsp/stm32g474 verify
node --test dashboard/test/
python3 -m unittest discover -s dashboard/bridge -p 'test_*.py'
node dashboard/tools/sil_smoke.mjs
python3 analysis/calc.py --check && python3 -m unittest analysis/test_calc.py
python3 analysis/verification.py --check
python3 -m unittest discover -s hardware/bom -p 'test_*.py'
python3 tools/check_pinmap.py
/usr/bin/python3 hardware/gen/fab.py          # KiCad 7 Python: DRC, parity, fab outputs
cd mechanical/cad && python3 build.py         # CadQuery: enclosure and interference check
```
