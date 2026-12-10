/*
 * hal.h : hardware abstraction contract.
 *
 * Implemented twice:
 *   firmware/bsp/stm32g474/hal_stm32.c  real board (REMS-DAQ-01 rev A)
 *   firmware/sim/hal_sim.c              host SIL, register level models
 *
 * Everything above this line (core, app, drivers) is portable C11 and must
 * compile for both. No vendor header is ever included above the HAL.
 *
 * Polarity: every logical signal below is "true = function active".
 * The BSP hides electrical polarity (active low CS, P-FET backlight, ...).
 */
#ifndef REMS_HAL_H
#define REMS_HAL_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* ---------------------------------------------------------------- time */
uint32_t hal_millis(void);          /* monotonic, wraps after 49 days     */
uint32_t hal_micros(void);          /* monotonic, wraps after 71 min      */
void     hal_delay_us(uint32_t us); /* busy wait, only for init sequences */

/* ------------------------------------------------------------------ SPI
 * Bus mapping on rev A:
 *   SPI1 (PA5/PA6/PA7, mode 1, <= 4 MHz): ADS1220, MAX31856 #1, #2
 *   SPI3 (PC10/PC11/PC12, mode 0, 20 MHz): W25Q128JV
 *   SPI2 (PB13/PB15, mode 0, TX only, 20 MHz): ST7789 display
 * begin() asserts CS and configures the bus mode for that device.
 * xfer() is full duplex; tx may be NULL (sends 0xFF), rx may be NULL.
 * Return 0 on success, negative on error.                                */
typedef enum {
    HAL_SPI_ADS1220 = 0,
    HAL_SPI_TC1,
    HAL_SPI_TC2,
    HAL_SPI_FLASH,
    HAL_SPI_LCD,
    HAL_SPI_DEV_COUNT
} hal_spi_dev_t;

int  hal_spi_begin(hal_spi_dev_t dev);
int  hal_spi_xfer(hal_spi_dev_t dev, const uint8_t *tx, uint8_t *rx, size_t len);
void hal_spi_end(hal_spi_dev_t dev);

/* ------------------------------------------------------------------ I2C
 * I2C2 (PA8 SDA, PA9 SCL), 400 kHz. INA226 at 0x40, Qwiic port J7.
 * 7 bit address. Return 0 on ACK, negative on NACK/timeout.              */
int hal_i2c_write(uint8_t addr7, const uint8_t *data, size_t len);
int hal_i2c_write_read(uint8_t addr7, const uint8_t *w, size_t wlen,
                       uint8_t *r, size_t rlen);

/* ----------------------------------------------------------------- GPIO */
typedef enum {
    HAL_OUT_EXC_EN = 0,   /* PB10 TPS2051 EN, sensor excitation on        */
    HAL_OUT_CAN_STBY,     /* PB12 MCP2562FD STBY, true = standby          */
    HAL_OUT_LED_RUN,      /* PB4  green                                   */
    HAL_OUT_LED_CAUTION,  /* PB7  amber                                   */
    HAL_OUT_LED_WARNING,  /* PB9  red                                     */
    HAL_OUT_LED_LOG,      /* PA10 blue, recording                         */
    HAL_OUT_BUZZER,       /* PC9  via BSS138                              */
    HAL_OUT_LCD_DC,       /* PB14 true = data, false = command            */
    HAL_OUT_LCD_RST,      /* PC8  true = held in reset                    */
    HAL_OUT_LCD_BL,       /* PC7  true = backlight on (P-FET, active low) */
    HAL_OUT_COUNT
} hal_out_t;

typedef enum {
    HAL_IN_ADS_DRDY = 0,  /* PC4  ADS1220 DRDY (active low on the pin)    */
    HAL_IN_TC1_DRDY,      /* PB1                                          */
    HAL_IN_TC2_DRDY,      /* PB2                                          */
    HAL_IN_TC1_FAULT,     /* PA0                                          */
    HAL_IN_TC2_FAULT,     /* PA1                                          */
    HAL_IN_EXC_FAULT,     /* PC3  TPS2051 FLT                             */
    HAL_IN_INA_ALERT,     /* PB11                                         */
    HAL_IN_ACK_BTN,       /* PC13 SW3 master caution/warning ACK          */
    HAL_IN_VBUS_PRESENT,  /* PA15 USB VBUS detect                         */
    HAL_IN_COUNT
} hal_in_t;

void hal_out(hal_out_t pin, bool on);
bool hal_in(hal_in_t pin);

/* ---------------------------------------------------------- MCU ADC
 * Returns: volts at the MCU pin for V5_SENSE, VEXC_SENSE, HW_REV
 * (already corrected with VDDA from VREFINT), VDDA in volts for VREFINT,
 * degC for TEMP (factory calibration). Dividers are applied by the app.  */
typedef enum {
    HAL_ADC_V5_SENSE = 0, /* PC0, V5_SYS / 2                              */
    HAL_ADC_VEXC_SENSE,   /* PC1, 5V_EXC / 2                              */
    HAL_ADC_HW_REV,       /* PC2, 1.65 V = rev A                          */
    HAL_ADC_VDDA,
    HAL_ADC_TEMP,
    HAL_ADC_COUNT
} hal_adc_t;

int hal_adc_read(hal_adc_t ch, float *out);

/* ----------------------------------------------------- host link
 * USB CDC when enumerated, otherwise USART2 (PA2/PA3, 921600 8N1).
 * write() never blocks: it returns how many bytes were accepted.
 * The app only writes whole frames, so on a short write it counts a drop
 * and must first check hal_link_tx_free().                               */
size_t hal_link_tx_free(void);
size_t hal_link_write(const uint8_t *data, size_t len);
size_t hal_link_read(uint8_t *buf, size_t max);

/* ----------------------------------------------------------------- CAN
 * FDCAN2 (PB5 RX, PB6 TX), classic frames 500 kbit/s. Non blocking.
 * Returns 0 if queued, negative if the TX FIFO is full or bus off.       */
int  hal_can_send(uint16_t id11, const uint8_t *data, uint8_t len);
bool hal_can_bus_off(void);

/* ------------------------------------------------------------- system */
void    hal_wdg_kick(void);            /* IWDG, 250 ms timeout            */
uint8_t hal_reset_cause(void);         /* REMS_RST_* bitmask              */
void    hal_uid(uint32_t uid[3]);
uint8_t hal_hw_rev(void);              /* 0 = rev A, 0xFF = SIL           */

#endif /* REMS_HAL_H */
