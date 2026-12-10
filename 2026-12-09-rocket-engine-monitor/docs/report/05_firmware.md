# Firmware

## Goals

* Acquire 14 channels at fixed rates, filter and calibrate them, and publish
  them at 100 Hz with a validity bit and an age for every channel.
* Detect sensor, converter, rail and firmware faults, raise caution and warning
  with persistence and hysteresis, and never hide a fault behind a stale value.
* Log every 10 ms sample to flash without ever blocking the 100 Hz loop.
* Be testable without hardware: the same core, driver and application code
  runs on the STM32G474 and in a host simulator.

## Layers

| Layer | Path | Depends on | Content |
|---|---|---|---|
| Contract | `include/rems_icd.h`, `include/hal.h` | nothing | Every message layout, enum and fault bit; the hardware abstraction the rest is written against |
| Core | `core/` | contract only | COBS, CRC-16, protocol codec, filters, faults, alarms, config store, flash logger |
| Drivers | `drivers/` | `hal.h` | ADS1220, MAX31856, INA226, W25Q128JV, ST7789; all non blocking (start, poll, read) |
| Application | `app/` | core, drivers, `hal.h` | Scheduler, acquisition, modes and BIT, command handler, telemetry, annunciation, UI |
| Target BSP | `bsp/stm32g474/` | CMSIS, TinyUSB | Startup, clock tree (HSE 16 MHz, PLL 160 MHz), `hal.h` on registers, USB CDC, IWDG |
| Simulator | `sim/` | `hal.h` | `hal.h` on register level device models, signal profiles, display dumps |

The core never includes a driver or the HAL, which is checked by the build: the
`test_core_*` executables link the core alone. All arithmetic is single precision
(`-Wdouble-promotion -Werror`), because the Cortex-M4F FPU has no double.

![Firmware architecture](../architecture/firmware_architecture.png)

## The 10 ms tick

The main loop calls `app_step()` as fast as it can. Each call does one non
blocking step: it services the host link, advances the converter state machines,
runs the 1 ms tasks once per millisecond, and when 10 ms have elapsed runs the
100 Hz frame. A frame that starts 10 ms or more late is counted as an overrun.
The work, in order:

1. **Acquire.** The ADS1220 runs single shot conversions at a data rate of
   1000 SPS, one every 1.25 ms slot in a round robin over AIN1 to AIN4 (800
   conversions per second, 200 Hz per channel, so two samples per channel per
   tick). The two MAX31856 convert continuously (about 10 Hz each) and are read
   on DRDY. The INA226 is read every 10 ms (it converts every 8.8 ms with 4
   averages). The MCU ADC (V5, VEXC, HW_REV, die temperature) is read every
   100 ms.
2. **Filter and calibrate.** Median of 3 against spikes, first order IIR at 10 Hz
   on the analog channels, moving average of 4 on the MCU ADC. Engineering value
   = gain x raw + offset per channel (ICD section 5); AIN channels are ratios of
   the excitation, so excitation drift cancels.
3. **Validity.** Each channel has a valid bit and an age; a channel older than its
   stale limit becomes invalid and its value is sent as NaN. A channel is NaN until
   its first valid sample.
4. **Faults.** 26 fault bits, each with its own debouncer (count or time based,
   ICD section 6). Every set and clear edge becomes an EVENT message.
5. **Alarms.** Caution and warning per channel with a 5 sample persistence and
   hysteresis; warnings latch until ACK. Master state NORMAL, CAUTION or WARNING.
6. **Annunciation.** RUN, CAUTION, WARNING and LOG LEDs, buzzer on WARNING until
   acknowledged, ACK button debounced.
7. **Telemetry.** One TLM frame (68 byte payload, 80 bytes on the wire) per tick on
   USB CDC or UART. Writes never block: a frame that does not fit in the link
   buffer is dropped and counted (`HEALTH.tx_dropped`).
8. **Record.** In RECORD mode a 32 byte record goes into a RAM ring; one 256 byte
   page is programmed every 8 ticks. The next 4 KiB sector is erased when the
   current one is half full, so no record waits for an erase in steady state.
9. **Slow outputs.** CAN summary frames every 10th tick, display refresh every
   20th, HEALTH every 100th.
10. **Watchdog.** The IWDG (250 ms, LSI 32 kHz typical) is kicked at the top
    of every `app_step()` call; tick overruns are counted in HEALTH.

Measured in the simulator, the longest gap between two watchdog kicks over the
90 s fault scenario is 191 ms, set by the blocking display initialisation at
boot; in steady state the nominal run shows 3.4 ms. The busy time of the worst
tick on the target is an estimate of 4.0 ms out of 10 ms (analysis AN-23, check
C-23a), of which 2.71 ms is the worst display redraw measured in the SIL. It has
not been measured on silicon, and the LSI tolerance of the watchdog is an open
item.

## Modes

| Mode | Entered | What runs |
|---|---|---|
| BOOT | reset | clocks, drivers, config load from flash (slot A or B, newest valid CRC wins) |
| BIT | after BOOT, or on command | converter identity and loopback checks, flash ID, rails; failure goes to SAFE |
| MONITOR | BIT passed | acquisition, alarms, telemetry, CAN, display |
| RECORD | command | MONITOR plus flash logging |
| CAL | command | MONITOR with channel alarms inhibited and calibration commands enabled; faults still drive the master state |
| SAFE | BIT failure or command | telemetry and HEALTH only, no recording, excitation off |

Commands that are not allowed in the current mode are answered with `BAD_STATE`
(ACK_ALARMS is accepted in every mode, SAFE included). Every intact command gets
exactly one ACK: `BAD_LEN` for a payload of the wrong length, `UNKNOWN` for an
unknown id. Frames with bad COBS, a bad CRC or fewer than 8 bytes are transport
errors: dropped without an ACK and counted (ICD section 2). Configuration is
saved to the older of two flash slots (A and B), so a power loss during a save
keeps the previous configuration.

## Link and logging

* **Framing:** COBS with a 0x00 delimiter, 8 byte header (id, flags, sequence,
  time in ms), CRC-16/CCITT-FALSE. Payloads are serialised byte by byte in
  little endian, never by copying structs.
* **Log:** 16 MiB NOR flash, config in two sectors (A/B), records from 0x010000:
  522240 records, 87.0 minutes at 100 Hz. The write pointer is found at boot by
  a binary search for the first erased record; an interrupted erase or program
  is detected and skipped. `LOG_DUMP` streams records after its ACK, at most 4
  LOG_DATA per tick and only when the link buffer keeps room for two TLM frames,
  so TLM is never starved (on the UART fallback the link sets the pace, about 3
  per tick, analysis F-06).
* **CAN:** classic CAN 500 kbit/s on FDCAN2, four summary frames (ids 0x101 to
  0x104) at 10 Hz, 1.1 % bus load.

## Target build

`firmware/bsp/stm32g474/` builds the full application for the STM32G474 with
`arm-none-eabi-gcc` against pinned commits of ST's CMSIS device headers and
TinyUSB. Vendor code is referenced, not copied. The schematic names the
RET6 (512 KiB flash); JLCPCB assembly fits the RBT6 (128 KiB, same datasheet
and pinout) because the RET6 was out of stock, so the image is linked for
128 KiB and runs on both. The build links with zero warnings; the image uses
39 252 bytes of the 128 KiB flash (30.0 %) and 18 312 bytes of the 128 KiB RAM
(14.0 %). The same image, with SHA256 sums and French flashing instructions,
is in `firmware/release/`. `make verify` rechecks every register constant copied into the BSP
against the ST headers. `tools/check_pinmap.py` checks every pin in `board.h`
against the schematic net and the alternate functions of the KiCad STM32G474RETx
symbol (PASS, 43 pins plus 7 reset state pins).

Nothing has been flashed: no board exists, and no programmer tool is installed in
the build environment. The open target items (I2C timing value, ADC sampling
times, LSI tolerance of the watchdog, HSE start margin, SPI timing at 20 MHz, DFU
entry, USB VID/PID placeholder 0xCAFE/0x4010) are listed in the BSP README and in
the open issues chapter.

## Software in the loop

`sim/` implements `hal.h` on a host with register level models of the ADS1220,
MAX31856, INA226, W25Q128JV and ST7789. Signal profiles drive the models
(nominal, ramps, open thermocouple, over temperature, bus overvoltage); the
simulated board writes the real byte stream to stdout, so the Python bridge and
the dashboard can run against it exactly as against hardware:

```
make -C firmware sil
firmware/build/rems_sil --duration 60 --profile faults --lcd-dump /tmp/lcd > run.bin
python3 tools/icd_ref.py --decode < run.bin
```

The display model renders what the firmware writes over SPI into images:

![Simulated display, fault sequence](../../firmware/sim/screens/faults_sequence_t25_to_t60.png)

*Display dumps at T+25, 30, 35, 45, 55 and 60 s of the `faults` profile, left to
right: caution for the default configuration (no configuration saved yet); TC2
open circuit (caution, channel shown as dashes); TC1 over temperature at
214.3 degC (warning); TC1 warning still latched after the value came back, until
acknowledged; bus undervoltage at 8.50 V (warning); after ACK, the caution that
is still active remains. Rendered from the simulated display memory over the SPI
traffic the firmware wrote, not a mock up.*

## Tests

`make -C firmware test sil` builds and runs 15 test executables with
AddressSanitizer and UndefinedBehaviorSanitizer, `-Werror` and `-Wpedantic`:

| Group | What is tested |
|---|---|
| core | COBS and CRC against reference values and random round trips; every payload codec against the golden vectors generated by the independent Python reference (`tools/icd_ref.py`); filters; fault debouncers and alarm rules 1 to 5; config A/B slots with corruption and power loss cases; logger boot search, pre erase ahead of the write pointer, records across page and sector boundaries, full log, interrupted erase and program |
| drivers | each driver against its register model: configuration sequences, conversions, fault flags, timeouts, SPI error paths, flash program and erase timing |
| SIL | the whole application: nominal run, fault scenario with expected EVENT and master state timeline, RECORD and LOG_DUMP round trip, command handling and malformed frames, UI rendering budget |

Results, counts and the exact commands are in the test and validation report.
