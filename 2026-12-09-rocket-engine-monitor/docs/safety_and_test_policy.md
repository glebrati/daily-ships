# REMS safety and test policy

Document REMS-SAF-001, rev A, 2026-12-09. Applies to everyone who assembles, powers, tests or demonstrates REMS,
and to every document and script in this repository.

## 1. Safety constraint

This is requirement SAF-001, quoted verbatim. It overrides every other document in this repository.

> Do not design or provide instructions for combustion chambers, propellant systems, igniters, ignition circuits,
> propulsion mechanisms, or hazardous pressure systems. All testing must be performed using safe electrical inputs,
> low-voltage power and simulated sensor signals.

Any text, drawing, script or test that contradicts it is a defect: stop, do not use it, and report it.

## 2. What REMS is, and what it is not

REMS (Rocket Engine Monitoring System) is a measurement and monitoring instrument. It reads thermocouples, ratiometric
sensors and its own supply, raises cautions and warnings, logs data and sends it to a dashboard. That is all.

* It has **no actuator outputs** (SAF-002). The only external power outputs are the switched, current limited 5 V
  sensor excitation on pin 1 of J10 to J13 (TPS2051C) and 3.3 V on the Qwiic port J7. Nothing on the board can
  drive a valve, relay, igniter or motor, and no such device may be connected to it.
* It is **never connected to an engine, a propellant system, an ignition system or a test stand control system**.
  In this project it is demonstrated on a bench with simulated sensor signals only.
* Warnings are information for a person. REMS does not shut anything down except its own sensor excitation.

## 3. Electrical limits

| Item | Limit | Reason |
|---|---|---|
| Supply | Laboratory bench supply with current limit, 9 to 24 V DC; absolute maximum 26 V continuous | SELV, below the SMBJ24CA breakdown (26.7 V min); VBUS_OV warns above 26.0 V |
| Current limit | 100 mA for the first power of a new or reworked board; at most 0.25 A otherwise; 1.0 A only for the excitation short test TC-HW-08B | Limits energy into an assembly fault (SAF-008) |
| USB | A computer USB port only | USB only mode is for programming and dashboard checks (F-09) |
| Batteries | None. No battery, cell, power bank or supercapacitor is connected to REMS or used to power a stimulus | SAF-003 |
| Mains | Only inside certified laboratory instruments (supply, oscilloscope, climate chamber). Never on a REMS connector | SAF-003 |
| Stimulus sources | At most 24 V, current limited to 50 mA or less (10 mA on thermocouple inputs) | Miswire tests stay within the analysed stress (AN-15, AN-16) |

## 4. Hazards and mitigations

The circuit features below are on the REMS-DAQ-01 rev A schematic (`hardware/gen/design.py`); the analysis
references are in [analysis/design_calculations.md](../analysis/design_calculations.md).

| ID | Hazard | Circuit mitigation | Procedural mitigation | Evidence |
|---|---|---|---|---|
| H-01 | Overvoltage on VIN (supply set too high, hot plug ringing) | D1 SMBJ24CA bidirectional TVS; F1 resettable PTC; INA226 VBUS_OV warning at 26.0 V; buck UVLO | Set and read the supply voltage before connecting J1; current limit always on | AN-16: C-16a to C-16d, C-16i; F-03 closed, F-07 |
| H-02 | Reverse polarity | Q1 AO3401A P-FET in the positive input path: off when reversed, gate pulled by R1 and clamped by D2 BZT52C10; D1 is bidirectional so it does not conduct at -24 V | Polarised pluggable J1 (Phoenix MSTB); label the supply leads | AN-16: C-16e, C-16f; F-11 (20 % VDS margin) |
| H-03 | Shorted sensor supply (5V_EXC) | U3 TPS2051C current limit (about 1 A) and fault flag; firmware removes excitation within 22 ms; F1 upstream | Sensor cables checked with a meter before connection; excitation off while wiring | AN-08: C-08a to C-08d |
| H-04 | Board fault drawing excess current | F1 0.5 A hold, 1 A trip; INA226 IBUS caution 0.40 A and IBUS_OC warning 0.60 A | Bench current limit 0.25 A (100 mA at first power); stop conditions in section 7 | AN-03, AN-09 |
| H-05 | Supply voltage wired onto a sensor input | AIN: 1 MOhm pull down, 24 V bidirectional TVS, 4.7 kOhm 1206 series resistor, BAT54S clamps to 5V_A, 1 kOhm; survives +/-24 V. TC: 24 V TVS, MAX31856 rated +/-45 V | Never connect anything to the excitation pins (pin 1 of J10 to J13): they are outputs without overvoltage protection (F-08) | AN-15: C-15a to C-15e (F-01 closed); AN-16: C-16g |
| H-06 | Electrostatic discharge | USBLC6-2SC6 on USB, NUP2105L on CAN, CDSOD323-T24C on every TC and AIN signal line, D1 on J1 | ESD mat and wrist strap when the board is out of its enclosure | ENV-005, HW-019 |
| H-07 | Hot surfaces, component overheating | Total input power 1.89 W worst case; LDO U2 junction 83 degC worst case at 40 degC ambient; enclosure surface rise 3.7 K | Do not touch U1, U2, D3 or L1 on a running bare board; keep vents clear | AN-07, AN-24: C-07a, C-24a to C-24d |
| H-08 | Battery hazards (fire, short circuit energy) | No battery on the board | No battery or power bank in the setup (section 3) | SAF-003 |
| H-09 | Stored energy | 47 uF bulk capacitor: 13.5 mJ at 24 V; 31 mJ upper bound for all bulk capacitors at 26 V | None needed | AN-24: C-24e |
| H-10 | Pressure stimulus | Pressure sensor of at most 100 kPa range on the printed pressure bracket | Hand syringe only, closed volume sized so a full stroke cannot exceed 100 kPa gauge (section 5.4); safety glasses while the tubing is pressurised | SAF-005 |
| H-11 | Soldering and reflow (burns, flux fumes, lead free paste) | None | Fume extraction, safety glasses, heat resistant mat, wash hands after handling paste; oven used per its manual | [assembly.md](assembly.md) |
| H-12 | Misleading data (stale values shown as live, missed alarm) | BIT at power up, SAFE mode, fault bits with EVENT frames, watchdog | Dashboard stale indication (GSE-005); test alarm latency (TC-FW-05A, TC-FW-05B) before a demonstration | SYS-006, SYS-010 |

## 5. Safe test methods

Only the stimuli in this section are used (SAF-005). Each is a safe electrical input or a simulated sensor signal.

### 5.1 Thermocouple simulation

A thermocouple calibrator in type K mode with type K extension leads, or a millivolt source with copper leads. With
copper leads the REMS terminal block is the reference junction, so set E = E_K(T) minus E_K(T_CJ), where T_CJ is the
CJ1 or CJ2 value in telemetry. Type K reference values (0 degC reference junction): 0 degC 0.000 mV, 100 degC
4.096 mV, 300 degC 12.209 mV, 600 degC 24.905 mV, 1000 degC 41.276 mV. No heat source is applied to a
thermocouple; a real thermocouple is only used at room temperature (and in the enclosure temperature tests, where it
reads air and surface temperatures of the running unit).

### 5.2 Potentiometers and resistor dividers

10 kOhm potentiometers in the printed pot box, wired excitation, wiper, ground: 0.5 mA each from 5V_EXC. Precision
dividers of 0.1 % metal film resistors give fixed ratios for accuracy and noise tests. Alarm steps are made by
switching between two dividers.

### 5.3 Supply faults

Undervoltage by slowly ramping the bench supply; reverse polarity by reversing the leads with a 50 mA current limit;
overvoltage only up to 26 V; excitation short with a push button between pin 1 and pin 3 of an AIN connector for at
most 1 s (TC-HW-08B, current limit 1.0 A for that test only). Faults that cannot be made safely in hardware (flash
failure, ADC failure) are tested in SIL only.

### 5.4 Pressure

A pressure sensor of at most 100 kPa range (MPX5100 class) is driven by a hand syringe, with a reference gauge in the
same closed volume. Size the closed volume first (Boyle's law): a full syringe stroke of volume Vs into a closed
volume Vc (tubing, gauge, sensor port, optional small reservoir, syringe excluded) gives a gauge pressure of about
101 kPa x Vs / Vc. Keep Vc at least 1.05 x Vs, so a full stroke stays below 100 kPa, and confirm it with the gauge
alone before the sensor is connected. No compressed gas, pump or regulator is used, and the plunger is not pulled
back past its start position with the sensor connected.

### 5.5 Current limited bench supply

Set the voltage with the output off, set the current limit by shorting the leads, then connect J1. The first power
of every new or reworked board is at 12 V with a 100 mA limit ([assembly.md](assembly.md) section 6).

## 6. Prohibited

* Any connection to an engine, motor, propellant, igniter, ignition circuit, valve, pyrotechnic or test stand control
  system.
* Combustion, flames, heat guns or heaters applied to sensors or to the board; compressed gas cylinders, pumps or
  regulators.
* Supplies above 26 V or without a current limit; batteries and power banks; mains on any REMS connector.
* External voltage on the excitation pins (pin 1 of J10 to J13).
* ESD simulator (high voltage) testing by the team. If ESD immunity data is ever needed, it is obtained from an
  accredited EMC laboratory.

## 7. Procedure

1. Before every test campaign: TC-SAF-01 in [test_plan.md](test_plan.md), signed.
2. First power of a board needs a second person present and follows [assembly.md](assembly.md) section 6.
3. Stop conditions: smell, smoke or sound; the supply enters current limit unexpectedly; any part too hot to touch;
   a reading outside the expected range of the test plan. Switch the supply off first, then investigate.
4. Results go into the record of [test_plan.md](test_plan.md) section 9. A requirement status changes only through a
   signed record.
5. Changes to this policy need the lead's approval and a new revision number.

## 8. Documentation rule

Every document and script in this repository follows section 1. Reviews check for it; the requirement SAF-001 is
verified by that inspection, and the verification script `analysis/verification.py` refuses a requirements set in
which SAF-001 does not carry the constraint verbatim.
