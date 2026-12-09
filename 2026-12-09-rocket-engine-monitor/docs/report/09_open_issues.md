# Open issues and next steps

Everything in this report was produced and checked without hardware. This
chapter lists what is still open, in the order it has to be closed: first the
items that block ordering rev A, then the bring up checks, then the rev B
changes. Each item points to where it is tracked in detail.

## 1. Before ordering rev A boards

| ID | Item | Why it matters | Action | Tracked in |
|---|---|---|---|---|
| OI-01 / F-10 | Crystal C0 of ABM8-16.000MHZ-B2-T | The oscillator gain margin holds only if C0 is below about 4.5 pF; at the family maximum (7 pF) the critical gm exceeds the STM32G474 limit | Get C0 for the exact part number, or choose a 16 MHz crystal with ESR at most 50 Ohm or CL 10 pF | analysis F-10 |
| I-05 | SW4 lead form | The footprint is now the KiCad CTS 219 land pattern (gull wing, 8.61 mm row span). The J lead variant needs 6.73 mm | Confirm on the CTS 219 drawing for 219-2MST | hardware/bom/ISSUES.md |
| OI-13 | 0.25 W rating of RC1206FR-074K7L | The ±24 V miswire claim on AIN (F-01) relies on it | Read the Yageo datasheet | analysis A-32 |
| I-11 | CL21A226MAQNNNE (C5 to C7) | One source calls it obsolete; the effective capacitance at 5 V DC bias was not checked | Check lifecycle and the DC bias curve, or use the Yageo alternative | ISSUES.md |
| I-04 | TL3342F160QG lifecycle | Distributors disagree (obsolete versus active). The footprint itself is correct | Buy from a distributor that lists it active | ISSUES.md |
| I-15 | J2 shrouded debug header | The STLINK-V3MINIE cable may not fit a shrouded 10 pin header | Order the STDC14 to 10 pin adapter in the bench kit, or the unshrouded FTSH-105-01-F-DV | ISSUES.md |
| I-20 | Parts with unverified specifications | Six MPNs were decoded, not checked against a datasheet | Check each datasheet | ISSUES.md |
| Layout review | The board was autorouted (Freerouting) | The router meets every rule but does not know which nets are sensitive | Have a person review the AIN and thermocouple routing, the SPI1 lines on In2.Cu and the buck loop. Bench checks TC-HW-10E (SPI crosstalk) and TC-HW-10F (buck noise at the ADC) exist for this | hardware/fab/README.md |

## 2. Design findings still open

| ID | Finding | Status |
|---|---|---|
| F-02 | An open AIN input may read a ratio of 0.03 to 0.16, above the 0.02 open detection threshold, because of ADS1220 input current and clamp leakage into the 1 MOhm pull down | Verify on hardware (TC-HW-10A). Options: burn out current source diagnostic in a 1 Hz slot, or a 100 to 220 kOhm pull down |
| F-04 | The worst case V5_SYS tolerance stack plus measurement error can cross the 4.75 V caution limit | Accepted. Trim the V5 gain in CAL mode on the first board (OI-12) |
| F-07 | The SMBJ24CA clamp at its rated pulse current exceeds the AP63200 35 V absolute maximum | Accepted for a bench instrument; not protected against automotive load dump |
| F-08 | The excitation terminals have no overvoltage protection | Controlled by procedure. Rev B: series PTC and 6 V TVS (OI-10) |
| F-09 | On USB power alone, V5_SYS is below the range of TPS2051C, MCP2562FD and the pressure sensor supply | By design: USB only mode is for programming and dashboard checks, and the firmware reports the degraded state |
| F-11 | Q1 reverse polarity margin is 20 % at 24 V | Accepted with a current limited bench supply |
| F-13 | AIN alarm latency is 92 ms against 100 ms | Margin can be gained in firmware: lower the persistence on fast channels or raise the IIR cut off |
| OI-02 to OI-08, OI-11, OI-12 | Datasheet confirmations and first board measurements | analysis/design_calculations.md, open items |

## 3. Firmware and target items not verified

The firmware has run only on the host, in unit tests and in the software in
the loop simulator. It has never run on an STM32G474.

* **Common mode risk in the SIL.** The register models in `firmware/sim/` and
  the drivers in `firmware/drivers/` were written from the same reading of the
  ADS1220, MAX31856, INA226, W25Q128JV and ST7789 datasheets. A misread
  register would pass every SIL test. A line by line datasheet review of each
  driver, then bring up on hardware, are needed before trusting the drivers.
* **BSP items** (firmware/bsp/stm32g474/README.md section 11): I2C2 TIMINGR,
  ADC sampling times, LSI tolerance (real IWDG window), HSI accuracy for CAN
  in the HSE fallback, USB DFU through the system bootloader, HSE start up
  margin, SPI timing at 20 MHz.
* **USB VID/PID 0xCAFE/0x4010** is a test placeholder. A real product needs an
  assigned identifier.
* **Timing on silicon.** Tick busy time (4.0 ms estimated), TLM jitter, alarm
  latency and watchdog margins are estimates or simulated time, not
  measurements.

Closed during integration: pin to net mapping (`tools/check_pinmap.py`, PASS)
and every alternate function number (14 of 14 against a CubeMX derived table).

## 4. Mechanical items

* **J4 and J5 are 1.4 mm apart.** A standard USB-C overmold (about 12 mm wide)
  touches the CAN plug. Use a slim USB-C cable on rev A; move J4 at least
  4 mm away from J5 on rev B.
* Heights of J4, J7, BZ1, F1, U11 and the test points are placeholders,
  because KiCad 7.0.11 has no 3D model for them. Check each against its
  drawing before printing the lid.
* SW4 (CAN termination) can only be reached with the lid off.
* Buzzer loudness through the lid grille is untested.
* Nothing has been printed or fitted. The interference check is model level
  only.

## 5. Rev B change list

1. Excitation terminal protection: series PTC and 6 V TVS on 5V_EXC at the
   connector bank (F-08, OI-10).
2. AIN open input detection: lower pull down or burn out diagnostic, decided
   from TC-HW-10A (F-02).
3. Move J4 at least 4 mm from J5.
4. A keyed or different connector for CAN, so a CAN cable cannot go into an
   AIN port (I-17).
5. Unshrouded debug header if the adapter is awkward (I-15).
6. Crystal choice settled by OI-01.
7. Any routing change from the layout review and the bench crosstalk and
   noise checks.
8. 3D models for the 13 parts without one, so the board STEP is complete.

## 6. Hardware test campaign

The test plan (`docs/test_plan.md`) has the procedures. Seventeen
requirements can only be closed on hardware. The campaign starts with a
current limited bench supply (0.25 A, 1.0 A only for the excitation short
test TC-HW-08B), no sensors, and the first power on checklist of the BSP
README. Sensor signals are safe and low energy: potentiometers on the AIN inputs, a
thermocouple simulator or a thermocouple in warm water, and a pressure sensor
of at most 100 kPa driven by a hand syringe in a closed volume that cannot
exceed 100 kPa gauge (safety and test policy, section 5.4).
