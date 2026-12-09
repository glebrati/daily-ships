/* test_sil_nominal.c : whole application on the nominal profile.
 *
 * Expected per docs/ICD.md: boot INFO and EV_BOOT, MONITOR mode, TLM at
 * 100 Hz, HEALTH at 1 Hz, no faults and master NORMAL for the whole run
 * (on a blank flash CFG_DEFAULT is allowed until SAVE_CONFIG, ICD section
 * 6), every channel valid, values tracking the synthetic profile, a clean
 * byte stream (no CRC, COBS or length errors, no sequence gaps). */
#include <math.h>
#include "rems_icd.h"
#include "sil_run.h"
#include "st7789.h"
#include "tst.h"

static sil_t h;

static struct {
    double   from_s;       /* invariants enforced from this time on */
    uint32_t violations;
    double   first_t;
    sh_tlm_t first;
} chk;

static void on_tlm(sil_t *hh, const sh_tlm_t *t, uint32_t t_ms)
{
    (void)hh;
    if ((double)t_ms * 1e-3 < chk.from_s || chk.from_s <= 0.0) {
        return;
    }
    bool ok = t->mode == REMS_MODE_MONITOR && t->master == REMS_MASTER_NORMAL &&
              t->fault == 0u && t->warning == 0u && t->caution == 0u && t->valid == 0x3FFFu;
    for (int i = 0; i < REMS_CH_COUNT; i++) {
        if (!isfinite(t->v[i])) {
            ok = false;
        }
    }
    if (!ok) {
        if (chk.violations == 0u) {
            chk.first_t = (double)t_ms * 1e-3;
            chk.first = *t;
        }
        chk.violations++;
    }
}

static void test_boot(void)
{
    TST_EQ(sil_start(&h, "nominal", 1), 0);
    sim_wdg_reset_stats();
    h.on_tlm = on_tlm;
    sil_run_until(&h, 3.0);
    TST_ASSERT(h.have_info);
    TST_EQ(h.info.icd_version, REMS_ICD_VERSION);
    TST_EQ(h.info.fw[0], REMS_FW_MAJOR);
    TST_EQ(h.info.fw[1], REMS_FW_MINOR);
    TST_EQ(h.info.fw[2], REMS_FW_PATCH);
    TST_EQ(h.info.hw_rev, 0xFF);
    TST_EQ(h.info.uid[0], 0x53494C00u);
    TST_EQ(h.info.reset_cause, REMS_RST_POR);
    int ev = sil_find_event(&h, REMS_EV_BOOT, 0);
    TST_ASSERT(ev >= 0);
    if (ev >= 0) {
        TST_NEAR(h.ev[ev].e.value, (double)REMS_RST_POR, 1e-6);
    }
    TST_ASSERT(h.have_tlm);
    TST_EQ(h.tlm.mode, REMS_MODE_MONITOR);
    /* blank flash: stored config missing, CFG_DEFAULT (caution) allowed */
    TST_EQ(h.tlm.fault & ~(1u << REMS_F_CFG_DEFAULT), 0);
    if (h.tlm.fault & (1u << REMS_F_CFG_DEFAULT)) {
        TST_EQ(h.tlm.master, REMS_MASTER_CAUTION);
    }
    TST_EQ(h.tlm.valid, 0x3FFF);
    TST_ASSERT(h.n_health >= 2);
    TST_EQ(h.health.bit_result & ~REMS_BIT_CFG, 0);
    TST_EQ(h.health.reset_cause, REMS_RST_POR);
}

static void test_save_config_clears_default(void)
{
    uint16_t seq = sil_send(&h, REMS_CMD_SAVE_CONFIG, NULL, 0);
    TST_EQ(sil_wait_ack(&h, REMS_CMD_SAVE_CONFIG, seq, 1.0), REMS_ACK_OK);
    sil_run_until(&h, sim_now_s() + 0.3);
    TST_EQ(sil_count_acks(&h, REMS_CMD_SAVE_CONFIG, seq), 1);
    TST_ASSERT(sil_find_event(&h, REMS_EV_CFG_SAVED, 0) >= 0);
    TST_EQ(h.tlm.fault, 0);
    TST_EQ(h.tlm.master, REMS_MASTER_NORMAL);
}

static void check_value(int ch, double expect, double tol)
{
    if (fabs((double)h.tlm.v[ch] - expect) > tol) {
        fprintf(stderr, "    ch %d at t=%.2f: %g, expected %g +- %g\n", ch, sim_now_s(),
                (double)h.tlm.v[ch], expect, tol);
    }
    TST_NEAR(h.tlm.v[ch], expect, tol);
}

static void test_run_profile(void)
{
    chk.from_s = sim_now_s() + 0.2;
    sil_run_until(&h, 8.0);                 /* PRETEST */
    check_value(REMS_CH_TC1, 22.0, 1.0);
    check_value(REMS_CH_TC2, 22.0, 1.0);
    check_value(REMS_CH_AIN1, 0.0, 1.0);
    check_value(REMS_CH_AIN2, 0.0, 1.0);
    check_value(REMS_CH_AIN3, 35.0, 0.5);
    check_value(REMS_CH_AIN4, 62.0, 0.5);
    check_value(REMS_CH_VBUS, 12.0, 0.05);
    check_value(REMS_CH_IBUS, 0.20, 0.01);
    check_value(REMS_CH_PBUS, 2.40, 0.1);
    check_value(REMS_CH_V5, 5.02, 0.05);
    check_value(REMS_CH_VEXC, 5.015, 0.05);
    check_value(REMS_CH_CJ1, 24.1, 0.5);
    check_value(REMS_CH_CJ2, 24.4, 0.5);
    check_value(REMS_CH_MCU, 33.4, 2.0);
    sil_run_until(&h, 15.0);                /* RAMP */
    check_value(REMS_CH_AIN1, 30.0, 2.0);
    check_value(REMS_CH_AIN2, 20.0, 2.0);
    sil_run_until(&h, 30.0);                /* STEADY */
    check_value(REMS_CH_TC1, 118.2, 1.5);
    check_value(REMS_CH_TC2, 61.5, 1.5);
    check_value(REMS_CH_AIN1, 60.0, 1.5);
    check_value(REMS_CH_AIN2, 40.0, 1.5);
    TST_EQ(sim_lcd_pixel(134, 1), RGB565(0, 170, 70)); /* display: NORMAL */
    sil_run_until(&h, 55.0);                /* SHUTDOWN, COOLDOWN */
    check_value(REMS_CH_AIN1, 0.0, 1.0);
    TST_ASSERT(h.tlm.v[REMS_CH_TC1] < 60.0f);
    sil_run_until(&h, 60.0);

    if (chk.violations) {
        fprintf(stderr, "    first invariant violation at t=%.3f: mode %u master %u fault 0x%08X "
                "warn 0x%04X caut 0x%04X valid 0x%04X\n", chk.first_t, (unsigned)chk.first.mode,
                (unsigned)chk.first.master, (unsigned)chk.first.fault, (unsigned)chk.first.warning,
                (unsigned)chk.first.caution, (unsigned)chk.first.valid);
        sil_print_events(&h, stderr);
    }
    TST_EQ(chk.violations, 0);
}

static void test_stream_and_health(void)
{
    TST_EQ(h.rx.n_crc_err, 0);
    TST_EQ(h.rx.n_cobs_err, 0);
    TST_EQ(h.rx.n_short, 0);
    TST_EQ(h.n_bad_len, 0);
    TST_EQ(h.n_unknown, 0);
    TST_EQ(h.seq_gaps, 0);
    TST_ASSERT(h.n_tlm > 5800 && h.n_tlm < 6100);   /* 100 Hz */
    TST_ASSERT(h.max_tlm_gap_ms <= 20);
    TST_ASSERT(h.n_health >= 58 && h.n_health <= 61); /* 1 Hz */
    TST_EQ(h.health.rx_errors, 0);
    TST_EQ(h.health.tx_dropped, 0);
    TST_EQ(h.health.loop_overruns, 0);
    TST_EQ(h.health.fault_sticky & ~(1u << REMS_F_CFG_DEFAULT), 0);
    TST_ASSERT(h.health.ads_rate_hz >= 150 && h.health.ads_rate_hz <= 250); /* about 200 */
    TST_ASSERT(h.health.tc_rate_hz_x10 >= 90 && h.health.tc_rate_hz_x10 <= 110); /* about 10 Hz */
    TST_NEAR(h.health.vdda_v, 3.30, 0.02);
    TST_ASSERT(h.health.uptime_s >= 58 && h.health.uptime_s <= 60);
    /* CAN: 4 frames at 10 Hz */
    TST_ASSERT(sim_can_frames() > 2200 && sim_can_frames() < 2500);
    /* watchdog kicked within its 250 ms window after init */
    TST_ASSERT(sim_wdg_kicks() > 0);
    TST_ASSERT(sim_wdg_max_gap_ns() < 250000000u);
    /* display: each ui_render within its 3 ms SPI budget */
    TST_ASSERT(h.lcd_max_step_bytes <= 7500u);
    TST_EQ(sim_st7789()->n_violations, 0);
    TST_EQ(sim_spi_errors(), 0);
    /* excitation on, no alarm lamps at the end of a fault free run */
    TST_ASSERT(sim_out_state(HAL_OUT_EXC_EN));
    TST_ASSERT(!sim_out_state(HAL_OUT_LED_WARNING));
    TST_ASSERT(!sim_out_state(HAL_OUT_LED_CAUTION));
    printf("  %u TLM, %u HEALTH, max TLM gap %u ms, ADS %u Hz/ch, TC %.1f Hz, "
           "LCD max %llu B per step, wdg max gap %.1f ms\n",
           (unsigned)h.n_tlm, (unsigned)h.n_health, (unsigned)h.max_tlm_gap_ms,
           (unsigned)h.health.ads_rate_hz, (double)h.health.tc_rate_hz_x10 * 0.1,
           (unsigned long long)h.lcd_max_step_bytes, (double)sim_wdg_max_gap_ns() * 1e-6);
}

int main(void)
{
    TST_RUN(test_boot);
    TST_RUN(test_save_config_clears_default);
    TST_RUN(test_run_profile);
    TST_RUN(test_stream_and_health);
    sim_shutdown();
    return TST_DONE();
}
