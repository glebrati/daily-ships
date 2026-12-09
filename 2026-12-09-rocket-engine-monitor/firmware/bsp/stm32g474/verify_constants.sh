#!/bin/sh
# verify_constants.sh : re-check every constant this BSP copied from ST
# sources against those sources. Run through `make verify`.
#
# Needs ST_HAL_G4 (stm32g4xx_hal_driver) and ST_CMSIS_G4 (cmsis_device_g4).
# Prints one line per check and exits non zero on the first mismatch.
# The AF checks prove the AF number exists for that peripheral on the G4
# family and report how many AF numbers the peripheral has; when it has
# more than one, the per pin choice still needs the datasheet.
set -eu

: "${ST_HAL_G4:?set ST_HAL_G4}"
: "${ST_CMSIS_G4:?set ST_CMSIS_G4}"
here=$(dirname "$0")
GPIOEX="$ST_HAL_G4/Inc/stm32g4xx_hal_gpio_ex.h"
LLADC="$ST_HAL_G4/Inc/stm32g4xx_ll_adc.h"
LLUTILS="$ST_HAL_G4/Src/stm32g4xx_ll_utils.c"
IWDGH="$ST_HAL_G4/Inc/stm32g4xx_hal_iwdg.h"
FDCANC="$ST_HAL_G4/Src/stm32g4xx_hal_fdcan.c"
DEV="$ST_CMSIS_G4/Include/stm32g474xx.h"
ICF="$ST_CMSIS_G4/Source/Templates/iar/linker/stm32g474xx_flash.icf"

fail=0
ok()  { echo "  ok    $1"; }
bad() { echo "  FAIL  $1"; fail=1; }
# has FILE REGEX LABEL
has() { if grep -Eq "$2" "$1"; then ok "$3"; else bad "$3"; fi; }

echo "AF numbers (board.h vs $GPIOEX)"
for p in I2C2 SPI1 SPI2 SPI3 USART2 FDCAN2; do
    v=$(sed -n "s/^#define BRD_AF_$p *\([0-9][0-9]*\)u.*/\1/p" "$here/board.h")
    n=$(grep -Ec "define GPIO_AF[0-9]+_$p[[:space:]]" "$GPIOEX" || true)
    line=$(grep -En "define GPIO_AF${v}_$p[[:space:]]" "$GPIOEX" | cut -d: -f1 || true)
    if [ -n "$line" ]; then
        if [ "$n" -eq 1 ]; then
            ok "$p AF$v (line $line, only AF for $p)"
        else
            ok "$p AF$v (line $line) but $n AF numbers exist for $p: pin choice from datasheet, UNVERIFIED"
        fi
    else
        bad "$p AF$v not found"
    fi
done
if grep -Eq "define GPIO_AF[0-9]+_USB[[:space:]]" "$GPIOEX"; then
    bad "a USB AF exists, PA11/PA12 setup must be revisited"
else
    ok "no USB AF on G4 (PA11/PA12 left analog)"
fi

echo "ADC factory calibration ($LLADC)"
has "$LLADC" 'define VREFINT_CAL_ADDR .*0x1FFF75AAUL'       "VREFINT_CAL_ADDR 0x1FFF75AA"
has "$LLADC" 'define VREFINT_CAL_VREF +\(3000UL\)'          "VREFINT_CAL_VREF 3000 mV"
has "$LLADC" 'define TEMPSENSOR_CAL1_ADDR .*0x1FFF75A8UL'   "TEMPSENSOR_CAL1_ADDR 0x1FFF75A8"
has "$LLADC" 'define TEMPSENSOR_CAL2_ADDR .*0x1FFF75CAUL'   "TEMPSENSOR_CAL2_ADDR 0x1FFF75CA"
has "$LLADC" 'define TEMPSENSOR_CAL1_TEMP +\(30L\)'         "TEMPSENSOR_CAL1_TEMP 30 degC"
has "$LLADC" 'define TEMPSENSOR_CAL2_TEMP +\(130L\)'        "TEMPSENSOR_CAL2_TEMP 130 degC"
has "$LLADC" 'define TEMPSENSOR_CAL_VREFANALOG +\(3000UL\)' "TEMPSENSOR_CAL_VREFANALOG 3000 mV"
has "$LLADC" 'define LL_ADC_CHANNEL_VREFINT +\(LL_ADC_CHANNEL_18 '        "VREFINT on ADC1 channel 18"
has "$LLADC" 'define LL_ADC_CHANNEL_TEMPSENSOR_ADC1 +\(LL_ADC_CHANNEL_16 ' "temperature sensor on ADC1 channel 16"

echo "Clock limits ($LLUTILS)"
has "$LLUTILS" 'UTILS_PLLVCO_INPUT_MIN +2660000U'               "VCO input min 2.66 MHz"
has "$LLUTILS" 'UTILS_PLLVCO_INPUT_MAX +16000000U'              "VCO input max 16 MHz"
has "$LLUTILS" 'UTILS_PLLVCO_OUTPUT_MIN +64000000U'             "VCO output min 64 MHz"
has "$LLUTILS" 'UTILS_PLLVCO_OUTPUT_MAX +344000000U'            "VCO output max 344 MHz"
has "$LLUTILS" 'UTILS_SCALE1_LATENCY4_BOOST_FREQ +136000000U'   "boost: 4 WS above 136 MHz"
has "$LLUTILS" 'UTILS_SCALE1_LATENCY5_BOOST_FREQ +170000000U'   "boost: 4 WS up to 170 MHz"
has "$LLUTILS" 'UTILS_SCALE1_LATENCY5_FREQ +150000000U'         "normal range 1 stops at 150 MHz"

echo "IWDG ($IWDGH)"
has "$IWDGH" 'define IWDG_PRESCALER_32 +\(IWDG_PR_PR_1 \| IWDG_PR_PR_0\)' "prescaler /32 = PR 3"
has "$IWDGH" 'define IWDG_KEY_RELOAD +0x0000AAAAu'               "reload key 0xAAAA"
has "$IWDGH" 'define IWDG_KEY_ENABLE +0x0000CCCCu'               "start key 0xCCCC"
has "$IWDGH" 'define IWDG_KEY_WRITE_ACCESS_ENABLE +0x00005555u'  "unlock key 0x5555"

echo "FDCAN message RAM ($FDCANC)"
has "$FDCANC" 'define SRAMCAN_FLS_NBR +\(28U\)'      "28 standard filters"
has "$FDCANC" 'define SRAMCAN_FLE_NBR +\( 8U\)'      "8 extended filters"
has "$FDCANC" 'define SRAMCAN_RF0_NBR +\( 3U\)'      "3 RX FIFO 0 elements"
has "$FDCANC" 'define SRAMCAN_RF1_NBR +\( 3U\)'      "3 RX FIFO 1 elements"
has "$FDCANC" 'define SRAMCAN_TEF_NBR +\( 3U\)'      "3 TX event elements"
has "$FDCANC" 'define SRAMCAN_TFQ_NBR +\( 3U\)'      "3 TX FIFO elements"
has "$FDCANC" 'define SRAMCAN_RF0_SIZE +\(18U \* 4U\)' "72 byte RX element"
has "$FDCANC" 'define SRAMCAN_TFQ_SIZE +\(18U \* 4U\)' "72 byte TX element"
has "$FDCANC" 'SramCanInstanceBase \+= SRAMCAN_SIZE;' "FDCAN2 RAM at SRAMCAN_BASE + SRAMCAN_SIZE"

echo "Memory map ($DEV, $ICF)"
has "$DEV" 'define FLASH_BASE +\(0x08000000UL\)'   "flash at 0x08000000"
has "$DEV" 'define SRAM1_SIZE_MAX +\(0x00014000UL\)' "SRAM1 80 KiB"
has "$DEV" 'define SRAM2_SIZE +\(0x00004000UL\)'   "SRAM2 16 KiB"
has "$DEV" 'define CCMSRAM_SIZE +\(0x00008000UL\)' "CCM SRAM 32 KiB"
has "$DEV" 'define UID_BASE +\(0x1FFF7590UL\)'     "UID at 0x1FFF7590"
has "$DEV" 'define FLASHSIZE_BASE +\(0x1FFF75E0UL\)' "flash size word at 0x1FFF75E0"
has "$ICF" 'region_ROM_end__ += 0x0807FFFF'       "IAR template ROM end 0x0807FFFF (512 KiB)"
has "$ICF" 'region_RAM_end__ += 0x2001FFFF'       "IAR template RAM end 0x2001FFFF (128 KiB)"

if [ "$fail" -ne 0 ]; then
    echo "verify: FAILED"
    exit 1
fi
echo "verify: all checks passed"
