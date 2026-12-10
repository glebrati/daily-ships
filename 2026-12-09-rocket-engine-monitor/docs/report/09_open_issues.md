# Open issues and next steps

Everything in this report was produced and checked without hardware. This
chapter lists what is still open, in the order it has to be closed: first the
items that block ordering rev A, then the bring up checks, then the rev B
changes. Each item points to where it is tracked in detail.

## 1. Before ordering rev A boards

Still open:

| ID | Item | Why it matters | Action | Tracked in |
|---|---|---|---|---|
| Layout review | The board was autorouted (Freerouting) | The router meets every rule but does not know which nets are sensitive | Have a person review the AIN and thermocouple routing, the SPI1 lines on In2.Cu and the buck loop. Bench checks TC-HW-10E (SPI crosstalk) and TC-HW-10F (buck noise at the ADC) exist for this | hardware/fab/README.md |
| I-22 | U2 (AP7361C-33E-13) stock at JLCPCB | 5 in stock on 2026-12-09, 0 on 2026-12-10; no pin compatible part was found there | Run `python3 hardware/bom/jlcpcb.py --check N` on the order day; if short, leave U2 unplaced and solder it by hand from a DigiKey or Mouser order | hardware/bom/ISSUES.md |
| I-21 | JLCPCB assembly substitutions | Stock forced U5 STM32G474RBT6 (128 KB flash) instead of RET6, and equivalent codes for D1, F1, SW1 to SW4, J2, U8 and U9 | None if the stock check passes; the firmware is linked for 128 KB | hardware/bom/jlcpcb.py |
| DFU | USB DFU on a factory fresh STM32G474 | The BOOT0 pin is honoured only if option bit nSWBOOT0 is 1; the factory value could not be confirmed from ST sources here | If DFU does not enumerate, flash once with an ST-LINK on J2 and set nSWBOOT0 | firmware/release/README.md |
| I-11 | CL21A226MAQNNNE (C5 to C7) | Listed obsolete by DigiKey and Mouser, still stocked by JLCPCB; effective capacitance at 5 V DC bias not checked | Low impact: bulk capacitors with margin (AN-05). Use CC0805MKX5R8BB226 if it disappears | ISSUES.md |
| I-15 | J2 shrouded debug header | The STLINK-V3MINIE cable (STDC14) does not fit a shrouded 10 pin header | Use the STLINK-V3SET MIPI10 cable or the STDC14 to 10 pin adapter in the bench kit; USB DFU needs no probe | ISSUES.md |
| I-04 | TL3342 lifecycle | Distributors disagree (obsolete versus active); the footprint is correct | Assembly uses TL3342F260QG (in stock, same series); for spares buy from a distributor that lists it active | ISSUES.md |

Closed on 2026-12-09 with manufacturer datasheets:

* **OI-01 / F-10, I-23** Crystal. The ABM8-16.000MHZ-B2-T failed the
  oscillator check at its datasheet maxima (critical gm 1.77 mA/V against the
  STM32G474 Gmcritmax of 1.5 mA/V). Y1 is now the YXC X322516MLB4SI (CL 9 pF,
  ESR 50 Ohm, C0 3 pF max) with 8.2 pF C0G load capacitors: 0.30 mA/V, a ratio
  of about 5 (AN-17). Same 3225 footprint, placement and copper unchanged.
* **I-05** SW4 lead form: gull wing, pad rows 8.60 mm apart on the CTS 219
  drawing, matching the 8.61 mm footprint.
* **OI-13** RC1206FR-074K7L: 0.25 W at 70 degC on the Yageo datasheet, so the
  F-01 miswire claim stands.
* **I-20** The six MPNs that were only decoded are now checked or no longer
  used.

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
6. Any routing change from the layout review and the bench crosstalk and
   noise checks.
7. 3D models for the 13 parts without one, so the board STEP is complete.
8. Replace U2 and C5 to C7 if their stock or lifecycle status gets worse
   (I-22, I-11).

## 6. Hardware test campaign

The test plan (`docs/test_plan.md`) has the procedures. Sixteen
requirements can only be closed on hardware. The campaign starts with a
current limited bench supply (0.25 A, 1.0 A only for the excitation short
test TC-HW-08B), no sensors, and the first power on checklist of the BSP
README. Sensor signals are safe and low energy: potentiometers on the AIN inputs, a
thermocouple simulator or a thermocouple in warm water, and a pressure sensor
of at most 100 kPa driven by a hand syringe in a closed volume that cannot
exceed 100 kPa gauge (safety and test policy, section 5.4).
