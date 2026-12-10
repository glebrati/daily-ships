# REMS-DAQ-01 assembly, bring up and enclosure guide

Document REMS-ASM-001, rev A, 2026-12-09. For the first prototype boards, assembled by hand in a university
laboratory. No board has been assembled yet: this guide is written from the design sources and will be corrected
after the first build.

> **Safety constraint (SAF-001).** Do not design or provide instructions for combustion chambers, propellant
> systems, igniters, ignition circuits, propulsion mechanisms, or hazardous pressure systems. All testing must be
> performed using safe electrical inputs, low-voltage power and simulated sensor signals.

Read [safety_and_test_policy.md](safety_and_test_policy.md) first. Soldering hazards: use fume extraction and safety
glasses, keep the iron in its stand, wash hands after handling solder paste. Work on an ESD mat with a wrist strap.

## 1. Inputs

| Item | Source |
|---|---|
| Bare PCB, 100 x 76 mm, 4 layers, ENIG | `hardware/fab/gerbers` (fab package `hardware/fab/REMS-DAQ-01-fab-rev-A.zip`) |
| Assembly drawing | `hardware/fab/assembly/REMS-DAQ-01-assembly-top.pdf` |
| Placement data | `hardware/fab/assembly/REMS-DAQ-01-pos-top.csv` (KiCad); `hardware/fab/assembly/REMS-DAQ-01_JLCPCB_CPL.csv` for JLCPCB (fiducials, mounting holes and test points excluded) |
| Bill of materials | `hardware/gen/design.py` (184 parts, every part with a manufacturer part number); `hardware/bom/REMS-DAQ-01_JLCPCB_BOM.csv` with an LCSC code on every line; stock check `python3 hardware/bom/jlcpcb.py --check N` |
| Enclosure parts | `mechanical/out/stl` (print), `mechanical/out/step`, renders in `mechanical/renders` |
| Firmware | prebuilt `firmware/release/rems_fw_revA.hex` with SHA256 sums, or `firmware/bsp/stm32g474` (`make`, then a flash target, see section 6.4) |

The board is single sided: 170 SMD parts (including 3 fiducials and 8 SMD test points) and 10 through hole
connectors, all on the top side. The fab package already
includes the 1206 miswire resistors (F-01 ECO) and the X322516MLB4SI crystal with 8.2 pF load capacitors.

## 2. Tools and materials

* SAC305 solder paste, type 4 powder (0.5 mm pitch parts), no clean flux.
* Laser cut stainless stencil, 0.12 mm, from the paste layer of the fab package.
* Reflow oven with a profile controller and a thermocouple on a scrap board, or a hot plate for a single board.
* Temperature controlled iron (fine conical and 2 mm chisel tips), hot air station, flux pen, solder wick, lead free
  wire solder 0.5 mm.
* Stereo microscope 10x to 20x, DMM, isopropyl alcohol and a soft brush.
* Kapton tape, tweezers, vacuum pick up.

## 3. Paste print

1. Inspect the bare board: no scratches through the mask, ENIG uniform, board flat (bow under 0.75 %).
2. Align the stencil on the fiducials FID1 to FID3. One pass at 45 degrees, firm and even pressure.
3. Inspect under the microscope before placement: complete deposits on the 0.5 mm pitch rows (U5 LQFP64, U4
   VSSOP-10, J4 USB-C signal row) with no bridging paste; full deposits on the U2 SOT-223 tab, L1, D1 and C1.
4. A bad print is wiped with IPA and reprinted. Do not touch up paste by hand on 0.5 mm pitch.

## 4. Placement order

Place from the centre outwards and from low to high parts, so tweezers never reach over placed parts. Check pin 1
and polarity against the assembly drawing for every marked part.

| Step | Parts | Notes |
|---|---|---|
| 1 | U5 STM32G474RET6 (LQFP64) | Pin 1 dot to the drawing mark; align all four sides before release |
| 2 | U7 ADS1220 (TSSOP-16), U8, U9 MAX31856 (TSSOP-14), U4 INA226 (VSSOP-10) | Pin 1 marks |
| 3 | U10 MCP2562FD, U11 W25Q128JV (SOIC-8) | Pin 1 marks |
| 4 | U1 AP63200 (TSOT-23-6), U3 TPS2051C (SOT-23-5), U6 USBLC6 (SOT-23-6), Q1 to Q3, D21 to D24, D40 (SOT-23) | Orientation by the footprint; check Q1 against the drawing (reverse polarity FET) |
| 5 | Diodes: D3, D4 PMEG4030ER (SOD123W), D2 (SOD-123), D11 to D14 and D31 to D34 (SOD-323), D1 SMBJ24CA (SMB) | D3, D4, D2: cathode bar to the drawing mark. D1 and the SOD-323 TVS are bidirectional, but keep the marking consistent |
| 6 | 0603 resistors and capacitors (100 parts), then 0805, 1206 (including the 4.7 kOhm miswire resistors R32, R36, R40, R44 and the shunt R2), 1210, F1 (1812), F2 (1206) | Check R2 (50 mOhm) and the 1206 4.7 kOhm parts are not swapped |
| 7 | LEDs D5 to D9 (0603) | Cathode mark; colours: D5 and D6 green, D7 yellow, D8 red, D9 blue |
| 8 | Y1 crystal (3225), C30, C31 (27 pF) | Y1 pad 1 mark |
| 9 | L1 XAL4030, C1 47 uF electrolytic (SMD can) | C1 polarity: the dark band (negative) to the drawing mark. Check the paste datasheet peak against the C1 rating; if in doubt, hand solder C1 after reflow |
| 10 | SW1 to SW3 (TL3342), SW4 slide switch, BZ1 buzzer, J2 SWD header (SMD), J7 Qwiic, TP1 to TP8 | BZ1 and SW4 have plastic bodies: check their reflow rating, hand solder if needed |
| 11 | J4 USB-C | Seat the pegs in the NPTH holes before release; check the 0.5 mm row once more |

## 5. Reflow and through hole parts

### 5.1 Reflow profile (typical SAC305)

This is a typical profile for SAC305 paste. The paste manufacturer's data sheet and the lowest component rating on
the board (C1, BZ1, SW4, J4) take precedence.

| Zone | Target |
|---|---|
| Preheat | 25 to 150 degC at 1 to 2 degC/s |
| Soak | 150 to 200 degC for 60 to 120 s |
| Ramp to peak | 1 to 2 degC/s |
| Time above liquidus (217 degC) | 45 to 75 s |
| Peak | 235 to 245 degC at the board (never above 250 degC) |
| Cooling | 2 to 4 degC/s down to 100 degC; do not move the board until it is below 150 degC |

Profile the oven with a thermocouple on a scrap board of the same thickness before the first real board.

### 5.2 Hand soldering

| Parts | Method |
|---|---|
| J1 (Phoenix MSTBA 5.08 mm), J5, J10 to J13 (Phoenix MC 3.5 mm, 3 pole), J8, J9 (MC 3.5 mm, 2 pole) | 350 degC chisel tip. Use the printed rear and front panels as a jig so the connectors sit flush and square to the board edge (they must line up with the panel cutouts). Solder one pin, check alignment, then the rest |
| J3 UART (1x3, 2.54 mm), J6 display (1x8, 2.54 mm) | Vertical, flush |
| C1, BZ1, SW4 if not reflowed | Flux, 330 degC, short dwell |

### 5.3 Cleaning

Clean the AFE area (U7, R30 to R45, C43 to C48, D11 to D14, D21 to D24, J10 to J13) and the thermocouple area (U8, U9, J8, J9)
with IPA and a brush even with no clean flux, and let it dry fully. The AIN inputs have a 1 MOhm pull down: flux
residue leakage directly affects open input detection (F-02, TC-HW-10A).

## 6. Inspection and bring up

### 6.1 Visual inspection points

* [ ] U5 LQFP64: no bridges on 0.5 mm pitch, every lead wetted, pin 1 correct (inspect all four sides at 20x).
* [ ] U7 ADS1220 (TSSOP-16) and U8, U9 MAX31856 (TSSOP-14, 0.65 mm): no bridges, pin 1. The MAX31856MUD+ used here is
      the TSSOP-14 package without an exposed pad, so there is no thermal pad to inspect; check its leads like the
      ADS1220.
* [ ] U4 INA226 VSSOP-10 (0.5 mm): no bridges; R2 shunt with both Kelvin connections soldered.
* [ ] J4 USB-C: no bridge on the 0.5 mm signal row (especially VBUS to CC and D+ to D-), shell legs soldered for
      mechanical strength.
* [ ] U2 SOT-223: tab fully soldered (the thermal analysis assumes it, AN-07).
* [ ] U1, L1, C5, C6: buck loop parts seated, no tombstones.
* [ ] D3, D4, D2 cathode orientation; LEDs D5 to D9 orientation; C1 polarity.
* [ ] Y1 four pads soldered; C30, C31 present.
* [ ] R32, R36, R40, R44 are 1206 4.7 kOhm (ECO F-01).
* [ ] Through hole connectors flush, no solder on the mating faces.
* [ ] No solder balls under the microscope, AFE area clean.

### 6.2 Unpowered checks (TC-HW-01)

Measure TP1, TP2, TP3, TP4, TP5 to TP6 (GND) with the DMM in both polarities. No rail below 100 Ohm. Record the
values: they are the reference for every later board.

### 6.3 First power (TC-HW-02)

Second person present. Bench supply set to 12.0 V with the output off, current limit 100 mA (check by shorting the
leads). Connect J1 (pin 1 positive), switch on, watch the current.

| Observation | Expected | Action if not |
|---|---|---|
| Input current, blank MCU | about 10 to 20 mA (estimate: PWR LED about 4 mA, MCU unprogrammed, excitation off) | Above 60 mA or in current limit: power off at once, look for shorts and hot parts |
| D5 PWR LED | on (green) | Check +3V3 |

Then measure the test points (DMM to TP6):

| Test point | Net | Expected (analysis) | Source |
|---|---|---|---|
| TP1 | VIN_BUS | supply voltage minus at most 0.1 V | AN-03 (F1, Q1, R2 path 0.51 Ohm) |
| TP2 | V5_SYS | 5.00 V; 4.75 to 5.24 V worst case | AN-05 |
| TP3 | +3V3 | 3.30 V; 3.234 to 3.366 V | AN-07 |
| TP4 | 5V_EXC | below 0.1 V (switch off after reset); 5.00 V when enabled | AN-08 |
| TP5 | 5V_A | equal to TP2 within 10 mV | AN-03 (0.5 mA through FB1) |
| TP6 | GND | reference | |

If all values are inside their ranges, raise the current limit to 0.25 A for the rest of the bring up.

### 6.4 Programming over SWD

1. Connect an ST-LINK (V2 or V3) to J2 (10 pin, 1.27 mm Cortex debug connector, shrouded). The STLINK-V3SET MIPI10
   cable fits; the STLINK-V3MINIE needs an STDC14 to 10 pin adapter (BOM I-15). Pin 1 is +3V3 target sense; the
   board is powered from J1, not from the probe.
2. Build and flash from `firmware/bsp/stm32g474`: `make`, then `make flash-openocd` or `make flash-cubeprog`
   (see `firmware/bsp/stm32g474/README.md`), or program the prebuilt `firmware/release/rems_fw_revA.hex`.
   Without a probe, hold SW2 BOOT, press SW1 RESET, release SW2, and use `make flash-dfu` over USB. This works only
   if option bit nSWBOOT0 is 1 (factory value not confirmed); otherwise flash once over SWD and set it.
3. Press SW1 RESET. D6 RUN is steady during BOOT and BIT, then blinks at 1 Hz in MONITOR (4 Hz means SAFE).

### 6.5 USB enumeration and dashboard

1. Connect J4 to a computer. The board enumerates as a USB CDC serial port (`/dev/ttyACM0` on Linux).
2. Start the bridge: `python3 dashboard/bridge/bridge.py --serial /dev/ttyACM0`, open `http://127.0.0.1:8765/`.
3. Expect TLM at 100 Hz, HEALTH at 1 Hz and the INFO frame with the firmware hash. VBUS in TLM equals TP1 within
   0.2 % + 10 mV.

### 6.6 Built in test result

Read the BIT fields in HEALTH (dashboard system panel). With no sensors connected the expected result is: ADS1220,
INA226, flash and rails pass; both thermocouple channels report an open thermocouple (correct, nothing is connected);
open AIN inputs may or may not be flagged (F-02, record what you see).

### 6.7 Sensors one at a time, with safe sources only

Turn the excitation off while wiring (CMD_EXC_ENABLE 0 from the dashboard; firmware switches it on by default after BIT) and check each cable with the DMM before connecting it. After each step confirm the value
in the dashboard, then remove the source.

1. TC1: thermocouple simulator (type K) on J8 at 0, 100 and 300 degC. Repeat on J9 for TC2.
2. AIN3, AIN4: 10 kOhm potentiometers from the pot box (excitation, wiper, ground). Enable excitation
   (CMD_EXC_ENABLE 1); turn each pot end to end: 0 to 100 %.
3. AIN1, AIN2: a precision divider at 0.5 first; then the pressure sensor on its bracket with the hand syringe and
   the reference gauge, closed volume sized per the safety policy section 5.4, at most 100 kPa.
4. CAN: USB CAN analyser with termination at 500 kbit/s; frames 0x101 to 0x104 at 10 Hz.
5. Display on J6 (pin 1 GND), Qwiic device on J7 if used.
6. Alarm check: move a potentiometer across its warning limit. The red WARNING LED blinks at 2 Hz, the buzzer
   sounds and the dashboard shows WARNING. Press SW3 ACK: the buzzer stops and the LED stays on while the cause is
   present. Return the pot: the warning clears. At every reset all LEDs light briefly (lamp test).

## 7. Enclosure assembly

Parts are designed in `mechanical/cad/enclosure.py` (parametric, derived from the board placement) and printed in
PETG from `mechanical/out/stl`. See `mechanical/renders/exploded.png` and `interior_lid_off.png`.

| Printed | Purchased |
|---|---|
| base, lid, front_panel, rear_panel, ack_plunger; options: din_clip; bench accessories: pressure_bracket, tc_clamp_base, tc_clamp_cap, pot_box, pot_box_lid | 4 M3 heat set inserts, 4 M3 x 25 male female hex standoffs, 4 M3 x 8 button head screws, 5 light pipes 3 mm, 4 rubber feet 10 mm, display module screws (self tapping, for the 1.6 mm pilot holes), zip ties |

1. Print each part in the orientation listed in `mechanical/out/mass_report.json` (base upright, lid upside down).
   Remove stringing from the vents and slots.
2. Press the four M3 heat set inserts into the base bosses with a soldering iron and an insert tip, square to the
   floor. Let them cool.
3. Fit the rubber feet into the recesses under the base.
4. Fit the light pipes into the lid from the inside, flush with the top surface.
5. Mount the display module on the lid bosses with self tapping screws (do not overtighten PETG). Fit the ACK plunger
   in its guide.
6. Slide the front and rear panels into the base grooves.
7. Lower the board onto the bosses with its connectors into the panel cutouts. Screw the four M3 x 25 standoffs
   through the board holes into the inserts (finger tight plus a quarter turn; H1 to H4 are plated and connected to
   GND).
8. Connect the display jumper to J6 (pin 1 GND) and route it clear of L1.
9. Close the lid: the light pipes sit over D5 to D9 and the plunger over SW3. Fix with four M3 x 8 screws into the
   standoffs.
10. Check that every plug mates with the lid closed and that SW3 clicks through the plunger (TC-MECH-01, TC-MECH-02).

## 8. Checklists

### 8.1 Assembly

* [ ] Bare board inspected; fab package matches the current design (1206 miswire resistors).
* [ ] Paste print inspected on all 0.5 mm pitch parts.
* [ ] Placement checked against the drawing: pin 1 and polarity of every marked part.
* [ ] Oven profiled; reflow done; component ratings respected (C1, BZ1, SW4, J4).
* [ ] Through hole connectors soldered flush using the panels as a jig.
* [ ] AFE and thermocouple areas cleaned and dry.
* [ ] Visual inspection list 6.1 complete; serial number written on the board.

### 8.2 Bring up

* [ ] TC-SAF-01 signed.
* [ ] Unpowered resistances recorded (6.2).
* [ ] First power 12 V, 100 mA limit: current and rails within the table (6.3).
* [ ] Firmware flashed, RUN LED blinking.
* [ ] USB enumeration, TLM at 100 Hz, VBUS reading checked.
* [ ] BIT result recorded.
* [ ] TC1, TC2, AIN1 to AIN4, CAN, display checked one at a time with safe sources.
* [ ] Alarm, LED and buzzer check done.

### 8.3 Enclosure

* [ ] Inserts square and flush; feet fitted.
* [ ] Light pipes and display fitted; ACK plunger moves freely.
* [ ] Board on standoffs, connectors aligned with the panel cutouts.
* [ ] Lid closed without force; all plugs mate; LEDs visible through the pipes.
* [ ] Markings legible (MECH-004).
