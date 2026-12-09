/* test_drv_sim.c : SIL infrastructure: host codec against the golden
 * vectors, signal profile, injections and board level HAL behaviour. */
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include "hal.h"
#include "profile.h"
#include "rems_icd.h"
#include "sil_host.h"
#include "sim.h"
#include "tst.h"

#define VECTORS "../docs/icd_vectors.json"

/* ------------------------------------------------ codec vs vectors */
static int hexval(char c)
{
    if (c >= '0' && c <= '9') { return c - '0'; }
    if (c >= 'a' && c <= 'f') { return c - 'a' + 10; }
    if (c >= 'A' && c <= 'F') { return c - 'A' + 10; }
    return -1;
}

static size_t unhex(const char *s, uint8_t *out, size_t cap)
{
    size_t n = 0;
    while (s[0] && s[0] != '"' && s[1] && n < cap) {
        out[n++] = (uint8_t)(hexval(s[0]) * 16 + hexval(s[1]));
        s += 2;
    }
    return n;
}

typedef struct {
    sh_pkt_t last;
    int      count;
} capture_t;

static void cap_fn(void *ctx, const sh_pkt_t *p)
{
    capture_t *c = ctx;
    c->last = *p;
    c->count++;
}

static void test_codec_golden_vectors(void)
{
    uint8_t t[9] = {'1', '2', '3', '4', '5', '6', '7', '8', '9'};
    TST_EQ(sh_crc16(t, 9), 0x29B1);
    FILE *f = fopen(VECTORS, "rb");
    TST_ASSERT(f != NULL);
    if (!f) {
        return;
    }
    static char js[1 << 20];
    size_t n = fread(js, 1, sizeof js - 1, f);
    fclose(f);
    js[n] = '\0';
    int vectors = 0;
    const char *p = js;
    while ((p = strstr(p, "\"payload_hex\": \"")) != NULL) {
        static uint8_t payload[1024], wire[2048], mine[2048];
        const char *ph = p + strlen("\"payload_hex\": \"");
        size_t pn = unhex(ph, payload, sizeof payload);
        const char *w = strstr(ph, "\"wire_hex\": \"");
        TST_ASSERT(w != NULL);
        if (!w) {
            break;
        }
        w += strlen("\"wire_hex\": \"");
        size_t wn = unhex(w, wire, sizeof wire);
        /* decode the golden wire bytes */
        sh_rx_t rx;
        memset(&rx, 0, sizeof rx);
        capture_t c = {0};
        sh_rx_feed(&rx, wire, wn, cap_fn, &c);
        TST_EQ(c.count, 1);
        TST_EQ(c.last.len, pn);
        TST_EQ(memcmp(c.last.payload, payload, pn), 0);
        /* re-encode byte for byte */
        size_t mn = sh_frame(mine, c.last.msg_id, c.last.seq, c.last.t_ms, payload, pn);
        TST_EQ(mn, wn);
        TST_EQ(memcmp(mine, wire, wn), 0);
        vectors++;
        p = w;
    }
    TST_ASSERT(vectors >= 12);
    /* a corrupted CRC is counted and dropped */
    uint8_t fr[64];
    size_t fl = sh_frame(fr, REMS_CMD_PING, 1, 0, NULL, 0);
    fr[3] ^= 0x01;
    sh_rx_t rx;
    memset(&rx, 0, sizeof rx);
    capture_t c = {0};
    sh_rx_feed(&rx, fr, fl, cap_fn, &c);
    TST_EQ(c.count, 0);
    TST_EQ(rx.n_crc_err + rx.n_cobs_err, 1);
}

/* ---------------------------------------------------------- profile */
static void test_profile_phases(void)
{
    profile_t p;
    sim_signals_t s;
    TST_EQ(profile_init(&p, "nominal", 1), 0);
    profile_eval(&p, 5.0, &s);
    TST_NEAR(s.tc_c[0], 22.0, 0.3);
    TST_NEAR(s.ain_ratio[0], 0.04, 0.002);
    TST_NEAR(s.ain_ratio[2], 0.35, 0.002);
    TST_NEAR(s.ain_ratio[3], 0.62, 0.002);
    TST_NEAR(s.vbus_v, 12.0, 0.02);
    TST_NEAR(s.ibus_a, 0.2, 0.01);
    TST_NEAR(s.v5_v, 5.0, 0.05);
    TST_NEAR(s.vdda_v, 3.30, 0.01);
    profile_eval(&p, 15.0, &s);
    TST_NEAR((s.ain_ratio[0] - 0.04f) / 0.009f, 30.0, 1.5);
    TST_NEAR((s.ain_ratio[1] - 0.04f) / 0.009f, 20.0, 1.5);
    profile_eval(&p, 30.0, &s);
    TST_NEAR(s.tc_c[0], 118.2, 1.5); /* 22 + 98 (1 - exp(-20 / 5)) */
    TST_NEAR((s.ain_ratio[0] - 0.04f) / 0.009f, 60.0, 2.0);
    TST_NEAR((s.ain_ratio[1] - 0.04f) / 0.009f, 40.0, 2.0);
    profile_eval(&p, 48.0, &s);
    TST_ASSERT((s.ain_ratio[0] - 0.04f) / 0.009f < 2.0f);
    TST_ASSERT(s.tc_c[0] < 80.0f && s.tc_c[0] > 50.0f);
    profile_eval(&p, 120.0, &s);
    TST_ASSERT(s.tc_c[0] < 30.0f);
    TST_ASSERT(!strcmp(profile_phase(0.0), "PRETEST"));
    TST_ASSERT(!strcmp(profile_phase(12.0), "RAMP"));
    TST_ASSERT(!strcmp(profile_phase(30.0), "STEADY"));
    TST_ASSERT(!strcmp(profile_phase(45.0), "SHUTDOWN"));
    TST_ASSERT(!strcmp(profile_phase(55.0), "COOLDOWN"));
    /* pure function of (seed, time) */
    sim_signals_t a, b;
    profile_eval(&p, 33.333, &a);
    profile_eval(&p, 33.333, &b);
    TST_EQ(memcmp(&a, &b, sizeof a), 0);
    profile_t q;
    TST_EQ(profile_init(&q, "nominal", 2), 0);
    profile_eval(&q, 33.333, &b);
    TST_ASSERT(a.tc_c[0] != b.tc_c[0]);
    TST_ASSERT(profile_init(&q, "bogus", 1) != 0);
}

static void test_profile_faults(void)
{
    profile_t p;
    sim_signals_t s;
    TST_EQ(profile_init(&p, "faults", 1), 0);
    profile_eval(&p, 24.9, &s);
    TST_ASSERT(!s.tc_open[1]);
    profile_eval(&p, 25.1, &s);
    TST_ASSERT(s.tc_open[1]);
    profile_eval(&p, 31.9, &s);
    TST_ASSERT(s.tc_c[0] < 125.0f);
    profile_eval(&p, 34.0, &s);
    TST_ASSERT(s.tc_c[0] > 205.0f);
    profile_eval(&p, 37.0, &s);
    TST_ASSERT(s.tc_c[0] < 140.0f);
    TST_ASSERT(s.ain_open[3]);
    profile_eval(&p, 45.5, &s);
    TST_ASSERT(s.exc_oc);
    TST_NEAR(s.exc_oc_since_s, 45.0, 1e-6);
    profile_eval(&p, 46.01, &s);
    TST_ASSERT(!s.exc_oc);
    profile_eval(&p, 53.0, &s);
    TST_NEAR(s.vbus_v, 8.5, 0.05);
    profile_eval(&p, 55.1, &s);
    TST_NEAR(s.vbus_v, 12.0, 0.05);
    profile_eval(&p, 58.1, &s);
    TST_ASSERT(s.ack_btn);
    profile_eval(&p, 58.3, &s);
    TST_ASSERT(!s.ack_btn);
    /* injection syntax */
    TST_EQ(profile_add_inject(&p, "MCU_HOT@3+2.5"), 0);
    TST_ASSERT(profile_add_inject(&p, "NOPE@3") != 0);
    TST_ASSERT(profile_add_inject(&p, "VBUS_SAG") != 0);
    TST_ASSERT(profile_add_inject(&p, "VBUS_SAG@x") != 0);
    TST_ASSERT(profile_add_inject(&p, "VBUS_SAG@3+") != 0);
    profile_eval(&p, 4.0, &s);
    TST_NEAR(s.mcu_c, 105.0, 0.01);
    profile_eval(&p, 5.6, &s);
    TST_ASSERT(s.mcu_c < 50.0f);
}

/* ------------------------------------------------- board behaviour */
static void test_hal_identity_and_adc(void)
{
    sim_cfg_t cfg = {.seed = 1u};
    TST_EQ(sim_init(&cfg), 0);
    uint32_t uid[3] = {1, 1, 1};
    hal_uid(uid);
    TST_EQ(uid[0], 0x53494C00u);
    TST_EQ(uid[1], 0);
    TST_EQ(uid[2], 0);
    TST_EQ(hal_hw_rev(), 0xFF);
    TST_EQ(hal_reset_cause(), REMS_RST_POR);
    float v = 0;
    TST_EQ(hal_adc_read(HAL_ADC_V5_SENSE, &v), 0);
    TST_NEAR(v * 2.0f, 5.02, 0.02);
    TST_EQ(hal_adc_read(HAL_ADC_VEXC_SENSE, &v), 0);
    TST_NEAR(v, 0.0, 0.005); /* excitation off at power on */
    hal_out(HAL_OUT_EXC_EN, true);
    TST_EQ(hal_adc_read(HAL_ADC_VEXC_SENSE, &v), 0);
    TST_NEAR(v * 2.0f, 5.01, 0.02);
    TST_EQ(hal_adc_read(HAL_ADC_VDDA, &v), 0);
    TST_NEAR(v, 3.30, 0.01);
    TST_EQ(hal_adc_read(HAL_ADC_TEMP, &v), 0);
    TST_ASSERT(v > 25.0f && v < 45.0f);
    TST_ASSERT(hal_adc_read((hal_adc_t)99, &v) != 0);
    TST_ASSERT(hal_in(HAL_IN_VBUS_PRESENT));
    TST_ASSERT(!hal_in(HAL_IN_ACK_BTN));
    /* time only moves forward and hal_millis follows the sim clock */
    uint32_t m0 = hal_millis();
    hal_delay_us(5000u);
    TST_EQ(hal_millis() - m0, 5);
    TST_ASSERT(hal_can_send(0x101, (const uint8_t *)"\1\2", 2) == 0);
    TST_ASSERT(hal_can_send(0x800, NULL, 0) != 0);
    TST_ASSERT(!hal_can_bus_off());
    TST_EQ(sim_can_frames(), 1);
}

static void test_excitation_fault_pin(void)
{
    sim_cfg_t cfg = {.seed = 1u, .profile = "nominal"};
    TST_EQ(sim_init(&cfg), 0);
    TST_EQ(sim_inject("EXC_OC@1+1"), 0);
    hal_out(HAL_OUT_EXC_EN, true);
    sim_advance_ns(1000000000ull);                 /* t = 1.000 s */
    TST_ASSERT(!hal_in(HAL_IN_EXC_FAULT));         /* deglitch running */
    TST_NEAR(sim_exc_voltage(), 0.35, 0.01);       /* output collapsed */
    sim_advance_ns(7000000u);
    TST_ASSERT(!hal_in(HAL_IN_EXC_FAULT));
    sim_advance_ns(2000000u);                      /* 9 ms after onset */
    TST_ASSERT(hal_in(HAL_IN_EXC_FAULT));
    hal_out(HAL_OUT_EXC_EN, false);                /* firmware cuts it */
    TST_ASSERT(!hal_in(HAL_IN_EXC_FAULT));
    TST_NEAR(sim_exc_voltage(), 0.0, 1e-6);
    sim_advance_ns(1100000000ull);                 /* overcurrent gone */
    hal_out(HAL_OUT_EXC_EN, true);
    sim_advance_ns(20000000u);
    TST_ASSERT(!hal_in(HAL_IN_EXC_FAULT));
    TST_NEAR(sim_exc_voltage(), 5.01, 0.02);
    TST_EQ(sim_out_edges(HAL_OUT_EXC_EN), 3);
}

static void test_link_fifo(void)
{
    sim_cfg_t cfg = {.seed = 1u};
    TST_EQ(sim_init(&cfg), 0);
    TST_EQ(hal_link_tx_free(), SIM_LINK_FIFO);
    static uint8_t big[3000];
    memset(big, 0x55, sizeof big);
    TST_EQ(hal_link_write(big, sizeof big), SIM_LINK_FIFO); /* short write */
    TST_EQ(hal_link_tx_free(), 0);
    sim_advance_ns(1000000u);                      /* 1 ms drains 1000 B */
    size_t fr = hal_link_tx_free();
    TST_ASSERT(fr >= 999 && fr <= 1001);
    static uint8_t got[4096];
    TST_EQ(sim_link_take(got, sizeof got), SIM_LINK_FIFO);
    TST_EQ(sim_link_take(got, sizeof got), 0);
    const uint8_t cmd[3] = {1, 2, 3};
    sim_link_send(cmd, 3);
    uint8_t r[8];
    TST_EQ(hal_link_read(r, 2), 2);
    TST_EQ(hal_link_read(r, 8), 1);
    TST_EQ(r[0], 3);
    TST_EQ(hal_link_read(r, 8), 0);
}

static void test_wdg_tracking(void)
{
    sim_cfg_t cfg = {.seed = 1u};
    TST_EQ(sim_init(&cfg), 0);
    hal_wdg_kick();
    sim_advance_ns(100000000u);
    hal_wdg_kick();
    sim_advance_ns(30000000u);
    TST_EQ(sim_wdg_max_gap_ns(), 100000000u);
    TST_EQ(sim_wdg_kicks(), 2);
    sim_shutdown();
}

int main(void)
{
    TST_RUN(test_codec_golden_vectors);
    TST_RUN(test_profile_phases);
    TST_RUN(test_profile_faults);
    TST_RUN(test_hal_identity_and_adc);
    TST_RUN(test_excitation_fault_pin);
    TST_RUN(test_link_fifo);
    TST_RUN(test_wdg_tracking);
    sim_shutdown();
    return TST_DONE();
}
