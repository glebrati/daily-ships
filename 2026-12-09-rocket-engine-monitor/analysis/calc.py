#!/usr/bin/env python3
"""REMS-DAQ-01 rev A: reproducible design calculations.

Usage, from the repository root:
    python3 analysis/calc.py              print every calculation, write analysis/design_calculations.md
    python3 analysis/calc.py --check      same, exit status 1 if any margin is negative and not waived
    python3 analysis/calc.py --no-write   do not rewrite the markdown report
    python3 analysis/calc.py --quiet      print only the check summary

Component values are read from hardware/gen/design.py (the single source of
truth of the circuit) when it can be imported. Otherwise the rev A baseline
values below are used and the report says so. Datasheet numbers that are not
part of the design file are listed as assumptions (A-xx) and every check
states its margin:

    margin = (limit-value)/abs(limit)   for an upper limit
    margin = (value-limit)/abs(limit)   for a lower limit

Status: OK (margin >= 10 %), TIGHT (0 to 10 %), NEGATIVE (< 0). A negative
margin fails --check unless it is waived by a documented design finding
(F-xx). Waivers are reported as prominently as failures: they are open
design issues, not accepted risks.

Style note: arithmetic is written without spaces around the minus operator
on purpose (the project prose rules forbid a spaced hyphen).
"""
from __future__ import annotations

import argparse
import itertools
import math
import os
import re
import sys

import numpy as np

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
GEN_DIR = os.path.join(ROOT, "hardware", "gen")
MD_PATH = os.path.join(HERE, "design_calculations.md")

RNG_SEED = 20261209
N_MC = 200_000
Q_LO, Q_HI = 0.00135, 0.99865          # +/-3 sigma equivalent quantiles

# ---------------------------------------------------------------- ICD limits
# docs/ICD.md sections 5 and 6 (owned by the ICD package, read only here)
ICD = dict(
    v5_caution=(4.75, 5.25), v5_warning=(4.60, 5.40), v5_tol=(4.5, 5.5), vexc_low=4.5,
    vdda_tol=(3.20, 3.40), vbus_uv=8.0, vbus_ov=26.0, vbus_caution=(10.0, 25.0),
    vbus_warning=(9.0, 26.5), ibus_caution=0.40, ibus_warning=0.45, ibus_oc=0.60,
    pbus_caution=5.0, ain_range=(0.02, 0.98),
)

# ------------------------------------------------- rev A baseline (fallback)
BASE_VAL = {
    "R1": "47k", "R2": "0.05", "R3": "100k", "R4": "22k", "R5": "169k", "R6": "30k", "C34": "100pF",
    "C5": "22uF", "C6": "22uF", "C1": "47uF", "L1": "6.8uH", "R9": "10k", "R10": "10k", "R11": "10k",
    "R12": "10k", "R13": "100", "R18": "22k", "R19": "33k", "R20": "10k", "R21": "10k", "R22": "10k",
    "R23": "100", "R24": "1k", "R25": "1k", "R26": "100", "R28": "1k", "R30": "100", "C43": "1uF",
    "C29": "100nF", "C33": "100nF", "C30": "8.2pF", "C31": "8.2pF", "R51": "60.4", "R52": "60.4",
    "R59": "2.2k", "R60": "2.2k", "R50": "10k", "R58": "10k", "R7": "10k",
    "R31": "1M", "R32": "4.7k", "R33": "1k", "C45": "10nF",
    "R35": "1M", "R36": "4.7k", "R37": "1k", "C46": "10nF",
    "R39": "1M", "R40": "4.7k", "R41": "1k", "C47": "10nF",
    "R43": "1M", "R44": "4.7k", "R45": "1k", "C48": "10nF",
}
BASE_FP = {r: "R_0603_1608Metric" for r in BASE_VAL if r.startswith("R")}
BASE_FP["R2"] = "R_1206_3216Metric"
for _r in ("R32", "R36", "R40", "R44"):     # F-01 ECO: 1206 miswire resistors
    BASE_FP[_r] = "R_1206_3216Metric"
BASE_MPN = {
    "U1": "AP63200WU-7", "U2": "AP7361C-33E-13", "U3": "TPS2051CDBVR", "U4": "INA226AIDGSR",
    "U5": "STM32G474RET6", "U7": "ADS1220IPWR", "U8": "MAX31856MUD+", "U10": "MCP2562FD-E/SN",
    "U11": "W25Q128JVSIQ", "L1": "XAL4030-682MEC", "D1": "SMBJ24CA", "D2": "BZT52C10-7-F",
    "D3": "PMEG4030ER", "D4": "PMEG4030ER", "F1": "MF-MSMF050/60X-2", "F2": "MF-NSMF050-2",
    "Q1": "AO3401A", "Y1": "X322516MLB4SI", "D11": "CDSOD323-T24C", "D21": "BAT54S,215",
    "D5": "150060GS75000", "D6": "150060GS75000", "D7": "150060YS75000", "D8": "150060RS75000",
    "D9": "150060BS75000", "R2": "WSL1206R0500FEA", "D40": "NUP2105LT1G", "BZ1": "CPT-9019S-SMT-TR",
}
R_POWER = {"0402": 0.063, "0603": 0.10, "0805": 0.125, "1206": 0.25, "1210": 0.5, "2512": 1.0}

_MULT = {"p": 1e-12, "n": 1e-9, "u": 1e-6, "m": 1e-3, "": 1.0, "k": 1e3, "M": 1e6, "G": 1e9}


def parse_value(text: str) -> float:
    """'4.7k' -> 4700, '6.8uH' -> 6.8e-6, '0.05' -> 0.05, '1M' -> 1e6, '27pF' -> 2.7e-11."""
    t = text.strip().split("/")[0].split("@")[0].replace("Ohm", "").replace("Ω", "")
    m = re.match(r"^([0-9]*\.?[0-9]+)\s*([pnumkMG]?)", t)
    if not m:
        raise ValueError(f"cannot parse component value {text!r}")
    return float(m.group(1))*_MULT[m.group(2)]


# ------------------------------------------------------------ assumptions
ASSUMPTIONS = {
    "A-01": "STM32G474 core at 160 MHz, run from flash with ART: 35 mA typ, 45 mA max (30 to 40 mA class at this clock). Confirm with the datasheet run mode table.",
    "A-02": "STM32G474 peripherals in use (USB FS, FDCAN, SPI1/2/3, I2C2, ADC1, DMA, timers): 8 mA typ, 12 mA max.",
    "A-03": "W25Q128JV: 1 mA average while logging, 25 mA during program or erase; page program 0.4 ms typ, 3 ms max; 4 KiB sector erase 45 ms typ, 400 ms max; 100k erase cycles.",
    "A-04": "MAX31856: 1 mA typ, 2 mA max per device (AVDD plus DVDD).",
    "A-05": "INA226: supply 0.33 mA typ, 0.42 mA max; shunt offset 10 uV max; gain error 0.1 % max; bus voltage offset 7.5 mV max.",
    "A-06": "ADS1220: AVDD 0.3 mA typ, 0.5 mA max in normal mode with the PGA bypassed; DVDD 0.1 mA typ, 0.2 mA max.",
    "A-07": "MPX5100 class sensor: supply 7 mA typ, 10 mA max; error 2.5 % of VFS (4.5 V span) over 0 to 85 degC; supply range 4.75 to 5.25 V; output resistance <= 100 Ohm.",
    "A-08": "MCP2562FD: VDD 6 mA average at about 1 % bus load, 50 mA max with a continuous dominant state into 60 Ohm; VIO 0.1 mA typ, 0.5 mA max; VDD operating range 4.5 to 5.5 V.",
    "A-09": "AP63200: VFB 0.800 V +/-1.5 % over temperature; switching frequency 500 kHz +/-10 %; efficiency 82 % typ and 78 % worst case at these loads (PFM region); EN thresholds 1.18 V rising and 1.10 V falling (+/-0.05 V); EN pull up current 1.5 uA (0.75 to 2.25 uA); VIN absolute maximum 35 V; EN rated up to VIN. To confirm against the datasheet.",
    "A-10": "AP7361C: output +/-2 % over line, load and temperature; dropout 0.36 V at 1 A, scaled linearly with current; ground current 0.07 mA typ, 0.1 mA max; thetaJA 110 degC/W (SOT-223 on this board); operating Tj max 125 degC.",
    "A-11": "PMEG4030ER forward voltage: 380 mV at 1 A and 25 degC; slope 80 mV per decade of current below 1 A; temperature coefficient -1.5 mV/degC; +/-10 % part to part.",
    "A-12": "PTC resistance: F2 MF-NSMF050-2 (USB) 0.40 Ohm typ, 1.0 Ohm max (one hour after trip); F1 MF-MSMF050/60X-2 (input) 0.40 Ohm typ, 0.9 Ohm max. The -2 suffix is the Bourns packaging code; electrical data as for MF-NSMF050 and MF-MSMF050/60X.",
    "A-13": "Display module on J6: ST7789 logic 3 mA typ, 6 mA max; backlight 30 mA typ, 40 mA max at 100 % PWM from +3V3 (on module resistor, module dependent).",
    "A-14": "ADS1220 noise at 1000 SPS, gain 1, normal mode: 37.53 uVrms (227.29 uVpp), datasheet SBAS501C noise table, AVDD 3.3 V, internal 2.048 V reference; assumed unchanged with the 5 V external reference. Confirm against the current datasheet revision (OI-04).",
    "A-15": "ADS1220 with PGA bypassed at gain 1: gain error 0.1 % max, offset 100 uV max, INL 15 ppm of FSR max (FSR = 2 x VREF); reference input current 10 nA.",
    "A-16": "ADS1220 average absolute input current with the PGA bypassed (unbuffered switched capacitor input, single shot round robin): 0.1 uA typ, 0.3 uA worst case, sign unknown. NOT confirmed from the datasheet: measured in test TC-HW-10B (OI-02).",
    "A-17": "BAT54S net reverse leakage at the clamp node (VR <= 5 V, 25 to 40 degC): 0.05 uA typ, 0.5 uA worst case (datasheet maximum 2 uA is specified at VR = 25 V). CDSOD323-T24C leakage at <= 5 V: 0.05 uA.",
    "A-18": "Sensor ground return: 10 mA through 20 mOhm of shared connector and trace resistance.",
    "A-19": "MAX31856: conversion and linearisation error 0.15 % of reading (type K); cold junction +/-0.7 degC from -20 to 85 degC; auto conversion period 100 ms with 50 Hz rejection. Terminal to die gradient +/-0.5 degC (layout dependent).",
    "A-20": "Thermocouple tolerance IEC 60584-1 class 2, type K: +/-2.5 degC or +/-0.75 % of abs(t), whichever is larger.",
    "A-21": "Crystal YXC X322516MLB4SI: ESR 50 Ohm max (16 to 31 MHz) and C0 3 pF max from the YXC YSX321SL datasheet; CL 9 pF from the LCSC and JLCPCB listings (the datasheet does not decode the part number); motional capacitance 4 fF assumed; tolerance +/-10 ppm and stability +/-20 ppm per the listings, +/-20 ppm each used, ageing 5 ppm. Stray capacitance 5 pF per pin. STM32G474 HSE Gmcritmax 1.5 mA/V at startup (DS12288 Table 41, guaranteed by design).",
    "A-22": "USB full speed CDC practical bulk throughput 500 kB/s (conservative; theoretical 19 x 64 B per 1 ms frame = 1.216 MB/s).",
    "A-23": "LED forward voltage model `Vf(I) = Vf1+n*Vt*ln(I/1 mA)+Rs*(I-1 mA)`. InGaN green (150060GS75000, 3.2 V typ at 20 mA) and blue (150060BS75000): Vf1 2.60/2.75/2.95 V (min/typ/max), n*Vt 50 mV, Rs 15 Ohm (gives 3.19 V typ at 20 mA, inside the 3.5 V datasheet maximum). AlInGaP red (150060RS75000) and yellow 590 nm (150060YS75000, CAUTION): Vf1 1.70/1.80/1.90 V, n*Vt 45 mV, Rs 10 Ohm. Indoor visibility threshold 0.2 mA for these high efficiency parts. STM32G4 GPIO high side modelled as VDD behind 15/25/50 Ohm (min/typ/max); 50 Ohm is the VOH = VDD-0.4 V at 8 mA datasheet limit. Resistors +/-1 %. MPN suffixes -2 (Bourns PTC) and MEC (Coilcraft) are packaging codes: electrical data as for the base part numbers.",
    "A-24": "Piezo CPT-9019S: driven with a 4 kHz square wave (firmware configurable); capacitance 20 nF.",
    "A-25": "TVS and protection ratings: SMBJ24CA VBR 26.7 V min / 29.5 V max at 1 mA, VC 38.9 V at IPP 15.4 A, leakage 1 uA at VRWM; CDSOD323-T24C and NUP2105L VRWM 24 V; MAX31856 T+/T- abs max +/-45 V; MCP2562FD CANH/CANL abs max +/-58 V; INA226 bus and input pins abs max 40 V; ADS1220 analog inputs abs max AVDD+0.3 V, 10 mA continuous; AO3401A VDS -30 V, VGS +/-12 V, RDS(on) 60 mOhm max at VGS -4.5 V; BZT52C10 +/-5 %; BAT54 IF 200 mA, Ptot 230 mW, VF 0.37 V at 4 mA.",
    "A-26": "Enclosure: external area from the outer box of mechanical/out/build_info.json (rev A CAD: 108 x 89 x 37.6 mm, 0.034 m2, PETG, vented; fallback 0.034 m2 if the file is missing), combined convection and radiation coefficient 6 W/(m2 K), no credit for the vents. Bench ambient 0 to 40 degC.",
    "A-27": "Package thermal resistance on this board: AP63200 TSOT-23-6 90 degC/W, STM32G474 LQFP-64 50 degC/W. D3, D4 PMEG4030ER in SOD123W (CFP3, footprint Nexperia_CFP3_SOD-123W): 220 degC/W is an ESTIMATE, no datasheet value confirmed for this pad layout (OI-06); at 330 degC/W the D3 junction would be about 10 K warmer, still far below its 150 degC limit.",
    "A-28": "Firmware timing: SPI1 4 MHz, SPI2 and SPI3 20 MHz, I2C 400 kHz; ADS1220 single shot conversion plus overhead 1.25 ms at 1000 SPS; I2C bus capacitance 100 pF; NRST internal pull up 40 kOhm; 160 MHz core, processing estimates in cycles as listed.",
    "A-29": "Load allowances: 50 mA total on 5V_EXC (HW-009), 10 mA on the Qwiic port J7.",
    "A-30": "Output capacitors C5, C6 (22 uF 25 V X5R 0805) keep 45 % of nominal capacitance at 5.3 V DC bias. L1 inductance tolerance +/-20 %, DCR 67 mOhm, Isat 3.6 A.",
    "A-31": "TPS2051C: RDS(on) 0.1 Ohm typ, 0.135 Ohm max; continuous rating 0.5 A; short circuit current limit about 1 A typ; FLT deglitch 6 to 12 ms; quiescent 0.05 mA typ, 0.1 mA max.",
    "A-32": "Resistor power ratings by size (R_POWER): 0603 0.1 W, 1206 0.25 W. For the F-01 ECO parts (Yageo RC1206FR-074K7L) the 0.25 W rating at 70 degC, 200 V working and 400 V overload were read on the Yageo RC series datasheet on 2026-12-09 (OI-13 closed).",
}

FINDINGS = {
    "F-01": "Closed by ECO in rev A. The AIN series resistors R32, R36, R40, R44 (4.7 kOhm) dissipate about 0.12 W with -24 V on an AIN signal pin, more than the 0.1 W of the first 0603 parts. design.py now uses 1206 parts (RC1206FR-074K7L, 0.25 W series rating, A-32, OI-13): C-15b has 52 % margin and the +/-24 V miswire claim holds for both polarities.",
    "F-02": "AIN open input detection (ratio < 0.02 with the 1 MOhm pull down) is not assured: the unbuffered ADS1220 input current and the clamp leakage flow in 1 MOhm and can lift an open input to a ratio of 0.03 to 0.16. Proposed: verify on hardware (TC-HW-10A); add a firmware diagnostic with the ADS1220 10 uA burn out current sources in a 1 Hz slot, or reduce the pull down to 100 to 220 kOhm.",
    "F-03": "Closed. The ICD VBUS_OV fault threshold was 28.0 V, above the SMBJ24CA minimum breakdown (26.7 V), so the TVS could conduct before firmware reported overvoltage. docs/ICD.md and the firmware now use 26.0 V. User documentation keeps: absolute maximum input 26 V continuous, bench current limit at most 0.25 A.",
    "F-04": "Open, accepted by the lead: the V5 caution low limit stays 4.75 V. The worst case tolerance stack of V5_SYS (low VFB, high load, cold diode) plus the +/-1.5 % V5 measurement error crosses 4.75 V (nuisance CAUTION possible); the +/-3 sigma Monte Carlo band is inside. Mitigation: trim the V5 channel gain in CAL mode on the first board (OI-12, owner firmware and test).",
    "F-05": "Closed in design.py. The first rev A values (R13 1.5 kOhm, R23 1 kOhm, R26 330 Ohm) ran the InGaN green and blue LEDs at 0.2 to 0.7 mA, below the visibility assumption at worst case forward voltage. design.py now uses 100 Ohm for R13, R23 and R26: AN-21 gives 2 to 6 mA, inside the 8 mA GPIO VOH specification (C-21d). Residual: green and blue now run about 3 times the yellow and red current (OI-11). Bench check TC-HW-17B.",
    "F-06": "Addressed in firmware. Unthrottled, 4 LOG_DATA per 10 ms tick plus the monitoring traffic would need 105 kB/s, 114 % of the USART2 fallback capacity at 921600 baud. app_link.c only sends a LOG_DATA when hal_link_tx_free() leaves room for two TLM frames, so on UART the dump slows to what the link drains (about 3 per tick, C-19d) and TLM keeps priority. The ICD now states 4 per tick as a ceiling, not a rate. To confirm on the bench with TC-FW-07.",
    "F-07": "SMBJ24CA clamp voltage at its rated IPP (38.9 V) exceeds the AP63200 VIN absolute maximum (35 V, A-09): the input is protected for surge currents up to about 9 A, which covers bench hot plug and supply transients but not automotive load dump. Acceptable for the bench use case.",
    "F-08": "The excitation terminals (pin 1 of J10 to J13) are outputs without overvoltage protection: an external voltage applied there reaches U3 OUT, U7 REFP0 (through R30) and PC1 (through R11). Controlled by procedure (safety and test policy); ECO option: series PTC and a 6 V TVS on 5V_EXC at the connector bank.",
    "F-09": "USB only operation (V5_SYS 4.4 to 4.9 V) is below the 4.5 V minimum of TPS2051C and MCP2562FD at low VBUS and below the 4.75 V MPX5100 supply range: USB only mode is for programming and dashboard checks, not for specified measurements. A V5 caution, VBUS_UV caution and possibly V5_TOL, BIT RAILS failure and SAFE mode are expected and correct.",
    "F-10": "Addressed in the design. The first crystal, ABM8-16.000MHZ-B2-T, has CL 18 pF, ESR 70 Ohm max and C0 7 pF max (Abracon ABM8 datasheet); its critical gm at those values is 1.77 mA/V, above the STM32G474 Gmcritmax of 1.5 mA/V, so start up was not guaranteed. Y1 is now YXC X322516MLB4SI (CL 9 pF, ESR 50 Ohm, C0 3 pF max) with 8.2 pF load capacitors: worst case gm_crit 0.30 mA/V, ratio about 5 (AN-17).",
    "F-11": "Reverse polarity: Q1 sees VDS = -24 V against its -30 V rating (20 % margin); a reverse transient beyond about 30 V would avalanche Q1. Acceptable with a current limited bench supply.",
    "F-12": "Addressed in firmware. A full 240 x 320 RGB565 frame would take 61 ms on SPI2 at 20 MHz (six ticks); the UI now redraws dirty regions only. Worst ui_render measured in SIL: 6786 bytes, 2.71 ms per call, included in the AN-23 tick budget (C-23a).",
    "F-13": "AIN alarm latency (about 92 ms against 100 ms) has little margin; it is dominated by the 5 evaluation persistence (50 ms). Reducing persist on fast channels or raising the IIR cut off would add margin.",
}

OPEN_ITEMS = {
    "OI-01": "Closed: crystal replaced by X322516MLB4SI with 8.2 pF load capacitors; Gmcritmax 1.5 mA/V confirmed in DS12288 (F-10, AN-17). Drive level is not computed; the YXC datasheet allows up to 200 uW.",
    "OI-02": "ADS1220 input current with the PGA bypassed: measure with and without an added 5.7 kOhm series resistor (TC-HW-10B), update A-16, AN-11 and AN-13.",
    "OI-03": "AP63200: confirm EN pull up current, EN and VIN absolute maximum ratings, and that the high side current limit stays below L1 Isat (3.6 A) during an output short.",
    "OI-04": "Confirm the ADS1220 noise at 1000 SPS, gain 1 in the current datasheet revision (A-14).",
    "OI-05": "LED forward voltage at 0.2 to 2 mA from the Wurth datasheets, or change R13/R23 (F-05).",
    "OI-06": "Confirm the PTC resistance values of F1 MF-MSMF050/60X-2 and F2 MF-NSMF050-2 (A-12) and the SOD123W thermal resistance of D3, D4 on this layout (A-27) from the manufacturer datasheets.",
    "OI-07": "Enclosure thermal estimate (A-26) uses the CAD outer box and ignores the vents: confirm the internal air rise with a thermocouple inside the closed enclosure at maximum load (TC-ENV-02).",
    "OI-08": "Display module backlight current (module dependent, A-13).",
    "OI-09": "Closed: VBUS_OV set to 26.0 V (F-03); LOG_DUMP pacing is link limited by hal_link_tx_free (F-06), ICD section 2 updated.",
    "OI-10": "Protection of the excitation terminals (F-08) and of the AIN series resistors (F-01): ECO decision for rev B.",
    "OI-11": "LED brightness balance and visibility (green and blue at 100 Ohm against yellow and red at 1 kOhm): judge on the first board (TC-HW-17B). The 47 Ohm fallback for R13, R23, R26 raises the GPIO LED current close to the 8 mA VOH limit (AN-21): use it for R13 (supplied from +3V3) first.",
    "OI-12": "F-04 mitigation: trim the V5 channel gain in CAL mode on the first board against a DMM at TP2 and record the trim (owner firmware and test, TC-HW-06A).",
    "OI-13": "Closed: the 0.25 W rating of the Yageo RC1206FR-074K7L (R32, R36, R40, R44) is confirmed on the Yageo RC series datasheet, read 2026-12-09 (A-32).",
}

# check id -> finding that waives a NEGATIVE margin (the finding stays open)
WAIVERS = {
    "C-13a": "F-02", "C-13b": "F-02", "C-05e": "F-04",
    "C-19c": "F-06",
}


# ================================================================ report
class Check:
    def __init__(self, cid, desc, value, op, limit, unit, req, nd=3, waiver=None):
        self.cid, self.desc, self.value, self.op, self.limit = cid, desc, float(value), op, float(limit)
        self.unit, self.req, self.nd = unit, req, nd
        if op == "<=":
            self.margin_abs = self.limit-self.value
        elif op == ">=":
            self.margin_abs = self.value-self.limit
        else:
            raise ValueError(op)
        self.margin = self.margin_abs/abs(self.limit) if self.limit != 0 else math.copysign(math.inf, self.margin_abs)
        self.waiver = waiver
        if self.margin < 0:
            self.status = "NEGATIVE"
        elif self.margin < 0.10:
            self.status = "TIGHT"
        else:
            self.status = "OK"

    @property
    def failed(self):
        return self.status == "NEGATIVE" and not self.waiver

    def status_text(self):
        if self.status == "NEGATIVE" and self.waiver:
            return f"NEGATIVE, waived by {self.waiver}"
        return self.status

    def fval(self, v):
        return f"{v:.{self.nd}g}"

    def limit_text(self):
        return (("max " if self.op == "<=" else "min ")+self.fval(self.limit)+" "+self.unit).strip()

    def margin_text(self):
        sign = "+" if self.margin_abs >= 0 else ""
        return f"{sign}{self.margin*100:.1f} % ({sign}{self.margin_abs:.3g} {self.unit}".rstrip()+")"


class Section:
    def __init__(self, sid, title, reqs):
        self.sid, self.title, self.reqs = sid, title, reqs
        self.items = []

    def text(self, s):
        self.items.append(("text", s))

    def inputs(self, rows):
        self.items.append(("inputs", rows))

    def calc(self, name, formula, result):
        self.items.append(("calc", (name, formula, result)))

    def table(self, header, rows, title=""):
        self.items.append(("table", (title, header, rows)))

    def check(self, rep, cid, desc, value, op, limit, unit, req, nd=3):
        c = Check(cid, desc, value, op, limit, unit, req, nd, WAIVERS.get(cid))
        rep.checks.append(c)
        self.items.append(("check", c))
        return c


class Report:
    def __init__(self):
        self.sections: list[Section] = []
        self.checks: list[Check] = []
        self.design_notes: list[str] = []

    def section(self, sid, title, reqs=""):
        s = Section(sid, title, reqs)
        self.sections.append(s)
        return s

    # ------------------------------------------------------------ text
    def render_text(self, quiet=False):
        out = []
        if not quiet:
            for s in self.sections:
                out.append("")
                out.append(f"=== {s.sid} {s.title}" + (f"  [{s.reqs}]" if s.reqs else ""))
                for kind, it in s.items:
                    if kind == "text":
                        out.append("  " + it)
                    elif kind == "inputs":
                        out.append("  Inputs:")
                        for name, val, src in it:
                            out.append(f"    {name:44s} {val:22s} {src}")
                    elif kind == "calc":
                        name, formula, result = it
                        out.append(f"  {name}: {formula} = {result}")
                    elif kind == "table":
                        title, header, rows = it
                        if title:
                            out.append("  " + title)
                        w = [max(len(str(x)) for x in col) for col in zip(header, *rows)]
                        out.append("    " + "  ".join(str(h).ljust(w[i]) for i, h in enumerate(header)))
                        for r in rows:
                            out.append("    " + "  ".join(str(x).ljust(w[i]) for i, x in enumerate(r)))
                    elif kind == "check":
                        c = it
                        out.append(f"  CHECK {c.cid} {c.desc}: {(c.fval(c.value)+' '+c.unit).strip()}, {c.limit_text()}, "
                                   f"margin {c.margin_text()} -> {c.status_text()}")
        out.append("")
        out.append(self.summary_text())
        return "\n".join(out)

    def summary_text(self):
        n = len(self.checks)
        ok = sum(c.status == "OK" for c in self.checks)
        tight = [c for c in self.checks if c.status == "TIGHT"]
        waived = [c for c in self.checks if c.status == "NEGATIVE" and c.waiver]
        failed = [c for c in self.checks if c.failed]
        lines = [f"SUMMARY: {n} checks: {ok} OK, {len(tight)} TIGHT, {len(waived)} NEGATIVE waived by findings, "
                 f"{len(failed)} NEGATIVE not waived"]
        for c in tight:
            lines.append(f"  TIGHT    {c.cid} {c.desc}: margin {c.margin_text()}")
        for c in waived:
            lines.append(f"  NEGATIVE {c.cid} {c.desc}: margin {c.margin_text()} (design finding {c.waiver})")
        for c in failed:
            lines.append(f"  FAILED   {c.cid} {c.desc}: margin {c.margin_text()}")
        stale = [cid for cid in WAIVERS if not any(c.cid == cid and c.status == "NEGATIVE" for c in self.checks)]
        for cid in stale:
            lines.append(f"  NOTE waiver for {cid} is no longer needed (margin not negative): update the finding")
        for note in self.design_notes:
            lines.append("  DESIGN: " + note)
        return "\n".join(lines)

    # -------------------------------------------------------- markdown
    def render_md(self, design_src, used_values):
        L = []
        L.append("# REMS-DAQ-01 rev A: design calculations")
        L.append("")
        L.append("Generated by `python3 analysis/calc.py` from the repository root. Do not edit by hand: change "
                 "the script or `hardware/gen/design.py` and run it again. `python3 analysis/calc.py --check` "
                 "exits with status 1 if any margin is negative and not covered by a design finding.")
        L.append("")
        L.append("No hardware exists yet. Every number below is a calculation from the design file and the "
                 "stated assumptions. Results become verified values only after the hardware tests in "
                 "`docs/test_plan.md`.")
        L.append("")
        L.append(f"Component values source: `{design_src}`.")
        L.append("")
        L.append("Margin convention: `(limit-value)/abs(limit)` for an upper limit, `(value-limit)/abs(limit)` "
                 "for a lower limit. OK means at least 10 %, TIGHT 0 to 10 %, NEGATIVE below 0.")
        L.append("")
        L.append("## Contents")
        L.append("")
        for s in self.sections:
            anchor = (s.sid+" "+s.title).lower()
            anchor = re.sub(r"[^a-z0-9 ]", "", anchor).replace(" ", "-")
            L.append(f"* [{s.sid} {s.title}](#{anchor})")
        L.append("")
        L.append("## Check summary")
        L.append("")
        L.append("| ID | Check | Value | Limit | Margin | Status | Req |")
        L.append("|---|---|---|---|---|---|---|")
        for c in self.checks:
            L.append(f"| {c.cid} | {c.desc} | {(c.fval(c.value)+' '+c.unit).strip()} | {c.limit_text()} | {c.margin_text()} | "
                     f"{c.status_text()} | {c.req} |")
        L.append("")
        n = len(self.checks)
        L.append(f"{n} checks: {sum(c.status == 'OK' for c in self.checks)} OK, "
                 f"{sum(c.status == 'TIGHT' for c in self.checks)} TIGHT, "
                 f"{sum(c.status == 'NEGATIVE' and bool(c.waiver) for c in self.checks)} NEGATIVE covered by a "
                 f"design finding, {sum(c.failed for c in self.checks)} NEGATIVE not covered.")
        L.append("")
        L.append("## Design findings")
        L.append("")
        L.append("Findings are open design issues raised by this analysis for the hardware, firmware and ICD "
                 "owners. A finding that covers a negative margin is not an accepted risk.")
        L.append("")
        L.append("| ID | Finding | Checks |")
        L.append("|---|---|---|")
        for fid, txt in FINDINGS.items():
            cks = ", ".join(c for c, f in WAIVERS.items() if f == fid) or "information"
            L.append(f"| {fid} | {txt} | {cks} |")
        L.append("")
        L.append("## Open items")
        L.append("")
        for oid, txt in OPEN_ITEMS.items():
            L.append(f"* **{oid}** {txt}")
        L.append("")
        L.append("## Assumptions")
        L.append("")
        L.append("Values that do not come from `design.py`. Datasheet figures quoted from memory or from "
                 "distributor data are marked to confirm; each is used only where stated.")
        L.append("")
        L.append("| ID | Assumption |")
        L.append("|---|---|")
        for aid, txt in ASSUMPTIONS.items():
            L.append(f"| {aid} | {txt} |")
        L.append("")
        L.append("## Component values used")
        L.append("")
        L.append("| Ref | Value | Footprint or MPN |")
        L.append("|---|---|---|")
        for ref, (val, extra) in sorted(used_values.items(), key=lambda kv: (re.sub(r"\d", "", kv[0]),
                                                                             int(re.sub(r"\D", "", kv[0]) or 0))):
            L.append(f"| {ref} | {val} | {extra} |")
        if self.design_notes:
            L.append("")
            for note in self.design_notes:
                L.append(f"* DESIGN NOTE: {note}")
        L.append("")
        for s in self.sections:
            L.append(f"## {s.sid} {s.title}")
            L.append("")
            if s.reqs:
                L.append(f"Requirements: {s.reqs}")
                L.append("")
            checks = []
            prev = None
            for kind, it in s.items:
                if prev == "calc" and kind != "calc":
                    L.append("")
                prev = kind
                if kind == "text":
                    L.append(it)
                    L.append("")
                elif kind == "inputs":
                    L.append("| Input | Value | Source |")
                    L.append("|---|---|---|")
                    for name, val, src in it:
                        L.append(f"| {name} | {val} | {src} |")
                    L.append("")
                elif kind == "calc":
                    name, formula, result = it
                    L.append(f"* {name}: `{formula}` = **{result}**")
                elif kind == "table":
                    title, header, rows = it
                    L.append("")
                    if title:
                        L.append(f"*{title}*")
                        L.append("")
                    L.append("| " + " | ".join(str(h) for h in header) + " |")
                    L.append("|" + "---|"*len(header))
                    for r in rows:
                        L.append("| " + " | ".join(str(x) for x in r) + " |")
                    L.append("")
                elif kind == "check":
                    checks.append(it)
            if checks:
                L.append("")
                L.append("| Check | Value | Limit | Margin | Status |")
                L.append("|---|---|---|---|---|")
                for c in checks:
                    L.append(f"| {c.cid} {c.desc} | {(c.fval(c.value)+' '+c.unit).strip()} | {c.limit_text()} | "
                             f"{c.margin_text()} | {c.status_text()} |")
            L.append("")
        txt = "\n".join(L).replace("\n\n\n", "\n\n")
        while "\n\n\n" in txt:
            txt = txt.replace("\n\n\n", "\n\n")
        return txt.rstrip() + "\n"


# ================================================================ design
class Design:
    """Component values: from hardware/gen/design.py when importable, else the rev A baseline."""

    def __init__(self, rep: Report):
        self.parts = {}
        self.source = "rev A baseline in analysis/calc.py (design.py not importable)"
        self.used = {}
        self.rep = rep
        try:
            sys.path.insert(0, GEN_DIR)
            import design as _design  # noqa: PLC0415
            for p in _design.PARTS:
                self.parts[p.ref] = dict(value=p.value, fp=p.fp, mpn=p.mpn)
            self.source = "hardware/gen/design.py"
        except Exception as e:  # pragma: no cover (depends on the KiCad libraries)
            rep.design_notes.append(f"design.py not importable ({type(e).__name__}); rev A baseline values used")
        finally:
            if GEN_DIR in sys.path:
                sys.path.remove(GEN_DIR)
        if self.parts:
            for ref, base in BASE_VAL.items():
                if ref in self.parts and abs(parse_value(self.parts[ref]["value"])-parse_value(base)) > 1e-15:
                    rep.design_notes.append(f"{ref} is {self.parts[ref]['value']} in design.py (baseline {base}); "
                                            f"the calculations use the design value, review the findings")
            for ref, mpn in BASE_MPN.items():
                if ref in self.parts and self.parts[ref]["mpn"] != mpn:
                    rep.design_notes.append(f"{ref} MPN is {self.parts[ref]['mpn']} in design.py; the datasheet "
                                            f"assumptions were made for {mpn}: re-check them")

    def val(self, ref):
        if ref in self.parts:
            raw = self.parts[ref]["value"]
            extra = self.parts[ref]["fp"].split(":")[-1]
        else:
            raw = BASE_VAL[ref]
            extra = BASE_FP.get(ref, "")
        self.used[ref] = (raw, extra)
        return parse_value(raw)

    def size(self, ref):
        fp = self.parts[ref]["fp"] if ref in self.parts else BASE_FP.get(ref, "R_0603")
        m = re.search(r"_(\d{4})_", fp)
        return m.group(1) if m else "0603"

    def mpn(self, ref):
        m = self.parts[ref]["mpn"] if ref in self.parts else BASE_MPN.get(ref, "")
        self.used.setdefault(ref, ("", m))
        return m


# ================================================================ helpers
def corners(fn, ranges: dict):
    """Evaluate fn(**kw) at every corner of the given (lo, hi) ranges, return (min, max)."""
    keys = list(ranges)
    vals = [fn(**dict(zip(keys, combo))) for combo in itertools.product(*(ranges[k] for k in keys))]
    return min(vals), max(vals)


def schottky_vf(i_a, t_c=25.0):
    """PMEG4030ER forward voltage model (A-11)."""
    return 0.380+0.080*math.log10(max(i_a, 1e-6))+(-1.5e-3)*(t_c-25.0)


def q3(x):
    lo, med, hi = np.quantile(x, [Q_LO, 0.5, Q_HI])
    return float(lo), float(med), float(hi)


def mA(x):
    return f"{x*1e3:.3g} mA"


def wire_len(payload):
    """Bytes on the wire for one ICD frame: COBS(header 8 + payload + CRC 2) + 0x00."""
    n = 8+payload+2
    return n+math.ceil(n/254)+1


# ================================================================ model
class Model:
    """Shared results between sections."""
    pass


def led_model(D, r_override=None):
    """LED currents from a current dependent forward voltage (A-23), solved by bisection."""
    r = {}
    v3 = (3.3*0.98, 3.3, 3.3*1.02)
    rout_gpio = (15.0, 25.0, 50.0)
    fam = {"InGaN": ((2.60, 2.75, 2.95), 0.050, 15.0), "AlInGaP": ((1.70, 1.80, 1.90), 0.045, 10.0)}
    leds = [("D5 PWR green", "R13", "+3V3", "InGaN"), ("D6 RUN green", "R23", "GPIO", "InGaN"),
            ("D7 CAUTION yellow", "R24", "GPIO", "AlInGaP"), ("D8 WARNING red", "R25", "GPIO", "AlInGaP"),
            ("D9 LOG blue", "R26", "GPIO", "InGaN")]

    def solve(vs, rtot, vf1, nvt, rs):
        lo, hi = 1e-7, 0.05
        for _ in range(80):
            i = math.sqrt(lo*hi)
            vf = vf1+nvt*math.log(i/1e-3)+rs*(i-1e-3)
            if vs-i*rtot-vf > 0:
                lo = i
            else:
                hi = i
        return math.sqrt(lo*hi)

    for name, rref, src, f in leds:
        R = (r_override or {}).get(rref, D.val(rref))
        vf1, nvt, rs = fam[f]
        ro = rout_gpio if src == "GPIO" else (0.0, 0.0, 0.0)
        imin = solve(v3[0], R*1.01+ro[2], vf1[2], nvt, rs)
        ityp = solve(v3[1], R+ro[1], vf1[1], nvt, rs)
        imax = solve(v3[2], R*0.99+ro[0], vf1[0], nvt, rs)
        vft = vf1[1]+nvt*math.log(ityp/1e-3)+rs*(ityp-1e-3)
        r[name] = dict(R=R, rref=rref, src=src, fam=f, imin=imin, ityp=ityp, imax=imax, vf_typ=vft)
    return r


def compute_loads(D, M):
    """Per rail load list: (rail, item, typ A, max A, basis)."""
    led = M.led
    gpio_led_typ = led["D6 RUN green"]["ityp"]+led["D9 LOG blue"]["ityp"]        # RUN and LOG on (RECORD)
    gpio_led_max = sum(led[k]["imax"] for k in ("D6 RUN green", "D7 CAUTION yellow", "D8 WARNING red", "D9 LOG blue"))
    v3 = 3.3
    hwrev = v3/(D.val("R21")+D.val("R22"))
    i2c_typ, i2c_max = 0.5e-3, 2*v3/D.val("R59")
    pull = v3/D.val("R50")                       # CAN_STBY driven low in normal operation
    blpull = v3/D.val("R58")                     # LCD_BL_N driven low with backlight on
    pull_typ = hwrev+i2c_typ+pull+blpull
    pull_max = hwrev+i2c_max+pull+blpull+v3/D.val("R7")+v3/D.val("R20")
    vexc_div = 5.0/(D.val("R11")+D.val("R12"))
    v5_div = 5.0/(D.val("R9")+D.val("R10"))
    pots = 2*5.0/10e3
    sensors_typ, sensors_max = 2*7e-3, 2*10e-3
    exc_allow = 50e-3
    buz_on = 5.0/D.val("R28")
    buz_max = buz_on+20e-9*5.0*4000
    L = [
        ("+3V3", "U5 MCU core, 160 MHz", 35e-3, 45e-3, "A-01"),
        ("+3V3", "U5 peripherals (USB, FDCAN, SPI x3, I2C, ADC, DMA)", 8e-3, 12e-3, "A-02"),
        ("+3V3", "U5 GPIO: LEDs D6..D9 (typ RUN+LOG on, max all on)", gpio_led_typ, gpio_led_max, "AN-21"),
        ("+3V3", "D5 PWR LED via R13", led["D5 PWR green"]["ityp"], led["D5 PWR green"]["imax"], "AN-21"),
        ("+3V3", "J6 display logic (ST7789 module)", 3e-3, 6e-3, "A-13"),
        ("+3V3", "J6 display backlight via Q3 (100 % PWM)", 30e-3, 40e-3, "A-13"),
        ("+3V3", "U11 W25Q128JV (average / program or erase)", 1e-3, 25e-3, "A-03"),
        ("+3V3", "U8, U9 MAX31856 x2 (3V3_A and +3V3)", 2e-3, 4e-3, "A-04"),
        ("+3V3", "U4 INA226", 0.33e-3, 0.42e-3, "A-05"),
        ("+3V3", "U7 ADS1220 DVDD", 0.1e-3, 0.2e-3, "A-06"),
        ("+3V3", "U10 MCP2562FD VIO", 0.1e-3, 0.5e-3, "A-08"),
        ("+3V3", "Pull ups and dividers (R21/R22, R59/R60, R50, R58, R7, R20)", pull_typ, pull_max, "design.py"),
        ("+3V3", "J7 Qwiic expansion allowance", 0.0, 10e-3, "A-29"),
        ("5V_A", "U7 ADS1220 AVDD", 0.3e-3, 0.5e-3, "A-06"),
        ("5V_EXC", "P1, P2 MPX5100 class sensors (2x)", sensors_typ, sensors_max, "A-07"),
        ("5V_EXC", "AIN3, AIN4 10 kOhm potentiometers", pots, pots, "5 V / 10 kOhm"),
        ("5V_EXC", "R11/R12 VEXC divider", vexc_div, vexc_div, "design.py"),
        ("5V_EXC", "Other user sensors (allowance up to 50 mA total)", 0.0,
         exc_allow-sensors_max-pots-vexc_div, "A-29"),
        ("V5_SYS", "U10 MCP2562FD VDD (1 % bus load / continuous dominant)", 6e-3, 50e-3, "A-08"),
        ("V5_SYS", "BZ1 buzzer via R28 and Q2 (off / sounding, stuck on)", 0.0, buz_max, "AN-21"),
        ("V5_SYS", "R9/R10 V5 divider", v5_div, v5_div, "design.py"),
        ("V5_SYS", "U2 LDO ground current", 0.07e-3, 0.1e-3, "A-10"),
        ("V5_SYS", "U3 TPS2051C quiescent", 0.05e-3, 0.1e-3, "A-31"),
    ]
    tot = {}
    for rail, _, t, m, _ in L:
        a = tot.setdefault(rail, [0.0, 0.0])
        a[0] += t
        a[1] += m
    i3 = tot["+3V3"]
    v5 = [i3[0]+tot["5V_A"][0]+tot["5V_EXC"][0]+tot["V5_SYS"][0], i3[1]+tot["5V_A"][1]+tot["5V_EXC"][1]+tot["V5_SYS"][1]]
    return L, tot, v5


# ================================================================ sections
def an01(rep, D, M):
    s = rep.section("AN-01", "Buck output voltage (AP63200 feedback divider)", "HW-005")
    R5, R6, C34 = D.val("R5"), D.val("R6"), D.val("C34")
    vfb, vfb_tol, rtol = 0.800, 0.015, 0.01
    s.inputs([("VFB", "0.800 V +/-1.5 %", "A-09"), ("R5 (top)", f"{R5/1e3:.0f} kOhm 1 %", "design.py"),
              ("R6 (bottom)", f"{R6/1e3:.0f} kOhm 1 %", "design.py"), ("C34 feed forward", f"{C34*1e12:.0f} pF", "design.py")])
    vout = vfb*(1+R5/R6)
    s.calc("V5_BUCK nominal", "VFB*(1+R5/R6)", f"{vout:.4f} V")
    lo, hi = corners(lambda v, a, b: v*(1+a/b), dict(v=(vfb*(1-vfb_tol), vfb*(1+vfb_tol)),
                                                     a=(R5*(1-rtol), R5*(1+rtol)), b=(R6*(1-rtol), R6*(1+rtol))))
    s.calc("V5_BUCK worst case", "corners of VFB, R5, R6", f"{lo:.3f} V to {hi:.3f} V")
    rng = np.random.default_rng(RNG_SEED)
    mc = vfb*(1+rng.uniform(-vfb_tol, vfb_tol, N_MC))*(1+R5*(1+rng.uniform(-rtol, rtol, N_MC))/(R6*(1+rng.uniform(-rtol, rtol, N_MC))))
    ml, mm, mh = q3(mc)
    s.calc("V5_BUCK Monte Carlo (uniform tolerances, 200k samples)", "0.135 % .. 99.865 % quantiles", f"{ml:.3f} V to {mh:.3f} V")
    fz = 1/(2*math.pi*R5*C34)
    s.calc("Feed forward zero", "1/(2*pi*R5*C34)", f"{fz/1e3:.2f} kHz")
    s.calc("Divider current", "VFB/R6", f"{vfb/R6*1e6:.1f} uA")
    s.text("V5_BUCK is set above 5 V on purpose: the OR-ing Schottky D3 (AN-05) brings V5_SYS back to about 5.0 V.")
    s.check(rep, "C-01a", "V5_BUCK nominal error vs 5.31 V design target", abs(vout-5.31), "<=", 0.0531, "V", "HW-005")
    M.vout, M.vout_lo, M.vout_hi, M.vout_mc = vout, lo, hi, mc


def an02(rep, D, M):
    s = rep.section("AN-02", "Buck enable divider: input undervoltage lockout", "HW-001, SYS-012")
    R3, R4 = D.val("R3"), D.val("R4")
    ven_r, ven_f, ipu, dv = 1.18, 1.10, 1.5e-6, 0.05
    s.inputs([("R3 (VIN_BUS to EN)", f"{R3/1e3:.0f} kOhm 1 %", "design.py"),
              ("R4 (EN to GND)", f"{R4/1e3:.0f} kOhm 1 %", "design.py"),
              ("EN threshold rising / falling", "1.18 V / 1.10 V (+/-0.05 V)", "A-09"),
              ("EN pull up current Ipu", "1.5 uA (0.75 to 2.25 uA)", "A-09")])
    s.text("Node equation at EN: `(VIN-VEN)/R3 + Ipu = VEN/R4`, so `VIN = VEN*(1+R3/R4)-Ipu*R3`. "
           "The pull up current lowers both input thresholds by `Ipu*R3`.")
    k = 1+R3/R4
    von0, voff0 = ven_r*k, ven_f*k
    von, voff = von0-ipu*R3, voff0-ipu*R3
    s.calc("Turn on without Ipu", "1.18*(1+R3/R4)", f"{von0:.3f} V")
    s.calc("Turn off without Ipu", "1.10*(1+R3/R4)", f"{voff0:.3f} V")
    s.calc("Turn on with Ipu", "1.18*(1+R3/R4)-Ipu*R3", f"{von:.3f} V")
    s.calc("Turn off with Ipu", "1.10*(1+R3/R4)-Ipu*R3", f"{voff:.3f} V")
    hyst = (ven_r-ven_f)*k
    s.calc("Hysteresis", "(1.18-1.10)*(1+R3/R4)", f"{hyst:.3f} V")

    def vin(v, a, b, i):
        return v*(1+a/b)-i*a
    rng_on = dict(v=(ven_r-dv, ven_r+dv), a=(R3*0.99, R3*1.01), b=(R4*0.99, R4*1.01), i=(0.75e-6, 2.25e-6))
    rng_off = dict(rng_on, v=(ven_f-dv, ven_f+dv))
    on_lo, on_hi = corners(vin, rng_on)
    off_lo, off_hi = corners(vin, rng_off)
    s.calc("Turn on worst case", "corners", f"{on_lo:.2f} V to {on_hi:.2f} V")
    s.calc("Turn off worst case", "corners", f"{off_lo:.2f} V to {off_hi:.2f} V")
    ven26 = 26.0*R4/(R3+R4)+ipu*(R3*R4/(R3+R4))
    s.calc("EN pin voltage at 26 V input", "26*R4/(R3+R4)+Ipu*(R3||R4)", f"{ven26:.2f} V (EN rated to VIN, A-09)")
    rsrc = 0.61
    droop = M.iin_max_at(on_lo)*rsrc
    s.calc("Input droop at max load at turn on (F1 0.40, Q1 0.06, R2 0.05, leads 0.10 Ohm)", "Iin(Von)*0.61 Ohm",
           f"{droop*1e3:.0f} mV")
    s.text("Between turn on and 9 V the board runs but VBUS is below its caution (10.0 V) and VBUS_UV fault (8.0 V) "
           "limits, so the operator sees the low input state.")
    s.check(rep, "C-02a", "Turn on threshold worst case high vs 9 V minimum operating input", on_hi, "<=", 9.0, "V", "HW-001")
    s.check(rep, "C-02b", "Turn on threshold worst case high vs 7.0 V requirement", on_hi, "<=", 7.0, "V", "HW-001")
    s.check(rep, "C-02c", "Turn on worst case low vs V5_BUCK + 0.5 V regulation headroom", on_lo, ">=", M.vout+0.5, "V", "HW-001")
    s.check(rep, "C-02d", "Turn off worst case low vs 5.4 V requirement", off_lo, ">=", 5.4, "V", "HW-001")
    s.check(rep, "C-02e", "Hysteresis vs input droop at max load (no on/off chatter)", hyst, ">=", droop, "V", "HW-001")
    M.von, M.voff = von, voff


def an03(rep, D, M):
    s = rep.section("AN-03", "Load and power budget per rail", "HW-004, HW-026, HW-008")
    L, tot, v5 = M.loads, M.rail_tot, M.i_v5
    rows = [(rail, item, f"{t*1e3:.2f}", f"{m*1e3:.2f}", basis) for rail, item, t, m, basis in L]
    s.table(["Rail", "Load", "Typ mA", "Max mA", "Basis"], rows, "Loads (typ: bench set of 2 pressure sensors and 2 potentiometers, RECORD mode; max: every load at its maximum at once)")
    rows = [(r, f"{v[0]*1e3:.1f}", f"{v[1]*1e3:.1f}") for r, v in tot.items()]
    rows.append(("V5_SYS total (includes +3V3, 5V_A, 5V_EXC)", f"{v5[0]*1e3:.1f}", f"{v5[1]*1e3:.1f}"))
    s.table(["Rail", "Typ mA", "Max mA"], rows, "Rail totals")
    eta_t, eta_w = 0.82, 0.78
    s.inputs([("Buck efficiency", "82 % typ, 78 % worst case", "A-09"),
              ("Input path resistance (F1, Q1, R2)", "0.40+0.06+0.05 Ohm", "A-12, A-25, design.py")])
    rows = []
    for vin in (9.0, 12.0, 24.0):
        for tag, i5, eta in (("typ", v5[0], eta_t), ("max", v5[1], eta_w)):
            pout = M.vout*i5
            p = pout/eta
            iin = p/vin
            for _ in range(5):
                iin = (p+iin**2*0.51)/vin
            rows.append((f"{vin:.0f} V", tag, f"{pout:.3f}", f"{p+iin**2*0.51:.3f}", f"{iin*1e3:.0f}"))
    s.table(["VIN", "Case", "Buck out W", "Input W", "Input mA"], rows, "Input power and current")
    s.calc("Buck output power", "V5_BUCK*I(V5_SYS)", "see table")
    i9 = M.iin_max_at(9.0)
    p_max = M.vout*v5[1]/eta_w+i9**2*0.51
    s.calc("Worst case input current at 9 V", "Pin/9 V", mA(i9))
    s.check(rep, "C-03a", "Input current at 9 V, max load vs 50 % of F1 hold current (0.25 A)", i9, "<=", 0.25, "A", "HW-004")
    s.check(rep, "C-03b", "Input power at max load (9 V) vs 2.0 W", p_max, "<=", 2.0, "W", "HW-026")
    s.check(rep, "C-03c", "Input current at 9 V vs ICD IBUS caution 0.40 A", i9, "<=", ICD["ibus_caution"], "A", "HW-026")
    s.check(rep, "C-03d", "Input power vs ICD PBUS caution 5.0 W", p_max, "<=", ICD["pbus_caution"], "W", "HW-026")
    s.check(rep, "C-03e", "USB only: V5_SYS max load vs 500 mA USB 2.0 budget", v5[1], "<=", 0.5, "A", "HW-008")
    s.check(rep, "C-03f", "+3V3 max load vs 50 % of AP7361C 1 A rating", tot["+3V3"][1], "<=", 0.5, "A", "HW-006")
    M.pin_max, M.pin_typ = p_max, M.vout*v5[0]/eta_t


def an04(rep, D, M):
    s = rep.section("AN-04", "Buck inductor ripple, peak current and output ripple", "HW-007")
    L, f = D.val("L1"), 500e3
    C = D.val("C5")+D.val("C6")
    isat, dcr = 3.6, 0.067
    vo = M.vout
    i_max = M.i_v5[1]
    s.inputs([("L1", f"{L*1e6:.1f} uH +/-20 %, Isat 3.6 A, DCR 67 mOhm", "design.py, A-30"),
              ("Switching frequency", "500 kHz +/-10 %", "A-09"),
              ("Output capacitors", f"2 x {D.val('C5')*1e6:.0f} uF, 45 % left at 5.3 V bias", "design.py, A-30"),
              ("Load", f"{i_max*1e3:.0f} mA max (AN-03), 300 mA design value", "AN-03, design.py note")])
    s.text("Formulas: `dI = Vout*(1-Vout/Vin)/(L*f)`, `Ipk = Iload + dI/2`, `dV = dI/(8*f*Ceff)`. "
           "Worst case uses L at -20 % and f at -10 %.")
    rows = []
    for vin in (9.0, 12.0, 24.0, 26.0):
        di = vo*(1-vo/vin)/(L*f)
        di_wc = vo*(1-vo/vin)/(L*0.8*f*0.9)
        rows.append((f"{vin:.0f} V", f"{vo/vin:.3f}", f"{di:.3f}", f"{di_wc:.3f}", f"{i_max+di/2:.3f}",
                     f"{i_max+di_wc/2:.3f}", f"{0.3+di/2:.3f}"))
    s.table(["VIN", "Duty", "dI A p-p", "dI WC A p-p", "Ipk A (max load)", "Ipk WC A", "Ipk A at 0.3 A"], rows)
    di12 = vo*(1-vo/12)/(L*f)
    di24 = vo*(1-vo/24)/(L*f)
    s.calc("Ripple at 12 V", "Vout*(1-Vout/12)/(L*f)", f"{di12:.3f} A p-p")
    s.calc("Ripple at 24 V", "Vout*(1-Vout/24)/(L*f)", f"{di24:.3f} A p-p")
    di_wc = vo*(1-vo/26)/(L*0.8*f*0.9)
    ipk_wc = i_max+di_wc/2
    s.calc("Peak current worst case (26 V, L-20 %, f-10 %, max load)", "Iload+dI/2", f"{ipk_wc:.3f} A")
    ton = vo/24/f
    s.calc("On time at 24 V", "D/f", f"{ton*1e9:.0f} ns")
    ceff = C*0.45
    dv = di24/(8*f*ceff)
    s.calc("Output ripple at 24 V (CCM estimate)", "dI/(8*f*Ceff)", f"{dv*1e3:.1f} mV p-p")
    irms = math.sqrt(i_max**2+di24**2/12)
    s.calc("Inductor copper loss at max load, 24 V", "(Iload^2+dI^2/12)*DCR", f"{irms**2*dcr*1e3:.1f} mW")
    s.text("At these loads the AP63200 runs in pulse frequency modulation, so the real ripple current is set by its "
           "PFM peak current threshold and the output ripple can be a few tens of mV; the CCM figures bound the "
           "inductor stress. Under an output short the inductor current is set by the AP63200 current limit (OI-03).")
    s.check(rep, "C-04a", "Peak inductor current worst case vs 50 % of Isat", ipk_wc, "<=", 0.5*isat, "A", "HW-007")
    s.check(rep, "C-04b", "Peak inductor current at 0.3 A design load, 24 V vs Isat", 0.3+di24/2, "<=", isat, "A", "HW-007")
    s.check(rep, "C-04c", "Output ripple at 24 V vs 1 % of V5_BUCK", dv, "<=", 0.01*vo, "V", "HW-007")
    M.buck_dcr_loss, M.di24, M.ipk_wc = irms**2*dcr, di24, ipk_wc


def an05(rep, D, M):
    s = rep.section("AN-05", "V5_SYS in VIN mode (Schottky OR) and V5 monitoring window", "HW-005, SAF-007")
    it, imax = M.i_v5
    s.inputs([("D3 PMEG4030ER", "380 mV at 1 A, 80 mV/decade, -1.5 mV/degC", "A-11 (lead figure 380 mV at 1 A)"),
              ("V5_SYS load", f"{it*1e3:.0f} mA typ, {imax*1e3:.0f} mA max", "AN-03"),
              ("V5 measurement", "R9/R10 10k/10k 1 %, MCU ADC with VREFINT correction", "design.py"),
              ("ICD V5 limits", "caution 4.75/5.25 V, warning 4.60/5.40 V, V5_TOL 4.5/5.5 V", "docs/ICD.md")])
    s.text("Assumption stated for the scaling: the lead figure (380 mV at 1 A) is scaled to the real load with a "
           "Schottky slope of 80 mV per decade (A-11). At about 0.1 A this gives 0.30 V instead of 0.38 V.")
    vf_t, vf_m = schottky_vf(it), schottky_vf(imax)
    s.calc("Vf at typ load", "0.380+0.080*log10(I/1 A)", f"{vf_t*1e3:.0f} mV")
    s.calc("Vf at max load", "0.380+0.080*log10(I/1 A)", f"{vf_m*1e3:.0f} mV")
    v_nom = M.vout-vf_t
    s.calc("V5_SYS nominal", "V5_BUCK-Vf(typ)", f"{v_nom:.3f} V")
    v_lo = M.vout_lo-schottky_vf(imax, 15.0)*1.10
    v_hi = M.vout_hi-schottky_vf(it, 50.0)*0.90
    s.calc("V5_SYS worst case low", "V5_BUCK min-Vf(max load, 15 degC)*1.1", f"{v_lo:.3f} V")
    s.calc("V5_SYS worst case high", "V5_BUCK max-Vf(typ load, 50 degC)*0.9", f"{v_hi:.3f} V")
    rng = np.random.default_rng(RNG_SEED+5)
    n = N_MC
    i_mc = rng.uniform(it, imax, n)
    t_mc = rng.uniform(15, 50, n)
    vf_mc = (0.380+0.080*np.log10(i_mc)-1.5e-3*(t_mc-25))*(1+rng.uniform(-0.1, 0.1, n))
    v5_mc = M.vout_mc-vf_mc
    ml, mm, mh = q3(v5_mc)
    s.calc("V5_SYS Monte Carlo (load, temperature, Vf, buck)", "+/-3 sigma quantiles", f"{ml:.3f} V to {mh:.3f} V")
    meas = 0.015
    s.calc("V5 measurement error", "divider ratio 1 % + MCU ADC 0.5 %", "+/-1.5 %")
    rd_lo = v_lo*(1-meas)
    meas_mc = v5_mc*(1+rng.uniform(-0.01, 0.01, n)+rng.uniform(-0.005, 0.005, n))
    rl, _, rh = q3(meas_mc)
    s.calc("V5 reading, worst case low", "V5_SYS min*(1-0.015)", f"{rd_lo:.3f} V")
    s.calc("V5 reading Monte Carlo", "+/-3 sigma quantiles", f"{rl:.3f} V to {rh:.3f} V")
    s.check(rep, "C-05a", "V5_SYS worst case low vs ICD V5 caution low", v_lo, ">=", ICD["v5_caution"][0], "V", "HW-005")
    s.check(rep, "C-05b", "V5_SYS worst case high vs ICD V5 caution high", v_hi, "<=", ICD["v5_caution"][1], "V", "HW-005")
    s.check(rep, "C-05c", "V5_SYS worst case high vs 5.5 V max of ADS1220, TPS2051C, MCP2562FD", v_hi, "<=", 5.5, "V", "HW-005")
    s.check(rep, "C-05d", "V5 reading Monte Carlo low vs caution low", rl, ">=", ICD["v5_caution"][0], "V", "HW-005")
    s.check(rep, "C-05e", "V5 reading worst case low (stack plus measurement) vs caution low", rd_lo, ">=", ICD["v5_caution"][0], "V", "HW-005")
    s.check(rep, "C-05f", "V5_SYS worst case low vs ICD V5 warning low", v_lo, ">=", ICD["v5_warning"][0], "V", "SAF-007")
    s.text(f"Source priority: D3 conducts whenever V5_BUCK exceeds VBUS. Nominal V5_BUCK {M.vout:.3f} V is above the "
           f"USB maximum of 5.25 V, but at the low tolerance corner ({M.vout_lo:.3f} V) a 5.25 V USB host can share "
           "the load through D4. This is harmless (both paths are PTC protected and diode isolated).")
    M.v5_nom, M.v5_lo, M.v5_hi, M.vf_typ, M.vf_max = v_nom, v_lo, v_hi, vf_t, vf_m


def an06(rep, D, M):
    s = rep.section("AN-06", "USB only operation", "HW-008, SYS-012")
    it, imax = M.i_v5
    exc_t = M.rail_tot["5V_EXC"][0]
    red = it-exc_t-6e-3-30e-3
    s.inputs([("VBUS at the receptacle", "4.75 / 5.00 / 5.25 V", "USB 2.0"),
              ("F2 MF-NSMF050 resistance", "0.40 Ohm typ, 1.0 Ohm max", "A-12"),
              ("D4 PMEG4030ER", "Vf model of AN-05", "A-11"),
              ("Loads", f"reduced {red*1e3:.0f} mA (excitation off, CAN idle, backlight off), typ {it*1e3:.0f} mA, max {imax*1e3:.0f} mA", "AN-03")])
    s.text("`V5_SYS = VBUS-I*R_PTC-Vf(I)`. Cable drop comes on top of these figures.")
    rows = []
    res = {}
    for vb in (4.75, 5.00, 5.25):
        for tag, i in (("reduced", red), ("typ", it), ("max", imax)):
            for rt, r in (("typ R", 0.40), ("max R", 1.0)):
                v = vb-i*r-schottky_vf(i)
                res[(vb, tag, rt)] = v
                flag = []
                if v < 4.5:
                    flag.append("below TPS2051C/MCP2562FD 4.5 V, V5_TOL")
                elif v < 4.75:
                    flag.append("below MPX5100 4.75 V, V5 caution")
                rows.append((f"{vb:.2f}", tag, rt, f"{i*1e3:.0f}", f"{v:.3f}", ", ".join(flag) or "in spec"))
    s.table(["VBUS V", "Load", "PTC", "I mA", "V5_SYS V", "Consequence"], rows)
    vmin = res[(4.75, "max", "max R")]
    vdo = 0.36*M.rail_tot["+3V3"][1]
    s.calc("Lowest V5_SYS (4.75 V, max load, max PTC R)", "4.75-I*1.0-Vf", f"{vmin:.3f} V")
    s.calc("LDO dropout at max +3V3 load", "0.36 V/A*I", f"{vdo*1e3:.0f} mV")
    s.text("Consequences: the 3.3 V rail, MCU, USB, SWD, DFU, UART, flash, INA226 and MAX31856 keep working down to the "
           "lowest case. TPS2051C and MCP2562FD are specified from 4.5 V and the MPX5100 class sensor from 4.75 V, so "
           "excitation, CAN and pressure accuracy are not guaranteed. The V5 channel reads below its caution limit, VBUS "
           "reads 0 V (VBUS_UV caution), and below 4.5 V the V5_TOL fault and the BIT RAILS item can put the unit in "
           "SAFE mode. USB only mode is therefore for programming, firmware update and dashboard checks, not for "
           "specified measurements (F-09).")
    s.check(rep, "C-06a", "Lowest USB only V5_SYS vs 3.3 V + LDO dropout (+3V3 in regulation)", vmin, ">=", 3.3*1.02+vdo, "V", "HW-008")
    s.check(rep, "C-06b", "V5_SYS at nominal VBUS, typ load, typ PTC vs V5_TOL 4.5 V", res[(5.0, "typ", "typ R")], ">=", 4.5, "V", "HW-008")
    s.check(rep, "C-06c", "VBUS divider at 4.40 V vs GPIO VIH (0.7 x 3.366 V)", 4.4*D.val("R19")/(D.val("R18")+D.val("R19")), ">=", 0.7*3.366, "V", "HW-021")
    M.usb_vmin, M.usb_vnom = vmin, res[(5.0, "typ", "typ R")]
    M.usb_range_typ = (res[(4.75, "typ", "typ R")], res[(5.25, "typ", "typ R")])


def an07(rep, D, M):
    s = rep.section("AN-07", "LDO dissipation, junction temperature and VDDA window", "HW-006")
    i3t, i3m = M.rail_tot["+3V3"]
    theta = 110.0
    s.inputs([("U2 AP7361C-33E", "3.3 V +/-2 %, Iq 0.07 mA, thetaJA 110 degC/W", "A-10, lead figure"),
              ("+3V3 load", f"{i3t*1e3:.1f} mA typ, {i3m*1e3:.1f} mA max", "AN-03"),
              ("V5_SYS", f"{M.v5_nom:.3f} V nominal, {M.v5_hi:.3f} V worst case high", "AN-05"),
              ("Air inside the enclosure", f"25 degC + {M.encl_rise_typ:.1f} K typ; 40 degC + {M.encl_rise_max:.1f} K max", "AN-24, A-26")])
    pd_t = (M.v5_nom-3.3)*i3t+M.v5_nom*0.07e-3
    pd_m = (M.v5_hi-3.3*0.98)*i3m+M.v5_hi*0.1e-3
    ta_t = 25+M.encl_rise_typ
    ta_m = 40+M.encl_rise_max
    tj_t, tj_m = ta_t+theta*pd_t, ta_m+theta*pd_m
    s.calc("Dissipation typ", "(V5_SYS-3.3)*I3V3+V5_SYS*Iq", f"{pd_t*1e3:.0f} mW")
    s.calc("Dissipation worst case", "(V5_SYS max-3.234)*I3V3 max+V5_SYS*Iq", f"{pd_m*1e3:.0f} mW")
    s.calc("Tj typ", "Ta+thetaJA*Pd", f"{tj_t:.1f} degC")
    s.calc("Tj worst case", "Ta+thetaJA*Pd", f"{tj_m:.1f} degC")
    s.calc("USB only dissipation (VBUS 5.25 V, max load)", "(5.25-0.4*I-Vf-3.234)*I", f"{(5.25-0.4*M.i_v5[1]-schottky_vf(M.i_v5[1])-3.234)*i3m*1e3:.0f} mW")
    vdda_lo, vdda_hi = 3.3*0.98-(2e-3+1e-3)*0.1, 3.3*1.02
    M.vdda_lo, M.vdda_hi = vdda_lo, vdda_hi
    s.calc("VDDA (3V3_A after FB2, 0.1 Ohm DCR at 3 mA)", "3.3*(1+/-0.02)-I*DCR", f"{vdda_lo:.3f} V to {vdda_hi:.3f} V")
    s.check(rep, "C-07a", "LDO junction temperature worst case vs 125 degC", tj_m, "<=", 125.0, "degC", "HW-006")
    s.check(rep, "C-07b", "VDDA low vs ICD VDDA_TOL 3.20 V", vdda_lo, ">=", ICD["vdda_tol"][0], "V", "HW-006")
    s.check(rep, "C-07c", "VDDA high vs ICD VDDA_TOL 3.40 V", vdda_hi, "<=", ICD["vdda_tol"][1], "V", "HW-006")
    M.ldo_pd_t, M.ldo_pd_m, M.ldo_tj_t, M.ldo_tj_m = pd_t, pd_m, tj_t, tj_m


def an08(rep, D, M):
    s = rep.section("AN-08", "Sensor excitation switch (TPS2051C) and reference filter", "HW-009, SAF-007, HW-010")
    et, em = M.rail_tot["5V_EXC"]
    R30, C43 = D.val("R30"), D.val("C43")
    s.inputs([("U3 TPS2051C", "RDS(on) 0.1/0.135 Ohm, 0.5 A continuous, limit about 1 A, FLT deglitch 6 to 12 ms", "A-31"),
              ("5V_EXC load", f"{et*1e3:.1f} mA typ, {em*1e3:.0f} mA allowance", "AN-03"),
              ("Reference filter", f"R30 {R30:.0f} Ohm, C43 {C43*1e6:.0f} uF", "design.py")])
    vexc = M.v5_nom-et*0.1
    s.calc("VEXC nominal", "V5_SYS-I*RDS(on)", f"{vexc:.3f} V")
    vexc_lo = M.v5_lo-em*0.135
    s.calc("VEXC worst case low (VIN mode, 50 mA)", "V5_SYS min-I*RDS(on) max", f"{vexc_lo:.3f} V")
    fc = 1/(2*math.pi*R30*C43)
    s.calc("Reference filter corner", "1/(2*pi*R30*C43)", f"{fc:.0f} Hz")
    s.calc("Reference DC error", "R30*10 nA", f"{R30*10e-9*1e6:.1f} uV")
    i_sc = 1.0
    p_in = M.vout*(M.i_v5[0]+i_sc)/0.78
    s.calc("Input current at 9 V during an excitation short (limit 1 A)", "V5_BUCK*(I+1 A)/0.78/9", f"{p_in/9*1e3:.0f} mA")
    t_off = 12e-3+10e-3
    s.calc("Time to EXC_EN off after a short", "FLT deglitch 12 ms + one 10 ms tick", f"{t_off*1e3:.0f} ms")
    s.text("During a short the TPS2051C limits the current at once; firmware then removes EXC_EN within about 22 ms "
           "and retries once after 1 s (ICD section 6). The input PTC F1 (1 A trip) does not reach its trip point in that "
           "time, and V5_SYS stays up because the AP63200 can deliver 2 A, so the other channels keep running.")
    s.check(rep, "C-08a", "5V_EXC allowance vs TPS2051C 0.5 A continuous rating", em, "<=", 0.5, "A", "HW-009")
    s.check(rep, "C-08b", "VEXC worst case low vs ICD VEXC_LOW 4.5 V", vexc_lo, ">=", ICD["vexc_low"], "V", "HW-009")
    s.check(rep, "C-08c", "Input current at 9 V during an excitation short vs F1 trip 1.0 A", p_in/9, "<=", 1.0, "A", "SAF-007")
    s.check(rep, "C-08d", "Excitation off time after a short vs 50 ms", t_off, "<=", 0.050, "s", "SAF-007")
    M.vexc_nom = vexc


def an09(rep, D, M):
    s = rep.section("AN-09", "INA226 calibration, range, resolution and accuracy", "HW-016")
    rsh = D.val("R2")
    lsb = 50e-6
    s.inputs([("R2 shunt", f"{rsh*1e3:.0f} mOhm 1 %", "design.py"), ("Current LSB", "50 uA", "drivers/ina226.h"),
              ("INA226 errors", "offset 10 uV, gain 0.1 %, bus offset 7.5 mV", "A-05"),
              ("Averaging, conversion", "AVG 4, VBUSCT 1.1 ms, VSHCT 1.1 ms", "drivers/ina226.h")])
    cal = 0.00512/(lsb*rsh)
    s.calc("CAL register", "0.00512/(Current_LSB*Rshunt)", f"{cal:.0f}")
    vsh_fs = 32768*2.5e-6
    ifs = vsh_fs/rsh
    s.calc("Shunt full scale", "32768*2.5 uV", f"{vsh_fs*1e3:.2f} mV")
    s.calc("Current full scale", "81.92 mV/Rshunt", f"{ifs:.4f} A")
    s.calc("Current resolution", "2.5 uV/Rshunt", f"{2.5e-6/rsh*1e6:.0f} uA")
    s.calc("Power LSB", "25*Current_LSB", f"{25*lsb*1e3:.2f} mW")
    s.calc("Bus voltage LSB and range", "1.25 mV, 36 V (register 40.96 V)", "1.25 mV")
    rate = 1/(4*(1.1e-3+1.1e-3))
    s.calc("Update rate", "1/(AVG*(VBUSCT+VSHCT))", f"{rate:.1f} Hz")
    rows = []
    for i in (0.05, 0.1, 0.2, 0.4, 0.6, 1.0):
        e = i*(0.01+0.001)+10e-6/rsh
        rows.append((f"{i:.2f}", f"{e*1e3:.2f}", f"{e/i*100:.2f}"))
    s.table(["IBUS A", "Error mA (WC)", "Error %"], rows, "IBUS worst case error: shunt 1 % + gain 0.1 % + offset 10 uV/R2")
    rows = []
    for v in (9.0, 12.0, 24.0):
        e = v*0.001+7.5e-3
        rows.append((f"{v:.0f}", f"{e*1e3:.1f}"))
    s.table(["VBUS V", "Error mV (WC)"], rows, "VBUS worst case error: gain 0.1 % + offset 7.5 mV")
    e01 = 0.1*0.011+10e-6/rsh
    spec01 = 0.1*0.015+0.5e-3
    s.check(rep, "C-09a", "CAL register fits 15 bits", cal, "<=", 32767, "", "HW-016")
    s.check(rep, "C-09b", "Current full scale vs F1 trip 1.0 A (overcurrent visible up to trip)", ifs, ">=", 1.0, "A", "HW-016")
    s.check(rep, "C-09c", "IBUS error at 0.1 A vs requirement 1.5 % + 0.5 mA", e01, "<=", spec01, "A", "HW-016")
    s.check(rep, "C-09d", "VBUS error at 24 V vs requirement 0.2 % + 10 mV", 24*0.001+7.5e-3, "<=", 24*0.002+10e-3, "V", "HW-016")
    M.ina_cal, M.ina_fs, M.ina_rate = cal, ifs, rate


def an10(rep, D, M):
    s = rep.section("AN-10", "Shunt dissipation", "HW-017")
    rsh = D.val("R2")
    prat = R_POWER.get(D.size("R2"), 0.25)
    s.inputs([("R2", f"{rsh*1e3:.0f} mOhm, {D.size('R2')}, rated {prat:.2f} W (WSL1206)", "design.py")])
    rows = []
    for tag, i in (("typ at 12 V", M.iin_typ_at(12.0)), ("max at 9 V", M.iin_max_at(9.0)), ("IBUS caution", 0.40),
                   ("IBUS_OC fault", 0.60), ("F1 hold", 0.5), ("F1 trip", 1.0)):
        rows.append((tag, f"{i:.3f}", f"{i**2*rsh*1e3:.2f}", f"{i*rsh*1e3:.1f}"))
    s.table(["Case", "I A", "P mW", "Shunt mV"], rows)
    s.calc("Dissipation at F1 trip current", "I^2*R", f"{1.0*rsh*1e3:.0f} mW")
    s.check(rep, "C-10a", "Shunt dissipation at 1.0 A vs 50 % of rating", 1.0**2*rsh, "<=", 0.5*prat, "W", "HW-017")


def an11(rep, D, M):
    s = rep.section("AN-11", "ADS1220 ratiometric error budget (AIN electronics)", "HW-010")
    vexc = 5.0
    rser = D.val("R32")+D.val("R33")
    R30, rpd = D.val("R30"), D.val("R31")
    s.inputs([("Excitation and reference", "5.0 V (VREF = 5V_EXC through R30)", "design.py"),
              ("Series resistance to the ADC pin", f"{rser/1e3:.1f} kOhm (R32+R33)", "design.py"),
              ("Pull down", f"{rpd/1e6:.0f} MOhm", "design.py"),
              ("ADC errors", "gain 0.1 %, offset 100 uV, INL 15 ppm FSR, IREF 10 nA", "A-15"),
              ("ADC input current", "0.1 uA typ, 0.3 uA worst case (unconfirmed)", "A-16"),
              ("Clamp leakage", "0.05 uA typ, 0.5 uA worst case", "A-17"),
              ("Noise", "37.53 uVrms at 1000 SPS", "A-14"),
              ("Filtering", "median of 3, IIR fc 10 Hz at about 200 Hz per channel", "docs/ICD.md section 7")])
    fs = 200.0
    alpha = 1-math.exp(-2*math.pi*10/fs)
    nf = math.sqrt(alpha/(2-alpha))
    noise = 37.53e-6*nf
    lsb = 2*vexc/2**24
    terms = [
        # name, typ ppm of excitation, worst case ppm, removed by 2 point cal (fraction), basis
        ("Gain error (ratio 1.0)", 300.0, 1000.0, 1.0, "A-15"),
        ("Offset", 20.0/2, 100e-6/vexc*1e6, 1.0, "A-15"),
        ("INL", 5.0, 15e-6*2*vexc/vexc*1e6, 0.0, "A-15"),
        ("Reference RC: R30*10 nA", R30*10e-9/vexc*1e6, R30*10e-9/vexc*1e6, 1.0, "A-15"),
        ("Input current in 5.7 kOhm", rser*0.1e-6/vexc*1e6, rser*0.3e-6/vexc*1e6, 0.5, "A-16"),
        ("Clamp leakage in 4.7 kOhm", D.val("R32")*0.05e-6/vexc*1e6, D.val("R32")*0.5e-6/vexc*1e6, 0.0, "A-17"),
        ("Source loading (100 Ohm into 1 MOhm)", 100/rpd*1e6, 100/rpd*1e6, 1.0, "A-07"),
        ("Ground return 10 mA x 20 mOhm", 10e-3*20e-3/vexc*1e6, 10e-3*20e-3/vexc*1e6, 0.0, "A-18"),
        ("Noise after filtering (3 sigma)", 3*noise/vexc*1e6, 3*noise/vexc*1e6, 0.0, "A-14"),
        ("Quantisation (1/2 LSB)", lsb/2/vexc*1e6, lsb/2/vexc*1e6, 0.0, "24 bit"),
    ]
    rows = []
    wc = rss = cal_wc = 0.0
    for name, t, w, rem, basis in terms:
        rows.append((name, f"{t:.1f}", f"{w:.1f}", f"{w*(1-rem):.1f}", basis))
        wc += w
        rss += w**2
        cal_wc += w*(1-rem)
    rss = math.sqrt(rss)
    rows.append(("Total, worst case sum", "", f"{wc:.0f}", f"{cal_wc:.0f}", ""))
    rows.append(("Total, root sum square", "", f"{rss:.0f}", "", ""))
    s.table(["Term", "Typ ppm (estimate)", "WC ppm", "WC after 2 point cal ppm", "Basis"], rows,
            "Errors in ppm of excitation (1 ppm = 5 uV at 5 V, = 0.000111 kPa on P1/P2)")
    s.calc("IIR coefficient", "1-exp(-2*pi*10/200)", f"{alpha:.4f}")
    s.calc("IIR noise factor (white noise)", "sqrt(a/(2-a))", f"{nf:.3f}")
    s.calc("Noise after filtering", "37.53 uV*factor", f"{noise*1e6:.1f} uVrms")
    s.calc("ADC LSB at VREF 5 V", "2*VREF/2^24", f"{lsb*1e9:.0f} nV")
    s.calc("Anti alias corner", "1/(2*pi*(R32+R33)*C45)", f"{1/(2*math.pi*rser*D.val('C45'))/1e3:.2f} kHz")
    s.text("Ratiometric operation: the sensor and the ADC reference share 5V_EXC, so excitation drift cancels for "
           "ratiometric transducers. The 100 Ohm / 1 uF reference filter (1.6 kHz) and the 5.7 kOhm / 10 nF input filter "
           "(2.8 kHz) have different corners, so excitation noise above about 1 kHz is not cancelled; both corners are "
           "far above the 10 Hz processing bandwidth.")
    x = 2/3
    pot_err = x-1/(1+(1-x)*(1+10e3*x/rpd)/x)
    s.calc("10 kOhm potentiometer loading by 1 MOhm, worst position 2/3", "x-Vout/Vexc", f"{pot_err*100:.3f} % of excitation (systematic, AIN3/AIN4)")
    s.check(rep, "C-11a", "AIN electronics error uncalibrated, worst case vs 0.3 % of excitation", wc/1e4, "<=", 0.3, "%", "HW-010")
    s.check(rep, "C-11b", "AIN electronics error after 2 point calibration vs 0.1 %", cal_wc/1e4, "<=", 0.1, "%", "HW-010")
    M.ain_wc_ppm, M.ain_rss_ppm, M.ain_cal_ppm, M.ain_noise = wc, rss, cal_wc, noise


def an12(rep, D, M):
    s = rep.section("AN-12", "Pressure channel accuracy (MPX5100 class sensor)", "HW-011")
    span_v, err_pct, vs = 4.5, 0.025, 5.0
    sens = 0.009*vs
    s.inputs([("Transfer function", "Vout = Vs*(0.009*P+0.04), P in kPa", "docs/ICD.md section 5"),
              ("Sensor error", "2.5 % of VFS = 2.5 % of 4.5 V", "A-07"),
              ("Electronics", f"{M.ain_wc_ppm:.0f} ppm WC, {M.ain_rss_ppm:.0f} ppm RSS of excitation", "AN-11"),
              ("Log and CAN resolution", "0.1 kPa per LSB (i16)", "rems_icd.h")])
    e_sens = err_pct*span_v/sens
    e_el_wc = M.ain_wc_ppm*1e-6/0.009
    e_el_rss = M.ain_rss_ppm*1e-6/0.009
    e_q = 0.05
    s.calc("Sensitivity", "0.009*Vs", f"{sens*1e3:.0f} mV/kPa")
    s.calc("Sensor error", "0.025*4.5 V/45 mV/kPa", f"{e_sens:.2f} kPa")
    s.calc("Electronics error, worst case", "ppm*1e-6/0.009", f"{e_el_wc:.3f} kPa")
    s.calc("Electronics error, RSS", "ppm*1e-6/0.009", f"{e_el_rss:.3f} kPa")
    s.calc("Noise after filtering (rms)", "uV/45 mV/kPa", f"{M.ain_noise/sens:.5f} kPa")
    tot_wc = e_sens+e_el_wc
    tot_rss = math.sqrt(e_sens**2+e_el_rss**2)
    share = e_sens**2/tot_rss**2
    s.calc("Total TLM path, worst case sum", "sensor+electronics", f"{tot_wc:.2f} kPa")
    s.calc("Total TLM path, RSS", "sqrt(sensor^2+electronics^2)", f"{tot_rss:.2f} kPa")
    s.calc("Sensor share of the RSS variance", "sensor^2/total^2", f"{share*100:.1f} %")
    s.calc("Log and CAN path adds quantisation", "0.1 kPa/2", f"{e_q:.2f} kPa (total {tot_wc+e_q:.2f} kPa WC)")
    s.text("The sensor dominates: improving the electronics would not change the channel accuracy. A per unit two "
           "point calibration in CAL mode (0 kPa and a reference pressure) removes most of the sensor offset and gain "
           "error; tests apply at most 100 kPa from a hand syringe (safety policy).")
    s.check(rep, "C-12a", "P channel total worst case vs 3.0 kPa", tot_wc, "<=", 3.0, "kPa", "HW-011")
    s.check(rep, "C-12b", "P channel electronics contribution vs 0.5 kPa", e_el_wc, "<=", 0.5, "kPa", "HW-011")
    s.check(rep, "C-12c", "Sensor share of RSS variance vs 90 % (sensor dominates)", share*100, ">=", 90.0, "%", "HW-011")
    M.p_tot_wc, M.p_tot_rss, M.p_el_wc, M.p_sens = tot_wc, tot_rss, e_el_wc, e_sens


def an13(rep, D, M):
    s = rep.section("AN-13", "AIN open input detection", "HW-012")
    rpd = D.val("R31")
    thr = ICD["ain_range"][0]
    s.inputs([("Pull down", f"{rpd/1e6:.0f} MOhm", "design.py"), ("Fault threshold", "ratio < 0.02", "docs/ICD.md section 6"),
              ("Currents into the open node", "clamp leakage A-17, ADC input current A-16", "A-16, A-17")])
    typ = (0.05e-6)*rpd/5.0
    wc = (0.5e-6+0.3e-6)*rpd/5.0
    s.calc("Open input ratio, leakage only (typ)", "0.05 uA*1 MOhm/5 V", f"{typ:.3f}")
    s.calc("Open input ratio, worst case", "(0.5+0.3) uA*1 MOhm/5 V", f"{wc:.3f}")
    s.calc("Open input ratio, typ leakage plus typ ADC current", "(0.05+0.1) uA*1 MOhm/5 V", f"{(0.15e-6)*rpd/5:.3f}")
    s.text("With the PGA bypassed the ADS1220 input is an unbuffered switched capacitor whose average current is not "
           "specified in the sources available here. If it is of the order of 0.1 uA it lifts an open input to a ratio "
           "near or above 0.02 and the AIN_RANGE fault is not raised. Detection is therefore not assured by analysis "
           "(F-02). Options: measure (TC-HW-10A), use the ADS1220 burn out current sources in a 1 Hz diagnostic slot, or "
           "a smaller pull down (100 kOhm loads a 4.7 V sensor output with 47 uA).")
    s.check(rep, "C-13a", "Open input ratio worst case vs 0.02 threshold", wc, "<=", thr, "", "HW-012")
    s.check(rep, "C-13b", "Open input ratio with typ ADC current vs 0.02 threshold", 0.15e-6*rpd/5, "<=", thr, "", "HW-012")
    s.check(rep, "C-13c", "Open input ratio, leakage only vs 0.02 threshold", typ, "<=", thr, "", "HW-012")


def an14(rep, D, M):
    s = rep.section("AN-14", "Thermocouple channel budget (type K, MAX31856)", "HW-015")
    s.inputs([("MAX31856 conversion and linearisation", "0.15 % of reading", "A-19"),
              ("Cold junction", "+/-0.7 degC (-20 to 85 degC)", "A-19, lead figure"),
              ("Terminal to die gradient", "+/-0.5 degC", "A-19"),
              ("Thermocouple class 2", "+/-2.5 degC or 0.75 % of abs(t)", "A-20, lead figure"),
              ("Resolution", "0.0078125 degC (TLM), 0.1 degC (log, CAN)", "drivers/max31856.h, rems_icd.h")])
    rows = []
    res = {}
    for t in (0, 25, 100, 150, 200, 300, 400, 600, 1000):
        conv = 0.0015*abs(t)
        cj, grad = 0.7, 0.5
        tc = max(2.5, 0.0075*abs(t))
        el_wc = conv+cj+grad
        el_rss = math.sqrt(conv**2+cj**2+grad**2)
        tot_wc = el_wc+tc
        tot_rss = math.sqrt(el_rss**2+tc**2)
        res[t] = (el_wc, tot_wc)
        rows.append((f"{t}", f"{conv:.2f}", f"{cj:.2f}", f"{grad:.2f}", f"{tc:.2f}", f"{el_wc:.2f}", f"{el_rss:.2f}",
                     f"{tot_wc:.2f}", f"{tot_rss:.2f}"))
    s.table(["T degC", "Conv", "CJ", "Gradient", "TC class 2", "Electronics WC", "Electronics RSS", "Total WC", "Total RSS"],
            rows, "Errors in degC")
    s.text("Filter and protection parts add no measurable DC error: the 100 nF differential capacitor carries no DC "
           "current, and TVS leakage at thermocouple voltages (mV) times a lead resistance of a few ohms is in the nV range.")
    s.check(rep, "C-14a", "TC electronics error at 300 degC (worst case) vs 2.0 degC", res[300][0], "<=", 2.0, "degC", "HW-015")
    s.check(rep, "C-14b", "TC total error at 300 degC (worst case) vs 5.0 degC", res[300][1], "<=", 5.0, "degC", "HW-015")
    M.tc_res = res


def an15(rep, D, M):
    s = rep.section("AN-15", "AIN miswire (+/-24 V) and clamp stress", "HW-013")
    R1, R2, rpd = D.val("R32"), D.val("R33"), D.val("R31")
    size = D.size("R32")
    prat = R_POWER.get(size, 0.1)
    v5a = 5.0
    s.text(f"Series resistors R32, R36, R40, R44: {D.mpn('R32') or 'MPN not in design.py'}, size {size}, rating "
           f"{prat:.2f} W (A-32). F-01 is closed by the rev A ECO to 1206.")
    vf = 0.37
    s.inputs([("Series R (stage 1)", f"{R1/1e3:.1f} kOhm {size}, rated {prat:.3f} W", "design.py"),
              ("Series R (stage 2)", f"{R2/1e3:.1f} kOhm", "design.py"),
              ("Clamp BAT54S", "VF 0.37 V at 4 mA, IF 200 mA, Ptot 230 mW", "A-25"),
              ("ADC input", "abs max AVDD+0.3 V, 10 mA", "A-25"), ("Input TVS", "24 V standoff, bidirectional", "A-25")])
    ip = (24-(v5a+vf))/R1
    pp = ip**2*R1
    ineg = (24-vf)/R1
    pn = ineg**2*R1
    s.calc("Current at +24 V", "(24-(5V_A+Vf))/R", f"{ip*1e3:.2f} mA")
    s.calc("Resistor power at +24 V", "I^2*R", f"{pp*1e3:.1f} mW")
    s.calc("Current at -24 V", "(24-Vf)/R", f"{ineg*1e3:.2f} mA")
    s.calc("Resistor power at -24 V", "I^2*R", f"{pn*1e3:.1f} mW")
    s.calc("Clamp diode power", "I*Vf", f"{ineg*vf*1e3:.2f} mW")
    iadc = max(0.0, (v5a+vf)-(v5a+0.3))/R2
    s.calc("Current into the ADC ESD diode (node 0.07 V above AVDD+0.3 V)", "(Vclamp-(AVDD+0.3))/R33", f"{iadc*1e6:.0f} uA")
    inj = 4*ip
    s.calc("Injection into 5V_A with all four inputs at +24 V", "4*I", f"{inj*1e3:.1f} mA")
    vmin_load = M.i_v5[0]*0.5
    s.calc("V5_SYS load that absorbs it (half of typ)", "", f"{vmin_load*1e3:.0f} mA")
    s.calc("Pull down power at 24 V", "24^2/1 MOhm", f"{24**2/rpd*1e3:.2f} mW")
    s.text("With the board unpowered, a +24 V miswire back powers 5V_A and V5_SYS through the clamp (about 4 mA per "
           "input). That is not destructive but can partly power the logic; the safety policy requires the board to be "
           "powered before sensors are connected.")
    s.check(rep, "C-15a", "Series R power at +24 V vs rating", pp, "<=", prat, "W", "HW-013")
    s.check(rep, "C-15b", "Series R power at -24 V vs rating", pn, "<=", prat, "W", "HW-013")
    s.check(rep, "C-15c", "Clamp diode current vs 200 mA", ineg, "<=", 0.2, "A", "HW-013")
    s.check(rep, "C-15d", "ADC pin injection vs 10 mA", iadc, "<=", 10e-3, "A", "HW-013")
    s.check(rep, "C-15e", "5V_A injection (4 inputs) vs V5_SYS sink by its own load", inj, "<=", vmin_load, "A", "HW-013")
    M.miswire = (ip, pp, ineg, pn, prat)


def an16(rep, D, M):
    s = rep.section("AN-16", "TVS clamping against downstream ratings, reverse polarity", "HW-002, HW-003, HW-019, ENV-004")
    vbr_min, vbr_max, vc, ipp = 26.7, 29.5, 38.9, 15.4
    rd = (vc-vbr_max)/ipp
    s.inputs([("D1 SMBJ24CA", "VBR 26.7/29.5 V, VC 38.9 V at 15.4 A", "A-25"),
              ("Downstream on VIN_BUS", "AP63200 35 V, INA226 40 V, C1/C2 50 V, Q1 VDS -30 V", "A-09, A-25, design.py"),
              ("Q1 AO3401A / D2 BZT52C10 / R1", f"VGS +/-12 V, Vz 10 V +/-5 %, R1 {D.val('R1')/1e3:.0f} kOhm", "A-25, design.py")])
    s.calc("SMBJ24CA dynamic resistance", "(VC-VBR max)/IPP", f"{rd:.2f} Ohm")
    rows = []
    for i in (0.001, 1.0, 5.0, 9.0, 15.4):
        v = vbr_max+rd*i
        rows.append((f"{i:g}", f"{v:.1f}", "yes" if v <= 35 else "NO", "yes" if v <= 40 else "NO", "yes" if v <= 50 else "NO"))
    s.table(["Surge A", "Clamp V", "<= AP63200 35 V", "<= INA226 40 V", "<= caps 50 V"], rows)
    i35 = (35-vbr_max)/rd
    s.calc("Surge current at which the clamp reaches 35 V", "(35-VBR max)/Rd", f"{i35:.1f} A")
    s.calc("Bulk capacitor energy at 26 V", "C1*V^2/2", f"{0.5*D.val('C1')*26**2*1e3:.1f} mJ")
    vz_hi = 10.5
    iz = (24-vz_hi)/D.val("R1")
    s.calc("Zener bias at 24 V", "(24-Vz)/R1", f"{iz*1e3:.2f} mA")
    s.calc("Q1 VGS at 24 V", "-Vz", "-9.5 to -10.5 V")
    s.calc("Q1 VDS with -24 V reversed", "VIN_F-VIN_PROT", "-24 V (channel off, body diode reverse biased)")
    s.calc("Reverse current", "TVS leakage + Q1 IDSS", "<= 2 uA")
    s.calc("Q1 conduction loss at max input current", "I^2*RDS(on)", f"{M.iin_max_at(9.0)**2*0.06*1e3:.1f} mW")
    rows = [
        ("AIN (D11..D14) CDSOD323-T24C", "24 V", "4.7 kOhm + BAT54S to 5V_A, then 1 kOhm", "ADS1220 AVDD+0.3 V", "series R limits current (AN-15)"),
        ("TC (D31..D34) CDSOD323-T24C", "24 V", "MAX31856 T+/T-", "+/-45 V", "clamp about 40 V at ESD current"),
        ("CAN (D40) NUP2105L", "24 V", "MCP2562FD CANH/CANL", "+/-58 V", "clamp below rating"),
        ("USB (U6) USBLC6-2SC6", "5.25 V", "STM32 PA11/PA12, VBUS path", "4 V above VDD (FT)", "low capacitance ESD clamp"),
        ("Input (D1) SMBJ24CA", "24 V", "AP63200, INA226, C1, C2", "35 V (AP63200)", "holds up to about 9 A surge (F-07)"),
    ]
    s.table(["Line", "Standoff", "Protected part", "Rating", "Comment"], rows, "Protection map")
    s.check(rep, "C-16a", "Maximum operating input 24 V vs SMBJ24CA VBR min (no conduction)", 24.0, "<=", vbr_min, "V", "HW-002")
    s.check(rep, "C-16b", "Absolute input 26 V vs SMBJ24CA VBR min", 26.0, "<=", vbr_min, "V", "HW-002")
    s.check(rep, "C-16c", "Clamp at 5 A surge vs AP63200 VIN abs max 35 V", vbr_max+rd*5, "<=", 35.0, "V", "HW-002")
    s.check(rep, "C-16d", "Clamp at full IPP (38.9 V) vs INA226 abs max 40 V", vc, "<=", 40.0, "V", "ENV-004")
    s.check(rep, "C-16e", "Q1 VGS max (Vz +5 %) vs 12 V rating", vz_hi, "<=", 12.0, "V", "HW-003")
    s.check(rep, "C-16f", "Q1 VDS at -24 V reverse vs 30 V rating", 24.0, "<=", 30.0, "V", "HW-003")
    s.check(rep, "C-16g", "TC TVS clamp (about 40 V) vs MAX31856 45 V", 40.0, "<=", 45.0, "V", "HW-019")
    s.check(rep, "C-16h", "CAN TVS clamp (about 40 V) vs MCP2562FD 58 V", 40.0, "<=", 58.0, "V", "HW-019")
    s.text("F-03 closed: the ICD VBUS_OV fault threshold is now 26.0 V, below the TVS minimum breakdown, so firmware "
           "reports an overvoltage before D1 starts to conduct. The absolute maximum input stays 26 V continuous.")
    s.check(rep, "C-16i", "ICD VBUS_OV threshold vs SMBJ24CA VBR min (fault before TVS conduction)", ICD["vbus_ov"], "<=",
            26.7, "V", "HW-002")


def an17(rep, D, M):
    s = rep.section("AN-17", "HSE crystal load capacitors and oscillator margin", "HW-018")
    cl, cs, esr, f, c0max, gmmax = 9e-12, 5e-12, 50.0, 16e6, 3e-12, 1.5e-3
    c0 = c0max
    cfit = D.val("C30")
    s.inputs([("Crystal CL", "9 pF", "A-21, LCSC and JLCPCB listings"), ("Stray per pin", "5 pF", "A-21"),
              ("ESR max", "50 Ohm", "A-21, YXC datasheet"), ("C0 max", "3 pF", "A-21, YXC datasheet"),
              ("Gmcritmax STM32G474 HSE", "1.5 mA/V", "A-21, DS12288"), ("Fitted C30, C31", f"{cfit*1e12:.1f} pF C0G", "design.py")])
    c_calc = 2*(cl-cs)
    s.calc("Load capacitor", "2*(CL-Cstray)", f"{c_calc*1e12:.0f} pF (nearest E12: 8.2 pF)")
    cl_eff = cfit/2+cs
    s.calc("Effective CL with fitted parts", "C/2+Cstray", f"{cl_eff*1e12:.1f} pF")
    cm = 4e-15
    pull = (cm/2)*(cl-cl_eff)/((c0+cl)*(c0+cl_eff))*1e6
    s.calc("Frequency pulling from the CL mismatch (Cm 4 fF)", "(Cm/2)*(CL-CLeff)/((C0+CL)*(C0+CLeff))", f"{pull:+.1f} ppm")

    def gm(c0_):
        return 4*esr*(2*math.pi*f)**2*(c0_+cl_eff)**2
    g3 = gm(c0max)
    g_cl20 = 4*esr*(2*math.pi*f)**2*(c0max+20e-12)**2
    s.text("Formula (ST AN2867): `gm_crit = 4*ESR*(2*pi*F)^2*(C0+CL)^2`; it must stay below the MCU Gmcritmax. The "
           "classic gain margin is the ratio Gmcritmax/gm_crit (AN2867 recommends the condition is met at worst case ESR).")
    s.calc("gm_crit at C0 max 3 pF, ESR max", f"4*50*(2*pi*16e6)^2*(3p+{cl_eff*1e12:.1f}p)^2", f"{g3*1e3:.2f} mA/V (ratio {gmmax/g3:.2f})")
    s.calc("Sensitivity: gm_crit if the real CL were 20 pF", "4*50*(2*pi*16e6)^2*(3p+20p)^2", f"{g_cl20*1e3:.2f} mA/V (ratio {gmmax/g_cl20:.2f})")
    s.text("The replaced ABM8-16.000MHZ-B2-T (CL 18 pF, ESR 70 Ohm, C0 7 pF max) gave 1.77 mA/V and failed this check (F-10).")
    c0_lim = math.sqrt(gmmax/(4*esr*(2*math.pi*f)**2))-cl_eff
    s.calc("Largest C0 that still meets Gmcritmax", "sqrt(Gmcritmax/(4*ESR*w^2))-CL", f"{c0_lim*1e12:.2f} pF")
    s.check(rep, "C-17a", "gm_crit at datasheet C0 max vs Gmcritmax", g3*1e3, "<=", gmmax*1e3, "mA/V", "HW-018")
    s.check(rep, "C-17b", "Fitted load capacitor vs computed value (within 2 pF)", abs(cfit-c_calc)*1e12, "<=", 2.0, "pF", "HW-018")
    M.gm3, M.gm_cl20, M.xtal_pull = g3, g_cl20, pull


def an18(rep, D, M):
    s = rep.section("AN-18", "Log capacity, duration and flash timing", "SYS-008, FW-007")
    start, end, rec, rate = 0x010000, 0xFFFFFF, 32, 100
    s.inputs([("Log region", "0x010000 to 0xFFFFFF (W25Q128JV, 16 MiB)", "rems_icd.h"),
              ("Record", "32 B at 100 Hz in RECORD mode", "rems_icd.h"),
              ("Flash timing", "page program 3 ms max, 4 KiB erase 400 ms max", "A-03")])
    size = end-start+1
    n = size//rec
    dur = n/rate
    s.calc("Region size", "0xFFFFFF-0x010000+1", f"{size} B ({size/2**20:.4f} MiB)")
    s.calc("Records", "size/32", f"{n}")
    s.calc("Duration", "records/100 Hz", f"{dur:.1f} s = {dur/60:.2f} min")
    s.calc("Write bandwidth", "32 B*100 Hz", f"{rec*rate} B/s")
    pages = rec*rate/256
    s.calc("Page programs", "3200 B/s/256 B", f"{pages:.1f} per s (one every {1e3/pages:.0f} ms)")
    sec_t = 4096/(rec*rate)
    s.calc("Time to fill one 4 KiB sector", "4096/3200", f"{sec_t:.2f} s")
    s.calc("Pre erase window (next sector erased while the current one is half full)", "sector time/2", f"{sec_t/2*1e3:.0f} ms")
    s.calc("Program busy duty, worst case", "12.5*3 ms", f"{pages*3e-3*100:.2f} %")
    s.calc("Endurance", "one erase per sector per full log", "100k full logs")
    s.calc("Boot pointer search", "ceil(log2(records)) reads of 32 B", f"{math.ceil(math.log2(n))} reads")
    s.check(rep, "C-18a", "Log duration vs 85 min", dur/60, ">=", 85.0, "min", "SYS-008")
    s.check(rep, "C-18b", "Sector erase max vs pre erase window", 0.400, "<=", sec_t/2, "s", "FW-007")
    s.check(rep, "C-18c", "Page program max vs one page period (80 ms)", 3e-3, "<=", 256/(rec*rate), "s", "FW-007")
    M.log_n, M.log_min = n, dur/60


def an19(rep, D, M):
    s = rep.section("AN-19", "Host link budget (TLM, HEALTH, LOG dump on UART and USB)", "SYS-002, SYS-003, FW-007")
    uart = 921600/10
    usb = 500e3
    s.inputs([("UART", "921600 baud 8N1 = 92160 B/s", "docs/ICD.md"), ("USB FS CDC", "500 kB/s practical", "A-22"),
              ("Frame", "COBS(8+n+2)+0x00", "rems_icd.h")])
    msgs = [("TLM", 68, 100), ("HEALTH", 40, 1), ("EVENT (burst budget)", 8, 20), ("ACK", 4, 10)]
    rows = []
    tot = 0.0
    for name, p, r in msgs:
        w = wire_len(p)
        bps = w*r
        tot += bps
        rows.append((name, p, 8+p+2, w, r, f"{bps:.0f}", f"{bps/uart*100:.2f}", f"{bps/usb*100:.2f}"))
    ld_p = 4+1+7*32
    ld_w = wire_len(ld_p)
    rows.append(("LOG_DATA (7 records)", ld_p, 8+ld_p+2, ld_w, "400 (4/tick)", f"{ld_w*400:.0f}", f"{ld_w*400/uart*100:.1f}", f"{ld_w*400/usb*100:.1f}"))
    s.table(["Message", "Payload B", "Packet B", "Wire B", "Rate /s", "B/s", "% UART", "% USB"], rows)
    s.calc("TLM on the wire", "COBS(78)+1", f"{wire_len(68)} B, {wire_len(68)*10/921600*1e3:.2f} ms on UART")
    s.calc("Monitoring traffic", "sum of TLM, HEALTH, EVENT, ACK", f"{tot:.0f} B/s = {tot/uart*100:.1f} % UART, {tot/usb*100:.2f} % USB")
    dump4 = ld_w*400+tot
    dump3 = ld_w*300+tot
    s.calc("LOG_DUMP at 4 per tick plus monitoring", "", f"{dump4:.0f} B/s = {dump4/uart*100:.0f} % UART, {dump4/usb*100:.0f} % USB")
    s.calc("LOG_DUMP at 3 per tick plus monitoring", "", f"{dump3:.0f} B/s = {dump3/uart*100:.0f} % UART")
    nmsg = math.ceil(M.log_n/7)
    s.calc("Full log dump time, USB (400 LOG_DATA/s)", "ceil(records/7)/400", f"{nmsg/400:.0f} s = {nmsg/400/60:.1f} min")
    s.calc("Full log dump time, UART (300 LOG_DATA/s)", "ceil(records/7)/300", f"{nmsg/300:.0f} s = {nmsg/300/60:.1f} min")
    s.check(rep, "C-19a", "Monitoring traffic vs 15 % of UART", tot/uart*100, "<=", 15.0, "%", "SYS-003")
    s.check(rep, "C-19b", "Monitoring traffic vs 5 % of USB FS", tot/usb*100, "<=", 5.0, "%", "SYS-003")
    s.check(rep, "C-19c", "LOG_DUMP at ICD pacing (4 per tick) on UART vs 100 %", dump4/uart*100, "<=", 100.0, "%", "FW-007")
    s.check(rep, "C-19d", "LOG_DUMP at 3 per tick on UART vs 100 %", dump3/uart*100, "<=", 100.0, "%", "FW-007")
    s.check(rep, "C-19e", "LOG_DUMP at 4 per tick on USB vs 100 %", dump4/usb*100, "<=", 100.0, "%", "FW-007")
    M.link_uart_pct, M.link_usb_pct, M.tlm_wire = tot/uart*100, tot/usb*100, wire_len(68)
    M.dump_usb_s, M.dump_uart_s = nmsg/400, nmsg/300


def an20(rep, D, M):
    s = rep.section("AN-20", "CAN bus load and bit timing tolerance", "SYS-004")
    br = 500e3
    s.inputs([("Frames", "0x101..0x104, 8 data bytes each, 10 Hz each", "rems_icd.h"),
              ("Bit rate", "500 kbit/s, FDCAN clock 80 MHz", "docs/ICD.md, gen_schematic.py notes"),
              ("Clock", "crystal +/-20 ppm, +/-20 ppm, ageing 5 ppm", "A-21")])
    dlc = 8
    nom = 44+8*dlc+3
    wc = 8*dlc+47+(34+8*dlc-1)//4
    s.calc("Frame length without stuffing (incl. 3 bit IFS)", "44+8*DLC+3", f"{nom} bit")
    s.calc("Frame length worst case stuffing", "8*DLC+47+floor((34+8*DLC-1)/4)", f"{wc} bit = {wc/br*1e6:.0f} us")
    load_n = 40*nom/br*100
    load_w = 40*wc/br*100
    s.calc("Bus load, nominal", "40 frames/s*111 bit/500k", f"{load_n:.2f} %")
    s.calc("Bus load, worst case", "40 frames/s*135 bit/500k", f"{load_w:.2f} %")
    nbt, sjw, ps2 = 16, 2, 2
    df1 = sjw/(20*nbt)
    df2 = min(13, ps2)/(2*(13*nbt-ps2))
    df = min(df1, df2)
    s.calc("Bit timing (example)", "80 MHz/10 = 8 MHz, 16 tq: 1+13+2, SJW 2, sample point 87.5 %", "")
    s.calc("Allowed oscillator tolerance", "min(SJW/(20*NBT), PS/(2*(13*NBT-PS2)))", f"{df*100:.3f} %")
    clk = (20+20+5+abs(M.xtal_pull))*1e-6
    s.calc("Clock tolerance of this node", "tolerance+stability+ageing+pulling", f"{clk*1e6:.0f} ppm")
    s.check(rep, "C-20a", "CAN bus load contribution (worst case) vs 5 %", load_w, "<=", 5.0, "%", "SYS-004")
    s.check(rep, "C-20b", "Allowed tolerance / node tolerance vs 10x", df/clk, ">=", 10.0, "x", "HW-018")
    M.can_load = load_w


def an21(rep, D, M):
    s = rep.section("AN-21", "Buzzer and LED currents", "HW-023")
    led = M.led
    s.inputs([("LED forward voltages and visibility threshold", "see A-23", "A-23"),
              ("+3V3", "3.234 to 3.366 V", "A-10"), ("GPIO high side", "VDD behind 15 to 50 Ohm", "A-23"),
              ("Buzzer", f"R28 {D.val('R28')/1e3:.0f} kOhm to V5_SYS, Q2 BSS138, piezo 20 nF at 4 kHz", "design.py, A-24")])
    rows = []
    for name, d in led.items():
        rows.append((name, d["rref"], f"{d['R']:.0f}", d["src"], d["fam"], f"{d['vf_typ']:.2f}", f"{d['imin']*1e3:.2f}",
                     f"{d['ityp']*1e3:.2f}", f"{d['imax']*1e3:.2f}"))
    s.table(["LED", "R", "Ohm", "Source", "Type", "Vf typ V", "Min mA", "Typ mA", "Max mA"], rows,
            "`Vsource = I*(R+Rout)+Vf(I)`, solved for I (A-23)")
    ratio = led["D5 PWR green"]["ityp"]/led["D7 CAUTION yellow"]["ityp"]
    s.calc("Current ratio green PWR to yellow CAUTION (typ)", "I(D5)/I(D7)", f"{ratio:.1f}:1 (brightness balance is cosmetic, OI-11)")
    gsum = sum(led[k]["imax"] for k in ("D6 RUN green", "D7 CAUTION yellow", "D8 WARNING red", "D9 LOG blue"))
    s.calc("Sum of GPIO LED currents (max)", "I(D6)+I(D7)+I(D8)+I(D9)", f"{gsum*1e3:.2f} mA")
    ibz = 5.0/D.val("R28")
    fb = led_model(D, {"R13": 47.0, "R23": 47.0, "R26": 47.0})
    s.calc("Fallback 47 Ohm for R13, R23, R26 (bench option, TC-HW-17B)", "same model",
           f"D5 {fb['D5 PWR green']['ityp']*1e3:.1f} mA typ, {fb['D5 PWR green']['imax']*1e3:.1f} mA max; "
           f"D6, D9 {fb['D6 RUN green']['ityp']*1e3:.1f} mA typ, {fb['D6 RUN green']['imax']*1e3:.1f} mA max "
           f"(GPIO VOH specified to 8 mA)")
    M.led_fb = fb
    s.calc("R28 current with Q2 on", "5 V/R28", f"{ibz*1e3:.1f} mA, {ibz**2*D.val('R28')*1e3:.0f} mW in R28")
    s.calc("Piezo charge current", "C*V*f", f"{20e-9*5*4000*1e3:.2f} mA")
    s.calc("Average while sounding (50 % duty)", "I_R28/2+C*V*f", f"{(ibz/2+20e-9*5*4000)*1e3:.2f} mA")
    s.calc("Q2 gate drive margin", "VOH min-VGS(th) max", f"{3.15-1.5:.2f} V")
    s.calc("Edge energy per switching", "C*V^2/2", f"{0.5*20e-9*25*1e6:.2f} uJ (pulse limited by RDS(on), tau about 0.1 us)")
    s.check(rep, "C-21a", "D5 PWR green min current vs 0.2 mA visibility", led["D5 PWR green"]["imin"]*1e3, ">=", 0.2, "mA", "HW-023")
    s.check(rep, "C-21b", "D6 RUN green min current vs 0.2 mA visibility", led["D6 RUN green"]["imin"]*1e3, ">=", 0.2, "mA", "HW-023")
    s.check(rep, "C-21c", "D9 LOG blue min current vs 0.2 mA visibility", led["D9 LOG blue"]["imin"]*1e3, ">=", 0.2, "mA", "HW-023")
    gmax = max(d["imax"] for d in led.values() if d["src"] == "GPIO")
    s.check(rep, "C-21d", "Highest GPIO LED current vs 8 mA (STM32G4 VOH specified current)", gmax*1e3, "<=", 8.0, "mA", "HW-023")
    s.check(rep, "C-21f", "D5 PWR LED max current vs 20 mA LED rating", led["D5 PWR green"]["imax"]*1e3, "<=", 20.0, "mA", "HW-023")
    s.check(rep, "C-21e", "R28 dissipation vs 0603 rating", ibz**2*D.val("R28"), "<=", 0.1, "W", "HW-023")


def an22(rep, D, M):
    s = rep.section("AN-22", "Housekeeping dividers, I2C and reset timing", "HW-021, HW-024")
    k_vb = D.val("R19")/(D.val("R18")+D.val("R19"))
    s.calc("VBUS_DET at 5.25 V", "5.25*R19/(R18+R19)", f"{5.25*k_vb:.2f} V")
    s.calc("VBUS_DET at 4.40 V", "4.40*R19/(R18+R19)", f"{4.40*k_vb:.2f} V")
    s.calc("V5_SENSE at V5_TOL high (5.5 V)", "5.5/2", "2.75 V")
    hw = 3.3*D.val("R22")/(D.val("R21")+D.val("R22"))
    s.calc("HW_REV rev A", "3.3*R22/(R21+R22)", f"{hw:.3f} V (+/-1 % ratio: {hw*0.99:.3f} to {hw*1.01:.3f} V)")
    tr = 0.8473*D.val("R59")*100e-12
    s.calc("I2C rise time", "0.8473*Rp*Cbus", f"{tr*1e9:.0f} ns (Fm limit 300 ns)")
    isink = 3.366/D.val("R59")
    s.calc("I2C sink current", "VDD/Rp", f"{isink*1e3:.2f} mA (Fm minimum 3 mA)")
    s.calc("NRST time constant", "40 kOhm*C29", f"{40e3*D.val('C29')*1e3:.1f} ms")
    s.calc("ACK button debounce", "R20*C33", f"{D.val('R20')*D.val('C33')*1e3:.1f} ms")
    rt = D.val("R51")+D.val("R52")
    s.calc("CAN split termination", "R51+R52", f"{rt:.1f} Ohm, common mode pole {1/(2*math.pi*(rt/4)*4.7e-9)/1e3:.0f} kHz")
    s.check(rep, "C-22a", "VBUS_DET at 5.25 V vs VDD min+0.3 V (no clamp current even on a non FT pin)", 5.25*k_vb, "<=", 3.234+0.3, "V", "HW-021")
    s.check(rep, "C-22b", "V5_SENSE at 5.5 V vs VREF+ min 3.234 V", 2.75, "<=", 3.234, "V", "HW-005")
    s.check(rep, "C-22c", "I2C rise time vs 300 ns", tr*1e9, "<=", 300.0, "ns", "HW-024")
    s.check(rep, "C-22d", "I2C pull up sink current vs 3 mA", isink*1e3, "<=", 3.0, "mA", "HW-024")


def an23(rep, D, M):
    s = rep.section("AN-23", "Processing timing and alarm latency", "FW-001, SYS-006, SYS-007")
    s.inputs([("Bus speeds, conversion times, cycles", "see A-28", "A-28"),
              ("Processing", "median of 3 + IIR 10 Hz (AIN), persist 5 at 100 Hz", "docs/ICD.md sections 5 and 7")])
    f = 160e6
    rows = [
        ("ADS1220: 8 conversions, 6 B at 4 MHz + 5 us overhead each", 8*(6*8/4e6+5e-6), 8*(6*8/4e6+5e-6)),
        ("MAX31856: burst read 7 B (avg 0.2 per tick, max 2)", 0.2*(7*8/4e6+5e-6), 2*(7*8/4e6+5e-6)),
        ("INA226: 3 register reads at 400 kHz (blocking, 1.14 per tick)", 1.14*3*54/400e3, 2*3*54/400e3),
        ("MCU ADC 4 channels at 10 Hz", 0.1*20e-6, 20e-6),
        ("Filters, faults, alarms for 14 channels (6000 cycles)", 6000/f, 6000/f),
        ("TLM encode, CRC, COBS (3000 cycles)", 3000/f, 3000/f),
        ("Log record and page program 256 B at 20 MHz (1 per 8 ticks)", 103e-6/8+1000/f, 103e-6+1000/f),
        ("CAN 4 frames (1 tick in 10)", 20e-6/10, 20e-6),
        ("Display dirty regions, worst ui_render 6786 B measured in SIL, 2.71 ms at 20 MHz (1 tick in 20)",
         6786*8/20e6/20, 6786*8/20e6),
        ("HEALTH, commands, housekeeping", 20e-6, 100e-6),
    ]
    avg = sum(r[1] for r in rows)
    wc = sum(r[2] for r in rows)
    s.table(["Task", "Average us per tick", "Worst case us"], [(n, f"{a*1e6:.0f}", f"{w*1e6:.0f}") for n, a, w in rows]
            + [("Total", f"{avg*1e6:.0f}", f"{wc*1e6:.0f}")], "Estimated CPU busy time per 10 ms tick (blocking I/O counted as busy)")
    s.calc("Average load estimate", "sum/10 ms", f"{avg/10e-3*100:.1f} %")
    s.calc("Worst case tick estimate", "sum/10 ms", f"{wc/10e-3*100:.1f} %")
    full = 240*320*2*8/20e6
    s.calc("Full display frame at 20 MHz", "240*320*2 B*8/20 MHz", f"{full*1e3:.0f} ms (F-12: the UI redraws dirty regions only)")
    fs = 200.0
    alpha = 1-math.exp(-2*math.pi*10/fs)
    n_iir = math.ceil(math.log(0.5)/math.log(1-alpha))
    ain = [("Sample spacing per channel (round robin)", 5e-3), ("Conversion", 1.25e-3),
           ("Median of 3 passes the step (2 samples)", 10e-3), (f"IIR reaches 50 % of the step ({n_iir} samples)", n_iir/fs),
           ("Persistence 5 evaluations at 100 Hz incl. tick alignment", 50e-3), ("Next TLM tick", 10e-3),
           ("UART frame time (80 B)", 80*10/921600)]
    tc = [("Conversion in progress when the step occurs", 100e-3), ("Next full conversion", 100e-3),
          ("DRDY to read (next tick)", 10e-3), ("Persistence 5 evaluations", 50e-3), ("Next TLM tick", 10e-3),
          ("UART frame time", 80*10/921600)]
    lat_a = sum(x[1] for x in ain)
    lat_t = sum(x[1] for x in tc)
    s.table(["AIN latency term", "ms"], [(n, f"{v*1e3:.2f}") for n, v in ain] + [("Total", f"{lat_a*1e3:.1f}")],
            "AIN alarm latency, step to 2x the threshold distance (threshold at 50 % of the step)")
    s.table(["TC latency term", "ms"], [(n, f"{v*1e3:.2f}") for n, v in tc] + [("Total", f"{lat_t*1e3:.1f}")],
            "TC alarm latency (MAX31856 auto conversion 100 ms)")
    s.check(rep, "C-23a", "Worst case tick busy time vs 50 % of 10 ms", wc*1e3, "<=", 5.0, "ms", "FW-001")
    s.check(rep, "C-23b", "AIN alarm latency vs 100 ms", lat_a*1e3, "<=", 100.0, "ms", "SYS-006")
    s.check(rep, "C-23c", "TC alarm latency vs 350 ms", lat_t*1e3, "<=", 350.0, "ms", "SYS-007")
    M.cpu_avg, M.cpu_wc, M.lat_ain, M.lat_tc = avg/10e-3*100, wc/10e-3*100, lat_a*1e3, lat_t*1e3


def an24(rep, D, M):
    s = rep.section("AN-24", "Thermal summary and stored energy", "ENV-001, ENV-002, SAF-006, SAF-004")
    i5t, i5m = M.i_v5
    exc_t, exc_m = M.rail_tot["5V_EXC"]
    p_buck_t = M.vout*i5t*(1/0.82-1)
    p_buck_m = M.vout*i5m*(1/0.78-1)
    rows = [
        ("U1 AP63200 + L1 (conversion loss)", p_buck_t, p_buck_m),
        ("D3 OR-ing Schottky", M.vf_typ*i5t, M.vf_max*i5m),
        ("U2 LDO", M.ldo_pd_t, M.ldo_pd_m),
        ("U5 MCU", 3.3*43e-3, 3.3*57e-3),
        ("Display module (in the lid)", 3.3*33e-3, 3.3*46e-3),
        ("U10 MCP2562FD", 5.0*6e-3, 5.0*50e-3),
        ("Other ICs, LEDs, dividers", 0.03, 0.06),
        ("Input path F1, Q1, R2", M.iin_typ_at(12.0)**2*0.51, M.iin_max_at(9.0)**2*0.51),
    ]
    pt = sum(r[1] for r in rows)
    pm = sum(r[2] for r in rows)
    s.table(["Source", "Typ mW", "Max mW"], [(n, f"{a*1e3:.0f}", f"{b*1e3:.0f}") for n, a, b in rows]
            + [("Total inside the enclosure", f"{pt*1e3:.0f}", f"{pm*1e3:.0f}"),
               ("Sensors (outside, from 5V_EXC)", f"{5*exc_t*1e3:.0f}", f"{5*exc_m*1e3:.0f}")])
    rth = 1/(6*M.encl_area)
    s.calc("Enclosure outer box", "A-26", f"{M.encl_src}, A = {M.encl_area:.4f} m2")
    s.calc("Enclosure thermal resistance", "1/(h*A)", f"{rth:.2f} K/W")
    s.calc("Internal air rise typ / max", "Rth*P", f"{rth*pt:.1f} K / {rth*pm:.1f} K")
    s.calc("Surface rise (half of the internal rise, estimate)", "", f"{rth*pm/2:.1f} K")
    tb = 40+rth*pm+90*(p_buck_m*0.95)
    tm = 40+rth*pm+50*3.3*57e-3
    s.calc("AP63200 Tj worst case (40 degC ambient)", "Ta+rise+90*P", f"{tb:.0f} degC")
    s.calc("MCU Tj worst case", "Ta+rise+50*P", f"{tm:.0f} degC")
    s.calc("D3 Tj worst case", "Ta+rise+220*P", f"{40+rth*pm+220*M.vf_max*i5m:.0f} degC")
    s.calc("LDO Tj worst case", "AN-07", f"{M.ldo_tj_m:.0f} degC")
    e1 = 0.5*D.val("C1")*24**2
    s.calc("Largest stored energy: C1 47 uF at 24 V", "C*V^2/2", f"{e1*1e3:.1f} mJ (no battery, no supercapacitor)")
    s.text("Cold junction: the MAX31856 reads its own die temperature, so heat from U1, U2 and D3 must not reach the "
           "thermocouple terminals unevenly (MECH-003). The worst case components stay well below 125 degC.")
    s.check(rep, "C-24a", "Internal air rise at max load vs 10 K", rth*pm, "<=", 10.0, "K", "ENV-002")
    s.check(rep, "C-24b", "Surface rise at max load vs 15 K", rth*pm/2, "<=", 15.0, "K", "SAF-006")
    s.check(rep, "C-24c", "AP63200 Tj worst case vs 125 degC", tb, "<=", 125.0, "degC", "ENV-001")
    s.check(rep, "C-24d", "MCU Tj worst case vs 105 degC (part rated 85 degC ambient)", tm, "<=", 105.0, "degC", "ENV-001")
    e_all = 0.5*(D.val("C1")+D.val("C5")+D.val("C6"))*26**2
    s.check(rep, "C-24e", "Stored energy in C1, C5, C6 at 26 V (upper bound) vs 0.1 J", e_all, "<=", 0.1, "J", "SAF-004")
    M.p_int_t, M.p_int_m = pt, pm


# ================================================================ main
def enclosure_area():
    """Outer surface of the enclosure box in m2 from the mechanical build output (A-26)."""
    try:
        import json
        with open(os.path.join(ROOT, "mechanical", "out", "build_info.json"), encoding="utf-8") as fh:
            o = json.load(fh)["summary"]["outer_mm"]
        x, y, z = o["x"], o["y"], o["z"]
        return 2*(x*y+x*z+y*z)*1e-6, f"{x:.0f} x {y:.0f} x {z:.1f} mm (mechanical/out/build_info.json)"
    except (OSError, KeyError, ValueError):
        return 0.034, "0.034 m2 fallback (mechanical/out/build_info.json not found)"


def build():
    rep = Report()
    D = Design(rep)
    M = Model()
    M.led = led_model(D)
    M.loads, M.rail_tot, M.i_v5 = compute_loads(D, M)

    vout_nom = 0.8*(1+D.val("R5")/D.val("R6"))

    def iin(vin, i5, eta):
        p = vout_nom*i5/eta
        i = p/vin
        for _ in range(5):
            i = (p+i**2*0.51)/vin
        return i
    M.iin_max_at = lambda vin: iin(vin, M.i_v5[1], 0.78)
    M.iin_typ_at = lambda vin: iin(vin, M.i_v5[0], 0.82)
    # enclosure rise needed by AN-07 before the thermal summary (same model as AN-24)
    M.encl_area, M.encl_src = enclosure_area()
    rth = 1/(6*M.encl_area)
    p_typ_est = vout_nom*M.i_v5[0]/0.82-5*M.rail_tot["5V_EXC"][0]
    p_max_est = vout_nom*M.i_v5[1]/0.78-5*M.rail_tot["5V_EXC"][1]
    M.encl_rise_typ, M.encl_rise_max = rth*p_typ_est, rth*p_max_est

    for fn in (an01, an02, an03, an04, an05, an06, an07, an08, an09, an10, an11, an12, an13, an14, an15, an16,
               an17, an18, an19, an20, an21, an22, an23, an24):
        fn(rep, D, M)
    return rep, D, M


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--check", action="store_true", help="exit 1 on a negative margin that is not waived")
    ap.add_argument("--no-write", action="store_true", help="do not write analysis/design_calculations.md")
    ap.add_argument("--quiet", action="store_true", help="print only the summary")
    a = ap.parse_args(argv)
    rep, D, M = build()
    print(rep.render_text(quiet=a.quiet))
    if not a.no_write:
        with open(MD_PATH, "w", encoding="utf-8") as fh:
            fh.write(rep.render_md(D.source, D.used))
        print(f"wrote {os.path.relpath(MD_PATH, ROOT)}")
    if a.check and any(c.failed for c in rep.checks):
        print("CHECK FAILED: negative margin without a design finding")
        return 1
    if a.check:
        print("CHECK PASSED (negative margins listed above are open design findings)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
