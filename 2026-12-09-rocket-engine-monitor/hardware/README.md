# REMS-DAQ-01 rev A: hardware

Bench data acquisition and monitoring board for the REMS demonstrator. It measures; it controls nothing. Every input is designed for safe low voltage sources: thermocouples, a 0 to 100 kPa ratiometric sensor driven by a hand syringe, potentiometers, a current limited bench supply.

Status: designed, generated, checked by software (ERC style checks, schematic to netlist parity, board to design parity, DRC). **Not fabricated, not tested on hardware.**

## How the hardware is produced

One Python file, `gen/design.py`, is the single source of truth: every part, value, footprint, manufacturer part number, selection reason and pin to net connection. Everything else is generated from it, so the schematic, the board and the BOM cannot drift apart.

| Step | Command (from `hardware/`) | Output |
|---|---|---|
| Schematic | `python3 gen/gen_schematic.py` | `kicad/*.kicad_sch` (root + 4 sheets), custom rail symbols, footprint paths |
| Checks | `python3 gen/checks.py [--pcb]` | unique refs, ERC style rules, netlist parity (KiCad export vs design), pad net parity on the PCB |
| Placement | `/usr/bin/python3 gen/gen_pcb.py place` | `kicad/REMS-DAQ-01.kicad_pcb`, `kicad/placement.json` |
| Routing | `/usr/bin/python3 gen/gen_pcb.py route` | net classes, GND plane, Kelvin sense, Freerouting, pours, stitching |
| Fab | `/usr/bin/python3 gen/fab.py` | `fab/`: DRC report, Gerbers, drill, pick and place, STEP, PDFs, renders, zip |

`/usr/bin/python3` is the interpreter that ships KiCad 7's `pcbnew` module. Freerouting 2.6.0 (Java 25) is the autorouter; its jar path is set by `FREEROUTING_JAR`.

KiCad 7 has no command line ERC or DRC. The board DRC runs through `pcbnew.WriteDRCReport`; ERC is replaced by `checks.py` (single pin nets, power inputs without a source, output conflicts with documented tri-state waivers) plus an exact comparison of the KiCad netlist export against `design.py`.

## Block summary

| Block | Parts | Key decisions |
|---|---|---|
| Input protection | J1 (Phoenix MSTBA 5.08), F1 MF-MSMF050/60X-2 PTC, D1 SMBJ24CA, Q1 AO3401A + D2 10 V zener + R1 | 9 to 24 V input. PTC rated 60 V so a TVS clamp event cannot exceed the fuse rating. P-FET ideal diode style reverse protection: no 0.4 V diode drop, zener keeps Vgs inside the +/-12 V rating at 24 V input. |
| Power monitor | R2 50 mOhm 1206 Kelvin, U4 INA226 | 1.64 A full scale, 50 uA LSB. Sense traces routed by hand as true Kelvin connections (see Layout). |
| 5 V | U1 AP63200 buck 500 kHz, L1 XAL4030 6.8 uH, 169k/30k + 100 pF feed forward | 5.31 V out so V5_SYS is about 5.0 V after the OR-ing Schottky. EN divider 100k/22k gives input undervoltage lockout (about 6.5 V on, 6.1 V off). |
| Power path | D3, D4 PMEG4030ER, F2 USB PTC | DC input and USB VBUS diode OR-ed. USB only operation powers the logic for programming and dashboard work but is below full spec for the 5 V sensor rail (see analysis). |
| 3.3 V | U2 AP7361C LDO | Low noise for the MCU and the converters; dissipation checked in the analysis. |
| Analog rails | FB1/FB2 ferrites + local caps | 5V_A for the ADC, 3V3_A for VDDA/VREF+ and the thermocouple converters. |
| Sensor excitation | U3 TPS2051C | 0.5 A current limited, fault flag to the MCU, firmware controlled. A shorted sensor cable cannot pull down the board. |
| Analog inputs x4 | U7 ADS1220, per channel 1M pull down, CDSOD323-T24C TVS, 4.7k + BAT54S clamp + 1k + 10 nF C0G | Ratiometric: the ADC reference is the excitation itself (100 ohm / 1 uF filter), so supply drift cancels for bridge or ratiometric sensors. Survives a 24 V miswire (about 4 mA into the clamp). |
| Thermocouples x2 | U8/U9 MAX31856, 100 nF differential + 2 x 10 nF common mode, TVS | Linearisation and cold junction compensation in the converter; open circuit detection. |
| MCU | U5 STM32G474RET6 (RBT6 fitted by JLCPCB for stock, same pinout), 16 MHz crystal, SWD, BOOT, RESET | FPU for float processing, FDCAN, USB FS, enough SPI for three buses. |
| Links | USB-C (USBLC6), CAN FD (MCP2562FD, switchable split termination, NUP2105), UART header, Qwiic | |
| Storage | U11 W25Q128JV | 87 min of 100 Hz records, soldered (no card connector to fret loose). |
| HMI | 5 LEDs (PWR, RUN, CAUTION, WARNING, LOG), buzzer, ACK button, off board ST7789 display | Aerospace style master caution and warning annunciation. |

## Layout (rev A)

* 100 x 76 mm, 4 layers: F.Cu signals, **In1.Cu solid GND plane**, In2.Cu signals, B.Cu signals + GND pour. One unbroken ground; analog and digital are separated by placement, not by a split plane.
* Front edge: the six sensor connectors (TC1, TC2, AIN1 to AIN4), each followed by its protection chain flowing toward the converters, so surge current is shunted at the connector before it reaches anything sensitive.
* The ADC sits between the analog inputs and the MCU with its analog pins toward the front and its SPI toward the MCU. The last RC of each input is at the ADC pin.
* Rear edge: power input, USB-C and CAN. Power flows from the rear right corner (fuse, TVS, reverse protection, shunt, buck, LDO) away from the analog front end.
* Kelvin sense of the shunt: the INA226 sense pins are moved to temporary nets during autorouting and connected by hand drawn traces that end inside the shunt pads, so no load current can ever share a sense trace. The tie between INA226 VBUS and Vin- is at the IC.
* Net classes: Power 0.5 mm (input and 5 V path), Supply 0.3 mm (rails reaching fine pitch pins), Default 0.2 mm, 0.15 mm clearance, 0.6/0.3 mm vias. Everything fits a standard 4 layer prototype process.
* Reference designators of small passives are on the assembly drawing (F.Fab) instead of the silkscreen.

Results of the checks and the manufacturing outputs are listed in `fab/README.md`.
