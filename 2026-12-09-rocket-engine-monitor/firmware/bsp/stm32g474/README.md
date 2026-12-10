# REMS-DAQ-01 board support package (STM32G474RET6 or RBT6)

Work package FW-BSP. This directory turns the portable REMS firmware (`firmware/core`, `firmware/app`, `firmware/drivers`) into an image for the REMS-DAQ-01 rev A measurement board. It implements every function of `firmware/include/hal.h` with bare metal CMSIS register code, adds USB CDC through TinyUSB, and provides startup code, linker script, clock tree and build.

The schematic names the STM32G474RET6 (512 KiB flash). JLCPCB assembly fits the STM32G474RBT6 (128 KiB flash, same DS12288 datasheet, pinout and 128 KiB RAM) because the RET6 had no stock on 2026-12-09 (BOM issue I-21). The image is linked for 128 KiB, so one binary runs on both parts and the link fails if the code ever outgrows the smaller one. A prebuilt image with checksums and flashing steps is in `firmware/release/`.

REMS only measures and reports. Nothing in this package drives an actuator; the only outputs are LEDs, a buzzer, the display, the sensor excitation switch and the communication links.

**Status, stated plainly.** No physical REMS-DAQ-01 board exists. This code compiles with zero warnings and links, together with `core`, `app` and `drivers`, into a complete image (section 13); it has never been executed on silicon or in an instruction set simulator. Every register value below is traced to an ST or ARM source that was read while writing it, or is listed under [Unverified items](#11-unverified-items). Bring up on real hardware must follow the checklist in section 12.

## 1. Files

| File | Content |
|---|---|
| `startup_stm32g474.c` | Vector table (16 core + 102 IRQ entries), `Reset_Handler` (FPU on, .data copy, .bss clear, init arrays), fault handler that stores a record in `.noinit` and resets |
| `stm32g474re_flash.ld` | GNU ld script: flash linked for 128 KiB (RBT6 and RET6), 128 KiB contiguous RAM, 8 KiB stack and 2 KiB heap reservation checked at link time |
| `bsp_clock.c` | `SystemInit`, `SystemCoreClock`, clock tree (HSE, PLL, boost mode, flash latency, HSI48 + CRS, kernel clock muxes) |
| `hal_stm32.c` | All of `hal.h`: time, GPIO, SPI1/2/3, I2C2, ADC1, host link (USB CDC or USART2), FDCAN2, IWDG, reset cause, UID, hardware revision; `bsp_init()` and `bsp_service()` |
| `board.h` | Pin map, AF numbers with their source lines, ADC channel numbers |
| `bsp.h` | Internal BSP interface (init, service, interrupt priorities, diagnostics) |
| `tusb_config.h`, `usb_descriptors.c` | TinyUSB configuration and descriptors (one CDC ACM port, test only VID/PID) |
| `main.c` | `bsp_clock_init(); bsp_init(); app_init(); for (;;) { tud_task(); bsp_service(); app_step(); }` |
| `syscalls.c` | Bounded `_sbrk` for newlib nano |
| `verify_constants.sh` | Re-checks every copied ST constant against the ST sources (`make verify`) |
| `Makefile` | Target build |

## 2. Build

```
cd firmware/bsp/stm32g474
make            # build/rems_fw.elf, .bin, .hex, .map, then size and memory use
make bsp        # BSP and TinyUSB objects only (no link)
make sections   # arm-none-eabi-objdump -h of the ELF
make verify     # re-check AF numbers and copied constants against ST headers
make clean
```

Toolchain: `arm-none-eabi-gcc` 13.2 with newlib nano. Flags: `-mcpu=cortex-m4 -mthumb -mfpu=fpv4-sp-d16 -mfloat-abi=hard -Os -ffunction-sections -fdata-sections`, link with `-Wl,--gc-sections`, map file `build/rems_fw.map`.

Warnings: BSP files use `-Wall -Wextra -Werror -Wshadow -Wdouble-promotion -Wstrict-prototypes -Wmissing-prototypes`; portable code from `core`, `app`, `drivers` uses `-Wall -Wextra -Werror` (`-std=c11`). Vendor code is isolated: CMSIS and TinyUSB headers come in through `-isystem`, and the six TinyUSB sources are compiled with `-std=gnu11 -Wall -Wextra` but without `-Werror` (TinyUSB uses GNU `asm`). With the pinned revisions they compile without a single warning.

### Dependencies

Referenced by path, never copied into the repository. Defaults point at the local clones; override `DEPS` or each variable.

| Variable | Repository | Pinned commit | Used for |
|---|---|---|---|
| `ST_CMSIS_G4` | github.com/STMicroelectronics/cmsis_device_g4 | `626ee412334a5ed2e5b320af5a8d77d69f03a558` | `stm32g4xx.h`, `stm32g474xx.h`, `system_stm32g4xx.h` (Apache 2.0) |
| `ARM_CMSIS` | github.com/ARM-software/CMSIS_5 | `55b19837f5703e418ca37894d5745b1dc05e4c91` | `core_cm4.h` and friends (Apache 2.0) |
| `TINYUSB` | github.com/hathach/tinyusb | `e16349565d7106e16e1217da4360a587093762cb` | USB device stack, `stm32_fsdev` port (MIT) |
| `ST_HAL_G4` | github.com/STMicroelectronics/stm32g4xx_hal_driver | `a6001282dfacfff57e9710250f15e4333b578865` | not compiled; source of truth for AF numbers and constants (`make verify`) |

To fetch exactly these revisions into `./deps` (git ignored) and build against them:

```
make deps
make DEPS=deps
```

`make deps` runs, for each repository, `git init`, `git fetch --depth 1 <url> <commit>` and `git checkout FETCH_HEAD`.

## 3. Clock tree

```
HSE 16 MHz (PF0/PF1)
  +> /M 4  = 4 MHz VCO input
     +> xN 80 = 320 MHz VCO output
        +> /R 2 = 160 MHz  SYSCLK
        +> /Q 4 =  80 MHz  FDCAN kernel clock
HSI48 48 MHz, CRS trimmed on USB SOF  => USB FS
HSI16 16 MHz                          => I2C2 kernel clock
LSI 32 kHz (typical)                  => IWDG
HCLK = PCLK1 = PCLK2 = 160 MHz; ADC12 synchronous HCLK/4 = 40 MHz
```

| Item | Value | Limit | Source |
|---|---|---|---|
| PLL VCO input | 4 MHz | 2.66 to 16 MHz | `stm32g4xx_ll_utils.c` lines 48, 49 |
| PLL VCO output | 320 MHz | 64 to 344 MHz | `stm32g4xx_ll_utils.c` lines 50, 51 |
| PLLN | 80 | 8 to 127 | `stm32g4xx_hal_rcc.h` line 3287 |
| PLL field encoding | PLLM = M minus 1, PLLR/PLLQ = R/2 minus 1 | | `__HAL_RCC_PLL_CONFIG`, `stm32g4xx_hal_rcc.h` line 3017 |
| SYSCLK | 160 MHz | 170 MHz in range 1 | `stm32g4xx_ll_utils.c` line 44 |
| Regulator | range 1 boost (`PWR_CR5.R1MODE = 0`) | normal mode stops at 150 MHz | `stm32g4xx_hal_pwr_ex.c` lines 133 to 138, `PWR_REGULATOR_VOLTAGE_SCALE1_BOOST` |
| Flash latency | 4 WS, prefetch, I and D cache on | boost: 4 WS for 136 < HCLK <= 170 MHz | `stm32g4xx_ll_utils.c` lines 58 to 62, latency table lines 230 to 243 |
| Switch sequence | latency first, HCLK = SYSCLK/2 during the switch, then /1 | PLL above 80 MHz | `HAL_RCC_ClockConfig`, `stm32g4xx_hal_rcc.c` lines 818 to 900 |
| USART2 kernel | PCLK1 | | `RCC_USART2CLKSOURCE_PCLK1`, `stm32g4xx_hal_rcc_ex.h` line 249 |
| I2C2 kernel | HSI16 (`I2C2SEL = 10`) | | `RCC_I2C2CLKSOURCE_HSI`, line 320 |
| FDCAN kernel | PLL Q (`FDCANSEL = 01`) | | `RCC_FDCANCLKSOURCE_PLL`, line 375 |
| USB kernel | HSI48 (`CLK48SEL = 00`) | | `RCC_USBCLKSOURCE_HSI48`, line 394 |
| CRS | SYNCSRC USB SOF, RELOAD 47999, FELIM 34 (reset values kept), AUTOTRIM on | | `stm32g4xx_hal_rcc_ex.h` lines 473, 505, 514 |
| ADC clock | CKMODE 11 = HCLK/4 = 40 MHz | | `LL_ADC_CLOCK_SYNC_PCLK_DIV4`, `stm32g4xx_ll_adc.h` line 749 |

Compile time checks (`_Static_assert` in `bsp_clock.c`) recompute VCO input, VCO output, SYSCLK, PLLQ and the latency band from the PLL factors.

HSE failure: if the crystal is not ready within 100 ms the PLL is fed from HSI16 with the same factors (HSI16 is also 16 MHz), so every derived clock keeps its nominal value; `bsp_clock_hse_ok()` returns false. A PLL that does not lock, or a clock switch that does not complete, triggers a system reset.

## 4. Pin and alternate function table

AF numbers are checked against `stm32g4xx_hal_driver/Inc/stm32g4xx_hal_gpio_ex.h` (commit `a6001282`). That header lists, for the whole G4 family, which AF numbers each peripheral uses. When a peripheral has a single AF number, the AF for our pins is fully determined by the header (marked **verified**). The header does not say which pin carries which signal: that pin to signal mapping comes from the schematic source (`hardware/gen/design.py`). It is checked by `tools/check_pinmap.py` (lead, after this package was written) against the KiCad stock symbol `MCU_ST_STM32G4:STM32G474RETx`, which KiCad generates from ST's pin database: every port pin in `board.h` is wired to the net it is named after, and every peripheral pin has the required alternate function (SPI1/2/3, I2C2, USART2, FDCAN2, USB, SWD, ADC1_IN6/7/8). Result: PASS, 43 defines and 7 reset state pins.

| Pin | Net | Mode | AF | Header define, line | Status |
|---|---|---|---|---|---|
| PA5 | SPI1_SCK | AF push pull, medium | 5 | `GPIO_AF5_SPI1`, 138 | verified (only SPI1 AF) |
| PA6 | SPI1_MISO | AF, pull up | 5 | `GPIO_AF5_SPI1`, 138 | verified |
| PA7 | SPI1_MOSI | AF push pull | 5 | `GPIO_AF5_SPI1`, 138 | verified |
| PB13 | LCD_SCK (SPI2_SCK) | AF push pull, high | 5 | `GPIO_AF5_SPI2`, 139 | verified: `GPIO_AF6_SPI2` (155) also exists, but the STM32G474RE AF table gives AF5 for PB13 and PB15 (see section 11) |
| PB15 | LCD_MOSI (SPI2_MOSI) | AF push pull, high | 5 | `GPIO_AF5_SPI2`, 139 | verified, as PB13 |
| PC10 | SPI3_SCK | AF push pull, high | 6 | `GPIO_AF6_SPI3`, 156 | verified (only SPI3 AF) |
| PC11 | SPI3_MISO | AF, pull up | 6 | `GPIO_AF6_SPI3`, 156 | verified |
| PC12 | SPI3_MOSI | AF push pull, high | 6 | `GPIO_AF6_SPI3`, 156 | verified |
| PA8 | I2C2_SDA | AF open drain, no pull (2.2k external) | 4 | `GPIO_AF4_I2C2`, 129 | verified (only I2C2 AF) |
| PA9 | I2C2_SCL | AF open drain, no pull | 4 | `GPIO_AF4_I2C2`, 129 | verified |
| PA2 | USART2_TX | AF push pull | 7 | `GPIO_AF7_USART2`, 175 | verified (only USART2 AF) |
| PA3 | USART2_RX | AF, pull up | 7 | `GPIO_AF7_USART2`, 175 | verified |
| PB5 | FDCAN2_RX | AF, pull up | 9 | `GPIO_AF9_FDCAN2`, 224 | verified (only FDCAN2 AF) |
| PB6 | FDCAN2_TX | AF push pull | 9 | `GPIO_AF9_FDCAN2`, 224 | verified |
| PA11, PA12 | USB DM, DP | analog (USB block owns them) | none | no `GPIO_AFx_USB` exists | verified absence of an AF; TinyUSB `hw/bsp/stm32g4/family.c` line 154 calls the DM/DP pin setup "optional" |
| PA13, PA14, PB3 | SWDIO, SWCLK, SWO | reset state, not touched | 0 | `GPIO_AF0_SWJ` 55, `GPIO_AF0_TRACE` 56 | verified |
| PA4, PC5, PB0 | ADS_CS_N, TC1_CS_N, TC2_CS_N | output, idle high | | | |
| PD2, PC6 | FLASH_CS_N, LCD_CS_N | output, idle high, high speed | | | |
| PC4, PB1, PB2 | ADS/TC1/TC2 DRDY_N | input, pull up, active low | | | |
| PA0, PA1 | TC1/TC2 FAULT_N | input, pull up, active low | | | |
| PC3 | EXC_FLT_N | input, no pull (10k external), active low | | | |
| PB11 | INA_ALERT_N | input, pull up, active low | | | |
| PC13 | ACK button | input, no pull (10k + RC external), active low | | | |
| PA15 | VBUS_DET | input, no pull (22k/33k divider; reset state JTDI pull up removed) | | | |
| PB10 | EXC_EN | output, init low (excitation off) | | | |
| PB12 | CAN_STBY | output, init low (transceiver active) | | | |
| PB4, PB7, PB9, PA10 | LED_RUN, LED_CAUTION, LED_WARNING, LED_LOG | output, init low | | | |
| PC9 | BUZZER | output, init low | | | |
| PB14 | LCD_DC | output, high speed | | | |
| PC7 | LCD_BL_N | output, init high (backlight off) | | | |
| PC8 | LCD_RST_N | output, init high (released; the driver pulses it) | | | |
| PC0, PC1, PC2 | V5_SENSE, VEXC_SENSE, HW_REV | analog, ADC1 IN6, IN7, IN8 | | | verified against the KiCad symbol (ADC1_IN6/7/8) by `tools/check_pinmap.py` |
| PB8, PF0, PF1, PG10, PC14, PC15 | BOOT0, HSE, NRST, spare | not touched | | | |

`make verify` repeats every AF check mechanically and prints the number of AF numbers each peripheral has.

PB4 and PB6 carry the UCPD1 dead battery pull downs after reset. `bsp_clock_init()` sets `PWR_CR3.UCPD_DBDIS` (`stm32g474xx.h` lines 10811 to 10813, the same write as `HAL_PWREx_DisableUCPDDeadBattery`) before any GPIO is configured.

## 5. Peripheral allocation

| Function | Peripheral | Settings |
|---|---|---|
| ADS1220, MAX31856 x2 | SPI1 | master, mode 1 (CPOL 0, CPHA 1), 160 MHz / 64 = 2.5 MHz, 8 bit, software CS |
| W25Q128JV | SPI3 | master, mode 0, 160 MHz / 8 = 20 MHz |
| ST7789 display | SPI2 | master, mode 0, 20 MHz, transmit only (BIDIMODE + BIDIOE, no MISO) |
| INA226, Qwiic | I2C2 | 400 kHz class, `TIMINGR = 0x1032040A` from HSI16 (section 6) |
| V5, VEXC, HW_REV, VDDA, die temperature | ADC1 | 12 bit, 247.5 cycle sampling, 8x hardware oversampling, single software conversions |
| Host link fallback | USART2 | 921600 8N1, FIFO on, interrupt driven rings (TX 2 KiB, RX 512 B) |
| Host link primary | USB FS device | TinyUSB CDC ACM, TX FIFO 2 KiB, RX FIFO 512 B |
| CAN broadcast | FDCAN2 | classic CAN 2.0, 500 kbit/s, TX FIFO mode, all reception rejected |
| Watchdog | IWDG | 250 ms nominal, started by the first `hal_wdg_kick()` |
| Time base | SysTick, DWT | 1 kHz tick (`hal_millis`), CYCCNT extended to microseconds (`hal_micros`) |

## 6. Peripheral details

**SPI.** `hal_spi_begin()` reserves the bus (a second device on the same bus gets `-2` until `hal_spi_end()`), reprograms CR1 only when the device needs a different mode or speed (SPE cleared while CPOL, CPHA and BR change), drains stale RX bytes and drives CS low. `hal_spi_xfer()` keeps at most 2 bytes in flight so the 4 byte RX FIFO cannot overrun; `tx == NULL` sends 0xFF, `rx == NULL` discards. The display device rejects `rx != NULL` with `-3`. Every wait has a deadline (1 ms plus 10 us per byte) and returns `-2` on timeout.

**I2C2 timing.** Kernel clock HSI16, tI2CCLK = 62.5 ns.

| Field | Value | Time |
|---|---|---|
| PRESC | 1 | tPRESC = 125 ns |
| SCLL | 10 | 1.375 us (tLOW min 1.3 us) |
| SCLH | 4 | 0.625 us (tHIGH min 0.6 us) |
| SDADEL | 2 | 0.250 us |
| SCLDEL | 3 | 0.500 us (covers tr 300 ns + tSU;DAT 100 ns) |

With the two synchronisation delays (analog filter, rise and fall time, 2 to 3 kernel clocks each) the SCL period is about 2.6 us, roughly 380 kHz. Field positions come from `stm32g474xx.h`; the timing formulas are RM0440 rules recalled from memory, so the value is listed as unverified. Transfers support any length (RELOAD chunks of 255), repeated START for `write_read`, return `-1` on NACK (address or data), `-2` on timeout, `-3` on bad arguments, `-4` on bus error or arbitration loss. After a timeout the peripheral is reset (PE low) and, if the bus is still busy, SCL is clocked up to 9 times by hand followed by a STOP.

**ADC1.** VDDA = 3.0 V x VREFINT_CAL / VREFINT_DATA (`__LL_ADC_CALC_VREFANALOG_VOLTAGE`, `stm32g4xx_ll_adc.h` line 3407), cached for 20 ms. Pin volts = code x VDDA / 4095. Die temperature uses TS_CAL1 (30 degC) and TS_CAL2 (130 degC) after scaling the reading to the 3.0 V calibration reference, as `__LL_ADC_CALC_TEMPERATURE` (line 3461). Calibration addresses `0x1FFF75AA`, `0x1FFF75A8`, `0x1FFF75CA` (lines 359 to 378). Internal channels: VREFINT = 18, temperature = 16 (lines 933, 936). One result (8 oversampled conversions) takes about 52 us.

**Hardware revision.** At boot PC2 is read as a fraction of VDDA and quantised in 16 bands. Band 8 (1.65 V of 3.3 V) is rev A and returns 0. Any other band returns `0x80 | band`; an ADC failure returns `0xFE`; `0xFF` stays reserved for the SIL.

**Host link.** USB is used while TinyUSB reports the device mounted and not suspended; otherwise USART2. On every switch the receive side of the new link is flushed (COBS resynchronises in any case). `hal_link_write()` never blocks: USB copies into the CDC FIFO and flushes, UART copies into the TX ring and enables the TX FIFO interrupt. Without DTR from the host the CDC FIFO overwrites old data (TinyUSB default, stated in `tusb_config.h`). The D+ pull up is only enabled while VBUS_DET is high (debounced 3 x 10 ms), following the USB rule that a device must not drive D+ without VBUS.

**FDCAN2.** 80 MHz / 5 = 16 MHz time quanta, 32 tq per bit (SYNC 1 + TSEG1 27 + TSEG2 4), sample point 87.5 %, SJW 4 tq; `_Static_assert` checks 500 kbit/s. Message RAM layout is fixed on the G4 (28 standard filters, 8 extended, 3 RX FIFO 0, 3 RX FIFO 1, 3 TX events, 3 TX buffers): FDCAN2 RAM starts at `SRAMCAN_BASE + 0x350`, TX FIFO at offset `0x278`, 72 bytes per element, offsets derived and asserted from the counts in `stm32g4xx_hal_fdcan.c` lines 211 to 235. TX element format as `FDCAN_CopyMessageToRAM` (line 3483). `hal_can_send()` returns `-1` when the 3 element FIFO is full, `-2` when bus off or not running, `-3` on bad arguments. `hal_can_bus_off()` reads `PSR.BO`. `bsp_service()` restarts a bus off controller (clears `CCCR.INIT`, the controller then waits for 128 x 11 recessive bits) at most every 100 ms.

**IWDG.** LSI / 32 (PR = 3), reload 249: (249 + 1) x 32 / 32 kHz = 250 ms nominal. It starts on the first `hal_wdg_kick()`, so slow init sequences (display reset 120 ms, flash wake up) cannot trip it before the super loop runs; it is frozen while a debugger halts the core (`DBGMCU_APB1FZR1.DBG_IWDG_STOP`). LSI tolerance is not in the local sources: the real timeout window is unverified.

**Reset cause** (`RCC_CSR`, flags cleared with RMVF after reading): IWDGRSTF to `REMS_RST_IWDG`, WWDGRSTF to `REMS_RST_WWDG`, SFTRSTF to `REMS_RST_SW`, BORRSTF to `REMS_RST_POR | REMS_RST_BOR` (the G4 header has no separate power on flag, BORRSTF covers both), PINRSTF to `REMS_RST_PIN` only when no other flag is set (every internal reset also pulls NRST). A fault handler reset therefore reads as `REMS_RST_SW`, with details in `bsp_fault_record`.

**Initial output states after `bsp_init()`.** Excitation off, CAN transceiver active (so `hal_can_send()` works without extra calls), LEDs and buzzer off, backlight off, display reset released (the ST7789 driver pulses it), all chip selects high.

## 7. Interrupt priorities

4 priority bits, all preemption (PRIGROUP at reset value).

| Source | Priority | Reason |
|---|---|---|
| USART2 | 2 | 921600 baud, one byte every 11 us; highest priority so the RX FIFO is drained in time |
| SysTick | 3 | 1 kHz time base, also extends CYCCNT |
| USB_HP, USB_LP | 5 | TinyUSB `dcd_int_handler`, events processed later in `tud_task()` |
| everything else | disabled | SPI, I2C, ADC, FDCAN are polled |

Unused vectors point at `Default_Handler`, which records the exception number, stacked PC and LR, CFSR, HFSR, MMFAR and BFAR in `.noinit` (`bsp_fault_record`, magic `0x46415554`), halts on a breakpoint if a debugger is attached, and otherwise resets so measurement resumes.

## 8. Memory map

| Region | Address | Size | Source |
|---|---|---|---|
| Flash | `0x08000000` | 128 KiB used by the link (RET6 has 512 KiB, RBT6 128 KiB) | `stm32g474xx.h` line 1132 (`FLASH_BASE`, "up to 512 kB"), IAR template lines 7, 8: ROM end `0x0807FFFF` for the 512 KiB part |
| RAM | `0x20000000` | 128 KiB contiguous: SRAM1 80 KiB + SRAM2 16 KiB + CCM SRAM alias 32 KiB | `stm32g474xx.h` lines 1133 to 1135 and 1150 to 1152 (SRAM1, SRAM2 at `0x20014000`, CCMSRAM 32 KiB); the ST IAR template `stm32g474xx_flash.icf` lines 9, 10 give RAM `0x20000000` to `0x2001FFFF`, which is where the 32 KiB alias above SRAM2 comes from |
| Unique ID | `0x1FFF7590` | 96 bit | `UID_BASE`, line 1325 |
| Flash size word | `0x1FFF75E0` | 16 bit, KiB | `FLASHSIZE_BASE`, line 1326, copied to `bsp_flash_kib` at boot |

Section placement: `.isr_vector` at `0x08000000` (512 byte aligned for VTOR, 118 words), then `.text`, `.rodata`, init arrays, `.data` load image; RAM holds `.data`, `.bss`, `.noinit` (not cleared at reset), heap (from `_heap_start`, bounded by `_sbrk`), and the main stack at the top (`_estack = 0x20020000`, 8 KiB reserved). The link fails if data + bss + noinit + 2 KiB heap + 8 KiB stack exceed 128 KiB.

## 9. Programming

Nothing below has been run: there is no board and none of these tools is installed in this workspace.

SWD with an ST-LINK (10 pin SWD header: SWDIO PA13, SWCLK PA14, SWO PB3, NRST):

```
make flash-openocd    # openocd -f interface/stlink.cfg -f target/stm32g4x.cfg -c "program build/rems_fw.elf verify reset exit"
make flash-cubeprog   # STM32_Programmer_CLI -c port=SWD -w build/rems_fw.hex -v -rst
```

USB DFU through the ST system bootloader: hold BOOT0 (PB8) high while releasing reset, connect USB, then

```
make flash-dfu        # dfu-util -a 0 -s 0x08000000:leave -D build/rems_fw.bin
```

The G4 system bootloader offering USB DFU on PA11/PA12 is from ST application note AN2606 as remembered; the note is not available locally. The BOOT0 pin is only honoured when option bit `nSWBOOT0` is 1, and the factory value could not be confirmed from the ST sources read here. If DFU does not enumerate on a new part, flash once over SWD and set `nSWBOOT0` in the STM32CubeProgrammer option bytes tab. J2 is a shrouded 2x5 1.27 mm header: the STLINK-V3SET MIPI10 cable fits it; the STLINK-V3MINIE needs an STDC14 to 10 pin adapter (BOM I-15). Step by step instructions in French: `firmware/release/README.md`.

## 10. Verified items

Checked against the local ST and ARM sources while writing, and re-checked by `make verify`:

* AF numbers for SPI1 (5), SPI3 (6), I2C2 (4), USART2 (7), FDCAN2 (9), SWD/SWO (0): unique per peripheral in `stm32g4xx_hal_gpio_ex.h`.
* No AF exists for USB on the G4.
* Vector order and count: ST GCC template `startup_stm32g474xx.s` and `IRQn_Type` in `stm32g474xx.h` (IRQ 0 to 101, slot 85 reserved).
* Flash and RAM sizes and addresses; UID and flash size word addresses.
* PLL limits, boost mode requirement above 150 MHz, 4 flash wait states, switch sequence through HCLK/2.
* Kernel clock mux encodings, CRS defaults and SOF sync source.
* ADC factory calibration addresses, temperatures and reference voltage; internal channel numbers 16 and 18; CKMODE, SMP, OVSR and OVSS encodings; regulator, calibration and sensor start up delays.
* IWDG keys and prescaler code.
* FDCAN message RAM layout, TX element format, init sequence (sleep exit, INIT, CCE) and global filter fields.
* `PWR_CR3.UCPD_DBDIS` for the PB4/PB6 dead battery pull downs.
* Register and bit names: every one is resolved by the compiler against `stm32g474xx.h`.

## 11. Unverified items

1. ~~SPI2 AF5 on PB13 and PB15~~: checked against the STM32G474RE AF table (CubeMX derived, second source), AF5 confirmed.
2. ~~Pin to signal mappings~~: now verified against the KiCad STM32G474RETx symbol by `tools/check_pinmap.py` (PASS). The AF numbers of all 14 alternate function pins (SPI1, SPI2, SPI3, I2C2, USART2, FDCAN2) were also checked against the STM32G474RE table of embassy-rs stm32-data-generated (generated from ST's STM32CubeMX database, read 2026-12-09): 14 of 14 match, including AF5 for SPI2 on PB13 and PB15. This is a second source, not the ST datasheet itself.
3. ~~ADC channels for PC0, PC1, PC2~~: verified as ADC1_IN6, IN7, IN8 by the same check.
4. I2C2 `TIMINGR = 0x1032040A`: computed from remembered RM0440 rules; check with the CubeMX timing tool and a scope.
5. Minimum ADC sampling times for VREFINT and the temperature sensor (247.5 cycles at 40 MHz = 6.2 us chosen with margin) and the ADC maximum clock (40 MHz used).
6. The 1 us dwell at HCLK = SYSCLK/2 during the switch to 160 MHz (harmless if not required).
7. LSI tolerance, hence the real IWDG timeout range around 250 ms.
8. HSI16 accuracy when the HSE fallback is active (CAN timing margin in that case).
9. USB DFU support of the system bootloader and BOOT0 handling (AN2606).
10. HSE start up within 100 ms with the YXC X322516MLB4SI 16 MHz crystal and 8.2 pF load capacitors. The oscillator gain margin is now about 5x (analysis AN-17, F-10, OI-01 closed: critical gm 0.30 mA/V at the datasheet C0 maximum against Gmcritmax 1.5 mA/V); the start up time itself is not computed.
11. SPI maximum clock at 20 MHz with the chosen GPIO speeds, and the ST7789 and W25Q128JV timing at that clock (driver datasheets, not checked here).
12. VID/PID `0xCAFE/0x4010` is a test only placeholder, not an assigned identifier.

## 12. First power on checklist (for when a board exists)

1. Current limited supply, no sensors, no USB. Attach ST-LINK, read IDCODE and `FLASHSIZE` (expect 128 on the RBT6 fitted by JLCPCB, 512 on a RET6).
2. Flash, halt in `main`, step over `bsp_clock_init()`: check `bsp_clock_hse_ok()` is true, `SystemCoreClock` is 160000000, `RCC_CFGR.SWS` is PLL, `FLASH_ACR.LATENCY` is 4.
3. Measure SPI1 SCK (2.5 MHz), SPI3 and SPI2 SCK (20 MHz) and I2C2 SCL (expect about 380 kHz, tLOW at least 1.3 us) with a scope.
4. Read VDDA and die temperature via `hal_adc_read()`; VDDA should be within 3.20 to 3.40 V.
5. Check `hal_hw_rev()` returns 0 on rev A.
6. Connect USB: the device must enumerate as a CDC ACM port with the test VID/PID; then unplug and confirm the UART fallback at 921600 baud on J3.
7. CAN at 500 kbit/s against a known good node: frames 0x101 to 0x104 at 10 Hz; pull the bus to provoke bus off and watch the recovery.
8. Stop kicking the watchdog in a debug build and confirm an IWDG reset reports `REMS_RST_IWDG`.

## 13. Build result

Last full build in this workspace: `make clean && make`, 2026-12-10, arm-none-eabi-gcc 13.2.1, linked for 128 KiB of flash. The same image is in `firmware/release/` with its SHA256 sums.

* 30 objects (6 BSP, 6 TinyUSB, 18 from `core`, `app`, `drivers`), 0 warnings, link OK.
* `arm-none-eabi-size`: text 39128, data 124, bss 18188 (dec 57440).
* Flash 39252 B of 128 KiB (29.95 %). `rems_fw.bin` is 39292 bytes because it also holds the gap between the vector table and the 512 byte aligned `.text`.
* Static RAM 18312 B of 128 KiB (13.97 %): `.data` 124 + `.bss` 18156 + `.noinit` 32, plus the 8 KiB stack and 2 KiB heap reservations (per symbol detail in `build/rems_fw.map`).

`make sections` (`arm-none-eabi-objdump -h`): `.isr_vector` VMA = LMA = `0x08000000`, size `0x1d8` (118 words); `.text` at `0x08000200`; `.data` VMA `0x20000000` with LMA `0x08009900` in flash; `.bss` from `0x2000007c`; `.noinit` at `0x20004768`. Vector word 0 is `0x20020000` (`_estack`), word 1 is `0x08000f11` (`Reset_Handler` with the Thumb bit); the SysTick, USB_HP, USB_LP and USART2 slots hold their handlers and IRQ slot 85 is 0, matching the ST template.
