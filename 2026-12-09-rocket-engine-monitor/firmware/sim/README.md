# REMS software in the loop (SIL) simulator

The SIL runs the unmodified REMS application (`app/*.c`, `core/*.c`, `drivers/*.c`) on a
host PC. `sim/hal_sim.c` implements every function of `include/hal.h` on a simulated
clock and routes the buses to register level models of the board's chips. The firmware
cannot tell it is not on the STM32: it sends the same SPI bytes, polls the same DRDY pins
and writes the same ICD byte stream.

No physical board exists yet. Everything below is simulation; nothing here has been
measured on hardware.

## Quick start

```sh
make -C firmware sil test            # build build/rems_sil, run every unit and SIL test
cd firmware
./build/rems_sil --duration 60 --profile faults --lcd-dump /path/to/lcd > out.bin
python3 ../tools/icd_ref.py --decode < out.bin | head
python3 sim/tools/ppm2png.py --out sim/screens /path/to/lcd/lcd_t035.ppm
```

Live dashboard: `./build/rems_sil --realtime --duration 0 --profile faults` paces
simulated time to the wall clock, streams frames on stdout and accepts host commands on
stdin (for example through a small bridge to a WebSocket or a pseudo terminal).

## Command line

| Option | Meaning |
|---|---|
| `--duration S` | simulated seconds to run (default 60, `0` = until interrupted) |
| `--realtime` | pace simulated time to the wall clock (default: as fast as possible) |
| `--seed N` | seed for every noise source (default 1); a run is reproducible per seed |
| `--profile nominal\|faults` | signal profile (below) |
| `--inject NAME@T[+D]` | add one scripted injection at T seconds, optional duration D; repeatable |
| `--flash FILE` | back the 16 MiB NOR array with a file (created if missing, written through) |
| `--lcd-dump DIR` | write `DIR/lcd_tNNN.ppm` every 5 s of simulated time |
| `--can-log FILE` | log every CAN frame as `t_s id len bytes` |

stdout carries only ICD frames (binary). stdin is polled without blocking, at most once
per simulated millisecond. A summary (simulated and wall time, link bytes, CAN frames,
largest watchdog gap, SPI misuse count) goes to stderr at the end.

`--flash FILE` survives restarts, so a second run boots with the configuration and log
written by the first one (for example after `SAVE_CONFIG`).

## Time model

One 64 bit nanosecond clock. It moves only when:

1. the firmware calls `hal_delay_us()`;
2. a bus transfer happens: 8 bit times per SPI byte at the bus clock (SPI1 4 MHz, 2 us
   per byte; SPI2 display and SPI3 flash 20 MHz, 0.4 us per byte), `(bytes + 1) x 9` bit
   times per I2C transaction at 400 kHz;
3. small fixed costs for polling: `hal_in()` and `hal_millis()` 0.1 us, `hal_adc_read()`
   2 us, so a busy wait on any of them always progresses;
4. the runner calls `sim_step_done()` after every `app_step()`: 20 us
   (`SIM_STEP_COST_NS`) for the code the models do not see;
5. a test calls `sim_advance_ns()`.

So a slow transfer delays the loop exactly as it would on the board: a full display frame
costs 61 ms, a 3 ms UI update shows up as 3 ms of loop time. Device timing (conversion
times, program and erase busy times, the excitation fault deglitch) is evaluated against
the same clock.

## Device models

Every model is a separate file with no HAL symbol in it; `hal_sim.c` passes the current
time and the analog inputs in. Register details that could not be checked against the
datasheets while writing this are marked "from datasheet memory, verify" in the source.

| Model | File | What is modelled |
|---|---|---|
| ADS1220 | `ads1220_model.c` | RESET, START/SYNC, POWERDOWN, RDATA, RREG, WREG; 4 config registers; single shot and continuous conversion with the conversion time in sim time; DRDY; every MUX code including the (VREFPx-VREFNx)/4 and (AVDD-AVSS)/4 monitors; gain; reference selection; 3 uV rms noise; DOUT high Z with CS high |
| MAX31856 x2 | `max31856_model.c` | full register map, 0x80 write bit, address auto increment, automatic and one shot conversion timing (169 ms first, 98 ms period at 50 Hz), LTCB 19 bit and CJ 14 bit formats, SR with OPEN, range and threshold faults, comparator and interrupt fault modes, MASK, DRDY and FAULT pins |
| INA226 | `ina226_model.c` | register pointer, MFG and DIE ids, CONFIG with reset bit, conversion period AVG x (VBUSCT + VSHCT), CAL, current register = shunt x CAL / 2048 and power register computed the way the device does, CVRF flag |
| W25Q128JV | `w25q_model.c` | 16 MiB array, optional file backing, JEDEC EF 40 18, RDSR1 with BUSY and WEL, WREN/WRDI and the WEL rules, page program with AND semantics and wrap inside the page, 4K/32K/64K/chip erase, busy times in sim time (typical, or worst case for tests), commands ignored while busy, power down and release |
| ST7789V | `st7789_model.c` | CASET, RASET, RAMWR into a 240 x 320 RGB565 frame buffer, sleep, display on/off, inversion, MADCTL BGR bit, reset pin, command timing checks, byte counter, PPM dump |

## Board behaviour in `hal_sim.c`

* Excitation: 5V_EXC = V5 minus 5 mV while `EXC_EN` is on, 0 V when off. During an injected
  overcurrent the output collapses to 0.35 V and the TPS2051 FLT input asserts after an 8 ms
  deglitch (ICD: 6 to 12 ms); FLT releases when `EXC_EN` goes off or the overcurrent ends.
  `EXC_EN` does nothing else.
* Sensors are ratiometric: AINx = ratio x 5V_EXC, REFP0 = 5V_EXC, AVDD = V5. An open
  connector reads 0 V (the 1M pulldown). Without excitation every ratio reads 0.
* INA226 shunt voltage = IBUS x 50 mOhm, bus voltage = VBUS.
* MCU ADC: V5_SENSE = V5/2, VEXC_SENSE = 5V_EXC/2, VDDA and die temperature from the
  profile, HW_REV pin 3.30 V.
* Link: an emulated USB CDC IN buffer of 2048 bytes draining at 1 MB/s, so
  `hal_link_tx_free()` behaves like a real buffer.
* CAN frames are accepted (never bus off) and optionally logged.
* Identity: reset cause POR, uid `0x53494C00 0 0`, hardware revision 0xFF.
* Watchdog: kicks are recorded; the largest gap is reported (the SIL does not reset).
* Two devices selected on the same SPI bus, or a transfer outside begin/end, is counted
  as an SPI error.

## Signal profile

Purely synthetic numbers with neutral phase names. Every signal is a pure function of
(seed, time, injections), so the result does not depend on how often the firmware polls.

| Phase | Time | Content |
|---|---|---|
| PRETEST | 0 to 10 s | TC about 22 degC, P1 and P2 at 0 kPa (ratio 0.04), pots at 35 % and 62 % |
| RAMP | 10 to 20 s | P1 to 60 kPa, P2 to 40 kPa (linear), TC1 first order toward 120 degC (tau 5 s), TC2 toward 65 degC |
| STEADY | 20 to 40 s | plateau with more noise and a small 0.7 Hz pressure ripple |
| SHUTDOWN | 40 to 50 s | pressures decay (tau 1.5 s), temperatures start to fall |
| COOLDOWN | after 50 s | slow return to ambient |

Bus 12.0 V, 0.20 A; V5 5.02 V; VDDA 3.30 V; die 33 to 37 degC; cold junctions 24 degC.

The `faults` profile adds: `TC2_OPEN@25`, `TC1_HOT@32+3` (excursion toward 215 degC),
`AIN4_OPEN@36`, `EXC_OC@45+1`, `VBUS_SAG@52+3` (8.5 V), `ACK@58+0.2` (button press).

Injections for `--inject NAME@T[+D]` (default duration in brackets, "end" = until the end):
`TC1_OPEN`, `TC2_OPEN` (end), `TC1_HOT`, `TC2_HOT` (3 s), `AIN1_OPEN`..`AIN4_OPEN` (end),
`AIN1_SHORT`..`AIN4_SHORT` (ratio 0.995, end), `EXC_OC` (1 s), `VBUS_SAG` (8.5 V, 3 s),
`VBUS_UV` (7.5 V, 3 s), `VBUS_OV` (29 V, 3 s), `IBUS_HIGH` (0.70 A, 3 s), `V5_LOW` (4.40 V,
3 s), `VDDA_LOW` (3.12 V, 3 s), `MCU_HOT` (105 degC, 5 s), `ACK` (0.2 s), `INA_NACK`,
`ADS_NODRDY`, `TC1_STUCK`, `TC2_STUCK` (no more conversions), `TC1_DEAD`, `TC2_DEAD`
(MISO stuck high), `FLASH_DEAD` (all end).

## Display dumps

`--lcd-dump DIR` writes what the panel shows (black while the backlight is off or the
controller sleeps) as binary PPM. `sim/tools/ppm2png.py` converts them (pillow):

```sh
python3 sim/tools/ppm2png.py --out sim/screens DIR/lcd_t010.ppm DIR/lcd_t035.ppm
python3 sim/tools/ppm2png.py --sheet sheet.png DIR/*.ppm
```

`sim/screens/` holds reference screenshots taken from `build/rems_sil` with seed 1:

| File | Run | Shows |
|---|---|---|
| `nominal_t25_normal.png` | nominal, second boot on the same `--flash` file | MONITOR, NORMAL, every channel valid |
| `faults_t30_caution_tc2_open.png` | faults | TC2 open: "----", FLT 0x00800004, CAUTION |
| `faults_t35_warning_tc1.png` | faults | TC1 excursion in red, WARNING |
| `faults_t55_warning_vbus.png` | faults | TC1 warning still latched, VBUS sag in red, AIN4 open |
| `faults_t60_after_ack.png` | faults | after the ACK button: back to CAUTION (TC2 and AIN4 open) |
| `faults_sequence_t25_to_t60.png` | faults | the dumps at 25, 30, 35, 45, 55 and 60 s side by side |

On a blank flash the first boot reports CFG_DEFAULT (caution, ICD section 6), so a single
run shows CAUTION in its bar. To get the NORMAL screen, boot twice on one flash file:

```sh
./build/rems_sil --duration 2 --profile nominal --flash flash.bin > /dev/null
./build/rems_sil --duration 30 --profile nominal --flash flash.bin --lcd-dump DIR > out.bin
```

## Tests

| Test | Links | Checks |
|---|---|---|
| `test_drv_ads1220` | core, drivers, sim | init readback, ratios, monitors, conversion timing, sign extension, raw RREG/WREG, shared bus, no DRDY |
| `test_drv_max31856` | core, drivers, sim | config readback, first and periodic conversion timing, values, LTCB/CJ bit formats, OPEN and FAULT pin, write bit, masked threshold fault, dead and stuck converter |
| `test_drv_ina226` | core, drivers, sim | ids, CAL and CONFIG, scaling, update period, CAL scaling like the device, reset bit, NACK |
| `test_drv_w25q` | core, drivers, sim | JEDEC, program and read, AND semantics, page wrap, WEL rules, sector erase timing, worst case timeout, power down, dead bus, file backing |
| `test_drv_st7789` | core, drivers, sim | init state, fill cost and timing, clipping, glyphs, blit, PPM format |
| `test_drv_sim` | core, drivers, sim | host codec against `docs/icd_vectors.json`, profile phases and injections, HAL identity, excitation fault pin, link buffer, watchdog tracking |
| `test_sil_ui` | + app | display content, colours, "----" for invalid channels, per call SPI budget |
| `test_sil_nominal` | + app | 60 s nominal run end to end: boot, INFO, SAVE_CONFIG clears CFG_DEFAULT, values against the profile, rates, clean stream, watchdog gaps |
| `test_sil_faults` | + app | 60 s faults run: exact fault bits, caution then warning, latching and ACK, master annunciator, an EVENT for every fault edge |
| `test_sil_record` | + app | commands and ACKs, receive errors (bad CRC, bad COBS, short frame: dropped and counted; wrong length: one ACK BAD_LEN, not counted), RECORD, LOG_DUMP, LOG_ERASE |

The SIL tests decode the device output with `sim/sil_host.c`, a second ICD decoder written
independently of `core/proto.c`, so a misunderstanding of the ICD shared by one code base
cannot hide. `sim/sil_run.h` is the whole application runner they share.

## Boot timing and the watchdog

`ui_init()` (called from `app_init()`) is the longest blocking stretch of the boot: the
panel reset and sleep out waits, a full screen clear (61 ms at 20 MHz) and the static
frame. It kicks the watchdog once between the panel init and the frame, so the longest
gap without a kick is the 192 ms panel init, against the 250 ms IWDG. `rems_sil` prints
the largest gap at the end of every run (191 ms at boot, 3.4 ms once running).

## Limitations

* Timing of the firmware's own code is a flat 20 us per `app_step()`, not cycle accurate.
* Analog front end filters (4.7k + 1k + 10 nF, the 100 ohm / 1 uF reference filter) and
  input settling are not modelled; the ADC sees the sensor voltage directly.
* MAX31856 linearisation is not modelled: the model reports the profile temperature.
* INA226 averaging is folded into the input noise; the ALERT pin is not modelled.
* ST7789 orientation bits other than BGR are ignored; reads are not supported (SPI2 is
  write only on the board anyway).
