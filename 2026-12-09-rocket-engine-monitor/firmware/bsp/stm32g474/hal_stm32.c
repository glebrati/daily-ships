/*
 * hal_stm32.c : hal.h for REMS-DAQ-01 rev A (STM32G474RET6), bare metal
 * CMSIS register code. No ST HAL/LL code is compiled; constants copied
 * from ST headers are cited with file and line and re-checked by
 * `make verify`.
 *
 * Status: compiles and links; never executed on a physical board.
 *
 * Contents
 *   time      SysTick 1 kHz (hal_millis), DWT CYCCNT (hal_micros, delay)
 *   gpio      hal_out / hal_in with polarity hidden
 *   spi       SPI1 (mode 1, 2.5 MHz), SPI2 (mode 0, 20 MHz, TX only),
 *             SPI3 (mode 0, 20 MHz); per device mode switch and CS
 *   i2c       I2C2 400 kHz from HSI16, NACK/timeout handling, bus recovery
 *   adc       ADC1: PC0, PC1, PC2, VREFINT, temperature sensor
 *   link      USB CDC (TinyUSB) when mounted, else USART2 921600 8N1
 *             with interrupt driven ring buffers
 *   can       FDCAN2 classic 500 kbit/s, TX FIFO, bus off detection
 *   system    IWDG 250 ms, reset cause, UID, hardware revision
 */
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include "stm32g4xx.h"
#include "tusb.h"

#include "hal.h"
#include "rems_icd.h"
#include "board.h"
#include "bsp.h"

/* ================================================================ time */

static volatile uint32_t s_ms;
static uint32_t s_cyc_per_us = BRD_SYSCLK_HZ / 1000000u;
static uint32_t s_us_last_cyc;
static uint32_t s_us_rem_cyc;
static uint32_t s_us_acc;

/* Extends the 32 bit cycle counter (wraps every 26.8 s at 160 MHz) into a
 * 32 bit microsecond count (wraps after 71.6 min). Called with interrupts
 * masked; SysTick calls it every 1 ms so no CYCCNT wrap is ever missed. */
static uint32_t micros_update_locked(void)
{
    uint32_t now   = DWT->CYCCNT;
    uint32_t total = s_us_rem_cyc + (now - s_us_last_cyc);
    s_us_last_cyc  = now;
    s_us_acc      += total / s_cyc_per_us;
    s_us_rem_cyc   = total % s_cyc_per_us;
    return s_us_acc;
}

void bsp_time_init(void)
{
    s_cyc_per_us  = SystemCoreClock / 1000000u;
    s_us_last_cyc = DWT->CYCCNT;
    s_us_rem_cyc  = 0u;
    s_us_acc      = 0u;
    s_ms          = 0u;
    (void)SysTick_Config(SystemCoreClock / 1000u);
    NVIC_SetPriority(SysTick_IRQn, BSP_IRQ_PRIO_SYSTICK);
}

void SysTick_Handler(void)
{
    uint32_t primask = __get_PRIMASK();
    __disable_irq();
    s_ms++;
    (void)micros_update_locked();
    __set_PRIMASK(primask);
}

uint32_t hal_millis(void)
{
    return s_ms;
}

uint32_t hal_micros(void)
{
    uint32_t primask = __get_PRIMASK();
    __disable_irq();
    uint32_t us = micros_update_locked();
    __set_PRIMASK(primask);
    return us;
}

void hal_delay_us(uint32_t us)
{
    while (us > 0u) {
        uint32_t chunk = (us > 10000u) ? 10000u : us;
        uint32_t cyc   = chunk * s_cyc_per_us;
        uint32_t t0    = DWT->CYCCNT;
        while ((DWT->CYCCNT - t0) < cyc) {
        }
        us -= chunk;
    }
}

/* Deadline helper for polled peripherals. */
typedef struct {
    uint32_t t0;
    uint32_t budget;
} deadline_t;

static deadline_t deadline_us(uint32_t us)
{
    deadline_t d;
    d.t0 = DWT->CYCCNT;
    /* cap at 2^31 cycles (13 s) so the wrap safe compare stays valid */
    uint64_t cyc = (uint64_t)us * s_cyc_per_us;
    d.budget = (cyc > 0x80000000u) ? 0x80000000u : (uint32_t)cyc;
    return d;
}

static bool expired(const deadline_t *d)
{
    return (DWT->CYCCNT - d->t0) > d->budget;
}

/* ================================================================ gpio */

enum { MODE_IN = 0u, MODE_OUT = 1u, MODE_AF = 2u, MODE_AN = 3u };
enum { PULL_NONE = 0u, PULL_UP = 1u, PULL_DOWN = 2u };
enum { SPEED_LOW = 0u, SPEED_MED = 1u, SPEED_HIGH = 2u, SPEED_VHIGH = 3u };

static void pin_cfg(GPIO_TypeDef *port, uint32_t pin, uint32_t mode, uint32_t pull,
                    uint32_t speed, bool open_drain, uint32_t af)
{
    const uint32_t s2 = pin * 2u;
    if (mode == MODE_AF) {
        const uint32_t idx = pin >> 3;
        const uint32_t s4  = (pin & 7u) * 4u;
        port->AFR[idx] = (port->AFR[idx] & ~(0xFu << s4)) | ((af & 0xFu) << s4);
    }
    port->OSPEEDR = (port->OSPEEDR & ~(3u << s2)) | (speed << s2);
    port->OTYPER  = (port->OTYPER & ~(1u << pin)) | ((open_drain ? 1u : 0u) << pin);
    port->PUPDR   = (port->PUPDR & ~(3u << s2)) | (pull << s2);
    port->MODER   = (port->MODER & ~(3u << s2)) | (mode << s2);
}

static inline void pin_write(GPIO_TypeDef *port, uint32_t pin, bool high)
{
    port->BSRR = high ? (1u << pin) : (1u << (pin + 16u));
}

static inline bool pin_read(GPIO_TypeDef *port, uint32_t pin)
{
    return ((port->IDR >> pin) & 1u) != 0u;
}

/* Output: level written before the pin becomes an output (no glitch). */
static void pin_out(GPIO_TypeDef *port, uint32_t pin, bool high, uint32_t speed)
{
    pin_write(port, pin, high);
    pin_cfg(port, pin, MODE_OUT, PULL_NONE, speed, false, 0u);
}

typedef struct {
    GPIO_TypeDef *port;
    uint8_t       pin;
    uint8_t       active_low;
} io_t;

static const io_t s_out[HAL_OUT_COUNT] = {
    [HAL_OUT_EXC_EN]      = {BRD_EXC_EN, 0u},
    [HAL_OUT_CAN_STBY]    = {BRD_CAN_STBY, 0u},
    [HAL_OUT_LED_RUN]     = {BRD_LED_RUN, 0u},
    [HAL_OUT_LED_CAUTION] = {BRD_LED_CAUTION, 0u},
    [HAL_OUT_LED_WARNING] = {BRD_LED_WARNING, 0u},
    [HAL_OUT_LED_LOG]     = {BRD_LED_LOG, 0u},
    [HAL_OUT_BUZZER]      = {BRD_BUZZER, 0u},
    [HAL_OUT_LCD_DC]      = {BRD_LCD_DC, 0u},
    [HAL_OUT_LCD_RST]     = {BRD_LCD_RST_N, 1u},
    [HAL_OUT_LCD_BL]      = {BRD_LCD_BL_N, 1u},
};

/* Logical state after bsp_init(): everything off, excitation off, CAN
 * transceiver in normal mode so hal_can_send() works without extra calls,
 * display released from reset (st7789_init pulses it). */
static const bool s_out_init[HAL_OUT_COUNT] = {
    [HAL_OUT_EXC_EN] = false,      [HAL_OUT_CAN_STBY] = false,
    [HAL_OUT_LED_RUN] = false,     [HAL_OUT_LED_CAUTION] = false,
    [HAL_OUT_LED_WARNING] = false, [HAL_OUT_LED_LOG] = false,
    [HAL_OUT_BUZZER] = false,      [HAL_OUT_LCD_DC] = false,
    [HAL_OUT_LCD_RST] = false,     [HAL_OUT_LCD_BL] = false,
};

typedef struct {
    GPIO_TypeDef *port;
    uint8_t       pin;
    uint8_t       active_low;
    uint8_t       pull;
} in_t;

static const in_t s_in[HAL_IN_COUNT] = {
    /* converter DRDY/FAULT outputs are push pull; the weak pull up keeps an
     * unpowered or missing converter reading "not ready / no fault" */
    [HAL_IN_ADS_DRDY]     = {BRD_ADS_DRDY_N, 1u, PULL_UP},
    [HAL_IN_TC1_DRDY]     = {BRD_TC1_DRDY_N, 1u, PULL_UP},
    [HAL_IN_TC2_DRDY]     = {BRD_TC2_DRDY_N, 1u, PULL_UP},
    [HAL_IN_TC1_FAULT]    = {BRD_TC1_FAULT_N, 1u, PULL_UP},
    [HAL_IN_TC2_FAULT]    = {BRD_TC2_FAULT_N, 1u, PULL_UP},
    [HAL_IN_EXC_FAULT]    = {BRD_EXC_FLT_N, 1u, PULL_NONE},  /* ext 10k */
    [HAL_IN_INA_ALERT]    = {BRD_INA_ALERT_N, 1u, PULL_UP},  /* open drain */
    [HAL_IN_ACK_BTN]      = {BRD_ACK_BTN_N, 1u, PULL_NONE},  /* ext 10k + RC */
    [HAL_IN_VBUS_PRESENT] = {BRD_VBUS_DET, 0u, PULL_NONE},   /* divider */
};

void hal_out(hal_out_t pin, bool on)
{
    if ((unsigned)pin >= (unsigned)HAL_OUT_COUNT) {
        return;
    }
    const io_t *o = &s_out[pin];
    pin_write(o->port, o->pin, o->active_low ? !on : on);
}

bool hal_in(hal_in_t pin)
{
    if ((unsigned)pin >= (unsigned)HAL_IN_COUNT) {
        return false;
    }
    const in_t *i = &s_in[pin];
    bool level = pin_read(i->port, i->pin);
    return i->active_low ? !level : level;
}

static void gpio_init(void)
{
    RCC->AHB2ENR |= RCC_AHB2ENR_GPIOAEN | RCC_AHB2ENR_GPIOBEN | RCC_AHB2ENR_GPIOCEN |
                    RCC_AHB2ENR_GPIODEN;
    (void)RCC->AHB2ENR;

    for (unsigned k = 0; k < (unsigned)HAL_OUT_COUNT; k++) {
        const io_t *o = &s_out[k];
        bool on = s_out_init[k];
        pin_out(o->port, o->pin, o->active_low ? !on : on, SPEED_LOW);
    }
    for (unsigned k = 0; k < (unsigned)HAL_IN_COUNT; k++) {
        const in_t *i = &s_in[k];
        pin_cfg(i->port, i->pin, MODE_IN, i->pull, SPEED_LOW, false, 0u);
    }

    /* Chip selects idle high (inactive). */
    pin_out(BRD_ADS_CS_N, true, SPEED_MED);
    pin_out(BRD_TC1_CS_N, true, SPEED_MED);
    pin_out(BRD_TC2_CS_N, true, SPEED_MED);
    pin_out(BRD_FLASH_CS_N, true, SPEED_HIGH);
    pin_out(BRD_LCD_CS_N, true, SPEED_HIGH);
    /* LCD D/C follows the SPI2 data, give it a fast edge too. */
    pin_cfg(BRD_LCD_DC, MODE_OUT, PULL_NONE, SPEED_HIGH, false, 0u);

    /* Analog inputs (also the reset state, written for clarity). */
    pin_cfg(BRD_V5_SENSE, MODE_AN, PULL_NONE, SPEED_LOW, false, 0u);
    pin_cfg(BRD_VEXC_SENSE, MODE_AN, PULL_NONE, SPEED_LOW, false, 0u);
    pin_cfg(BRD_HW_REV, MODE_AN, PULL_NONE, SPEED_LOW, false, 0u);
    pin_cfg(BRD_USB_DM, MODE_AN, PULL_NONE, SPEED_LOW, false, 0u);
    pin_cfg(BRD_USB_DP, MODE_AN, PULL_NONE, SPEED_LOW, false, 0u);
}

/* ================================================================= spi */

#define SPI_CR1_COMMON (SPI_CR1_MSTR | SPI_CR1_SSM | SPI_CR1_SSI)
#define SPI_MODE_0     0u
#define SPI_MODE_1     SPI_CR1_CPHA
#define SPI_BR_DIV8    (2u << SPI_CR1_BR_Pos) /* 160 MHz / 8  = 20 MHz  */
#define SPI_BR_DIV64   (5u << SPI_CR1_BR_Pos) /* 160 MHz / 64 = 2.5 MHz */
#define SPI_TX_ONLY    (SPI_CR1_BIDIMODE | SPI_CR1_BIDIOE)

enum { BUS_SPI1 = 0, BUS_SPI2, BUS_SPI3, BUS_COUNT };

typedef struct {
    SPI_TypeDef  *spi;
    GPIO_TypeDef *cs_port;
    uint8_t       cs_pin;
    uint8_t       bus;
    uint8_t       tx_only;
    uint16_t      cr1;
} spi_dev_t;

/* PCLK2 (SPI1) and PCLK1 (SPI2, SPI3) are both 160 MHz. */
static const spi_dev_t s_spi[HAL_SPI_DEV_COUNT] = {
    [HAL_SPI_ADS1220] = {SPI1, BRD_ADS_CS_N, BUS_SPI1, 0u,
                         SPI_CR1_COMMON | SPI_MODE_1 | SPI_BR_DIV64},
    [HAL_SPI_TC1]     = {SPI1, BRD_TC1_CS_N, BUS_SPI1, 0u,
                         SPI_CR1_COMMON | SPI_MODE_1 | SPI_BR_DIV64},
    [HAL_SPI_TC2]     = {SPI1, BRD_TC2_CS_N, BUS_SPI1, 0u,
                         SPI_CR1_COMMON | SPI_MODE_1 | SPI_BR_DIV64},
    [HAL_SPI_FLASH]   = {SPI3, BRD_FLASH_CS_N, BUS_SPI3, 0u,
                         SPI_CR1_COMMON | SPI_MODE_0 | SPI_BR_DIV8},
    [HAL_SPI_LCD]     = {SPI2, BRD_LCD_CS_N, BUS_SPI2, 1u,
                         SPI_CR1_COMMON | SPI_MODE_0 | SPI_BR_DIV8 | SPI_TX_ONLY},
};

static int8_t s_spi_owner[BUS_COUNT] = {-1, -1, -1};

#define SPI_DR8(spi) (*(volatile uint8_t *)&(spi)->DR)

static void spi_hw_init(SPI_TypeDef *spi)
{
    spi->CR1 = 0u;
    /* 8 bit frames, RXNE at 8 bit FIFO level */
    spi->CR2 = (7u << SPI_CR2_DS_Pos) | SPI_CR2_FRXTH;
}

static bool spi_wait_idle(SPI_TypeDef *spi, const deadline_t *d)
{
    while ((spi->SR & (SPI_SR_FTLVL | SPI_SR_BSY)) != 0u) {
        if (expired(d)) {
            return false;
        }
    }
    return true;
}

static void spi_init(void)
{
    RCC->APB2ENR  |= RCC_APB2ENR_SPI1EN;
    RCC->APB1ENR1 |= RCC_APB1ENR1_SPI2EN | RCC_APB1ENR1_SPI3EN;
    (void)RCC->APB1ENR1;

    pin_cfg(BRD_SPI1_SCK, MODE_AF, PULL_NONE, SPEED_MED, false, BRD_AF_SPI1);
    pin_cfg(BRD_SPI1_MISO, MODE_AF, PULL_UP, SPEED_MED, false, BRD_AF_SPI1);
    pin_cfg(BRD_SPI1_MOSI, MODE_AF, PULL_NONE, SPEED_MED, false, BRD_AF_SPI1);
    pin_cfg(BRD_SPI2_SCK, MODE_AF, PULL_NONE, SPEED_HIGH, false, BRD_AF_SPI2);
    pin_cfg(BRD_SPI2_MOSI, MODE_AF, PULL_NONE, SPEED_HIGH, false, BRD_AF_SPI2);
    pin_cfg(BRD_SPI3_SCK, MODE_AF, PULL_NONE, SPEED_HIGH, false, BRD_AF_SPI3);
    pin_cfg(BRD_SPI3_MISO, MODE_AF, PULL_UP, SPEED_HIGH, false, BRD_AF_SPI3);
    pin_cfg(BRD_SPI3_MOSI, MODE_AF, PULL_NONE, SPEED_HIGH, false, BRD_AF_SPI3);

    spi_hw_init(SPI1);
    spi_hw_init(SPI2);
    spi_hw_init(SPI3);
}

int hal_spi_begin(hal_spi_dev_t dev)
{
    if ((unsigned)dev >= (unsigned)HAL_SPI_DEV_COUNT) {
        return -1;
    }
    const spi_dev_t *d = &s_spi[dev];
    if (s_spi_owner[d->bus] >= 0 && s_spi_owner[d->bus] != (int8_t)dev) {
        return -2; /* bus held by another device */
    }
    s_spi_owner[d->bus] = (int8_t)dev;

    SPI_TypeDef *spi = d->spi;
    const uint32_t want = d->cr1;
    if ((spi->CR1 & ~SPI_CR1_SPE) != want || (spi->CR1 & SPI_CR1_SPE) == 0u) {
        deadline_t t = deadline_us(1000u);
        (void)spi_wait_idle(spi, &t);
        spi->CR1 = want;               /* SPE = 0 while CPOL/CPHA/BR change */
        spi->CR1 = want | SPI_CR1_SPE;
    }
    while ((spi->SR & SPI_SR_FRLVL) != 0u) {
        (void)SPI_DR8(spi); /* drop stale RX bytes */
    }
    pin_write(d->cs_port, d->cs_pin, false);
    return 0;
}

int hal_spi_xfer(hal_spi_dev_t dev, const uint8_t *tx, uint8_t *rx, size_t len)
{
    if ((unsigned)dev >= (unsigned)HAL_SPI_DEV_COUNT) {
        return -1;
    }
    const spi_dev_t *d = &s_spi[dev];
    if (s_spi_owner[d->bus] != (int8_t)dev) {
        return -1; /* hal_spi_begin() not called */
    }
    if (len == 0u) {
        return 0;
    }
    SPI_TypeDef *spi = d->spi;
    /* 1 ms plus 10 us per byte: far above the 3.2 us byte time at 2.5 MHz */
    uint64_t budget_us = 1000u + (uint64_t)len * 10u;
    deadline_t t = deadline_us(budget_us > 0x7FFFFFFFu ? 0x7FFFFFFFu : (uint32_t)budget_us);

    if (d->tx_only) {
        if (rx != NULL) {
            return -3; /* SPI2 has no MISO */
        }
        for (size_t i = 0; i < len; i++) {
            while ((spi->SR & SPI_SR_TXE) == 0u) {
                if (expired(&t)) {
                    return -2;
                }
            }
            SPI_DR8(spi) = (tx != NULL) ? tx[i] : 0xFFu;
        }
        return spi_wait_idle(spi, &t) ? 0 : -2;
    }

    /* Full duplex, at most 2 bytes in flight so the 4 byte RX FIFO can
     * never overrun. */
    size_t txi = 0, rxi = 0;
    while (rxi < len) {
        uint32_t sr = spi->SR;
        if (txi < len && (txi - rxi) < 2u && (sr & SPI_SR_TXE) != 0u) {
            SPI_DR8(spi) = (tx != NULL) ? tx[txi] : 0xFFu;
            txi++;
        }
        if ((sr & SPI_SR_RXNE) != 0u) {
            uint8_t b = SPI_DR8(spi);
            if (rx != NULL) {
                rx[rxi] = b;
            }
            rxi++;
        }
        if (expired(&t)) {
            return -2;
        }
    }
    return 0;
}

void hal_spi_end(hal_spi_dev_t dev)
{
    if ((unsigned)dev >= (unsigned)HAL_SPI_DEV_COUNT) {
        return;
    }
    const spi_dev_t *d = &s_spi[dev];
    if (s_spi_owner[d->bus] != (int8_t)dev) {
        return;
    }
    deadline_t t = deadline_us(1000u);
    (void)spi_wait_idle(d->spi, &t);
    pin_write(d->cs_port, d->cs_pin, true);
    s_spi_owner[d->bus] = -1;
}

/* ================================================================= i2c
 * Kernel clock HSI16 (16 MHz, tI2CCLK = 62.5 ns), independent of SYSCLK.
 * TIMINGR fields (stm32g474xx.h I2C_TIMINGR_*_Pos):
 *   PRESC  = 1   tPRESC  = 2 / 16 MHz = 125 ns
 *   SCLL   = 10  tSCLL   = 11 * 125 ns = 1.375 us   (tLOW  >= 1.3 us)
 *   SCLH   = 4   tSCLH   =  5 * 125 ns = 0.625 us   (tHIGH >= 0.6 us)
 *   SDADEL = 2   tSDADEL =  2 * 125 ns = 0.250 us   (data hold)
 *   SCLDEL = 3   tSCLDEL =  4 * 125 ns = 0.500 us   (>= tr 300 ns + tSU;DAT 100 ns)
 * SCL period = tSCLL + tSCLH + two synchronisation delays (filter, rise
 * and fall, 2 to 3 kernel clocks each, about 0.6 us together with 2.2k
 * pull ups), so about 2.6 us: roughly 380 kHz, below the 400 kHz limit.
 * The formulas are from RM0440 as remembered (not available locally):
 * UNVERIFIED. Check with the CubeMX I2C timing tool and a scope. */
#define I2C_TIMING_400K ((1u << I2C_TIMINGR_PRESC_Pos) | (3u << I2C_TIMINGR_SCLDEL_Pos) | \
                         (2u << I2C_TIMINGR_SDADEL_Pos) | (4u << I2C_TIMINGR_SCLH_Pos) |   \
                         (10u << I2C_TIMINGR_SCLL_Pos))
_Static_assert(I2C_TIMING_400K == 0x1032040Au, "TIMINGR value documented in README");

#define I2C_OK           0
#define I2C_ERR_NACK    (-1)
#define I2C_ERR_TIMEOUT (-2)
#define I2C_ERR_ARG     (-3)
#define I2C_ERR_BUS     (-4)
#define I2C_STEP_US      2000u /* per byte or per condition */

static void i2c_pins_af(void)
{
    pin_cfg(BRD_I2C2_SDA, MODE_AF, PULL_NONE, SPEED_MED, true, BRD_AF_I2C2);
    pin_cfg(BRD_I2C2_SCL, MODE_AF, PULL_NONE, SPEED_MED, true, BRD_AF_I2C2);
}

static void i2c_peripheral_reset(void)
{
    /* PE low for at least 3 APB cycles resets the state machine. */
    I2C2->CR1 &= ~I2C_CR1_PE;
    (void)I2C2->CR1;
    (void)I2C2->CR1;
    (void)I2C2->CR1;
    I2C2->CR1 |= I2C_CR1_PE;
}

/* A slave left holding SDA low (reset mid transfer) is released by
 * clocking SCL up to 9 times, then a STOP is generated by hand. */
static void i2c_bus_recover(void)
{
    I2C2->CR1 &= ~I2C_CR1_PE;
    pin_write(BRD_I2C2_SCL, true);
    pin_write(BRD_I2C2_SDA, true);
    pin_cfg(BRD_I2C2_SCL, MODE_OUT, PULL_NONE, SPEED_LOW, true, 0u);
    pin_cfg(BRD_I2C2_SDA, MODE_OUT, PULL_NONE, SPEED_LOW, true, 0u);
    hal_delay_us(5u);
    for (int k = 0; k < 9 && !pin_read(BRD_I2C2_SDA); k++) {
        pin_write(BRD_I2C2_SCL, false);
        hal_delay_us(5u);
        pin_write(BRD_I2C2_SCL, true);
        hal_delay_us(5u);
    }
    pin_write(BRD_I2C2_SDA, false);
    hal_delay_us(5u);
    pin_write(BRD_I2C2_SCL, true);
    hal_delay_us(5u);
    pin_write(BRD_I2C2_SDA, true);
    hal_delay_us(5u);
    i2c_pins_af();
    I2C2->CR1 |= I2C_CR1_PE;
}

static void i2c_init(void)
{
    RCC->APB1ENR1 |= RCC_APB1ENR1_I2C2EN;
    (void)RCC->APB1ENR1;
    i2c_pins_af();
    I2C2->CR1     = 0u;            /* analog filter on, no digital filter */
    I2C2->TIMINGR = I2C_TIMING_400K;
    I2C2->CR1     = I2C_CR1_PE;
}

static int i2c_wait(uint32_t flag)
{
    deadline_t t = deadline_us(I2C_STEP_US);
    for (;;) {
        uint32_t isr = I2C2->ISR;
        if ((isr & flag) != 0u) {
            return I2C_OK;
        }
        if ((isr & I2C_ISR_NACKF) != 0u) {
            return I2C_ERR_NACK;
        }
        if ((isr & (I2C_ISR_BERR | I2C_ISR_ARLO)) != 0u) {
            return I2C_ERR_BUS;
        }
        if (expired(&t)) {
            return I2C_ERR_TIMEOUT;
        }
    }
}

/* Leave the peripheral idle whatever happened, return the error code. */
static int i2c_finish(int rc)
{
    if (rc == I2C_ERR_NACK) {
        /* The master sends STOP after a NACK; force it if it did not. */
        deadline_t t = deadline_us(I2C_STEP_US);
        while ((I2C2->ISR & I2C_ISR_STOPF) == 0u) {
            if (expired(&t)) {
                I2C2->CR2 |= I2C_CR2_STOP;
                break;
            }
        }
    }
    if (rc == I2C_ERR_TIMEOUT || rc == I2C_ERR_BUS) {
        i2c_peripheral_reset();
        if ((I2C2->ISR & I2C_ISR_BUSY) != 0u) {
            i2c_bus_recover();
        }
    }
    I2C2->ICR = I2C_ICR_NACKCF | I2C_ICR_STOPCF | I2C_ICR_BERRCF | I2C_ICR_ARLOCF;
    I2C2->ISR = I2C_ISR_TXE; /* flush TXDR */
    I2C2->CR2 = 0u;
    return rc;
}

static uint32_t i2c_chunk_cr2(size_t remaining, bool last_phase_end)
{
    if (remaining > 255u) {
        return (255u << I2C_CR2_NBYTES_Pos) | I2C_CR2_RELOAD;
    }
    return ((uint32_t)remaining << I2C_CR2_NBYTES_Pos) | (last_phase_end ? I2C_CR2_AUTOEND : 0u);
}

/* One phase (write or read) with RELOAD chunking for > 255 bytes.
 * end_with_stop: AUTOEND on the last chunk, else software end (TC). */
static int i2c_phase(uint8_t addr7, bool read, const uint8_t *w, uint8_t *r, size_t len,
                     bool end_with_stop)
{
    uint32_t sadd = ((uint32_t)addr7 << 1) & I2C_CR2_SADD;
    I2C2->CR2 = sadd | (read ? I2C_CR2_RD_WRN : 0u) | i2c_chunk_cr2(len, end_with_stop) |
                I2C_CR2_START;
    size_t done = 0, chunk_left = (len > 255u) ? 255u : len;
    int rc;
    while (done < len) {
        if (read) {
            rc = i2c_wait(I2C_ISR_RXNE);
            if (rc != I2C_OK) {
                return rc;
            }
            r[done] = (uint8_t)I2C2->RXDR;
        } else {
            rc = i2c_wait(I2C_ISR_TXIS);
            if (rc != I2C_OK) {
                return rc;
            }
            I2C2->TXDR = w[done];
        }
        done++;
        chunk_left--;
        if (chunk_left == 0u && done < len) {
            rc = i2c_wait(I2C_ISR_TCR);
            if (rc != I2C_OK) {
                return rc;
            }
            size_t rem = len - done;
            I2C2->CR2 = (I2C2->CR2 & ~(I2C_CR2_NBYTES | I2C_CR2_RELOAD | I2C_CR2_AUTOEND)) |
                        i2c_chunk_cr2(rem, end_with_stop);
            chunk_left = (rem > 255u) ? 255u : rem;
        }
    }
    return i2c_wait(end_with_stop ? I2C_ISR_STOPF : I2C_ISR_TC);
}

static int i2c_xfer(uint8_t addr7, const uint8_t *w, size_t wlen, uint8_t *r, size_t rlen)
{
    if (addr7 > 0x7Fu || (wlen > 0u && w == NULL) || (rlen > 0u && r == NULL)) {
        return I2C_ERR_ARG;
    }
    if ((I2C2->CR1 & I2C_CR1_PE) == 0u) {
        I2C2->CR1 |= I2C_CR1_PE;
    }
    if ((I2C2->ISR & I2C_ISR_BUSY) != 0u) {
        deadline_t t = deadline_us(I2C_STEP_US);
        while ((I2C2->ISR & I2C_ISR_BUSY) != 0u) {
            if (expired(&t)) {
                return i2c_finish(I2C_ERR_TIMEOUT);
            }
        }
    }
    I2C2->ICR = I2C_ICR_NACKCF | I2C_ICR_STOPCF | I2C_ICR_BERRCF | I2C_ICR_ARLOCF;

    int rc = I2C_OK;
    if (wlen > 0u || rlen == 0u) {
        /* rlen == 0 with wlen == 0 is an address probe (NBYTES = 0) */
        rc = i2c_phase(addr7, false, w, NULL, wlen, rlen == 0u);
    }
    if (rc == I2C_OK && rlen > 0u) {
        rc = i2c_phase(addr7, true, NULL, r, rlen, true); /* repeated START */
    }
    return i2c_finish(rc);
}

int hal_i2c_write(uint8_t addr7, const uint8_t *data, size_t len)
{
    return i2c_xfer(addr7, data, len, NULL, 0u);
}

int hal_i2c_write_read(uint8_t addr7, const uint8_t *w, size_t wlen, uint8_t *r, size_t rlen)
{
    return i2c_xfer(addr7, w, wlen, r, rlen);
}

/* ================================================================= adc
 * ADC1, single conversion, software trigger, 12 bit, synchronous clock
 * HCLK/4 = 40 MHz (LL_ADC_CLOCK_SYNC_PCLK_DIV4 = CKMODE 11, ll_adc.h line
 * 749). Sampling 247.5 cycles = 6.2 us (SMP = 110, ll_adc.h line 1718),
 * hardware oversampling 8x with right shift 3 (OVSR = 010, OVSS = 0011,
 * ll_adc.h lines 2186, 2221): 8 * 260 cycles = 52 us per result.
 * The datasheet minimum sampling times for VREFINT and the sensor (a few
 * us) are not available locally: 6.2 us chosen with margin, UNVERIFIED.
 *
 * Factory calibration, stm32g4xx_ll_adc.h lines 359..378 (verified):     */
#define CAL_VREFINT_ADDR  ((const volatile uint16_t *)0x1FFF75AAu) /* VREFINT_CAL_ADDR   */
#define CAL_VREFINT_MV    3000.0f                                 /* VREFINT_CAL_VREF   */
#define CAL_TS1_ADDR      ((const volatile uint16_t *)0x1FFF75A8u) /* TEMPSENSOR_CAL1    */
#define CAL_TS2_ADDR      ((const volatile uint16_t *)0x1FFF75CAu) /* TEMPSENSOR_CAL2    */
#define CAL_TS1_DEGC      30.0f                                   /* TEMPSENSOR_CAL1_TEMP */
#define CAL_TS2_DEGC      130.0f                                  /* TEMPSENSOR_CAL2_TEMP */
#define CAL_TS_VREF_MV    3000.0f                                 /* TEMPSENSOR_CAL_VREFANALOG */

/* ADC_CR bits with "rs" behaviour (ll_adc.h line 350): never write back a
 * 1 read from them. */
#define ADC_CR_RS_BITS (ADC_CR_ADCAL | ADC_CR_ADEN | ADC_CR_ADDIS | ADC_CR_JADSTART | \
                        ADC_CR_JADSTP | ADC_CR_ADSTART | ADC_CR_ADSTP)
#define ADC_SMP_247C5  6u
#define VDDA_CACHE_MS  20u

static bool     s_adc_ok;
static float    s_vdda = 3.3f;
static uint32_t s_vdda_ms;
static bool     s_vdda_valid;
static uint8_t  s_hw_rev = 0xFEu;

static void adc_cr_set(uint32_t bits)
{
    ADC1->CR = (ADC1->CR & ~ADC_CR_RS_BITS) | bits;
}

static void adc_init(void)
{
    RCC->AHB2ENR |= RCC_AHB2ENR_ADC12EN;
    (void)RCC->AHB2ENR;

    ADC12_COMMON->CCR = (ADC12_COMMON->CCR & ~(ADC_CCR_CKMODE | ADC_CCR_PRESC)) |
                        (3u << ADC_CCR_CKMODE_Pos) | ADC_CCR_VREFEN | ADC_CCR_VSENSESEL;

    /* Leave deep power down, start the regulator, wait 20 us
     * (LL_ADC_DELAY_INTERNAL_REGUL_STAB_US, ll_adc.h line 2395). */
    ADC1->CR = 0u;
    ADC1->CR = ADC_CR_ADVREGEN;
    hal_delay_us(20u);

    /* Single ended calibration. */
    adc_cr_set(ADC_CR_ADCAL);
    deadline_t t = deadline_us(10000u);
    while ((ADC1->CR & ADC_CR_ADCAL) != 0u) {
        if (expired(&t)) {
            return; /* s_adc_ok stays false */
        }
    }
    hal_delay_us(1u); /* >= 4 ADC clocks after calibration (line 2421) */

    ADC1->ISR = ADC_ISR_ADRDY;
    adc_cr_set(ADC_CR_ADEN);
    t = deadline_us(10000u);
    while ((ADC1->ISR & ADC_ISR_ADRDY) == 0u) {
        if (expired(&t)) {
            return;
        }
    }

    ADC1->CFGR  = ADC_CFGR_JQDIS | ADC_CFGR_OVRMOD; /* 12 bit, right aligned, single */
    ADC1->CFGR2 = ADC_CFGR2_ROVSE | (2u << ADC_CFGR2_OVSR_Pos) | (3u << ADC_CFGR2_OVSS_Pos);
    ADC1->SMPR1 = (ADC_SMP_247C5 << ADC_SMPR1_SMP6_Pos) | (ADC_SMP_247C5 << ADC_SMPR1_SMP7_Pos) |
                  (ADC_SMP_247C5 << ADC_SMPR1_SMP8_Pos);
    ADC1->SMPR2 = (ADC_SMP_247C5 << ADC_SMPR2_SMP16_Pos) | (ADC_SMP_247C5 << ADC_SMPR2_SMP18_Pos);

    /* Sensor start up 120 us (LL_ADC_DELAY_TEMPSENSOR_STAB_US, line 2409),
     * covers VREFINT's 12 us too. */
    hal_delay_us(120u);
    s_adc_ok = true;
}

static int adc_convert(uint32_t channel, uint16_t *raw)
{
    if (!s_adc_ok) {
        return -1;
    }
    ADC1->SQR1 = channel << ADC_SQR1_SQ1_Pos; /* L = 0: one conversion */
    ADC1->ISR  = ADC_ISR_EOC | ADC_ISR_EOS | ADC_ISR_OVR;
    adc_cr_set(ADC_CR_ADSTART);
    deadline_t t = deadline_us(1000u);
    while ((ADC1->ISR & ADC_ISR_EOC) == 0u) {
        if (expired(&t)) {
            return -2;
        }
    }
    *raw = (uint16_t)(ADC1->DR & 0xFFFFu);
    return 0;
}

static int adc_vdda(float *vdda)
{
    if (s_vdda_valid && (hal_millis() - s_vdda_ms) < VDDA_CACHE_MS) {
        *vdda = s_vdda;
        return 0;
    }
    uint16_t raw;
    if (adc_convert(BRD_ADC_CH_VREFINT, &raw) != 0 || raw == 0u) {
        return -1;
    }
    /* __LL_ADC_CALC_VREFANALOG_VOLTAGE (ll_adc.h line 3407) */
    s_vdda       = (CAL_VREFINT_MV * 0.001f) * (float)(*CAL_VREFINT_ADDR) / (float)raw;
    s_vdda_ms    = hal_millis();
    s_vdda_valid = true;
    *vdda        = s_vdda;
    return 0;
}

int hal_adc_read(hal_adc_t ch, float *out)
{
    if (out == NULL || (unsigned)ch >= (unsigned)HAL_ADC_COUNT) {
        return -1;
    }
    float vdda;
    if (adc_vdda(&vdda) != 0) {
        return -2;
    }
    uint16_t raw;
    switch (ch) {
    case HAL_ADC_VDDA:
        *out = vdda;
        return 0;
    case HAL_ADC_TEMP: {
        if (adc_convert(BRD_ADC_CH_TEMP, &raw) != 0) {
            return -2;
        }
        float cal1 = (float)(*CAL_TS1_ADDR);
        float cal2 = (float)(*CAL_TS2_ADDR);
        if (cal2 <= cal1) {
            return -3; /* blank or corrupt calibration words */
        }
        /* same formula as __LL_ADC_CALC_TEMPERATURE (ll_adc.h line 3461):
         * rescale the reading to the 3.0 V calibration reference first */
        float ts = (float)raw * (vdda * 1000.0f / CAL_TS_VREF_MV);
        *out = (CAL_TS2_DEGC - CAL_TS1_DEGC) / (cal2 - cal1) * (ts - cal1) + CAL_TS1_DEGC;
        return 0;
    }
    case HAL_ADC_V5_SENSE:
    case HAL_ADC_VEXC_SENSE:
    case HAL_ADC_HW_REV: {
        _Static_assert(HAL_ADC_V5_SENSE == 0 && HAL_ADC_VEXC_SENSE == 1 && HAL_ADC_HW_REV == 2,
                       "chan[] below is indexed by hal_adc_t");
        static const uint8_t chan[3] = {BRD_ADC_CH_V5, BRD_ADC_CH_VEXC, BRD_ADC_CH_HW_REV};
        if (adc_convert(chan[ch], &raw) != 0) {
            return -2;
        }
        *out = (float)raw * vdda / 4095.0f;
        return 0;
    }
    default:
        return -1;
    }
}

/* HW_REV divider: rev A = mid supply (1.65 V of 3.3 V). The ratio to VDDA
 * is quantised in 16 bands; band 8 is rev A (returns 0). Any other band
 * returns 0x80 | band (revision not known to this firmware), ADC failure
 * returns 0xFE. 0xFF stays reserved for the SIL. */
static void hw_rev_detect(void)
{
    float v, vdda;
    if (hal_adc_read(HAL_ADC_HW_REV, &v) != 0 || hal_adc_read(HAL_ADC_VDDA, &vdda) != 0 ||
        vdda <= 0.0f) {
        s_hw_rev = 0xFEu;
        return;
    }
    float ratio = v / vdda;
    int band = (int)(ratio * 16.0f + 0.5f);
    if (band < 0) {
        band = 0;
    }
    if (band > 16) {
        band = 16;
    }
    s_hw_rev = (band == 8) ? 0u : (uint8_t)(0x80u | (uint32_t)band);
}

uint8_t hal_hw_rev(void)
{
    return s_hw_rev;
}

/* ================================================================ link */

#define UART_TX_SIZE 2048u
#define UART_RX_SIZE 512u
_Static_assert((UART_TX_SIZE & (UART_TX_SIZE - 1u)) == 0u, "power of two");
_Static_assert((UART_RX_SIZE & (UART_RX_SIZE - 1u)) == 0u, "power of two");

/* Single producer, single consumer rings with free running indexes. */
static uint8_t           s_utx[UART_TX_SIZE];
static volatile uint32_t s_utx_head, s_utx_tail;
static uint8_t           s_urx[UART_RX_SIZE];
static volatile uint32_t s_urx_head, s_urx_tail;

volatile uint32_t bsp_uart_rx_dropped;
volatile uint32_t bsp_uart_rx_errors;

#define USART_BAUD 921600u

static void usart2_init(void)
{
    RCC->APB1ENR1 |= RCC_APB1ENR1_USART2EN;
    (void)RCC->APB1ENR1;
    pin_cfg(BRD_USART2_TX, MODE_AF, PULL_NONE, SPEED_MED, false, BRD_AF_USART2);
    pin_cfg(BRD_USART2_RX, MODE_AF, PULL_UP, SPEED_MED, false, BRD_AF_USART2);

    USART2->CR1 = 0u;
    /* Oversampling 16: BRR = 160 MHz / 921600 = 173.6 -> 174,
     * actual 919540 baud, -0.22 %. */
    USART2->BRR = (SystemCoreClock + USART_BAUD / 2u) / USART_BAUD;
    USART2->CR2 = 0u;
    USART2->CR3 = 0u;
    USART2->CR1 = USART_CR1_FIFOEN | USART_CR1_TE | USART_CR1_RE | USART_CR1_RXNEIE_RXFNEIE;
    USART2->CR1 |= USART_CR1_UE;

    NVIC_SetPriority(USART2_IRQn, BSP_IRQ_PRIO_USART2);
    NVIC_EnableIRQ(USART2_IRQn);
}

void USART2_IRQHandler(void)
{
    uint32_t isr = USART2->ISR;
    if ((isr & (USART_ISR_ORE | USART_ISR_FE | USART_ISR_NE | USART_ISR_PE)) != 0u) {
        USART2->ICR = USART_ICR_ORECF | USART_ICR_FECF | USART_ICR_NECF | USART_ICR_PECF;
        bsp_uart_rx_errors++;
    }
    while ((USART2->ISR & USART_ISR_RXNE_RXFNE) != 0u) {
        uint8_t b = (uint8_t)USART2->RDR;
        uint32_t head = s_urx_head;
        if ((head - s_urx_tail) < UART_RX_SIZE) {
            s_urx[head & (UART_RX_SIZE - 1u)] = b;
            s_urx_head = head + 1u;
        } else {
            bsp_uart_rx_dropped++;
        }
    }
    if ((USART2->CR1 & USART_CR1_TXEIE_TXFNFIE) != 0u) {
        uint32_t tail = s_utx_tail;
        while (tail != s_utx_head && (USART2->ISR & USART_ISR_TXE_TXFNF) != 0u) {
            USART2->TDR = s_utx[tail & (UART_TX_SIZE - 1u)];
            tail++;
        }
        s_utx_tail = tail;
        if (tail == s_utx_head) {
            USART2->CR1 &= ~USART_CR1_TXEIE_TXFNFIE;
        }
    }
}

static size_t uart_tx_free(void)
{
    return UART_TX_SIZE - (size_t)(s_utx_head - s_utx_tail);
}

static size_t uart_write(const uint8_t *data, size_t len)
{
    size_t room = uart_tx_free();
    size_t n    = (len < room) ? len : room;
    uint32_t head = s_utx_head;
    for (size_t i = 0; i < n; i++) {
        s_utx[(head + i) & (UART_TX_SIZE - 1u)] = data[i];
    }
    __DMB();
    s_utx_head = head + (uint32_t)n;
    if (n > 0u) {
        uint32_t primask = __get_PRIMASK();
        __disable_irq();
        USART2->CR1 |= USART_CR1_TXEIE_TXFNFIE;
        __set_PRIMASK(primask);
    }
    return n;
}

static size_t uart_read(uint8_t *buf, size_t max)
{
    uint32_t tail = s_urx_tail;
    size_t avail  = (size_t)(s_urx_head - tail);
    size_t n      = (max < avail) ? max : avail;
    for (size_t i = 0; i < n; i++) {
        buf[i] = s_urx[(tail + i) & (UART_RX_SIZE - 1u)];
    }
    __DMB();
    s_urx_tail = tail + (uint32_t)n;
    return n;
}

static bool s_link_usb;

/* USB is the link while the device is mounted (configured) and not
 * suspended. On a switch the receive side of the new link is flushed so
 * stale bytes do not reach the decoder; COBS resynchronises anyway. */
static bool link_is_usb(void)
{
    bool usb = tud_mounted() && !tud_suspended();
    if (usb != s_link_usb) {
        s_link_usb = usb;
        if (usb) {
            tud_cdc_read_flush();
        } else {
            s_urx_tail = s_urx_head;
        }
    }
    return usb;
}

size_t hal_link_tx_free(void)
{
    if (link_is_usb()) {
        return (size_t)tud_cdc_write_available();
    }
    return uart_tx_free();
}

size_t hal_link_write(const uint8_t *data, size_t len)
{
    if (data == NULL || len == 0u) {
        return 0u;
    }
    if (link_is_usb()) {
        size_t n = (size_t)tud_cdc_write(data, (uint32_t)len);
        (void)tud_cdc_write_flush();
        return n;
    }
    return uart_write(data, len);
}

size_t hal_link_read(uint8_t *buf, size_t max)
{
    if (buf == NULL || max == 0u) {
        return 0u;
    }
    if (link_is_usb()) {
        return (size_t)tud_cdc_read(buf, (uint32_t)max);
    }
    return uart_read(buf, max);
}

/* ================================================================= usb */

static bool     s_vbus_state;
static uint8_t  s_vbus_count;
static uint32_t s_vbus_ms;

static void usb_init(void)
{
    RCC->APB1ENR1 |= RCC_APB1ENR1_USBEN;
    (void)RCC->APB1ENR1;
    NVIC_SetPriority(USB_HP_IRQn, BSP_IRQ_PRIO_USB);
    NVIC_SetPriority(USB_LP_IRQn, BSP_IRQ_PRIO_USB);

    const tusb_rhport_init_t dev_init = {.role = TUSB_ROLE_DEVICE, .speed = TUSB_SPEED_AUTO};
    (void)tusb_init(0, &dev_init);

    /* No D+ pull up without VBUS (USB 2.0 back drive rule). */
    s_vbus_state = hal_in(HAL_IN_VBUS_PRESENT);
    if (!s_vbus_state) {
        (void)tud_disconnect();
    }
    s_vbus_ms = hal_millis();
}

/* VBUS debounced over 3 samples 10 ms apart, then connect/disconnect. */
static void usb_vbus_service(void)
{
    uint32_t now = hal_millis();
    if ((now - s_vbus_ms) < 10u) {
        return;
    }
    s_vbus_ms = now;
    bool v = hal_in(HAL_IN_VBUS_PRESENT);
    if (v == s_vbus_state) {
        s_vbus_count = 0u;
        return;
    }
    if (++s_vbus_count < 3u) {
        return;
    }
    s_vbus_count = 0u;
    s_vbus_state = v;
    if (v) {
        (void)tud_connect();
    } else {
        (void)tud_disconnect();
    }
}

void USB_HP_IRQHandler(void)
{
    tud_int_handler(0);
}

void USB_LP_IRQHandler(void)
{
    tud_int_handler(0);
}

/* Required by TinyUSB with OPT_OS_NONE (osal_none.h). */
uint32_t tusb_time_millis_api(void)
{
    return hal_millis();
}

/* ================================================================= can
 * FDCAN2, classic CAN 2.0, 500 kbit/s, kernel clock PLL Q = 80 MHz.
 *   prescaler 5 -> tq = 62.5 ns, 32 tq per bit:
 *   SYNC 1 + TSEG1 27 + TSEG2 4 = 32 tq = 2.0 us, sample point 87.5 %,
 *   SJW 4 tq. NBTP fields hold the value minus one (stm32g474xx.h FDCAN_NBTP_*).
 * Message RAM (fixed on G4, stm32g4xx_hal_fdcan.c lines 211..235): per
 * instance 0x350 bytes from SRAMCAN_BASE, FDCAN2 at +0x350; TX FIFO at
 * offset 0x278, 3 elements of 18 words. TX element word 0: standard id
 * in bits 28:18; word 1: DLC in bits 19:16 (FDCAN_CopyMessageToRAM,
 * line 3483). Received frames are rejected (no filters, ANFS = ANFE =
 * reject, remote frames rejected): the board only broadcasts.          */
#define CAN_BITRATE      500000u
#define CAN_PRESC        5u
#define CAN_TSEG1        27u
#define CAN_TSEG2        4u
#define CAN_SJW          4u
_Static_assert(BRD_PLLQ_HZ / CAN_PRESC / (1u + CAN_TSEG1 + CAN_TSEG2) == CAN_BITRATE,
               "CAN bit timing does not give 500 kbit/s");

/* element counts and sizes from stm32g4xx_hal_fdcan.c lines 211..223 */
#define MRAM_FLS_BYTES         (28u * 4u)  /* 28 standard filters      */
#define MRAM_FLE_BYTES         (8u * 8u)   /* 8 extended filters       */
#define MRAM_RF0_BYTES         (3u * 72u)  /* RX FIFO 0, 3 elements    */
#define MRAM_RF1_BYTES         (3u * 72u)  /* RX FIFO 1, 3 elements    */
#define MRAM_TEF_BYTES         (3u * 8u)   /* TX event FIFO, 3         */
#define MRAM_TFQ_BYTES         (3u * 72u)  /* TX FIFO, 3 elements      */
#define SRAMCAN_TFQ_OFFSET     (MRAM_FLS_BYTES + MRAM_FLE_BYTES + MRAM_RF0_BYTES + \
                                MRAM_RF1_BYTES + MRAM_TEF_BYTES)
#define SRAMCAN_INSTANCE_BYTES (SRAMCAN_TFQ_OFFSET + MRAM_TFQ_BYTES)
#define SRAMCAN_TFQ_ELEM_BYTES 72u
_Static_assert(SRAMCAN_TFQ_OFFSET == 0x278u && SRAMCAN_INSTANCE_BYTES == 0x350u,
               "FDCAN message RAM layout");
#define FDCAN2_MRAM            (SRAMCAN_BASE + SRAMCAN_INSTANCE_BYTES)
#define CAN_RECOVERY_MS        100u

static bool     s_can_ok;
static uint32_t s_can_recover_ms;

static void can_init(void)
{
    RCC->APB1ENR1 |= RCC_APB1ENR1_FDCANEN;
    (void)RCC->APB1ENR1;
    pin_cfg(BRD_FDCAN2_RX, MODE_AF, PULL_UP, SPEED_MED, false, BRD_AF_FDCAN2);
    pin_cfg(BRD_FDCAN2_TX, MODE_AF, PULL_NONE, SPEED_MED, false, BRD_AF_FDCAN2);

    /* Sequence as HAL_FDCAN_Init: leave sleep, INIT, CCE. */
    FDCAN2->CCCR &= ~FDCAN_CCCR_CSR;
    deadline_t t = deadline_us(10000u);
    while ((FDCAN2->CCCR & FDCAN_CCCR_CSA) != 0u) {
        if (expired(&t)) {
            return;
        }
    }
    FDCAN2->CCCR |= FDCAN_CCCR_INIT;
    t = deadline_us(10000u);
    while ((FDCAN2->CCCR & FDCAN_CCCR_INIT) == 0u) {
        if (expired(&t)) {
            return;
        }
    }
    FDCAN2->CCCR |= FDCAN_CCCR_CCE;
    /* Classic frames, automatic retransmission, normal operation. */
    FDCAN2->CCCR &= ~(FDCAN_CCCR_FDOE | FDCAN_CCCR_BRSE | FDCAN_CCCR_DAR | FDCAN_CCCR_TXP |
                      FDCAN_CCCR_TEST | FDCAN_CCCR_MON | FDCAN_CCCR_ASM);
    FDCAN2->CCCR |= FDCAN_CCCR_PXHD;
    FDCAN2->NBTP = ((CAN_SJW - 1u) << FDCAN_NBTP_NSJW_Pos) |
                   ((CAN_PRESC - 1u) << FDCAN_NBTP_NBRP_Pos) |
                   ((CAN_TSEG1 - 1u) << FDCAN_NBTP_NTSEG1_Pos) |
                   ((CAN_TSEG2 - 1u) << FDCAN_NBTP_NTSEG2_Pos);

    volatile uint32_t *ram = (volatile uint32_t *)FDCAN2_MRAM;
    for (uint32_t k = 0; k < SRAMCAN_INSTANCE_BYTES / 4u; k++) {
        ram[k] = 0u;
    }
    FDCAN2->RXGFC = (2u << FDCAN_RXGFC_ANFS_Pos) | (2u << FDCAN_RXGFC_ANFE_Pos) |
                    FDCAN_RXGFC_RRFS | FDCAN_RXGFC_RRFE;
    FDCAN2->TXBC = 0u; /* TX FIFO mode (frames leave in write order) */

    FDCAN2->CCCR &= ~FDCAN_CCCR_INIT;
    t = deadline_us(10000u);
    while ((FDCAN2->CCCR & FDCAN_CCCR_INIT) != 0u) {
        if (expired(&t)) {
            return;
        }
    }
    s_can_ok = true;
}

bool hal_can_bus_off(void)
{
    return (FDCAN2->PSR & FDCAN_PSR_BO) != 0u;
}

int hal_can_send(uint16_t id11, const uint8_t *data, uint8_t len)
{
    if (len > 8u || (len > 0u && data == NULL)) {
        return -3;
    }
    if (!s_can_ok || hal_can_bus_off() || (FDCAN2->CCCR & FDCAN_CCCR_INIT) != 0u) {
        return -2;
    }
    uint32_t txfqs = FDCAN2->TXFQS;
    if ((txfqs & FDCAN_TXFQS_TFQF) != 0u) {
        return -1;
    }
    uint32_t idx = (txfqs & FDCAN_TXFQS_TFQPI) >> FDCAN_TXFQS_TFQPI_Pos;
    volatile uint32_t *e =
        (volatile uint32_t *)(FDCAN2_MRAM + SRAMCAN_TFQ_OFFSET + idx * SRAMCAN_TFQ_ELEM_BYTES);
    uint8_t b[8] = {0};
    for (uint8_t k = 0; k < len; k++) {
        b[k] = data[k];
    }
    e[0] = ((uint32_t)id11 & 0x7FFu) << 18;      /* XTD = RTR = ESI = 0 */
    e[1] = (uint32_t)len << 16;                  /* DLC, classic, no event */
    e[2] = (uint32_t)b[0] | ((uint32_t)b[1] << 8) | ((uint32_t)b[2] << 16) | ((uint32_t)b[3] << 24);
    e[3] = (uint32_t)b[4] | ((uint32_t)b[5] << 8) | ((uint32_t)b[6] << 16) | ((uint32_t)b[7] << 24);
    FDCAN2->TXBAR = 1u << idx;
    return 0;
}

/* Bus off sets CCCR.INIT. Clearing it starts the standard recovery (the
 * controller waits for 128 x 11 recessive bits before it may transmit).
 * Attempts are spaced by CAN_RECOVERY_MS. */
static void can_service(void)
{
    if (!s_can_ok) {
        return;
    }
    uint32_t now = hal_millis();
    if (hal_can_bus_off() && (FDCAN2->CCCR & FDCAN_CCCR_INIT) != 0u &&
        (now - s_can_recover_ms) >= CAN_RECOVERY_MS) {
        s_can_recover_ms = now;
        FDCAN2->CCCR &= ~FDCAN_CCCR_INIT;
    }
}

/* ============================================================== system */

static bool    s_wdg_started;
static uint8_t s_reset_cause;

/* IWDG: LSI 32 kHz (typical), prescaler /32 (PR = 3, IWDG_PRESCALER_32 in
 * stm32g4xx_hal_iwdg.h line 85), reload 249: (249 + 1) * 32 / 32 kHz =
 * 250 ms. Keys 0xCCCC/0x5555/0xAAAA: stm32g4xx_hal_iwdg.h lines 164..166.
 * The watchdog starts on the first hal_wdg_kick(), so slow init sequences
 * (display reset, flash wake up) before the super loop cannot trip it.
 * Frozen while the core is halted by a debugger (DBGMCU_APB1FZR1). */
#define IWDG_PR_DIV32 3u
#define IWDG_RELOAD   249u

void hal_wdg_kick(void)
{
    if (!s_wdg_started) {
        DBGMCU->APB1FZR1 |= DBGMCU_APB1FZR1_DBG_IWDG_STOP;
        IWDG->KR  = 0x0000CCCCu; /* start (also starts LSI) */
        IWDG->KR  = 0x00005555u; /* unlock PR/RLR */
        IWDG->PR  = IWDG_PR_DIV32;
        IWDG->RLR = IWDG_RELOAD;
        deadline_t t = deadline_us(2000u);
        while (IWDG->SR != 0u && !expired(&t)) {
        }
        s_wdg_started = true;
    }
    IWDG->KR = 0x0000AAAAu;
}

/* RCC_CSR flags (stm32g474xx.h lines 12857..12878). The G4 has no separate
 * power on flag: BORRSTF is set by power on and by brown out alike, so both
 * REMS_RST_POR and REMS_RST_BOR are reported. PINRSTF accompanies every
 * internal reset (the reset pulse drives NRST), so PIN is reported only
 * when no other cause is present. */
static void reset_cause_capture(void)
{
    uint32_t csr = RCC->CSR;
    uint8_t c = 0u;
    if ((csr & RCC_CSR_IWDGRSTF) != 0u) {
        c |= REMS_RST_IWDG;
    }
    if ((csr & RCC_CSR_WWDGRSTF) != 0u) {
        c |= REMS_RST_WWDG;
    }
    if ((csr & RCC_CSR_SFTRSTF) != 0u) {
        c |= REMS_RST_SW;
    }
    if ((csr & RCC_CSR_BORRSTF) != 0u) {
        c |= (uint8_t)(REMS_RST_POR | REMS_RST_BOR);
    }
    if (c == 0u && (csr & RCC_CSR_PINRSTF) != 0u) {
        c |= REMS_RST_PIN;
    }
    s_reset_cause = c;
    RCC->CSR |= RCC_CSR_RMVF;
}

uint8_t hal_reset_cause(void)
{
    return s_reset_cause;
}

void hal_uid(uint32_t uid[3])
{
    if (uid == NULL) {
        return;
    }
    const volatile uint32_t *p = (const volatile uint32_t *)UID_BASE; /* 0x1FFF7590 */
    uid[0] = p[0];
    uid[1] = p[1];
    uid[2] = p[2];
}

volatile uint16_t bsp_flash_kib;

void bsp_init(void)
{
    reset_cause_capture();
    bsp_flash_kib = *(const volatile uint16_t *)FLASHSIZE_BASE;
    bsp_time_init();
    gpio_init();
    spi_init();
    i2c_init();
    adc_init();
    hw_rev_detect();
    usart2_init();
    can_init();
    usb_init();
}

void bsp_service(void)
{
    usb_vbus_service();
    (void)link_is_usb();
    can_service();
}
