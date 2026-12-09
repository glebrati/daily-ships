/* test_drv_ads1220.c : ADS1220 driver against the register level model. */
#include <string.h>
#include "ads1220.h"
#include "hal.h"
#include "sim.h"
#include "tst.h"

static sim_signals_t sig;

static void setup(void)
{
    sim_cfg_t cfg = {.seed = 42u};
    TST_ASSERT(sim_init(&cfg) == 0);
    memset(&sig, 0, sizeof sig);
    sig.ain_ratio[0] = 0.25f;
    sig.ain_ratio[1] = 0.58f;
    sig.ain_ratio[2] = 0.35f;
    sig.ain_ratio[3] = 0.62f;
    sig.v5_v = 5.00f;
    sig.vdda_v = 3.30f;
    sig.cj_c[0] = 25.0f;
    sim_override(&sig);
    hal_out(HAL_OUT_EXC_EN, true);
}

/* Polls ready() every 10 us. Returns elapsed us, or -1 on timeout. */
static long wait_ready(long timeout_us)
{
    uint64_t t0 = sim_now_ns();
    while (!ads1220_ready()) {
        if ((long)((sim_now_ns() - t0) / 1000u) > timeout_us) {
            return -1;
        }
        hal_delay_us(10u);
    }
    return (long)((sim_now_ns() - t0) / 1000u);
}

static float convert(ads1220_input_t in, long *us)
{
    int32_t code = 0;
    TST_EQ(ads1220_start(in), 0);
    TST_ASSERT(!ads1220_ready());
    long t = wait_ready(5000);
    if (us) {
        *us = t;
    }
    TST_EQ(ads1220_read(&code), 0);
    TST_ASSERT(!ads1220_ready()); /* DRDY released by the read */
    return in >= ADS1220_IN_AVDD_MON ? ads1220_code_to_monitor_v(code) : ads1220_code_to_ratio(code);
}

static void raw(const uint8_t *tx, uint8_t *rx, size_t n)
{
    TST_EQ(hal_spi_begin(HAL_SPI_ADS1220), 0);
    TST_EQ(hal_spi_xfer(HAL_SPI_ADS1220, tx, rx, n), 0);
    hal_spi_end(HAL_SPI_ADS1220);
}

static void test_init_readback(void)
{
    setup();
    TST_EQ(ads1220_init(), 0);
    ads1220m_t *m = sim_ads1220();
    TST_EQ(m->reg[0], 0x81);
    TST_EQ(m->reg[1], 0xC0);
    TST_EQ(m->reg[2], 0x40);
    TST_EQ(m->reg[3], 0x00);
    TST_EQ(m->n_timing_violations, 0);
    TST_EQ(m->n_bad_cmds, 0);
    TST_EQ(sim_spi_errors(), 0);
}

static void test_ratios_and_timing(void)
{
    setup();
    TST_EQ(ads1220_init(), 0);
    long us = 0;
    TST_NEAR(convert(ADS1220_IN_AIN0, &us), 0.25, 1e-4);
    TST_ASSERT(us >= 1000 && us <= 1200); /* single shot at 1000 SPS */
    TST_NEAR(convert(ADS1220_IN_AIN1, NULL), 0.58, 1e-4);
    TST_NEAR(convert(ADS1220_IN_AIN2, NULL), 0.35, 1e-4);
    TST_NEAR(convert(ADS1220_IN_AIN3, NULL), 0.62, 1e-4);
    TST_EQ(sim_ads1220()->reg[0], 0xB1); /* MUX 1011 = AIN3 to AVSS */
    TST_EQ(sim_ads1220()->n_overwritten, 0);
}

static void test_ratiometric_cancels_supply(void)
{
    setup();
    TST_EQ(ads1220_init(), 0);
    sig.v5_v = 4.80f; /* excitation follows V5 */
    sim_override(&sig);
    TST_NEAR(convert(ADS1220_IN_AIN0, NULL), 0.25, 1e-4);
}

static void test_monitors(void)
{
    setup();
    TST_EQ(ads1220_init(), 0);
    TST_NEAR(convert(ADS1220_IN_AVDD_MON, NULL), 5.00, 0.002);
    TST_EQ(sim_ads1220()->reg[0] >> 4, 0xD);
    TST_NEAR(convert(ADS1220_IN_REF_MON, NULL), 4.995, 0.002);
    TST_EQ(sim_ads1220()->reg[0] >> 4, 0xC);
}

static void test_excitation_off_and_open(void)
{
    setup();
    TST_EQ(ads1220_init(), 0);
    hal_out(HAL_OUT_EXC_EN, false);
    TST_ASSERT(convert(ADS1220_IN_AIN1, NULL) < 0.01f);
    TST_NEAR(convert(ADS1220_IN_REF_MON, NULL), 0.0, 0.01);
    hal_out(HAL_OUT_EXC_EN, true);
    sig.ain_open[3] = true;
    sim_override(&sig);
    float r = convert(ADS1220_IN_AIN3, NULL);
    TST_ASSERT(r < 0.02f && r > -0.02f);
}

static void test_sign_extension(void)
{
    setup();
    TST_EQ(ads1220_init(), 0);
    /* MUX 0110 = AIN1 - AIN0 positive, then swap the inputs. */
    const uint8_t wr[3] = {0x40, 0x61, 0x08};
    raw(wr, NULL, sizeof wr);
    TST_ASSERT(wait_ready(5000) >= 0);
    int32_t code = 0;
    TST_EQ(ads1220_read(&code), 0);
    TST_NEAR(ads1220_code_to_ratio(code), 0.33, 1e-4);
    sig.ain_ratio[0] = 0.70f;
    sim_override(&sig);
    raw(wr, NULL, sizeof wr);
    TST_ASSERT(wait_ready(5000) >= 0);
    TST_EQ(ads1220_read(&code), 0);
    TST_ASSERT(code < 0);
    TST_NEAR(ads1220_code_to_ratio(code), -0.12, 1e-4);
    TST_NEAR(ads1220_code_to_ratio(-8388608), -1.0, 1e-7);
    TST_NEAR(ads1220_code_to_monitor_v(8388607 / 2), 4.096, 1e-3);
}

static void test_raw_registers_and_bus(void)
{
    setup();
    TST_EQ(ads1220_init(), 0);
    /* WREG reg 2 only, RREG all four */
    const uint8_t w[2] = {0x48, 0xC0};
    raw(w, NULL, sizeof w);
    uint8_t tx[5] = {0x23, 0xFF, 0xFF, 0xFF, 0xFF}, rx[5] = {0};
    raw(tx, rx, sizeof tx);
    TST_EQ(rx[1], 0x81);
    TST_EQ(rx[2], 0xC0);
    TST_EQ(rx[3], 0xC0);
    TST_EQ(rx[4], 0x00);
    /* undefined opcode is counted, not executed */
    const uint8_t bad = 0x80;
    raw(&bad, NULL, 1);
    TST_EQ(sim_ads1220()->n_bad_cmds, 1);
    /* DOUT high Z with CS high: the model returns 0xFF */
    TST_EQ(ads1220m_xfer(sim_ads1220(), 0x23, sim_now_ns()), 0xFF);
    /* SPI1 is shared: a second device cannot be selected at the same time */
    TST_EQ(hal_spi_begin(HAL_SPI_ADS1220), 0);
    TST_ASSERT(hal_spi_begin(HAL_SPI_TC1) != 0);
    TST_ASSERT(hal_spi_begin(HAL_SPI_FLASH) == 0); /* other bus is fine */
    hal_spi_end(HAL_SPI_FLASH);
    hal_spi_end(HAL_SPI_ADS1220);
}

static void test_data_rate_20sps(void)
{
    setup();
    TST_EQ(ads1220_init(), 0);
    const uint8_t w[3] = {0x44, 0x00, 0x08}; /* REG1 = 20 SPS, then START */
    raw(w, NULL, sizeof w);
    TST_ASSERT(!ads1220_ready());
    hal_delay_us(45000u);
    TST_ASSERT(!ads1220_ready());
    long t = wait_ready(10000);
    TST_ASSERT(t >= 0);
}

static void test_no_drdy_injection(void)
{
    setup();
    TST_EQ(ads1220_init(), 0);
    sig.ads_no_drdy = true;
    sim_override(&sig);
    TST_EQ(ads1220_start(ADS1220_IN_AIN0), 0);
    TST_EQ(wait_ready(10000), -1);
}

static void test_bad_input(void)
{
    setup();
    TST_EQ(ads1220_init(), 0);
    TST_ASSERT(ads1220_start((ads1220_input_t)9) != 0);
}

int main(void)
{
    TST_RUN(test_init_readback);
    TST_RUN(test_ratios_and_timing);
    TST_RUN(test_ratiometric_cancels_supply);
    TST_RUN(test_monitors);
    TST_RUN(test_excitation_off_and_open);
    TST_RUN(test_sign_extension);
    TST_RUN(test_raw_registers_and_bus);
    TST_RUN(test_data_rate_20sps);
    TST_RUN(test_no_drdy_injection);
    TST_RUN(test_bad_input);
    sim_shutdown();
    return TST_DONE();
}
