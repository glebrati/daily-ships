# Executive summary

## Purpose

REMS (Rocket Engine Monitoring System) is a bench data acquisition and
monitoring unit of the kind used on a test stand. It is built as a complete
electronics and instrumentation project: requirements, architecture, a
manufacturable board, firmware, a ground station console, an enclosure,
analysis and a verification record.

It **measures, monitors, records and annunciates**. It controls nothing. All
inputs used to exercise it are safe, low energy and simulated:

* potentiometers on the analog inputs;
* a thermocouple simulator;
* a pressure sensor of at most 100 kPa driven by a hand syringe in a closed
  volume.

The safety rule of the brief is reproduced word for word in the safety and
test policy chapter and checked by a script.

## What was built

| Deliverable | Content | Where |
|---|---|---|
| Architecture | System, power tree, firmware and data flow diagrams; decision records AD-1 to AD-12 | Chapter 4, `docs/architecture/` |
| Schematic | Hierarchical KiCad 7 schematic: a root sheet and four sub sheets (power, MCU, analog front end, communications), 184 parts, 106 nets | `hardware/kicad/`, `hardware/fab/schematic/` |
| PCB | 100 x 76 mm, 4 layers (solid GND plane on In1), routed, DRC clean | `hardware/kicad/REMS-DAQ-01.kicad_pcb` |
| Manufacturing files | Gerber X2, Excellon, drill maps, placement files (KiCad and JLCPCB), assembly drawing, board STEP | `hardware/fab/` |
| BOM | Every part with manufacturer, part number, key specifications, estimated price, supplier links and the reason for the choice | `hardware/bom/` |
| Firmware | Portable C11 core, five device drivers, application, STM32G474 BSP, software in the loop simulator | `firmware/` |
| Dashboard | Browser console with live values, charts, power, health, faults, events and commands, and a view of the routed board with every block tied to its telemetry; Python bridge for USB, UART, simulator and replay | `dashboard/` |
| Enclosure | Parametric CadQuery model, STEP and STL per part, six dimensioned drawings, interference check | `mechanical/` |
| Assembly | Assembly and bring up guide | Chapter 13 |
| Verification | Test and validation report, hardware test plan, 72 requirements in a verification matrix | Chapters 3, 14, 15 |
| Renderings | Board renders, enclosure renders, simulated display images, console screenshots | `hardware/fab/renders/`, `mechanical/renders/`, `firmware/sim/screens/`, `dashboard/screenshots/` |

![REMS-DAQ-01 rev A, top side as routed](../../hardware/fab/renders/REMS-DAQ-01-top.png)

![Enclosure assembly built around the board STEP](../../mechanical/renders/assembly_iso.png)

## Key design choices

* **STM32G474** for its FPU, its 12 bit ADC with hardware oversampling, CAN
  FD and crystal-less capable USB. The firmware uses 30 % of the 128 KiB
  flash of the STM32G474RBT6 that JLCPCB fits (the RET6 named in the
  schematic was out of stock; same datasheet and pinout).
* **One converter per signal type.** The ADS1220 (24 bit, ratiometric) reads
  bridge style sensors and potentiometers, two MAX31856 read the
  thermocouples with cold junction compensation and open circuit detection,
  and the INA226 reads input voltage, current and power. The excitation is a
  current limited 5 V switch (TPS2051C), so an external short cannot take
  down the logic supply.
* **Protection at every connector.** Reverse polarity FET, PTC fuse and TVS on
  the input; series resistors and clamps sized for a ±24 V miswire on the
  analog inputs; ESD protection on USB and CAN.
* **One source of truth.** `hardware/gen/design.py` describes every part and
  connection. The schematic, the board, the BOM and the calculations are
  generated from it, so they cannot disagree. Netlist parity is checked
  automatically: 525 of 525 connections match.
* **A firmware that is tested without hardware.** The same core, drivers and
  application build for the STM32G474 and for a host simulator with register
  level device models. The ground console was developed against that
  simulator.
* **A documented interface.** An interface control document defines the
  framing (COBS, CRC-16), all messages, the 14 channels and the 26 fault bits.
  It has four independent implementations that agree on 12 golden vectors.

## Results

| Check | Result |
|---|---|
| KiCad DRC | 0 errors, 0 unconnected pads, 28 silkscreen warnings waived with reasons |
| Schematic and board parity | 525 connections, 0 mismatches |
| Firmware pin map against the schematic and the MCU | PASS (43 pins), alternate functions 14 of 14 |
| Design calculations | 90 checks: 66 OK, 20 tight, 4 negative, each tied to a documented finding |
| Firmware tests (unit and SIL, with sanitizers) | 15 executables, 5317 checks, 0 failed |
| STM32G474 build | 0 warnings, 39 252 B flash (30 % of 128 KiB), 18 312 B RAM; prebuilt image with SHA256 sums in `firmware/release/` |
| Dashboard and bridge | 155 and 16 tests pass; end to end against the simulator: 12 of 12 commands acknowledged |
| Enclosure interference | 297 solid pairs without overlap, 37 clearances within limits |
| BOM | 23 tests pass; 90.38 USD per board for 5 boards (estimates marked as such); every JLCPCB line has an LCSC code; on 2026-12-10 all were in stock except U2; an economy assembly variant cuts distinct extended parts from 60 to 37 |

## Status, stated plainly

**No board has been built, powered or measured, and no enclosure part has
been printed.** "Verified" in this report always names its method: analysis,
inspection of design files, or simulation. Of the 72 requirements:

* 22 are verified by analysis and 13 by inspection;
* 5 are verified and 15 partly verified by the software tests;
* 1 is still planned for simulation;
* 16 can only be closed by the hardware test campaign described in the test
  plan.

The integration work found and fixed real problems before any hardware cost:

* analog input resistors that would have overheated in a miswire;
* an overvoltage threshold above the TVS breakdown;
* LEDs too dim to see;
* a display redraw that would have blocked the 10 ms loop;
* a footprint drawn for the wrong switch series;
* a dashboard timeout twice the required value.

What remains before ordering boards, and the rev B change list, are in the
last chapter.
