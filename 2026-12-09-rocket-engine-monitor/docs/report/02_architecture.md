# System architecture

## What the system is

REMS (Rocket Engine Monitoring System) is a ground support style data acquisition
unit. It reads temperatures, pressures, voltages and currents, checks them against
limits, raises caution and warning annunciation, logs everything at 100 Hz and
streams it to a browser dashboard. It is built around one board, REMS-DAQ-01, in
an aluminium or printed enclosure, plus host software.

It only measures. There is no output able to drive an igniter, a valve or any
actuator: the only things the board switches are its own LEDs, a buzzer and a
current limited 5 V excitation rail for passive sensors (TPS2051C, 0.5 A
continuous, current limit about 1 A, switched off by firmware within about 22 ms
of a short, AN-08). Every input is exercised on the bench with low voltage sources,
potentiometers, a thermocouple simulator or a hand syringe on a 0 to 100 kPa
sensor (see the safety and test policy chapter).

![System architecture](../architecture/system_architecture.png)

## Partitioning

| Block | Parts | Job |
|---|---|---|
| Bench stimuli | Type K thermocouples or a simulator, MPX5100 class pressure sensors, 10 kOhm pots, bench supply | Stand in for engine instrumentation at safe levels |
| Input protection and conditioning | TVS per input, 1 MOhm pull down (open input detection), 4.7 kOhm series + BAT54S clamp, 1 kOhm / 10 nF C0G anti alias (2.8 kHz), TC common and differential mode filters | Survive a +24 V miswire on any input, keep RF and switching noise out of the converters |
| Converters | ADS1220 24 bit (4 AIN, ratiometric to 5V_EXC), 2 x MAX31856 (thermocouples with cold junction), INA226 (bus V, I, P), STM32 internal ADC (rails, die temperature) | Digitise at the source, with diagnostics built into each converter |
| Processing | STM32G474RET6, Cortex-M4F at 160 MHz, 16 MHz crystal | 100 Hz acquisition, filters, calibration, faults, alarms, logging, links |
| Links | USB-C full speed CDC (primary), UART 921600 Bd on a 3 pin header (fallback), CAN 500 kbit/s via MCP2562FD (four summary frames at 10 Hz), SWD | Telemetry and commands to the ground segment, summary data to other bus users |
| Storage and HMI | W25Q128JV 16 MiB NOR flash, 5 LEDs, buzzer, ACK button, off board ST7789 240 x 320 display, Qwiic I2C | 87 minutes of 100 Hz records, local annunciation |
| Power | PTC, SMBJ24CA, P-FET reverse protection, 50 mOhm Kelvin shunt, AP63200 buck (5.31 V), Schottky OR with USB VBUS, 3.3 V LDO, ferrite filtered analog rails | 9 to 24 V input, USB only operation for programming |
| Ground segment | `bridge.py` (serial, SIL or replay to SSE), browser dashboard | Live display, history, commands, log download |

![Power tree](../architecture/power_tree.png)

## Architecture decisions

Each decision lists the alternatives that were considered and why they lost.
Numbers come from `analysis/design_calculations.md` (AN-xx) and the datasheets
cited in the BOM.

| # | Decision | Alternatives | Why this one |
|---|---|---|---|
| AD-1 | STM32G474RET6 | STM32F405, RP2040, ESP32-S3 | FPU, FDCAN, crystal less USB (HSI48 + CRS), five 12 bit ADCs and a very mature free toolchain (CMSIS, TinyUSB). RP2040 has no CAN and no FPU. ESP32-S3 brings radio and an RTOS the job does not need and a weaker ADC. F405 works but is older and has no CAN FD path for a rev B. |
| AD-2 | External ADS1220 for the analog inputs | MCU ADC only, ADS1115, ADS1256 | 24 bit delta sigma with PGA and an external reference input, so pressure and pot channels are measured ratiometrically to the excitation rail and its drift cancels (AN-11). ADS1115 has no external reference input. ADS1256 costs several times more for speed the 100 Hz loop does not use. |
| AD-3 | MAX31856 per thermocouple | MAX31855, op amp + MCU ADC, ADS1220 second unit | Cold junction compensation, linearisation, 50/60 Hz rejection and open, short and range fault flags in one part (AN-14). Each MAX31855 variant handles one fixed thermocouple type and has no mains rejection filter. A discrete front end would need its own cold junction sensor and more calibration. |
| AD-4 | INA226 on a 50 mOhm Kelvin shunt | MCU ADC with a current amplifier, INA219 | 36 V common mode, 16 bit, bus voltage and power in one I2C part, 1.25 mV bus LSB and about 50 uA current LSB (AN-09). INA219 is limited to 26 V, too close to a 24 V supply with transients. |
| AD-5 | USB CDC primary, UART fallback, CAN for summaries | Ethernet, RS-485, Wi-Fi | USB needs no adapter on a laptop and carries 100 Hz telemetry at 1.7 % of full speed (AN-19). The UART survives a broken USB stack. CAN mirrors the four most important values to other GSE equipment at 1.1 % bus load (AN-20). Wireless is deliberately absent from a safety monitor. |
| AD-6 | COBS framing, CRC-16/CCITT-FALSE, little endian packed payloads | Text (CSV, JSON), protobuf, MAVLink | Binary keeps 100 Hz frames at 80 bytes on the wire. COBS gives an unambiguous 0x00 frame delimiter so the receiver resynchronises after any byte loss. A one page ICD with golden vectors is easier to verify in three languages (C, Python, JavaScript) than a code generated protocol. |
| AD-7 | 100 Hz super loop, no RTOS | FreeRTOS, Zephyr | One periodic job with fixed order is easy to reason about and to replay in simulation: CPU estimate 8 % average, 33 % worst tick (AN-23). Non blocking drivers keep every step bounded. An RTOS becomes worth it if networking or a file system is added. |
| AD-8 | Portable core behind `hal.h`, two implementations | Vendor HAL everywhere | The same core, drivers and app code run on the STM32 and in a host software in the loop simulator with register level device models, so most of the firmware is tested before any board exists. |
| AD-9 | Raw NOR flash log of 32 byte records | microSD with FAT, FRAM | No file system to corrupt on power loss, deterministic page programming (one page every 8 ticks), 16 MiB for 87 minutes at 100 Hz (AN-18). microSD adds a connector, a file system and card quality variance. |
| AD-10 | Buck to 5.31 V then LDO to 3.3 V, Schottky OR with USB | Single LDO from VIN, buck direct to 3.3 V | An LDO from 24 V would dissipate watts. The 5 V rail is needed anyway for sensor excitation and CAN. The LDO after the buck gives a clean 3.3 V and analog rails behind ferrites (AN-03, AN-07). |
| AD-11 | P-FET reverse polarity protection | Series Schottky, no protection | No 0.4 V drop and no diode heating at full load; a 10 V zener keeps Vgs inside the rating at 24 V input (AN-16). |
| AD-12 | Off board display on a header | On board display | Keeps the PCB at 100 x 76 mm and lets the enclosure place the display in the lid; the display is optional for operation. |

## Firmware structure in one view

![Firmware architecture](../architecture/firmware_architecture.png)

The firmware chapter details each layer. Two properties shape the whole system:

* **One interface definition.** `firmware/include/rems_icd.h` fixes every byte of
  every message. The Python bridge, the dashboard and the simulator decode the
  same golden vectors (`docs/icd_vectors.json`) in their unit tests, so a layout
  change that is not made everywhere fails a test.
* **One timing source.** Everything happens inside a 10 ms tick in a fixed order:
  acquire, filter and calibrate, validity, faults, alarms, annunciation,
  telemetry, logging, slow outputs, watchdog.

![Data flow and timing](../architecture/data_flow_timing.png)

## Fault containment

| Failure | Detected by | System response |
|---|---|---|
| Sensor open or shorted | MAX31856 fault register, 1 MOhm pull down on AIN (reads near 0 V, AN-13) | Channel marked invalid, fault bit, EVENT message, CAUTION |
| Value outside limits | Alarm engine: persistence of 5 samples, hysteresis | CAUTION or WARNING (latched until ACK), buzzer on WARNING |
| Converter not answering | Driver timeouts and stale counters per channel | Channel invalid after its stale limit, fault bit |
| Rail out of window | MCU ADC on V5, VEXC, VDDA; INA226 bus voltage | Fault bit; excitation switch flag from TPS2051C |
| Firmware hang | Independent watchdog at 250 ms | Reset, reset cause reported in INFO and EVENT |
| Link loss | Host side frame timeout; CRC failures counted | Board keeps logging; dashboard shows link lost |
| Boot self test failure | BIT of converters, flash, rails | SAFE mode: no recording, telemetry still flows |

## Where to find the rest

* Requirements and their verification method: requirements chapter.
* Every number above: design calculations chapter, by AN identifier.
* Message layouts, rates, limits and fault table: interface control document.
* What has been verified, how, and what still needs hardware: test and validation report.
