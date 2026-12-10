/* test_drv_ina226.c : INA226 driver against the register level model. */
#include <string.h>
#include "hal.h"
#include "ina226.h"
#include "sim.h"
#include "tst.h"

static sim_signals_t sig;

static void setup(void)
{
    sim_cfg_t cfg = {.seed = 3u};
    TST_ASSERT(sim_init(&cfg) == 0);
    memset(&sig, 0, sizeof sig);
    sig.vbus_v = 12.0f;
    sig.ibus_a = 0.200f;
    sig.v5_v = 5.0f;
    sim_override(&sig);
}

static uint16_t rd_raw(uint8_t reg)
{
    uint8_t b[2] = {0};
    TST_EQ(hal_i2c_write_read(INA226_ADDR, &reg, 1u, b, 2u), 0);
    return (uint16_t)((b[0] << 8) | b[1]);
}

static void wr_raw(uint8_t reg, uint16_t v)
{
    const uint8_t b[3] = {reg, (uint8_t)(v >> 8), (uint8_t)v};
    TST_EQ(hal_i2c_write(INA226_ADDR, b, 3u), 0);
}

static void test_init(void)
{
    setup();
    TST_EQ(ina226_init(), 0);
    TST_EQ(sim_ina226()->cfg, 0x4327);
    TST_EQ(sim_ina226()->cal, 2048);
    TST_EQ(rd_raw(0xFE), 0x5449);
    TST_EQ(rd_raw(0xFF), 0x2260);
    /* AVG 4 x (1.1 ms + 1.1 ms) */
    TST_EQ(ina226m_period_ns(sim_ina226()), 8800000);
}

static void test_read(void)
{
    setup();
    TST_EQ(ina226_init(), 0);
    hal_delay_us(10000u);
    ina226_sample_t s;
    TST_EQ(ina226_read(&s), 0);
    TST_NEAR(s.vbus_v, 12.0, 0.004);
    TST_NEAR(s.ibus_a, 0.200, 0.0002);
    TST_NEAR(s.pbus_w, 2.40, 0.004);
    /* raw scaling: shunt 10 mV = 4000 LSB, current equals shunt with CAL 2048 */
    TST_NEAR(rd_raw(0x01), 4000, 2);
    TST_NEAR(rd_raw(0x04), 4000, 2);
    TST_NEAR(rd_raw(0x02), 9600, 4);
}

static void test_update_rate(void)
{
    setup();
    TST_EQ(ina226_init(), 0);
    hal_delay_us(9000u);
    ina226_sample_t s;
    TST_EQ(ina226_read(&s), 0);
    uint32_t n0 = sim_ina226()->n_conversions;
    hal_delay_us(1000000u);
    TST_EQ(ina226_read(&s), 0);
    /* one register update per 8.8 ms, folded lazily: at least one */
    TST_ASSERT(sim_ina226()->n_conversions > n0);
    sig.vbus_v = 9.0f;
    sim_override(&sig);
    hal_delay_us(9000u);
    TST_EQ(ina226_read(&s), 0);
    TST_NEAR(s.vbus_v, 9.0, 0.004);
}

static void test_cal_scaling_like_device(void)
{
    setup();
    TST_EQ(ina226_init(), 0);
    wr_raw(0x05, 1024); /* half the CAL: the current register halves */
    hal_delay_us(10000u);
    ina226_sample_t s;
    TST_EQ(ina226_read(&s), 0);
    TST_NEAR(s.ibus_a, 0.100, 0.0002);
    sig.ibus_a = -0.1f;
    sim_override(&sig);
    wr_raw(0x05, 2048);
    hal_delay_us(10000u);
    TST_EQ(ina226_read(&s), 0);
    TST_NEAR(s.ibus_a, -0.100, 0.0002);
    TST_NEAR(s.pbus_w, 1.20, 0.004); /* power register is unsigned */
}

static void test_reset_bit(void)
{
    setup();
    TST_EQ(ina226_init(), 0);
    wr_raw(0x00, 0x8000);
    TST_EQ(rd_raw(0x00), 0x4127);
    TST_EQ(rd_raw(0x05), 0);
}

static void test_nack(void)
{
    setup();
    sig.ina_nack = true;
    sim_override(&sig);
    TST_EQ(ina226_init(), -1);
    ina226_sample_t s;
    TST_EQ(ina226_read(&s), -1);
    const uint8_t p = 0;
    TST_ASSERT(hal_i2c_write(0x41, &p, 1u) != 0); /* nobody at 0x41 */
}

int main(void)
{
    TST_RUN(test_init);
    TST_RUN(test_read);
    TST_RUN(test_update_rate);
    TST_RUN(test_cal_scaling_like_device);
    TST_RUN(test_reset_bit);
    TST_RUN(test_nack);
    sim_shutdown();
    return TST_DONE();
}
