/* test_drv_max31856.c : MAX31856 driver against the register level model. */
#include <string.h>
#include "hal.h"
#include "max31856.h"
#include "sim.h"
#include "tst.h"

static sim_signals_t sig;

static void setup(void)
{
    sim_cfg_t cfg = {.seed = 7u};
    TST_ASSERT(sim_init(&cfg) == 0);
    memset(&sig, 0, sizeof sig);
    sig.tc_c[0] = 123.456f;
    sig.tc_c[1] = 61.0f;
    sig.cj_c[0] = 24.2f;
    sig.cj_c[1] = 24.6f;
    sig.v5_v = 5.0f;
    sim_override(&sig);
}

/* Returns elapsed ms until DRDY, -1 on timeout. Polls every 0.5 ms. */
static long wait_drdy(hal_spi_dev_t dev, long timeout_ms)
{
    uint64_t t0 = sim_now_ns();
    while (!max31856_ready(dev)) {
        if ((long)((sim_now_ns() - t0) / 1000000u) > timeout_ms) {
            return -1;
        }
        hal_delay_us(500u);
    }
    return (long)((sim_now_ns() - t0) / 1000000u);
}

static void raw(hal_spi_dev_t dev, const uint8_t *tx, uint8_t *rx, size_t n)
{
    TST_EQ(hal_spi_begin(dev), 0);
    TST_EQ(hal_spi_xfer(dev, tx, rx, n), 0);
    hal_spi_end(dev);
}

static void test_init_readback(void)
{
    setup();
    TST_EQ(max31856_init(HAL_SPI_TC1), 0);
    TST_EQ(max31856_init(HAL_SPI_TC2), 0);
    max31856m_t *m = sim_max31856(0);
    TST_EQ(m->reg[0], 0x91);
    TST_EQ(m->reg[1], 0x03);
    TST_EQ(m->reg[2], 0xFC);
    TST_ASSERT(max31856_init(HAL_SPI_ADS1220) != 0);
}

static void test_timing(void)
{
    setup();
    TST_EQ(max31856_init(HAL_SPI_TC1), 0);
    long first = wait_drdy(HAL_SPI_TC1, 400);
    TST_ASSERT(first >= 165 && first <= 175); /* longer first conversion */
    max31856_sample_t s;
    TST_EQ(max31856_read(HAL_SPI_TC1, &s), 0);
    TST_ASSERT(!max31856_ready(HAL_SPI_TC1)); /* released by the read */
    long next = wait_drdy(HAL_SPI_TC1, 400);
    TST_ASSERT(next >= 94 && next <= 102);    /* about 100 ms at 50 Hz */
    uint32_t n0 = sim_max31856(0)->n_conversions;
    hal_delay_us(1000000u);
    (void)max31856_ready(HAL_SPI_TC1);
    uint32_t n = sim_max31856(0)->n_conversions - n0;
    TST_ASSERT(n >= 10 && n <= 11);
}

static void test_values(void)
{
    setup();
    TST_EQ(max31856_init(HAL_SPI_TC1), 0);
    TST_EQ(max31856_init(HAL_SPI_TC2), 0);
    TST_ASSERT(wait_drdy(HAL_SPI_TC1, 400) >= 0);
    max31856_sample_t s;
    TST_EQ(max31856_read(HAL_SPI_TC1, &s), 0);
    TST_NEAR(s.tc_c, 123.456, 0.15);
    TST_NEAR(s.cj_c, 24.2, 0.06);
    TST_EQ(s.fault, 0);
    TST_ASSERT(wait_drdy(HAL_SPI_TC2, 400) >= 0);
    TST_EQ(max31856_read(HAL_SPI_TC2, &s), 0);
    TST_NEAR(s.tc_c, 61.0, 0.15);
    TST_NEAR(s.cj_c, 24.6, 0.06);
    sig.tc_c[0] = -40.25f;
    sig.cj_c[0] = -5.5f;
    sim_override(&sig);
    TST_ASSERT(wait_drdy(HAL_SPI_TC1, 400) >= 0);
    TST_EQ(max31856_read(HAL_SPI_TC1, &s), 0);
    TST_NEAR(s.tc_c, -40.25, 0.15);
    TST_NEAR(s.cj_c, -5.5, 0.06);
}

static void test_register_formats(void)
{
    setup();
    TST_EQ(max31856_init(HAL_SPI_TC1), 0);
    max31856m_t *m = sim_max31856(0);
    m->conv_active = false; /* freeze the registers */
    max31856_sample_t s;
    /* LTCB -1 LSB = 0xFFFFE0, CJ +25.0 = 0x1900 */
    m->reg[0x0A] = 0x19; m->reg[0x0B] = 0x00;
    m->reg[0x0C] = 0xFF; m->reg[0x0D] = 0xFF; m->reg[0x0E] = 0xE0; m->reg[0x0F] = 0;
    TST_EQ(max31856_read(HAL_SPI_TC1, &s), 0);
    TST_NEAR(s.tc_c, -0.0078125, 1e-9);
    TST_NEAR(s.cj_c, 25.0, 1e-9);
    /* +1600 degC = 204800 << 5 = 0x640000, CJ -1 LSB = 0xFFFC */
    m->reg[0x0A] = 0xFF; m->reg[0x0B] = 0xFC;
    m->reg[0x0C] = 0x64; m->reg[0x0D] = 0x00; m->reg[0x0E] = 0x00; m->reg[0x0F] = 0x40;
    TST_EQ(max31856_read(HAL_SPI_TC1, &s), 0);
    TST_NEAR(s.tc_c, 1600.0, 1e-9);
    TST_NEAR(s.cj_c, -0.015625, 1e-9);
    TST_EQ(s.fault, 0x40);
    /* the unused low bits are ignored */
    m->reg[0x0B] = 0xFF; /* 0xFFFC with both unused bits set */
    m->reg[0x0E] = 0x1F;
    TST_EQ(max31856_read(HAL_SPI_TC1, &s), 0);
    TST_NEAR(s.tc_c, 1600.0, 1e-9);
    TST_NEAR(s.cj_c, -0.015625, 1e-9);
}

static void test_open_fault(void)
{
    setup();
    TST_EQ(max31856_init(HAL_SPI_TC2), 0);
    TST_ASSERT(wait_drdy(HAL_SPI_TC2, 400) >= 0);
    TST_ASSERT(!hal_in(HAL_IN_TC2_FAULT));
    sig.tc_open[1] = true;
    sim_override(&sig);
    max31856_sample_t s;
    TST_EQ(max31856_read(HAL_SPI_TC2, &s), 0);
    TST_ASSERT(wait_drdy(HAL_SPI_TC2, 400) >= 0);
    TST_EQ(max31856_read(HAL_SPI_TC2, &s), 0);
    TST_EQ(s.fault & MAX31856_SR_OPEN, MAX31856_SR_OPEN);
    TST_ASSERT(hal_in(HAL_IN_TC2_FAULT));
    TST_ASSERT(!hal_in(HAL_IN_TC1_FAULT));
    sig.tc_open[1] = false;
    sim_override(&sig);
    TST_ASSERT(wait_drdy(HAL_SPI_TC2, 400) >= 0);
    TST_EQ(max31856_read(HAL_SPI_TC2, &s), 0);
    TST_EQ(s.fault, 0);
    TST_ASSERT(!hal_in(HAL_IN_TC2_FAULT));
}

static void test_write_bit(void)
{
    setup();
    TST_EQ(max31856_init(HAL_SPI_TC1), 0);
    const uint8_t w[2] = {0x83, 0x50};     /* write CJHF */
    raw(HAL_SPI_TC1, w, NULL, sizeof w);
    const uint8_t nw[2] = {0x04, 0x11};    /* no write bit: CJLF untouched */
    raw(HAL_SPI_TC1, nw, NULL, sizeof nw);
    uint8_t tx[3] = {0x03, 0xFF, 0xFF}, rx[3] = {0};
    raw(HAL_SPI_TC1, tx, rx, sizeof tx);
    TST_EQ(rx[1], 0x50);
    TST_EQ(rx[2], 0xC0);
    /* read only registers ignore writes */
    const uint8_t ro[2] = {0x8F, 0xAA};
    raw(HAL_SPI_TC1, ro, NULL, sizeof ro);
    TST_EQ(sim_max31856(0)->reg[0x0F], 0x00);
}

static void test_threshold_fault_masked(void)
{
    setup();
    TST_EQ(max31856_init(HAL_SPI_TC1), 0);
    /* LTHFT = 100 degC (1600 * 0.0625): TCHIGH set in SR, masked on the pin */
    const uint8_t w[3] = {0x85, 0x06, 0x40};
    raw(HAL_SPI_TC1, w, NULL, sizeof w);
    TST_ASSERT(wait_drdy(HAL_SPI_TC1, 400) >= 0);
    max31856_sample_t s;
    TST_EQ(max31856_read(HAL_SPI_TC1, &s), 0);
    TST_EQ(s.fault, 0x08);
    TST_ASSERT(!hal_in(HAL_IN_TC1_FAULT));
}

static void test_comm_faults(void)
{
    setup();
    sig.tc_dead[0] = true;
    sim_override(&sig);
    TST_ASSERT(max31856_init(HAL_SPI_TC1) != 0);
    max31856_sample_t s;
    TST_EQ(max31856_read(HAL_SPI_TC1, &s), -3);
    sig.tc_dead[0] = false;
    sig.tc_stuck[1] = true;
    sim_override(&sig);
    TST_EQ(max31856_init(HAL_SPI_TC2), 0);
    TST_EQ(wait_drdy(HAL_SPI_TC2, 500), -1);
}

int main(void)
{
    TST_RUN(test_init_readback);
    TST_RUN(test_timing);
    TST_RUN(test_values);
    TST_RUN(test_register_formats);
    TST_RUN(test_open_fault);
    TST_RUN(test_write_bit);
    TST_RUN(test_threshold_fault_masked);
    TST_RUN(test_comm_faults);
    sim_shutdown();
    return TST_DONE();
}
