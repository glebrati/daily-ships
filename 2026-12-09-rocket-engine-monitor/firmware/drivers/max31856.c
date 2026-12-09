/*
 * max31856.c : MAX31856 thermocouple converter driver (SPI1, mode 1).
 *
 * Verified: 0x80 write bit on the address byte, SR at 0x0F with OPEN in
 * bit 0, TC LSB 0.0078125 degC (19 bit), CJ LSB 0.015625 degC, OCFAULT 01
 * for source resistance below 5 kOhm, automatic conversion about every
 * 100 ms with 50 Hz rejection.
 *
 * From datasheet memory, verify:
 *   CR0 (0x00): CMODE[7] 1SHOT[6] OCFAULT[5:4] CJ[3] FAULT[2] FAULTCLR[1]
 *               50/60[0]; 0x91 = automatic, OCFAULT 01, comparator fault
 *               mode, 50 Hz rejection.
 *   CR1 (0x01): AVGSEL[6:4] TC TYPE[3:0]; 0x03 = 1 sample, type K.
 *   MASK (0x02): 1 = fault masked from the FAULT pin; 0xFC leaves OV/UV
 *               and OPEN on the pin, the threshold faults stay masked.
 *   Burst read from 0x0A returns CJTH, CJTL, LTCBH, LTCBM, LTCBL, SR.
 *   LTCB is 19 bits left justified in 24, CJ 14 bits left justified in 16.
 */
#include "max31856.h"

#define REG_CR0   0x00u
#define REG_CJTH  0x0Au
#define WRITE_BIT 0x80u

#define CR0_VAL   0x91u
#define CR1_VAL   0x03u
#define MASK_VAL  0xFCu

static bool valid_dev(hal_spi_dev_t dev)
{
    return dev == HAL_SPI_TC1 || dev == HAL_SPI_TC2;
}

static int xfer(hal_spi_dev_t dev, const uint8_t *tx, uint8_t *rx, size_t n)
{
    if (hal_spi_begin(dev) != 0) {
        return -1;
    }
    int r = hal_spi_xfer(dev, tx, rx, n);
    hal_spi_end(dev);
    return r == 0 ? 0 : -1;
}

int max31856_init(hal_spi_dev_t dev)
{
    if (!valid_dev(dev)) {
        return -1;
    }
    /* CR1 and MASK first, then CR0 so conversions start fully configured. */
    const uint8_t w1[3] = {(uint8_t)(WRITE_BIT | 0x01u), CR1_VAL, MASK_VAL};
    const uint8_t w0[2] = {(uint8_t)(WRITE_BIT | REG_CR0), CR0_VAL};
    if (xfer(dev, w1, NULL, sizeof w1) != 0 || xfer(dev, w0, NULL, sizeof w0) != 0) {
        return -1;
    }
    const uint8_t tx[4] = {REG_CR0, 0xFFu, 0xFFu, 0xFFu};
    uint8_t rx[4] = {0};
    if (xfer(dev, tx, rx, sizeof tx) != 0) {
        return -1;
    }
    if (rx[1] != CR0_VAL || rx[2] != CR1_VAL || rx[3] != MASK_VAL) {
        return -2;
    }
    return 0;
}

bool max31856_ready(hal_spi_dev_t dev)
{
    if (dev == HAL_SPI_TC1) {
        return hal_in(HAL_IN_TC1_DRDY);
    }
    if (dev == HAL_SPI_TC2) {
        return hal_in(HAL_IN_TC2_DRDY);
    }
    return false;
}

int max31856_read(hal_spi_dev_t dev, max31856_sample_t *out)
{
    if (!valid_dev(dev) || !out) {
        return -1;
    }
    const uint8_t tx[7] = {REG_CJTH, 0xFFu, 0xFFu, 0xFFu, 0xFFu, 0xFFu, 0xFFu};
    uint8_t rx[7] = {0};
    if (xfer(dev, tx, rx, sizeof tx) != 0) {
        return -1;
    }
    /* SR = 0xFF is impossible (CJ high and low at once): MISO stuck high. */
    if ((rx[1] & rx[2] & rx[3] & rx[4] & rx[5] & rx[6]) == 0xFFu) {
        return -3;
    }
    uint32_t cj = ((uint32_t)rx[1] << 8) | rx[2];
    cj &= 0xFFFCu;                                  /* 14 bit, 2 unused */
    int32_t cjs = (int32_t)(cj ^ 0x8000u) - 0x8000; /* sign extend 16   */
    uint32_t tc = ((uint32_t)rx[3] << 16) | ((uint32_t)rx[4] << 8) | rx[5];
    tc &= 0xFFFFE0u;                                    /* 19 bit, 5 unused */
    int32_t tcs = (int32_t)(tc ^ 0x800000u) - 0x800000; /* sign extend 24   */
    /* left justified: 0.015625 / 4 per raw16 LSB, 0.0078125 / 32 per raw24 LSB */
    out->cj_c = (float)cjs * (1.0f / 256.0f);
    out->tc_c = (float)tcs * (1.0f / 4096.0f);
    out->fault = rx[6];
    return 0;
}
