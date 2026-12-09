/*
 * board.h : REMS-DAQ-01 rev A, STM32G474RET6 (LQFP64) pin map and constants.
 *
 * Pin to net assignment: hardware/gen/design.py (schematic source) and the
 * FW-BSP work package brief. Alternate function (AF) numbers: see the AF
 * table below; every entry names the define and line in
 *   stm32g4xx_hal_driver/Inc/stm32g4xx_hal_gpio_ex.h (commit a6001282)
 * that it was checked against. `make verify` in this directory re-checks
 * them mechanically. The HAL header lists, per peripheral, which AF numbers
 * exist on the G4 family; it does not list which pin carries which signal.
 * Where a peripheral has a single AF number on the whole family the number
 * is fully determined by the header. Where it has two (SPI2) the choice
 * for our pins comes from the datasheet pinout table, which is not
 * available in this workspace: marked UNVERIFIED.
 *
 * Nothing in this file has been checked on a physical board.
 */
#ifndef REMS_BOARD_H
#define REMS_BOARD_H

/* ------------------------------------------------------------ clocks */
#define BRD_HSE_HZ          16000000u   /* Y1 16 MHz ABM8, 27 pF loads      */
#define BRD_SYSCLK_HZ      160000000u   /* PLL R output, see bsp_clock.c    */
#define BRD_PLLQ_HZ         80000000u   /* PLL Q output, FDCAN kernel clock */
#define BRD_HSI16_HZ        16000000u   /* I2C2 kernel clock                */
#define BRD_LSI_HZ             32000u   /* IWDG clock, typical (HAL conf
                                           template LSI_VALUE 32000)        */

/* ------------------------------------------------------ AF numbers
 * value  define in stm32g4xx_hal_gpio_ex.h      line  status            */
#define BRD_AF_SYS      0u  /* GPIO_AF0_SWJ, GPIO_AF0_TRACE  55,56 verified */
#define BRD_AF_I2C2     4u  /* GPIO_AF4_I2C2                 129  verified,
                               only AF listed for I2C2                       */
#define BRD_AF_SPI1     5u  /* GPIO_AF5_SPI1                 138  verified,
                               only AF listed for SPI1                       */
#define BRD_AF_SPI2     5u  /* GPIO_AF5_SPI2                 139  verified:
                               GPIO_AF6_SPI2 also exists (line 155), but the
                               STM32G474RE AF table (embassy-rs
                               stm32-data-generated, built from ST's CubeMX
                               database, read 2026-12-09) gives AF5 for PB13
                               SCK and PB15 MOSI; AF6 is only PC6 I2S2_MCK  */
#define BRD_AF_SPI3     6u  /* GPIO_AF6_SPI3                 156  verified,
                               only AF listed for SPI3                       */
#define BRD_AF_USART2   7u  /* GPIO_AF7_USART2               175  verified,
                               only AF listed for USART2                     */
#define BRD_AF_FDCAN2   9u  /* GPIO_AF9_FDCAN2               224  verified,
                               only AF listed for FDCAN2                     */
/* USB DM/DP (PA11/PA12): no GPIO_AFx_USB define exists in the header; the
 * TinyUSB stm32g4 family.c notes the pin setup is optional. The pins are
 * left in analog mode and the USB block takes them when enabled.
 * Status: PARTIAL (no AF needed per both sources; RM0440 not available). */

/* -------------------------------------------------------- pin map
 * Port letter and pin number. "in"/"out"/"af"/"an" = mode used by the BSP. */

/* SPI1, mode 1: ADS1220 and 2x MAX31856 */
#define BRD_SPI1_SCK        GPIOA, 5u   /* af  SPI1_SCK                     */
#define BRD_SPI1_MISO       GPIOA, 6u   /* af  SPI1_MISO                    */
#define BRD_SPI1_MOSI       GPIOA, 7u   /* af  SPI1_MOSI                    */
#define BRD_ADS_CS_N        GPIOA, 4u   /* out, idle high                   */
#define BRD_TC1_CS_N        GPIOC, 5u   /* out, idle high                   */
#define BRD_TC2_CS_N        GPIOB, 0u   /* out, idle high                   */
#define BRD_ADS_DRDY_N      GPIOC, 4u   /* in, active low                   */
#define BRD_TC1_DRDY_N      GPIOB, 1u   /* in, active low                   */
#define BRD_TC2_DRDY_N      GPIOB, 2u   /* in, active low                   */
#define BRD_TC1_FAULT_N     GPIOA, 0u   /* in, active low, push pull source */
#define BRD_TC2_FAULT_N     GPIOA, 1u   /* in, active low, push pull source */

/* SPI2, mode 0, TX only: ST7789 display on J6 */
#define BRD_SPI2_SCK        GPIOB, 13u  /* af  SPI2_SCK                     */
#define BRD_SPI2_MOSI       GPIOB, 15u  /* af  SPI2_MOSI                    */
#define BRD_LCD_CS_N        GPIOC, 6u   /* out, idle high                   */
#define BRD_LCD_DC          GPIOB, 14u  /* out, high = data                 */
#define BRD_LCD_RST_N       GPIOC, 8u   /* out, low = reset                 */
#define BRD_LCD_BL_N        GPIOC, 7u   /* out, low = backlight on (P-FET,
                                           external 10k pull up)            */

/* SPI3, mode 0: W25Q128JV */
#define BRD_SPI3_SCK        GPIOC, 10u  /* af  SPI3_SCK                     */
#define BRD_SPI3_MISO       GPIOC, 11u  /* af  SPI3_MISO                    */
#define BRD_SPI3_MOSI       GPIOC, 12u  /* af  SPI3_MOSI                    */
#define BRD_FLASH_CS_N      GPIOD, 2u   /* out, idle high                   */

/* I2C2 400 kHz: INA226 at 0x40, Qwiic J7, external 2.2k pull ups */
#define BRD_I2C2_SDA        GPIOA, 8u   /* af open drain                    */
#define BRD_I2C2_SCL        GPIOA, 9u   /* af open drain                    */
#define BRD_INA_ALERT_N     GPIOB, 11u  /* in, active low, internal pull up */

/* USART2 921600 8N1, debug header J3 */
#define BRD_USART2_TX       GPIOA, 2u   /* af                               */
#define BRD_USART2_RX       GPIOA, 3u   /* af, internal pull up             */

/* FDCAN2 + MCP2562FD */
#define BRD_FDCAN2_RX       GPIOB, 5u   /* af                               */
#define BRD_FDCAN2_TX       GPIOB, 6u   /* af                               */
#define BRD_CAN_STBY        GPIOB, 12u  /* out, high = standby (ext 10k PU) */

/* Analog: VREF+ = VDDA = 3V3_A */
#define BRD_V5_SENSE        GPIOC, 0u   /* an, V5_SYS / 2                   */
#define BRD_VEXC_SENSE      GPIOC, 1u   /* an, 5V_EXC / 2                   */
#define BRD_HW_REV          GPIOC, 2u   /* an, 1.65 V on rev A              */

/* Excitation switch TPS2051 */
#define BRD_EXC_EN          GPIOB, 10u  /* out, high = on (ext 100k PD)     */
#define BRD_EXC_FLT_N       GPIOC, 3u   /* in, active low (ext 10k PU)      */

/* Annunciators and user input */
#define BRD_LED_RUN         GPIOB, 4u   /* out, active high (UCPD DB pin)   */
#define BRD_LED_CAUTION     GPIOB, 7u   /* out, active high                 */
#define BRD_LED_WARNING     GPIOB, 9u   /* out, active high                 */
#define BRD_LED_LOG         GPIOA, 10u  /* out, active high                 */
#define BRD_BUZZER          GPIOC, 9u   /* out, high = on (BSS138 gate)     */
#define BRD_ACK_BTN_N       GPIOC, 13u  /* in, active low (ext 10k PU + RC) */

/* USB full speed device */
#define BRD_USB_DM          GPIOA, 11u  /* an, owned by the USB block       */
#define BRD_USB_DP          GPIOA, 12u  /* an, owned by the USB block       */
#define BRD_VBUS_DET        GPIOA, 15u  /* in, no pull: 22k/33k divider,
                                           5 V VBUS gives 3.0 V             */

/* Left at reset state: PA13 SWDIO, PA14 SWCLK, PB3 SWO (AF0), PB8 BOOT0,
 * PF0/PF1 HSE (taken by RCC when HSEON), PG10 NRST, PC14/PC15 spare (analog). */

/* ------------------------------------------------------ ADC channels
 * ADC1 inputs. PC0/PC1/PC2 -> ADC12_IN6/IN7/IN8 is the datasheet pinout
 * table, which is NOT available locally: UNVERIFIED. Internal channels:
 * stm32g4xx_ll_adc.h line 936 LL_ADC_CHANNEL_TEMPSENSOR_ADC1 = channel 16,
 * line 933 LL_ADC_CHANNEL_VREFINT = channel 18: verified.                  */
#define BRD_ADC_CH_V5        6u
#define BRD_ADC_CH_VEXC      7u
#define BRD_ADC_CH_HW_REV    8u
#define BRD_ADC_CH_TEMP     16u
#define BRD_ADC_CH_VREFINT  18u

#endif /* REMS_BOARD_H */
