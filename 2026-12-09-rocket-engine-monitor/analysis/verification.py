#!/usr/bin/env python3
"""REMS requirements database and verification cross reference.

    python3 analysis/verification.py            write docs/requirements.md and docs/verification_matrix.csv
    python3 analysis/verification.py --check    validate only (exit 1 on an inconsistency)

The requirement table lives here, in one place, so that the requirements
document, the CSV matrix, the design calculations (analysis/calc.py) and the
test plan (docs/test_plan.md) cannot drift apart. validate() enforces:

* every requirement has an ID, a method and a status allowed for that method;
* a SIL status carries a dated SIL run record, and a partial one says what is open;
* "Verified by analysis" cites an AN section and none of its calc checks is negative;
* "Verified by inspection" states what was inspected;
* every calc check names a requirement that exists here;
* every test case ID cited here exists in docs/test_plan.md (when that file exists).

Status rule: a requirement carries the status of its primary verification
method. Supporting evidence that already exists (analysis, inspection) is listed
in the Evidence column, and hardware confirmation tests are listed even when the
primary method is analysis. No hardware exists, so no requirement is verified by
test.
"""
from __future__ import annotations

import argparse
import csv
import io
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DOCS = os.path.join(ROOT, "docs")
sys.path.insert(0, HERE)

VA, VI, SIL, HWT = "Verified by analysis", "Verified by inspection", "Planned: SIL", "Pending hardware test"
VS, PS = "Verified by SIL", "Partly verified by SIL"
STATUSES = (VA, VI, VS, PS, SIL, HWT)
SIL_RUN = "SIL run 2026-12-09"
METHODS = {"A": "Analysis", "I": "Inspection", "T": "Test (hardware)", "S": "Simulation (SIL)"}
PRIMARY_STATUS = {"A": VA, "I": VI, "S": SIL, "T": HWT}
ALLOWED_STATUS = {"A": (VA,), "I": (VI,), "S": (VS, PS, SIL), "T": (HWT,)}
INSPECTED = "Inspection 2026-12-09"
DASHES = (chr(0x2014), chr(0x2013), " " + "-" + " ")

SAFETY_TEXT = ("Do not design or provide instructions for combustion chambers, propellant systems, igniters, "
               "ignition circuits, propulsion mechanisms, or hazardous pressure systems. All testing must be "
               "performed using safe electrical inputs, low-voltage power and simulated sensor signals.")

GROUPS = [
    ("SAF", "Safety"),
    ("SYS", "System"),
    ("HW", "Hardware (REMS-DAQ-01 rev A)"),
    ("FW", "Firmware"),
    ("GSE", "Ground support equipment (bridge and dashboard)"),
    ("MECH", "Mechanical"),
    ("ENV", "Environment"),
]


def R(rid, title, text, rationale, method, status, evidence="", tests="", notes=""):
    return dict(id=rid, title=title, text=text, rationale=rationale, method=method, status=status,
                evidence=evidence, tests=tests, notes=notes)


REQS = [
    # ------------------------------------------------------------------ SAF
    R("SAF-001", "Measurement only (top level safety constraint)",
      SAFETY_TEXT,
      "Project constraint. REMS is a monitoring instrument demonstrated on a bench; it never controls or "
      "contains anything that burns, ignites, propels or stores pressure.",
      "I", VI,
      f"{INSPECTED}: hardware/gen/design.py part list (184 parts, no actuator driver, no high voltage part); "
      "docs/ set reviewed against this text; stimuli limited by SAF-005.",
      "TC-SAF-01", "Every document in docs/ repeats or references this constraint."),
    R("SAF-002", "No actuator outputs",
      "The board shall have no output able to drive a valve, relay, igniter or any other actuator. The only "
      "external power outputs shall be the switched, current limited 5V_EXC sensor excitation (J10 to J13 pin 1, "
      "TPS2051C) and 3.3 V on the Qwiic port J7.",
      "Makes SAF-001 a property of the circuit, not only of the software.",
      "I", VI,
      f"{INSPECTED}: design.py connector nets J1 to J13; transistors Q1 (reverse polarity), Q2 (buzzer), "
      "Q3 (backlight) are internal.",
      "TC-SAF-01"),
    R("SAF-003", "Low voltage supply only",
      "REMS shall be powered only from a 9 to 24 V DC current limited bench supply (absolute maximum 26 V) or "
      "from USB VBUS. It shall contain no mains circuit, no battery and no energy storage cell.",
      "Keeps every node below 60 V DC (safety extra low voltage) and removes battery hazards.",
      "I", VI,
      f"{INSPECTED}: design.py (J1 'PWR IN 9-24V', no battery or mains parts); safety_and_test_policy.md section 3.",
      "TC-SAF-01"),
    R("SAF-004", "Stored energy",
      "Energy stored on the board shall be below 0.1 J at the 26 V absolute maximum input.",
      "No stored energy hazard on handling or short circuit.",
      "A", VA, "AN-24, C-24e (31 mJ upper bound)", "TC-SAF-01"),
    R("SAF-005", "Safe stimuli only",
      "All tests shall use only: a thermocouple simulator or a millivolt source, 10 kOhm potentiometers, a hand "
      "syringe on a pressure sensor of at most 100 kPa range (closed volume sized so that a full stroke stays at "
      "or below 100 kPa gauge), and a current limited bench supply (at most 26 V; current limit at most 0.25 A, "
      "100 mA for first power, 1.0 A only for the excitation short test TC-HW-08B). No compressed gas, open "
      "flame or heat source shall be applied to a sensor or to the board; temperatures are simulated "
      "electrically.",
      "Implements the test half of SAF-001 with concrete, checkable limits.",
      "I", VI,
      f"{INSPECTED}: every test case in docs/test_plan.md and every step in docs/assembly.md uses only these "
      "stimuli (safety_and_test_policy.md section 5).",
      "TC-SAF-01"),
    R("SAF-006", "Touch temperature",
      "The enclosure surface temperature rise shall not exceed 15 K at maximum load.",
      "Safe to handle on a bench at 40 degC ambient.",
      "A", VA, "AN-24, C-24b (3.7 K)", "TC-ENV-02"),
    R("SAF-007", "Fault containment",
      "A short circuit on 5V_EXC shall keep the input current below the F1 trip current (1.0 A) and the firmware "
      "shall remove excitation within 50 ms of the TPS2051C fault flag. V5_SYS shall stay within the ICD warning "
      "window (4.60 to 5.40 V) in normal operation so that a warning indicates a real fault.",
      "A wiring fault on a sensor cable must not escalate to the supply or the bench wiring.",
      "S", SIL, "AN-05, AN-08: C-05f, C-08c, C-08d all OK (hardware part verified by analysis)",
      "TC-HW-08B, TC-HW-08C"),
    R("SAF-008", "Current limited first power",
      "First power of every new or reworked board shall be at 12 V with a 100 mA current limit; normal bench "
      "operation shall use a current limit of at most 0.25 A.",
      "Limits the energy into an assembly fault (solder bridge, reversed part).",
      "I", VI, f"{INSPECTED}: docs/assembly.md section 6, docs/test_plan.md TC-HW-02.", "TC-HW-02A"),

    # ------------------------------------------------------------------ SYS
    R("SYS-001", "Channels",
      "REMS shall measure 14 telemetry channels as defined in docs/ICD.md: TC1, TC2 (type K), AIN1 to AIN4 "
      "(ratiometric), VBUS, IBUS, PBUS, V5, VEXC, CJ1, CJ2 and the MCU die temperature.",
      "Demonstrates every sensor class found on an engine test stand with safe bench substitutes.",
      "I", VI, f"{INSPECTED}: firmware/include/rems_icd.h (REMS_CH_COUNT = 14), design.py U4, U7, U8, U9.",
      "TC-FW-09"),
    R("SYS-002", "Telemetry rate",
      "REMS shall send one TLM frame with all 14 channels every 10 ms (100 Hz, jitter below 1 ms) while in "
      "MONITOR or RECORD mode.",
      "100 Hz resolves the slow thermal and pressure transients of a static fire class test.",
      "S", SIL, "AN-19 (80 B per frame on the wire)", "TC-FW-09"),
    R("SYS-003", "Host link capacity",
      "Monitoring traffic (TLM, HEALTH, EVENT) shall use at most 15 % of the 921600 baud UART and at most 5 % "
      "of USB full speed.",
      "Leaves capacity for log dump and commands; the UART fallback must carry full telemetry.",
      "A", VA, "AN-19, C-19a (9.3 %), C-19b (1.7 %)", "TC-FW-09"),
    R("SYS-004", "CAN output",
      "REMS shall publish frames 0x101 to 0x104 at 10 Hz on CAN at 500 kbit/s, using at most 5 % bus load.",
      "Lets a test stand data system log REMS data without the USB link.",
      "T", HWT, "AN-20, C-20a (1.08 %), C-20b; frame content Planned: SIL", "TC-FW-08"),
    R("SYS-005", "Operating modes",
      "REMS shall implement the modes BOOT, BIT, MONITOR, RECORD, CAL and SAFE with the transitions of "
      "docs/ICD.md section 5; a BIT failure shall lead to SAFE.",
      "Predictable behaviour on the stand; a failed self test must never look like valid data.",
      "S", SIL, "", "TC-FW-10"),
    R("SYS-006", "AIN alarm latency",
      "A step on an AIN channel across a warning limit shall be reported by an EVENT frame within 100 ms.",
      "Operator reaction budget on the stand.",
      "S", SIL, "AN-23, C-23b (92 ms, TIGHT, F-13)", "TC-FW-05A"),
    R("SYS-007", "TC alarm latency",
      "A step on a thermocouple channel across a warning limit shall be reported by an EVENT frame within 350 ms.",
      "Thermocouple conversion takes about 100 ms; two conversions plus filtering must fit.",
      "S", SIL, "AN-23, C-23c (271 ms)", "TC-FW-05B"),
    R("SYS-008", "Log capacity",
      "The on board log shall hold at least 85 min of 100 Hz records of all channels.",
      "Covers a full test day sequence (pre test checks, runs, cool down) without the host.",
      "A", VA, "AN-18, C-18a (87.0 min, TIGHT)", "TC-FW-06"),
    R("SYS-009", "Ground display",
      "The ground segment shall display all 14 channels, the master caution and warning annunciator, events and "
      "faults, and shall send every command of docs/ICD.md section 4.",
      "The operator works from the dashboard, not from raw frames.",
      "S", SIL, "", "TC-GSE-02"),
    R("SYS-010", "Built in test",
      "At power up and on CMD_RUN_BIT, REMS shall test the ADS1220, both MAX31856, the INA226, the log flash and "
      "the rails V5, VEXC and VDDA, and report the result in the BIT fields of HEALTH.",
      "Detects assembly and wiring faults before a run.",
      "S", SIL, "", "TC-FW-04"),
    R("SYS-011", "Single ICD",
      "Firmware, SIL, bridge and dashboard shall all encode and decode the golden vectors of docs/icd_vectors.json "
      "without difference.",
      "One interface definition, checked by every implementation.",
      "S", SIL, "", "TC-GSE-01"),
    R("SYS-012", "Power on and power sources",
      "REMS shall reach MONITOR within 2 s of power on from VIN (9 to 24 V) and shall run from USB VBUS alone for "
      "programming and dashboard checks (degraded, measurements not specified).",
      "Fast start on the stand; a laptop alone is enough for software work.",
      "S", SIL, "AN-02 (UVLO), AN-06 (USB only), F-09", "TC-HW-07, TC-FW-04"),

    # ------------------------------------------------------------------ HW
    R("HW-001", "Input range and undervoltage lockout",
      "The board shall operate from 9 to 24 V. The buck converter shall start at or below 7.0 V and stop at or "
      "above 5.4 V, with hysteresis larger than the input droop at maximum load.",
      "Clean start and stop on a slowly ramping bench supply, no chatter.",
      "A", VA, "AN-02, C-02a to C-02e (C-02b, C-02c, C-02d TIGHT)", "TC-HW-03"),
    R("HW-002", "Input overvoltage",
      "The input shall withstand 26 V continuously without TVS conduction, and the TVS shall hold VIN_BUS at or "
      "below 35 V for surge currents up to 5 A.",
      "Bench supply overshoot and hot plug ringing.",
      "A", VA, "AN-16, C-16a, C-16b, C-16c, C-16i (TIGHT); F-03 closed (ICD VBUS_OV 26.0 V); F-07", "TC-HW-05"),
    R("HW-003", "Reverse polarity",
      "The board shall survive a reversed input of up to 24 V indefinitely, with no input current other than "
      "leakage.",
      "Bench wiring mistakes are the most likely fault.",
      "A", VA, "AN-16, C-16e, C-16f, F-11", "TC-HW-04"),
    R("HW-004", "Input fuse",
      "The worst case input current at 9 V and maximum load shall be at most 50 % of the F1 hold current.",
      "No nuisance trip at low input voltage and high ambient.",
      "A", VA, "AN-03, C-03a (0.21 A)", "TC-HW-19"),
    R("HW-005", "5 V system rail",
      "V5_SYS shall be 4.75 to 5.25 V from VIN over load and temperature, and the V5 reading shall stay inside "
      "the ICD caution window in normal operation.",
      "Supply for ADS1220 AVDD (through FB1), excitation, CAN transceiver.",
      "T", HWT, "AN-01, AN-05: C-05a to C-05d TIGHT, C-05e NEGATIVE (F-04), C-22b OK", "TC-HW-06A",
      "F-04 open: the worst case reading can fall 68 mV below the caution limit; the limit stays 4.75 V and the V5 "
      "gain is trimmed in CAL mode on the first board (OI-12)."),
    R("HW-006", "3.3 V rails",
      "+3V3 shall be 3.3 V +/-2 % at up to 0.5 A capability, 3V3_A (VDDA) shall stay within 3.20 to 3.40 V and "
      "the LDO junction temperature shall stay below 125 degC.",
      "MCU, ADC reference and digital logic.",
      "A", VA, "AN-07, C-03f, C-07a, C-07b, C-07c (TIGHT)", "TC-HW-06B"),
    R("HW-007", "Buck design margins",
      "The inductor peak current shall be at most 50 % of Isat in the worst case and the buck output ripple at "
      "most 1 % of V5_BUCK.",
      "Margin against saturation and ripple into the 5 V analog path.",
      "A", VA, "AN-04, C-04a, C-04b, C-04c", "TC-HW-06C"),
    R("HW-008", "USB only operation",
      "From USB VBUS alone the board shall draw at most 500 mA and keep +3V3 in regulation.",
      "USB 2.0 port budget for programming and dashboard work without a bench supply.",
      "A", VA, "AN-06, C-03e, C-06a, C-06b (TIGHT), F-09", "TC-HW-07"),
    R("HW-009", "Sensor excitation",
      "5V_EXC shall be switched by firmware (default off), current limited, and stay at or above 4.5 V with a "
      "50 mA load.",
      "Ratiometric sensors and potentiometers share the ADC reference.",
      "A", VA, "AN-08, C-08a, C-08b (TIGHT)", "TC-HW-08A"),
    R("HW-010", "AIN accuracy",
      "The AIN electronics error shall be at most 0.3 % of excitation uncalibrated and 0.1 % after a 2 point "
      "calibration, over 0 to 40 degC.",
      "Electronics must be small against the sensor error (HW-011).",
      "T", HWT, "AN-11, C-11a (0.20 %), C-11b (0.072 %)", "TC-HW-10C, TC-HW-10D, TC-HW-10E, TC-HW-10F",
      "TC-HW-10E and TC-HW-10F check the routed layout (SPI on In2.Cu, buck switching noise), see "
      "hardware/fab/README.md."),
    R("HW-011", "Pressure channel accuracy",
      "A pressure channel with an MPX5100 class sensor shall read within 3.0 kPa worst case over 0 to 100 kPa, "
      "with the electronics contributing at most 0.5 kPa.",
      "Requirement at the engineering unit seen by the operator.",
      "T", HWT, "AN-12, C-12a (2.72 kPa, TIGHT), C-12b, C-12c", "TC-HW-11"),
    R("HW-012", "AIN open input detection",
      "An open AIN input shall read below 2 % of excitation so that firmware can flag it.",
      "A disconnected sensor must never look like a valid low reading.",
      "T", HWT, "AN-13, C-13a, C-13b NEGATIVE (F-02), C-13c OK", "TC-HW-10A, TC-HW-10B",
      "F-02: not assured by analysis; burn out current diagnostic or smaller pull down proposed."),
    R("HW-013", "AIN miswire survival",
      "Each AIN signal input shall survive +/-24 V applied indefinitely with no damage and no effect on other "
      "channels after removal.",
      "The most likely bench wiring error is a supply lead on a signal terminal.",
      "T", HWT, "AN-15, C-15a to C-15e OK (F-01 closed by the rev A ECO to 1206 resistors)", "TC-HW-12",
      "OI-13: the 0.25 W rating of RC1206FR-074K7L is still to be confirmed on the datasheet."),
    R("HW-014", "Thermocouple inputs",
      "TC1 and TC2 shall accept type K thermocouples (or a simulator) over -200 to +1350 degC, report open "
      "thermocouple and out of range faults, and tolerate +/-24 V on the terminals.",
      "Standard type K practice; MAX31856 fault detection.",
      "T", HWT, "AN-16, C-16g", "TC-HW-13, TC-HW-14"),
    R("HW-015", "Thermocouple accuracy",
      "At 300 degC the TC electronics error shall be at most 2.0 degC and the total error (class 2 thermocouple "
      "included) at most 5.0 degC.",
      "Engine case and plume shield temperatures are read to a few degrees.",
      "T", HWT, "AN-14, C-14a (1.65 degC), C-14b (4.15 degC)", "TC-HW-13"),
    R("HW-016", "Power monitor",
      "The INA226 shall measure VBUS 0 to 36 V within 0.2 % + 10 mV and IBUS up to at least 1.0 A within "
      "1.5 % + 0.5 mA.",
      "The bench supply is the first suspect in every anomaly.",
      "T", HWT, "AN-09, C-09a to C-09d", "TC-HW-09"),
    R("HW-017", "Shunt rating",
      "The current shunt shall dissipate at most 50 % of its rating at 1.0 A.",
      "Stability of the Kelvin shunt and of the measurement.",
      "A", VA, "AN-10, C-10a (50 mW of 250 mW)", "TC-HW-09"),
    R("HW-018", "Clocks",
      "The 16 MHz HSE oscillator shall meet the STM32G4 gain margin (gm_crit at or below Gmcritmax) with the "
      "fitted load capacitors, and the CAN clock tolerance margin shall be at least 10 times the oscillator "
      "tolerance.",
      "Reliable start up and CAN timing over temperature.",
      "T", HWT, "AN-17, AN-20: C-17a, C-17b, C-20b OK at the assumed C0 = 3 pF; F-10, OI-01", "TC-HW-15",
      "F-10: margin depends on the crystal shunt capacitance C0, not yet confirmed."),
    R("HW-019", "Interface protection",
      "TC, CAN, USB and AIN lines shall carry TVS or ESD protection that clamps below the absolute maximum of "
      "the connected IC.",
      "Connectors are handled on a bench without ESD control.",
      "A", VA, "AN-16, C-16g, C-16h", "TC-HW-20"),
    R("HW-020", "Board format",
      "The board shall be 100 x 76 mm, 4 layers, with four M3 plated mounting holes connected to GND.",
      "Fits the rev A enclosure and a standard prototype panel.",
      "I", VI, f"{INSPECTED}: hardware/gen/gen_pcb.py (W, H = 100, 76; 4 copper layers); design.py H1 to H4.",
      "TC-HW-20"),
    R("HW-021", "USB presence detection",
      "VBUS_DET shall read high for VBUS from 4.40 V and shall not exceed the GPIO input rating at 5.25 V.",
      "Firmware selects USB or UART host link from this signal.",
      "A", VA, "AN-06, AN-22: C-06c, C-22a", "TC-HW-07"),
    R("HW-022", "Hardware revision",
      "The board shall carry a resistor divider readable by the MCU ADC that identifies the hardware revision "
      "(rev A = 1.65 V).",
      "Firmware can refuse to run on an unknown board.",
      "I", VI, f"{INSPECTED}: design.py R21, R22 (10k, 10k on HW_REV).", "TC-HW-20"),
    R("HW-023", "Indicators",
      "Every LED shall run at 0.2 mA or more in the worst case, GPIO driven LEDs at 8 mA or less, and the buzzer "
      "driver parts within their ratings.",
      "Visible annunciation without overloading the MCU pins.",
      "A", VA, "AN-21, C-21a to C-21f", "TC-HW-17A, TC-HW-17B",
      "F-05 closed in design.py (100 Ohm for R13, R23, R26); 47 Ohm bench fallback assessed in AN-21."),
    R("HW-024", "I2C bus",
      "The I2C bus (INA226 and Qwiic J7) shall have a rise time of at most 300 ns at 400 kHz and pull ups that "
      "need at most 3 mA sink current.",
      "I2C fast mode specification.",
      "A", VA, "AN-22, C-22c, C-22d", "TC-HW-18"),
    R("HW-025", "Programming and test access",
      "The board shall provide a 10 pin SWD header with SWO, a 3.3 V UART header, a BOOT button for USB DFU, and "
      "test points TP1 to TP6 for VIN_BUS, V5_SYS, +3V3, 5V_EXC, 5V_A and GND.",
      "Bring up and repair without fine pitch probing.",
      "I", VI, f"{INSPECTED}: design.py J2, J3, SW2, TP1 to TP6.", "TC-HW-20"),
    R("HW-026", "Input power",
      "Input power shall be at most 2.0 W at maximum load and input current below the ICD IBUS caution limit "
      "(0.40 A) at 9 V.",
      "Runs from a small bench supply; keeps the enclosure cool.",
      "A", VA, "AN-03, C-03b (1.89 W, TIGHT), C-03c, C-03d", "TC-HW-19"),

    # ------------------------------------------------------------------ FW
    R("FW-001", "Processing budget",
      "The worst case processing time in one 10 ms tick shall be at most 50 % of the tick.",
      "Margin for log dump, display and future features without overruns.",
      "A", VA, "AN-23, C-23a (4.0 ms: estimate from cycle counts plus the worst ui_render measured in SIL)", "TC-FW-01",
      "Estimate to be confirmed on target with the overrun counter and a GPIO timing pin."),
    R("FW-002", "Portability and layering",
      "Code in firmware/core, firmware/app and firmware/drivers shall use only firmware/include/hal.h and "
      "rems_icd.h for hardware access, so that the same sources build for the STM32G474 and for the SIL host.",
      "One code base, tested in simulation before hardware exists.",
      "I", VI, f"{INSPECTED}: #include lines in firmware/core, app and drivers (no BSP or vendor header).",
      "TC-FW-01"),
    R("FW-003", "Framing and ICD conformance",
      "Frames shall use COBS with CRC-16/CCITT-FALSE as in docs/ICD.md. Frames with bad COBS, bad CRC or shorter "
      "than the 8 byte header shall be dropped and counted in HEALTH.rx_errors; an intact command with a wrong "
      "payload length shall be answered with ACK BAD_LEN and an unknown command with ACK UNKNOWN.",
      "Robust link over UART and USB.",
      "S", SIL, "", "TC-GSE-01"),
    R("FW-004", "Acquisition and filtering",
      "AIN samples shall pass a median of 3 and a first order IIR with a 10 Hz cut off; MCU ADC values a moving "
      "average of 4; calibration eng = gain * raw + offset per channel.",
      "Removes single sample spikes, keeps latency inside SYS-006.",
      "S", SIL, "AN-11 (IIR noise 14.8 uVrms), AN-23", "TC-HW-10D"),
    R("FW-005", "Fault detection",
      "The firmware shall maintain the 26 fault bits of docs/ICD.md with set and clear debounce and send an EVENT "
      "frame on every change.",
      "Faults are visible and timestamped.",
      "S", SIL, "", "TC-FW-04"),
    R("FW-006", "Alarm logic",
      "Caution and warning limits shall be evaluated per channel with a persistence of 5 evaluations and "
      "hysteresis; warnings shall latch until acknowledged (CMD_ACK_ALARMS or ACK button) and the cause is gone.",
      "Master caution and warning convention, no flicker on noise.",
      "S", SIL, "AN-23", "TC-FW-05A, TC-FW-05B"),
    R("FW-007", "Logger",
      "In RECORD mode every TLM sample shall be logged as a 32 B record without tick overruns, using sector pre "
      "erase; LOG_DUMP shall be paced to the capacity of the active link.",
      "Complete records; a dump must not starve telemetry.",
      "S", SIL, "AN-18, AN-19: C-18b, C-18c, C-19d, C-19e OK; C-19c NEGATIVE (F-06)", "TC-FW-06, TC-FW-07",
      "F-06: 4 LOG_DATA per tick would load the UART to 114 %; the firmware gates each LOG_DATA on hal_link_tx_free with two TLM frames reserved, so the UART dump runs at about 3 per tick."),
    R("FW-008", "Commands",
      "Every command of docs/ICD.md section 4 shall be answered by exactly one ACK with a result code; commands "
      "not allowed in the current mode shall be rejected.",
      "Deterministic operator interface.",
      "S", SIL, "", "TC-FW-10"),
    R("FW-009", "Configuration store",
      "Limits and calibration shall be stored in two flash slots with sequence number and CRC so that a power "
      "loss during a save leaves the previous valid configuration.",
      "Calibration survives power cycles and bad saves.",
      "S", SIL, "", "TC-FW-11"),
    R("FW-010", "Excitation control and SAFE",
      "5V_EXC shall be off from reset until BIT has passed (hardware pull down on EN), switched on at entry to "
      "MONITOR unless the host disabled it with CMD_EXC_ENABLE 0, and switched off within 50 ms of the TPS2051C "
      "fault flag and at entry to SAFE.",
      "Firmware half of SAF-007.",
      "S", SIL, "AN-08, C-08d", "TC-HW-08C"),
    R("FW-011", "Non blocking outputs",
      "Telemetry, log and display output shall never block the 10 ms tick; when the link is busy frames shall be "
      "dropped and counted in HEALTH. The display shall update at 5 Hz using dirty regions or DMA.",
      "Acquisition timing must not depend on the host or the display.",
      "S", SIL, "AN-23 (worst ui_render 6786 B, 2.71 ms, measured in SIL); F-12 addressed by dirty region redraw",
      "TC-FW-12"),
    R("FW-012", "Target bring up",
      "On the STM32G474 the firmware shall run the core at 160 MHz from the 16 MHz HSE, enumerate as a USB CDC "
      "device (HSI48 with CRS), use FDCAN at 80 MHz kernel clock, and reset through the 250 ms IWDG with the "
      "reset cause reported in HEALTH.",
      "These functions exist only on silicon.",
      "T", HWT, "", "TC-FW-02, TC-FW-03"),

    # ------------------------------------------------------------------ GSE
    R("GSE-001", "Bridge",
      "The bridge shall use only the Python 3 standard library and accept a serial port at 921600 baud, the SIL "
      "process or a .rems recording as its source.",
      "Runs on any lab PC without installation.",
      "I", VI, f"{INSPECTED}: import list and argument parser of dashboard/bridge/bridge.py.", "TC-GSE-01"),
    R("GSE-002", "Dashboard",
      "The dashboard shall show all 14 channels with units, the annunciator (NORMAL, CAUTION, WARNING), faults, "
      "events and the link state, and refresh at least 10 times per second.",
      "Operator situational awareness.",
      "S", SIL, "", "TC-GSE-02"),
    R("GSE-003", "Recording and replay",
      "The bridge shall record every received frame with a timestamp to dashboard/recordings/*.rems and replay a "
      "recording at its original timing.",
      "Post test review and demonstration without hardware.",
      "S", SIL, "", "TC-GSE-03"),
    R("GSE-004", "Command access control",
      "The bridge shall listen on 127.0.0.1 by default and accept POST /cmd only from a local client carrying the "
      "X-REMS-Client header.",
      "No remote or cross site command injection.",
      "I", VI, f"{INSPECTED}: dashboard/bridge/bridge.py (--host default 127.0.0.1, header and host checks).",
      "TC-GSE-04"),
    R("GSE-005", "Stale data indication",
      "The dashboard shall mark a channel or the link as stale when no valid TLM frame arrived for 0.5 s.",
      "Frozen numbers must not look live.",
      "S", SIL, "", "TC-GSE-05"),

    # ------------------------------------------------------------------ MECH
    R("MECH-001", "Enclosure fit and access",
      "The enclosure shall hold the board on four M3 standoffs and give access to J1, J4, J5, J8 to J13, the "
      "display, the five LEDs (light pipes) and the ACK button without opening it.",
      "Bench use without exposing the board.",
      "T", HWT, "mechanical/cad (parametric from the KiCad placement), mechanical/out/build_info.json",
      "TC-MECH-01, TC-MECH-02"),
    R("MECH-002", "Strain relief",
      "Sensor and power cables shall be strain relieved so that a 20 N pull on any cable does not load the PCB "
      "connector.",
      "Bench cables get pulled.",
      "T", HWT, "mechanical/cad/enclosure.py (tc_clamp, cable management)", "TC-MECH-02"),
    R("MECH-003", "Cold junction environment",
      "The thermocouple connectors J8 and J9 shall be placed and shielded so that the temperature difference "
      "between connector and MAX31856 stays below 0.5 K in steady state.",
      "The MAX31856 measures its own die as the cold junction.",
      "T", HWT, "AN-24 (heat sources U1, U2, D3)", "TC-MECH-03"),
    R("MECH-004", "Marking",
      "The enclosure shall be marked with the product name, 'Measurement only', the input rating '9 to 24 V DC' "
      "and the connector names.",
      "Safe and correct connection by a new user.",
      "T", HWT, "mechanical/cad/enclosure.py (engraved labels)", "TC-MECH-04"),

    # ------------------------------------------------------------------ ENV
    R("ENV-001", "Operating ambient",
      "REMS shall meet its requirements at 0 to 40 degC ambient indoors, with all junction temperatures within "
      "their ratings.",
      "Laboratory and test cell control room.",
      "A", VA, "AN-24, C-24c, C-24d", "TC-ENV-01"),
    R("ENV-002", "Internal temperature rise",
      "The air inside the closed enclosure shall rise at most 10 K above ambient at maximum load.",
      "Keeps the analog front end and the cold junction stable.",
      "A", VA, "AN-24, C-24a (7.4 K, CAD outer box, OI-07)", "TC-ENV-02"),
    R("ENV-003", "Storage",
      "REMS shall survive storage at -20 to +60 degC and 10 to 80 % relative humidity, non condensing.",
      "Transport and storage between campaigns.",
      "T", HWT, "", "TC-ENV-03"),
    R("ENV-004", "Supply transients",
      "Hot plugging a 24 V bench supply through 1 m leads shall not exceed the absolute maximum rating of any part "
      "on VIN_BUS.",
      "Inductive leads ring on hot plug.",
      "A", VA, "AN-16, C-16d (38.9 V vs 40 V, TIGHT), F-07", "TC-HW-05"),
    R("ENV-005", "ESD protection at the connectors",
      "Every line of a connector reachable from outside the closed enclosure (J1, J4, J5, J8 to J13) shall have "
      "an ESD or TVS protection device at the connector, ahead of any IC pin.",
      "Handling on a bench without ESD control. Immunity testing with an ESD simulator needs high voltage test "
      "equipment and is outside the team bench plan (accredited EMC laboratory only, if ever required).",
      "I", VI, f"{INSPECTED}: design.py D1 (J1), U6 (J4), D40 (J5), D31 to D34 (J8, J9), D11 to D14 (J10 to "
      "J13 signal pins). Exception: excitation pins of J10 to J13 (F-08).", "TC-HW-20",
      "F-08: the excitation terminals are protected only by the TPS2051C current limit."),
]



# ------------------------------------------------------------------ SIL results
# Results of the software test campaign run on 2026-12-09 (make -C firmware test sil,
# node --test dashboard/test, bridge unit tests, dashboard/tools/sil_smoke.mjs).
# Each entry was written after reading the test source. "Verified by SIL" means the
# acceptance criterion is fully exercised in simulated time; "Partly verified by SIL"
# names what is still open. Nothing here says anything about timing on silicon.
SIL_RESULTS = {
    "SAF-007": (PS, "test_sil_faults test_run: an excitation short injected at 45.0 s turns EXC_EN off by 45.05 s "
                    "and one retry restores it; EXC_OC raised with an EVENT (test_events)",
                "Input current below the F1 trip current needs hardware (TC-HW-08B)."),
    "SYS-002": (PS, "test_sil_nominal test_stream_and_health: 5972 TLM in 60 s, every frame with 14 channels, "
                    "0 sequence gaps, maximum gap 10 ms in simulated time",
                "Jitter below 1 ms on the target needs TC-FW-09."),
    "SYS-005": (PS, "test_sil_nominal test_boot (BOOT, BIT, MONITOR), test_sil_record test_record_and_dump "
                    "(MONITOR to RECORD and back), sil_smoke.mjs (CAL entered and left), test_commands "
                    "(SAFE not reachable by SET_MODE: BAD_ARG)",
                "BIT failure leading to SAFE is not exercised in the SIL yet."),
    "SYS-006": (PS, "test_sil_faults test_alarms and test_events: limit crossings raise caution and warning, "
                    "with their EVENT, inside the expected windows",
                "Latency from a step to the EVENT is not measured in the SIL; analysis gives 92 ms (C-23b)."),
    "SYS-007": (PS, "test_sil_faults test_alarms: TC1 caution then warning with EVENT, value above 200 degC",
                "Latency from a step to the EVENT is not measured in the SIL; analysis gives 271 ms (C-23c)."),
    "SYS-009": (VS, "sil_smoke.mjs: all 12 host commands sent from the console and acknowledged, LOG_DUMP to CSV, "
                    "823 frames 0 errors; screenshot tours show the 14 channels, annunciator, events and faults "
                    "pages; policy.test.mjs: the command surface is exactly the 12 ICD commands", ""),
    "SYS-010": (PS, "test_sil_nominal test_boot: BIT runs at boot and HEALTH.bit_result reports pass for every "
                    "device and rail",
                "Detection of each BIT failure (one device or rail at a time) is not exercised yet."),
    "SYS-011": (VS, "test_core_proto (C core, used by firmware and SIL), icd_vectors.test.mjs (dashboard), "
                    "test_bridge test_unframe_every_golden_vector (bridge): all 12 golden vectors identical", ""),
    "SYS-012": (PS, "test_sil_nominal test_boot: MONITOR reached and asserted at 3.0 s of simulated time",
                "Power up time from VIN and USB only operation need hardware (TC-HW-07, TC-FW-04)."),
    "FW-003": (VS, "test_core_framing (501 checks: COBS, CRC, malformed frames); test_sil_record "
                   "test_rx_errors_counted (bad CRC, bad COBS, short frame counted, no ACK; wrong length gets "
                   "BAD_LEN) and test_commands (UNKNOWN, BAD_LEN)", ""),
    "FW-004": (PS, "test_core_filter: median of 3, IIR at fc 10 Hz and fs 200 Hz against the sampled RC "
                   "response, median then IIR, moving average of 4",
                "The effect of SET_CAL gain and offset on engineering values is not checked by a test."),
    "FW-005": (PS, "test_core_fault_alarm: count and time debounce, set and clear edges, fault classes; "
                   "test_sil_faults test_events: every fault edge seen in TLM has its EVENT within 50 ms",
                ("The SIL fault profile raises TC2_OPEN, AIN4_RANGE and EXC_OC (plus STALE and the AIN range bits during the "
                 "excitation cut); the detection conditions of the other fault bits are not exercised by a test, only "
                 "the debounce mechanism is unit tested.")),
    "FW-006": (VS, "test_core_fault_alarm: persistence and hysteresis, low limits, latch until ACK, NaN and "
                   "invalid samples, inhibit, master state; test_sil_faults test_alarms: latched warnings "
                   "cleared by ACK at 58.0 s", ""),
    "FW-007": (PS, "test_core_storage (3416 checks: page assembly, pre erase ordering, full log, recovery); "
                   "test_sil_record test_record_and_dump: every record written in RECORD read back by LOG_DUMP; "
                   "no tick overrun in the SIL runs",
                "Dump pacing on the UART at full log size needs TC-FW-07."),
    "FW-008": (PS, "sil_smoke.mjs: each of the 12 commands answered by one ACK; test_sil_record test_commands: "
                   "SET_CAL outside CAL gets BAD_STATE, UNKNOWN and BAD_LEN result codes",
                "The full command by mode matrix is TC-FW-10."),
    "FW-009": (VS, "test_core_storage test_cfg_flash_ab and test_cfg_select: two slots with sequence number "
                   "and CRC, corruption and power loss during a save keep the previous valid configuration", ""),
    "FW-010": (PS, "test_sil_nominal: excitation on in MONITOR; test_sil_faults test_run: off within 50 ms of "
                   "the fault, one retry; sil_smoke.mjs: EXC_ENABLE 0 makes channel P1 invalid",
                "Off from reset until BIT passed and off at entry to SAFE are not asserted by a test."),
    "FW-011": (PS, "test_sil_nominal: tx_dropped 0, loop_overruns 0, worst ui_render 6786 B (2.71 ms at 20 MHz); "
                   "test_sil_ui test_budget_worst_case",
                "Dropping and counting frames when the link is busy is not exercised; tick time on silicon is TC-FW-01."),
    "GSE-002": (PS, "screenshot tours and sil_smoke.mjs: 14 channels with units, annunciator, faults, events and "
                    "link state shown with no console error",
                "The refresh rate of at least 10 per second is not measured by a test."),
    "GSE-003": (PS, "test_bridge test_recorder_and_hub and test_command_round_trip_and_recording (frames "
                    "recorded), test_sse_relays_every_byte_paced and test_frame_times (replay paced on device time)",
                "Replay timing accuracy against the original is not measured."),
    "GSE-005": (SIL, "dashboard/js/app.js LINK_STALE_MS = 500 (set to the requirement on 2026-12-09)",
                "No automated test drives the stale threshold yet."),
}
for _r in REQS:
    if _r["id"] in SIL_RESULTS:
        _st, _ev, _note = SIL_RESULTS[_r["id"]]
        _r["status"] = _st
        _ev = f"{SIL_RUN}: {_ev}" if _st in (VS, PS) else _ev
        _r["evidence"] = f"{_ev}; {_r['evidence']}" if _r["evidence"] else _ev
        if _note:
            _r["notes"] = f"{_note} {_r['notes']}".strip()

# ------------------------------------------------------------------ checks
def calc_checks():
    import calc
    rep, _, _ = calc.build()
    return rep.checks


def test_ids_in_plan():
    p = os.path.join(DOCS, "test_plan.md")
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as fh:
        return set(re.findall(r"\bTC-[A-Z]+-\d{2}[A-Z]?\b", fh.read()))


def validate(checks=None):
    errs = []
    ids = [r["id"] for r in REQS]
    if len(ids) != len(set(ids)):
        errs.append("duplicate requirement IDs")
    known = set(ids)
    by_req = {}
    for c in (checks if checks is not None else calc_checks()):
        by_req.setdefault(c.req, []).append(c)
        if c.req not in known:
            errs.append(f"{c.cid} names {c.req}, which is not a requirement")
    plan = test_ids_in_plan()
    for r in REQS:
        rid = r["id"]
        if not re.match(r"^(SYS|SAF|HW|FW|GSE|MECH|ENV)-\d{3}$", rid):
            errs.append(f"{rid}: bad ID")
        if r["status"] not in STATUSES:
            errs.append(f"{rid}: status {r['status']!r} not allowed")
        if r["method"] not in METHODS:
            errs.append(f"{rid}: method {r['method']!r} unknown")
        elif r["status"] not in ALLOWED_STATUS[r["method"]]:
            errs.append(f"{rid}: status {r['status']!r} does not follow primary method {r['method']}")
        if r["status"] in (VS, PS) and not r["evidence"].startswith(SIL_RUN):
            errs.append(f"{rid}: SIL status without a dated SIL run record")
        if r["status"] == PS and not r["notes"]:
            errs.append(f"{rid}: partly verified without saying what is open")
        if r["status"] == VA:
            if "AN-" not in r["evidence"]:
                errs.append(f"{rid}: verified by analysis without an AN reference")
            bad = [c.cid for c in by_req.get(rid, []) if c.status == "NEGATIVE"]
            if bad:
                errs.append(f"{rid}: verified by analysis but {bad} negative")
        if r["status"] == VI and not r["evidence"].startswith(INSPECTED):
            errs.append(f"{rid}: inspection record missing")
        if not r["tests"]:
            errs.append(f"{rid}: no test case")
        if plan is not None:
            for t in re.findall(r"TC-[A-Z]+-\d{2}[A-Z]?", r["tests"]):
                if t not in plan:
                    errs.append(f"{rid}: test case {t} not in docs/test_plan.md")
        for k in ("title", "text", "rationale", "evidence", "notes"):
            v = r[k]
            if any(x in v for x in DASHES):
                errs.append(f"{rid}: dash punctuation in {k}")
    if not any(r["id"] == "SAF-001" and r["text"] == SAFETY_TEXT for r in REQS):
        errs.append("SAF-001 does not carry the safety constraint verbatim")
    return errs, by_req


# ------------------------------------------------------------------ output
def checks_cell(by_req, rid):
    cs = by_req.get(rid, [])
    if not cs:
        return ""
    return " ".join(f"{c.cid}:{c.status[0]}" for c in sorted(cs, key=lambda c: c.cid))


def write_csv(by_req, path):
    buf = io.StringIO()
    w = csv.writer(buf, lineterminator="\n")
    w.writerow(["id", "group", "title", "requirement", "rationale", "method", "status", "evidence",
                "calc_checks", "test_cases", "notes"])
    for r in REQS:
        g = r["id"].split("-")[0]
        w.writerow([r["id"], g, r["title"], r["text"], r["rationale"], r["method"], r["status"], r["evidence"],
                    checks_cell(by_req, r["id"]), r["tests"], r["notes"]])
    with open(path, "w", encoding="utf-8", newline="") as fh:
        fh.write(buf.getvalue())


def md_escape(s):
    return s.replace("|", "\\|")


def write_md(by_req, path):
    L = []
    a = L.append
    a("# REMS requirements and verification")
    a("")
    a("Document REMS-REQ-001, rev A, 2026-12-09. Generated by `python3 analysis/verification.py` from the table in "
      "that script; do not edit by hand. The same data is in [verification_matrix.csv](verification_matrix.csv).")
    a("")
    a("> **Top level safety constraint (SAF-001).** " + SAFETY_TEXT)
    a("")
    a("## 1. Scope")
    a("")
    a("REMS (Rocket Engine Monitoring System) is a bench demonstrator of a test stand data acquisition unit: the "
      "REMS-DAQ-01 board (STM32G474, ADS1220, two MAX31856, INA226), its firmware, the SIL simulator, the Python "
      "bridge and the browser dashboard. It measures, monitors, records and annunciates. It controls nothing.")
    a("")
    a("No REMS hardware has been built. Requirements are verified by analysis (analysis/calc.py, written out as "
      "[analysis/design_calculations.md](../analysis/design_calculations.md)) and by inspection of the design "
      "sources, or by the software tests (unit tests, software in the loop simulation (SIL), dashboard tests), or "
      "are planned for hardware test "
      "([test_plan.md](test_plan.md)).")
    a("")
    a("## 2. Verification methods and status")
    a("")
    a("| Code | Method | Meaning here |")
    a("|---|---|---|")
    a("| A | Analysis | Calculation in analysis/calc.py; section AN-xx, numbered checks C-xx with margins |")
    a("| I | Inspection | Review of design sources (design.py, firmware, bridge, CAD) or documents, dated |")
    a("| S | Simulation | Firmware and ground software run against the SIL device models |")
    a("| T | Test | Measurement on built hardware (test_plan.md) |")
    a("")
    a("Each requirement has one **primary** method; its status follows that method:")
    a("")
    a(f"* **{VA}**: the analysis is complete, cited, and none of its checks has a negative margin.")
    a(f"* **{VI}**: the inspection was done on the date given, against the sources named.")
    a(f"* **{VS}**: an executed unit, SIL or dashboard test covers the whole acceptance criterion, in "
      "simulated time; the evidence names the test.")
    a(f"* **{PS}**: executed tests cover part of the criterion; the notes say what is still open.")
    a(f"* **{SIL}**: no executed test covers it yet; analysis evidence that already exists is listed.")
    a(f"* **{HWT}**: needs measurement on hardware; analysis predictions are listed so the test has an expected "
      "value.")
    a("")
    a("Analysis checks are shown as `C-xx:O` (margin 10 % or more), `C-xx:T` (TIGHT, 0 to 10 %) and `C-xx:N` "
      "(NEGATIVE, a design finding F-xx). A requirement with a negative check is never marked verified.")
    a("")
    counts = {s: sum(1 for r in REQS if r["status"] == s) for s in STATUSES}
    a("## 3. Summary")
    a("")
    a("| Group | Requirements | " + " | ".join(STATUSES) + " |")
    a("|---|---|" + "---|"*len(STATUSES))
    for g, name in GROUPS:
        rs = [r for r in REQS if r["id"].startswith(g+"-")]
        a(f"| {g} {name} | {len(rs)} | " + " | ".join(str(sum(1 for r in rs if r['status'] == s)) for s in STATUSES)
          + " |")
    a(f"| **Total** | **{len(REQS)}** | " + " | ".join(f"**{counts[s]}**" for s in STATUSES) + " |")
    a("")
    neg = sorted({r["id"] for r in REQS for c in by_req.get(r["id"], []) if c.status == "NEGATIVE"})
    a("Requirements with a negative analysis margin (open design findings, see "
      "[design_calculations.md](../analysis/design_calculations.md)): " + ", ".join(neg) + ".")
    a("")
    sec = 4
    for g, name in GROUPS:
        a(f"## {sec}. {name}")
        a("")
        sec += 1
        for r in [r for r in REQS if r["id"].startswith(g+"-")]:
            a(f"### {r['id']} {r['title']}")
            a("")
            a(r["text"])
            a("")
            a(f"* Rationale: {r['rationale']}")
            a(f"* Method: {r['method']} ({METHODS[r['method']]})")
            a(f"* Status: **{r['status']}**")
            if r["evidence"]:
                a(f"* Evidence: {r['evidence']}")
            cc = checks_cell(by_req, r["id"])
            if cc:
                a(f"* Calc checks: `{cc}`")
            a(f"* Test cases: {r['tests']}")
            if r["notes"]:
                a(f"* Note: {r['notes']}")
            a("")
    a(f"## {sec}. Verification cross reference matrix")
    a("")
    a("| ID | Title | Method | Status | Evidence | Calc checks | Test cases |")
    a("|---|---|---|---|---|---|---|")
    for r in REQS:
        a(f"| {r['id']} | {md_escape(r['title'])} | {r['method']} | {r['status']} | {md_escape(r['evidence'])} | "
          f"{checks_cell(by_req, r['id'])} | {r['tests']} |")
    a("")
    with open(path, "w", encoding="utf-8") as fh:
        fh.write("\n".join(L))


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="validate only")
    args = ap.parse_args(argv)
    errs, by_req = validate()
    if errs:
        for e in errs:
            print("ERROR", e)
        return 1
    if args.check:
        print(f"VERIFICATION OK: {len(REQS)} requirements consistent with analysis/calc.py and docs/test_plan.md")
        return 0
    write_md(by_req, os.path.join(DOCS, "requirements.md"))
    write_csv(by_req, os.path.join(DOCS, "verification_matrix.csv"))
    print(f"wrote docs/requirements.md and docs/verification_matrix.csv ({len(REQS)} requirements)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
