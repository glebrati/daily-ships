/* test_sil_faults.c : whole application on the "faults" profile.
 *
 * Script (sim/profile.c): TC2 open at 25 s, TC1 excursion to 215 degC at
 * 32..35 s, AIN4 open at 36 s, excitation overcurrent 45..46 s, VBUS sag
 * to 8.5 V at 52..55 s, ACK button at 58 s.
 *
 * Expected from docs/ICD.md sections 5 and 6:
 *   TC2_OPEN (caution) after 3 conversions (~0.3 s) and for good.
 *   TC1 warning (> 200 degC, persist 5) latched in warning_mask until ACK.
 *   AIN4_RANGE (caution) after 10 samples (~50 ms) and for good.
 *   EXC_OC (warning class) immediately, EXC_EN dropped, one retry after
 *   1 s which succeeds because the overcurrent is gone, then EXC_OC clear.
 *   VBUS warning (< 9.0 V) latched; VBUS_UV not raised (8.5 > 8.0 V).
 *   ACK clears both latched warnings (conditions gone); master falls back
 *   to CAUTION because TC2_OPEN and AIN4_RANGE remain.
 *   Every fault set and clear produces an EVENT.
 * Tolerated because the ICD leaves them open:
 *   STALE while TC2 is open or channels are invalid (the ICD golden vector
 *   shows TC2_OPEN together with STALE),
 *   AIN1..AIN3_RANGE while the excitation is off (45 to 47 s): every
 *   ratiometric input reads 0 without excitation,
 *   AIN4_RANGE cleared while the excitation is off: the application stops
 *   judging range without excitation and sets the bit again once the
 *   excitation is back and settled.
 * Anything else in fault_mask is a failure. CFG_DEFAULT is cleared with
 * SAVE_CONFIG at 1 s so the expected set is exact. */
#include <math.h>
#include "rems_icd.h"
#include "sil_run.h"
#include "st7789.h"
#include "tst.h"

#define MAX_REC 8000
#define BIT(n) (1u << (n))

typedef struct {
    uint32_t t_ms;
    uint32_t fault;
    uint16_t warning, caution, valid;
    uint8_t  master, mode;
    float    tc1, vbus;
} rec_t;

static sil_t h;
static rec_t rec[MAX_REC];
static int n_rec;

static void on_tlm(sil_t *hh, const sh_tlm_t *t, uint32_t t_ms)
{
    (void)hh;
    if (n_rec < MAX_REC) {
        rec[n_rec++] = (rec_t){t_ms, t->fault, t->warning, t->caution, t->valid, t->master,
                               t->mode, t->v[REMS_CH_TC1], t->v[REMS_CH_VBUS]};
    }
}

/* Latest record at or before t. */
static const rec_t *at(double t_s)
{
    const rec_t *r = NULL;
    uint32_t t = (uint32_t)(t_s * 1000.0 + 0.5);
    for (int i = 0; i < n_rec && rec[i].t_ms <= t; i++) {
        r = &rec[i];
    }
    static const rec_t none = {0};
    return r ? r : &none;
}

/* First time (s) at or after from_s where (field & mask) becomes nonzero
 * (set = true) or zero (set = false). -1 if never. */
static double first_change(double from_s, int which, uint32_t mask, bool set)
{
    uint32_t from = (uint32_t)(from_s * 1000.0);
    for (int i = 0; i < n_rec; i++) {
        if (rec[i].t_ms < from) {
            continue;
        }
        uint32_t v = which == 0 ? rec[i].fault : which == 1 ? rec[i].warning : rec[i].caution;
        if (((v & mask) != 0u) == set) {
            return (double)rec[i].t_ms * 1e-3;
        }
    }
    return -1.0;
}

/* True if (field & mask) has the same truth value for every record in
 * [t0, t1]. */
static bool holds(double t0, double t1, int which, uint32_t mask, bool set)
{
    for (int i = 0; i < n_rec; i++) {
        double t = (double)rec[i].t_ms * 1e-3;
        if (t < t0 || t > t1) {
            continue;
        }
        uint32_t v = which == 0 ? rec[i].fault : which == 1 ? rec[i].warning : rec[i].caution;
        if (((v & mask) != 0u) != set) {
            fprintf(stderr, "    at t=%.3f field %d = 0x%08X, mask 0x%08X expected %s\n", t, which,
                    (unsigned)v, (unsigned)mask, set ? "set" : "clear");
            return false;
        }
    }
    return true;
}

#define F 0
#define W 1
#define C 2

static void in_window(const char *what, double t, double lo, double hi)
{
    if (!(t >= lo && t <= hi)) {
        fprintf(stderr, "    %s at %.3f s, expected %.3f..%.3f\n", what, t, lo, hi);
    }
    TST_ASSERT(t >= lo && t <= hi);
}

static void test_run(void)
{
    TST_EQ(sil_start(&h, "faults", 1), 0);
    h.on_tlm = on_tlm;
    sil_run_until(&h, 1.0);
    uint16_t seq = sil_send(&h, REMS_CMD_SAVE_CONFIG, NULL, 0);
    TST_EQ(sil_wait_ack(&h, REMS_CMD_SAVE_CONFIG, seq, 1.0), REMS_ACK_OK);
    sil_run_until(&h, 34.0);
    TST_EQ(sim_lcd_pixel(134, 1), RGB565(230, 20, 20));  /* display shows WARNING */
    sil_run_until(&h, 45.05);
    TST_ASSERT(!sim_out_state(HAL_OUT_EXC_EN));          /* excitation cut      */
    sil_run_until(&h, 46.5);
    TST_ASSERT(sim_out_state(HAL_OUT_EXC_EN));           /* one retry, success  */
    sil_run_until(&h, 60.0);
    TST_EQ(sim_lcd_pixel(134, 1), RGB565(255, 176, 0));  /* back to CAUTION     */
}

static void test_fault_bits(void)
{
    const uint32_t required = BIT(REMS_F_TC2_OPEN) | BIT(REMS_F_AIN4_RANGE) | BIT(REMS_F_EXC_OC);
    const uint32_t ain_exc = BIT(REMS_F_AIN1_RANGE) | BIT(REMS_F_AIN2_RANGE) | BIT(REMS_F_AIN3_RANGE);
    /* nothing before the first injection */
    TST_ASSERT(holds(2.0, 24.99, F, 0xFFFFFFFFu, false));
    /* exact set over the run, with the documented tolerances */
    uint32_t unexpected = 0;
    for (int i = 0; i < n_rec; i++) {
        double t = (double)rec[i].t_ms * 1e-3;
        if (t < 2.0) {
            continue;
        }
        uint32_t allowed = required;
        if (t >= 25.0) {
            allowed |= BIT(REMS_F_STALE);
        }
        if (t >= 45.0 && t <= 47.5) {
            allowed |= ain_exc;
        }
        unexpected |= rec[i].fault & ~allowed;
    }
    if (unexpected) {
        fprintf(stderr, "    unexpected fault bits 0x%08X\n", (unsigned)unexpected);
    }
    TST_EQ(unexpected, 0);
    TST_EQ(h.fault_union & required, required);

    in_window("TC2_OPEN set", first_change(24.0, F, BIT(REMS_F_TC2_OPEN), true), 25.0, 25.6);
    TST_ASSERT(holds(25.6, 60.0, F, BIT(REMS_F_TC2_OPEN), true));
    in_window("AIN4_RANGE set", first_change(30.0, F, BIT(REMS_F_AIN4_RANGE), true), 36.0, 36.3);
    TST_ASSERT(holds(36.3, 44.99, F, BIT(REMS_F_AIN4_RANGE), true));
    TST_ASSERT(holds(47.5, 60.0, F, BIT(REMS_F_AIN4_RANGE), true));
    in_window("EXC_OC set", first_change(40.0, F, BIT(REMS_F_EXC_OC), true), 45.0, 45.1);
    TST_ASSERT(holds(35.0, 44.99, F, BIT(REMS_F_EXC_OC), false));
    double oc_clr = first_change(45.1, F, BIT(REMS_F_EXC_OC), false);
    in_window("EXC_OC clear", oc_clr, 46.0, 47.5);
    TST_ASSERT(holds(47.5, 60.0, F, BIT(REMS_F_EXC_OC), false));
    TST_ASSERT(holds(47.5, 60.0, F, ain_exc, false));
    TST_ASSERT(holds(2.0, 60.0, F, BIT(REMS_F_VBUS_UV) | BIT(REMS_F_VEXC_LOW), false));
    /* the channels that lost their sensor are no longer valid */
    TST_EQ(at(30.0)->valid & BIT(REMS_CH_TC2), 0);
    TST_EQ(at(37.0)->valid & BIT(REMS_CH_AIN4), 0);
    TST_EQ(at(30.0)->valid & BIT(REMS_CH_TC1), BIT(REMS_CH_TC1));
    TST_EQ(at(59.0)->valid & BIT(REMS_CH_TC1), BIT(REMS_CH_TC1));
}

static void test_alarms(void)
{
    const uint32_t w_tc1 = BIT(REMS_CH_TC1), w_vbus = BIT(REMS_CH_VBUS);
    TST_ASSERT(holds(2.0, 32.0, W, 0xFFFFu, false));
    TST_ASSERT(holds(2.0, 32.0, C, 0xFFFFu, false));
    /* caution (> 150 degC) on the way up, then warning (> 200 degC) */
    in_window("TC1 caution", first_change(30.0, C, w_tc1, true), 32.1, 32.6);
    in_window("TC1 warning", first_change(30.0, W, w_tc1, true), 32.6, 33.2);
    /* latched until the ACK although TC1 is back near 120 degC */
    TST_ASSERT(holds(33.2, 57.95, W, w_tc1, true));
    TST_ASSERT(at(40.0)->tc1 < 150.0f);
    in_window("VBUS warning", first_change(50.0, W, w_vbus, true), 52.0, 52.3);
    TST_ASSERT(holds(52.3, 57.95, W, w_vbus, true));
    TST_ASSERT(at(56.0)->vbus > 11.5f);
    /* warning implies caution is not reported for that channel */
    TST_EQ(at(34.0)->caution & w_tc1, 0);
    TST_EQ(at(53.5)->caution & w_vbus, 0);
    /* caution does not latch: nothing pending once the conditions are gone */
    TST_EQ(at(37.5)->caution, 0);
    TST_EQ(at(57.0)->caution, 0);
    /* ACK at 58.0 clears both latched warnings */
    double ack = first_change(57.0, W, w_tc1 | w_vbus, false);
    in_window("warnings cleared by ACK", ack, 58.0, 58.6);
    TST_ASSERT(holds(58.6, 60.0, W, 0xFFFFu, false));
    /* master annunciator */
    TST_EQ(at(20.0)->master, REMS_MASTER_NORMAL);
    TST_EQ(at(30.0)->master, REMS_MASTER_CAUTION);
    TST_EQ(at(34.0)->master, REMS_MASTER_WARNING);
    TST_EQ(at(50.0)->master, REMS_MASTER_WARNING);
    TST_EQ(at(57.9)->master, REMS_MASTER_WARNING);
    TST_EQ(at(59.0)->master, REMS_MASTER_CAUTION);
    TST_EQ(at(59.9)->mode, REMS_MODE_MONITOR);
}

static void test_events(void)
{
    /* every fault set/clear seen in TLM has its EVENT */
    for (int i = 1; i < n_rec; i++) {
        uint32_t ch = rec[i].fault ^ rec[i - 1].fault;
        for (int b = 0; b < 32; b++) {
            if (!(ch & BIT(b))) {
                continue;
            }
            bool set = (rec[i].fault & BIT(b)) != 0u;
            uint16_t code = (uint16_t)((set ? REMS_EV_FAULT_SET : REMS_EV_FAULT_CLR) + b);
            uint32_t t = rec[i].t_ms;
            int e = sil_find_event(&h, code, t > 50u ? t - 50u : 0u);
            bool ok = e >= 0 && h.ev[e].t_ms <= t + 50u;
            if (!ok) {
                fprintf(stderr, "    no EVENT 0x%04X near t=%.3f\n", (unsigned)code, (double)t * 1e-3);
            }
            TST_ASSERT(ok);
        }
    }
    int e = sil_find_event(&h, REMS_EV_WARNING_SET + REMS_CH_TC1, 30000);
    TST_ASSERT(e >= 0);
    if (e >= 0) {
        TST_EQ(h.ev[e].e.severity, 2);
        TST_EQ(h.ev[e].e.channel, REMS_CH_TC1);
        TST_ASSERT(h.ev[e].e.value > 200.0f);
    }
    TST_ASSERT(sil_find_event(&h, REMS_EV_WARNING_SET + REMS_CH_VBUS, 50000) >= 0);
    e = sil_find_event(&h, REMS_EV_ALARM_ACK, 57000);
    TST_ASSERT(e >= 0);
    if (e >= 0) {
        TST_ASSERT(h.ev[e].t_ms >= 58000u && h.ev[e].t_ms <= 58600u);
    }
    TST_ASSERT(sil_find_event(&h, REMS_EV_WARNING_CLR + REMS_CH_TC1, 57000) >= 0);
    TST_ASSERT(sil_find_event(&h, REMS_EV_WARNING_CLR + REMS_CH_VBUS, 57000) >= 0);
    e = sil_find_event(&h, REMS_EV_FAULT_SET + REMS_F_TC2_OPEN, 0);
    TST_ASSERT(e >= 0);
    if (e >= 0) {
        TST_EQ(h.ev[e].e.severity, 1);
    }
    e = sil_find_event(&h, REMS_EV_FAULT_SET + REMS_F_EXC_OC, 0);
    TST_ASSERT(e >= 0);
    if (e >= 0) {
        TST_EQ(h.ev[e].e.severity, 2);
    }
    /* clean stream throughout */
    TST_EQ(h.rx.n_crc_err + h.rx.n_cobs_err + h.rx.n_short, 0);
    TST_EQ(h.n_bad_len, 0);
    TST_EQ(h.seq_gaps, 0);
    TST_ASSERT(h.lcd_max_step_bytes <= 7500u);
    if (tst_failed) {
        sil_print_events(&h, stderr);
    }
}

int main(void)
{
    TST_RUN(test_run);
    TST_RUN(test_fault_bits);
    TST_RUN(test_alarms);
    TST_RUN(test_events);
    printf("  %d TLM records, %d events\n", n_rec, h.n_ev);
    sim_shutdown();
    return TST_DONE();
}
