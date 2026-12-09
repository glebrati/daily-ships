/* test_core_fault_alarm.c : debounce timing of every fault class of ICD
 * section 6, fault word and edge reporting, channel alarms (rules 1..5 of
 * ICD section 5: persistence, hysteresis, latch, ACK, NaN limits, invalid
 * channels, warning masks caution) and the master annunciator. */
#include <math.h>
#include <string.h>

#include "alarm.h"
#include "config.h"
#include "fault.h"
#include "tst.h"

/* ------------------------------------------------------- edge capture */
typedef struct {
    uint8_t a, b;
    bool    set;
    float   value;
} edge_t;
static edge_t edges[256];
static int n_edges;

static void fault_cb(void *ctx, uint8_t bit, bool set)
{
    (void)ctx;
    if (n_edges < 256) {
        edges[n_edges++] = (edge_t){bit, 0, set, 0.0f};
    }
}

static void alarm_cb(void *ctx, uint8_t ch, uint8_t level, bool set, float value)
{
    (void)ctx;
    if (n_edges < 256) {
        edges[n_edges++] = (edge_t){ch, level, set, value};
    }
}

/* ------------------------------------------------------------ faults */
static void test_fault_classes(void)
{
    /* ICD section 6 class column */
    const uint8_t warn[] = {8, 10, 12, 13, 14, 15, 16, 17, 21, 25};
    const uint8_t caut[] = {0, 1, 2, 3, 4, 5, 6, 7, 9, 11, 18, 19, 20, 22, 23, 24};
    for (unsigned i = 0; i < sizeof warn; i++) {
        TST_EQ(fault_severity(warn[i]), 2);
    }
    for (unsigned i = 0; i < sizeof caut; i++) {
        TST_EQ(fault_severity(caut[i]), 1);
    }
    TST_EQ(fault_severity(26), 0);
    TST_EQ(fault_severity(31), 0);
    TST_EQ(FAULT_WARNING_MASK & FAULT_CAUTION_MASK, 0);
    TST_EQ(FAULT_DEFINED_MASK, 0x03FFFFFFu);
}

static void test_count_debounce(void)
{
    fault_mgr_t f;
    n_edges = 0;
    fault_init(&f, fault_cb, NULL);
    /* TC1_OPEN 3 conversions / 3 */
    fault_update(&f, REMS_F_TC1_OPEN, true, 0);
    fault_update(&f, REMS_F_TC1_OPEN, true, 0);
    TST_ASSERT(!fault_active(&f, REMS_F_TC1_OPEN));
    fault_update(&f, REMS_F_TC1_OPEN, false, 0); /* not consecutive: restart */
    fault_update(&f, REMS_F_TC1_OPEN, true, 0);
    fault_update(&f, REMS_F_TC1_OPEN, true, 0);
    TST_ASSERT(!fault_active(&f, REMS_F_TC1_OPEN));
    fault_update(&f, REMS_F_TC1_OPEN, true, 0);
    TST_ASSERT(fault_active(&f, REMS_F_TC1_OPEN));
    TST_EQ(n_edges, 1);
    TST_EQ(edges[0].a, REMS_F_TC1_OPEN);
    TST_ASSERT(edges[0].set);
    fault_update(&f, REMS_F_TC1_OPEN, false, 0);
    fault_update(&f, REMS_F_TC1_OPEN, false, 0);
    TST_ASSERT(fault_active(&f, REMS_F_TC1_OPEN));
    fault_update(&f, REMS_F_TC1_OPEN, false, 0);
    TST_ASSERT(!fault_active(&f, REMS_F_TC1_OPEN));
    TST_EQ(n_edges, 2);
    TST_ASSERT(!edges[1].set);
    /* sticky remembers */
    TST_ASSERT((f.sticky & FAULT_BIT(REMS_F_TC1_OPEN)) != 0u);
    TST_EQ(f.word, 0);

    /* AIN2_RANGE 10 / 10 samples */
    for (int i = 0; i < 9; i++) {
        fault_update(&f, REMS_F_AIN2_RANGE, true, 0);
    }
    TST_ASSERT(!fault_active(&f, REMS_F_AIN2_RANGE));
    fault_update(&f, REMS_F_AIN2_RANGE, true, 0);
    TST_ASSERT(fault_active(&f, REMS_F_AIN2_RANGE));

    /* ADS_COMM 3 consecutive errors / 10 good */
    for (int i = 0; i < 3; i++) {
        fault_update(&f, REMS_F_ADS_COMM, true, 0);
    }
    TST_ASSERT(fault_active(&f, REMS_F_ADS_COMM));
    for (int i = 0; i < 9; i++) {
        fault_update(&f, REMS_F_ADS_COMM, false, 0);
    }
    TST_ASSERT(fault_active(&f, REMS_F_ADS_COMM));
    fault_update(&f, REMS_F_ADS_COMM, true, 0); /* one more error: good count restarts */
    for (int i = 0; i < 9; i++) {
        fault_update(&f, REMS_F_ADS_COMM, false, 0);
    }
    TST_ASSERT(fault_active(&f, REMS_F_ADS_COMM));
    fault_update(&f, REMS_F_ADS_COMM, false, 0);
    TST_ASSERT(!fault_active(&f, REMS_F_ADS_COMM));

    /* immediate class */
    fault_update(&f, REMS_F_EXC_OC, true, 0);
    TST_ASSERT(fault_active(&f, REMS_F_EXC_OC));
    fault_update(&f, REMS_F_EXC_OC, false, 0);
    TST_ASSERT(!fault_active(&f, REMS_F_EXC_OC));
    /* out of range bits are ignored */
    fault_update(&f, 30, true, 0);
    fault_force(&f, 31, true);
    TST_EQ(f.word & 0xFC000000u, 0);
}

static void test_time_debounce(void)
{
    fault_mgr_t f;
    n_edges = 0;
    fault_init(&f, fault_cb, NULL);
    /* V5_TOL 100 ms / 100 ms sampled at 10 Hz (MCU ADC rate) */
    fault_update(&f, REMS_F_V5_TOL, true, 1000);
    TST_ASSERT(!fault_active(&f, REMS_F_V5_TOL));
    fault_update(&f, REMS_F_V5_TOL, true, 1099);
    TST_ASSERT(!fault_active(&f, REMS_F_V5_TOL));
    fault_update(&f, REMS_F_V5_TOL, true, 1100);
    TST_ASSERT(fault_active(&f, REMS_F_V5_TOL));
    fault_update(&f, REMS_F_V5_TOL, false, 1200);
    fault_update(&f, REMS_F_V5_TOL, false, 1299);
    TST_ASSERT(fault_active(&f, REMS_F_V5_TOL));
    fault_update(&f, REMS_F_V5_TOL, false, 1300);
    TST_ASSERT(!fault_active(&f, REMS_F_V5_TOL));

    /* VBUS_OV sampled at 100 Hz, with a glitch that restarts the timer */
    uint32_t t = 5000;
    int set_at = -1;
    for (int i = 0; i < 40; i++, t += 10) {
        bool raw = !(i == 5); /* one good sample at 50 ms */
        fault_update(&f, REMS_F_VBUS_OV, raw, t);
        if (set_at < 0 && fault_active(&f, REMS_F_VBUS_OV)) {
            set_at = (int)(t - 5000);
        }
    }
    TST_EQ(set_at, 160); /* restart at 60 ms, set 100 ms later */

    /* MCU_OVERT 1 s / 1 s at 10 Hz */
    t = 20000;
    for (int i = 0; i < 10; i++, t += 100) {
        fault_update(&f, REMS_F_MCU_OVERT, true, t);
    }
    TST_ASSERT(!fault_active(&f, REMS_F_MCU_OVERT)); /* 900 ms */
    fault_update(&f, REMS_F_MCU_OVERT, true, t);
    TST_ASSERT(fault_active(&f, REMS_F_MCU_OVERT)); /* 1000 ms */

    /* time wraps (hal_millis after 49 days) */
    fault_update(&f, REMS_F_VDDA_TOL, true, 0xFFFFFFC0u);
    fault_update(&f, REMS_F_VDDA_TOL, true, 0x00000024u); /* +100 ms */
    TST_ASSERT(fault_active(&f, REMS_F_VDDA_TOL));
}

static void test_force_and_edges(void)
{
    fault_mgr_t f;
    n_edges = 0;
    fault_init(&f, fault_cb, NULL);
    fault_force(&f, REMS_F_CFG_DEFAULT, true);
    fault_force(&f, REMS_F_CFG_DEFAULT, true); /* no duplicate edge */
    fault_force(&f, REMS_F_WDG_RESET, true);
    TST_EQ(n_edges, 2);
    TST_EQ(f.word, FAULT_BIT(REMS_F_CFG_DEFAULT) | FAULT_BIT(REMS_F_WDG_RESET));
    fault_force(&f, REMS_F_CFG_DEFAULT, false);
    TST_EQ(n_edges, 3);
    TST_ASSERT(!edges[2].set);
    TST_EQ(f.sticky, FAULT_BIT(REMS_F_CFG_DEFAULT) | FAULT_BIT(REMS_F_WDG_RESET));
    /* force re-syncs the debouncer: a count fault forced on needs a full
     * clear count afterwards */
    fault_force(&f, REMS_F_TC2_COMM, true);
    for (int i = 0; i < 9; i++) {
        fault_update(&f, REMS_F_TC2_COMM, false, 0);
    }
    TST_ASSERT(fault_active(&f, REMS_F_TC2_COMM));
    fault_update(&f, REMS_F_TC2_COMM, false, 0);
    TST_ASSERT(!fault_active(&f, REMS_F_TC2_COMM));
}

/* ------------------------------------------------------------ alarms */
static cfg_t cfg;
static float val[REMS_CH_COUNT];

static void eval_n(alarm_t *a, int n, uint16_t valid)
{
    for (int i = 0; i < n; i++) {
        alarm_eval(a, cfg.ch, val, valid);
    }
}

static void nominal(void)
{
    cfg_defaults(&cfg);
    const float v[REMS_CH_COUNT] = {23.0f, 23.0f, 50.0f, 50.0f, 50.0f, 50.0f, 12.0f, 0.2f,
                                    2.4f, 5.0f, 5.0f, 24.0f, 24.0f, 40.0f};
    memcpy(val, v, sizeof val);
}

static void test_alarm_persistence_and_hysteresis(void)
{
    alarm_t a;
    nominal();
    n_edges = 0;
    alarm_init(&a, alarm_cb, NULL);
    eval_n(&a, 20, 0x3FFF);
    TST_EQ(alarm_caution_mask(&a), 0);
    TST_EQ(n_edges, 0);
    /* TC1 caution hi 150, hyst 2, persist 5 */
    val[0] = 151.0f;
    eval_n(&a, 4, 0x3FFF);
    TST_EQ(alarm_caution_mask(&a), 0);
    val[0] = 149.0f; /* interrupts the run */
    eval_n(&a, 1, 0x3FFF);
    val[0] = 151.0f;
    eval_n(&a, 4, 0x3FFF);
    TST_EQ(alarm_caution_mask(&a), 0);
    eval_n(&a, 1, 0x3FFF);
    TST_EQ(alarm_caution_mask(&a), 0x0001);
    TST_EQ(n_edges, 1);
    TST_EQ(edges[0].a, 0);
    TST_EQ(edges[0].b, ALARM_LEVEL_CAUTION);
    TST_ASSERT(edges[0].set);
    TST_NEAR(edges[0].value, 151.0f, 0);
    TST_ASSERT(alarm_take_new_cautions(&a) == 0x0001);
    TST_ASSERT(alarm_take_new_cautions(&a) == 0);
    /* inside the hysteresis band: stays set forever */
    val[0] = 149.0f;
    eval_n(&a, 50, 0x3FFF);
    TST_EQ(alarm_caution_mask(&a), 0x0001);
    /* exactly at limit minus hyst counts as inside */
    val[0] = 148.0f;
    eval_n(&a, 4, 0x3FFF);
    TST_EQ(alarm_caution_mask(&a), 0x0001);
    eval_n(&a, 1, 0x3FFF);
    TST_EQ(alarm_caution_mask(&a), 0);
    TST_EQ(n_edges, 2);
    TST_ASSERT(!edges[1].set);
    /* caution does not latch: nothing for ACK to do */
    TST_EQ(alarm_ack(&a), 0);
    TST_EQ(alarm_warning_mask(&a), 0);
    TST_EQ(alarm_master(alarm_caution_mask(&a), alarm_warning_mask(&a), 0), REMS_MASTER_NORMAL);
}

static void test_alarm_low_limits(void)
{
    alarm_t a;
    nominal();
    n_edges = 0;
    alarm_init(&a, alarm_cb, NULL);
    /* VBUS: caution lo 10.0, warning lo 9.0, hyst 0.2 */
    val[REMS_CH_VBUS] = 9.5f;
    eval_n(&a, 5, 0x3FFF);
    TST_EQ(alarm_caution_mask(&a), 1u << REMS_CH_VBUS);
    val[REMS_CH_VBUS] = 8.9f;
    eval_n(&a, 5, 0x3FFF);
    TST_EQ(alarm_warning_mask(&a), 1u << REMS_CH_VBUS);
    TST_EQ(alarm_caution_mask(&a), 0); /* rule 3 */
    /* back to 10.1: within caution hysteresis (needs >= 10.2) */
    val[REMS_CH_VBUS] = 10.1f;
    eval_n(&a, 10, 0x3FFF);
    TST_EQ(alarm_warning_mask(&a), 1u << REMS_CH_VBUS); /* latched */
    uint16_t cleared = alarm_ack(&a);
    TST_EQ(cleared, 1u << REMS_CH_VBUS);
    TST_EQ(alarm_warning_mask(&a), 0);
    /* caution condition still active, now reported */
    TST_EQ(alarm_caution_mask(&a), 1u << REMS_CH_VBUS);
    val[REMS_CH_VBUS] = 10.3f;
    eval_n(&a, 5, 0x3FFF);
    TST_EQ(alarm_caution_mask(&a), 0);
}

static void test_alarm_latch_and_ack(void)
{
    alarm_t a;
    nominal();
    n_edges = 0;
    alarm_init(&a, alarm_cb, NULL);
    /* TC2 to 201: caution and warning cross together, warning wins */
    val[1] = 201.0f;
    eval_n(&a, 5, 0x3FFF);
    TST_EQ(alarm_warning_mask(&a), 0x0002);
    TST_EQ(alarm_caution_mask(&a), 0);
    TST_ASSERT(alarm_warning_unacked(&a));
    TST_EQ(n_edges, 1);
    TST_EQ(edges[0].b, ALARM_LEVEL_WARNING);
    TST_EQ(alarm_master(alarm_caution_mask(&a), alarm_warning_mask(&a), 0), REMS_MASTER_WARNING);
    /* ACK while the condition is present: latch stays, silenced */
    TST_EQ(alarm_ack(&a), 0);
    TST_EQ(alarm_warning_mask(&a), 0x0002);
    TST_ASSERT(!alarm_warning_unacked(&a));
    /* condition goes away: latch remains until the next ACK */
    val[1] = 100.0f;
    eval_n(&a, 20, 0x3FFF);
    TST_EQ(alarm_warning_mask(&a), 0x0002);
    TST_EQ(alarm_master(alarm_caution_mask(&a), alarm_warning_mask(&a), 0), REMS_MASTER_WARNING);
    /* re-trigger while latched: unacknowledged again */
    val[1] = 205.0f;
    eval_n(&a, 5, 0x3FFF);
    TST_ASSERT(alarm_warning_unacked(&a));
    val[1] = 100.0f;
    eval_n(&a, 5, 0x3FFF);
    n_edges = 0;
    TST_EQ(alarm_ack(&a), 0x0002);
    TST_EQ(alarm_warning_mask(&a), 0);
    TST_EQ(n_edges, 1);
    TST_EQ(edges[0].b, ALARM_LEVEL_WARNING);
    TST_ASSERT(!edges[0].set);
    TST_EQ(alarm_master(alarm_caution_mask(&a), alarm_warning_mask(&a), 0), REMS_MASTER_NORMAL);
}

static void test_alarm_nan_and_invalid(void)
{
    alarm_t a;
    nominal();
    n_edges = 0;
    alarm_init(&a, alarm_cb, NULL);
    /* AIN3 lower limits are NaN: very low values raise nothing */
    val[REMS_CH_AIN3] = -1000.0f;
    eval_n(&a, 20, 0x3FFF);
    TST_EQ(alarm_caution_mask(&a) | alarm_warning_mask(&a), 0);
    /* all limits NaN: nothing either way */
    cfg.ch[REMS_CH_AIN3].caution_hi = NAN;
    cfg.ch[REMS_CH_AIN3].warning_hi = NAN;
    val[REMS_CH_AIN3] = 1e6f;
    eval_n(&a, 20, 0x3FFF);
    TST_EQ(alarm_caution_mask(&a) | alarm_warning_mask(&a), 0);
    /* invalid channel (valid bit clear) beyond its limit: no alarm */
    val[REMS_CH_MCU] = 120.0f;
    uint16_t valid = (uint16_t)(0x3FFF & ~(1u << REMS_CH_MCU));
    eval_n(&a, 20, valid);
    TST_EQ(alarm_caution_mask(&a) | alarm_warning_mask(&a), 0);
    /* NaN value with valid bit set is treated as invalid */
    val[REMS_CH_MCU] = NAN;
    eval_n(&a, 20, 0x3FFF);
    TST_EQ(alarm_caution_mask(&a) | alarm_warning_mask(&a), 0);
    /* an active caution clears at once when the channel goes invalid */
    val[REMS_CH_MCU] = 90.0f;
    eval_n(&a, 5, 0x3FFF);
    TST_EQ(alarm_caution_mask(&a), 1u << REMS_CH_MCU);
    eval_n(&a, 1, valid);
    TST_EQ(alarm_caution_mask(&a), 0);
    /* alarms disabled in the channel flags */
    cfg.ch[REMS_CH_MCU].flags = REMS_CHCFG_ENABLED;
    eval_n(&a, 10, 0x3FFF);
    TST_EQ(alarm_caution_mask(&a), 0);
    /* a warning latched before the channel went invalid is still latched,
     * and ACK clears it because the condition is gone */
    cfg.ch[REMS_CH_MCU].flags = REMS_CHCFG_ENABLED | REMS_CHCFG_ALARMS;
    val[REMS_CH_MCU] = 101.0f;
    eval_n(&a, 5, 0x3FFF);
    TST_EQ(alarm_warning_mask(&a), 1u << REMS_CH_MCU);
    eval_n(&a, 1, valid);
    TST_EQ(alarm_warning_mask(&a), 1u << REMS_CH_MCU);
    TST_EQ(alarm_ack(&a), 1u << REMS_CH_MCU);
    TST_EQ(alarm_warning_mask(&a), 0);
    /* persist 1: immediate */
    cfg.ch[REMS_CH_TC1].persist = 1;
    val[REMS_CH_TC1] = 150.5f;
    eval_n(&a, 1, 0x3FFF);
    TST_EQ(alarm_caution_mask(&a), 1u << REMS_CH_TC1);
}

static void test_alarm_inhibit(void)
{
    alarm_t a;
    nominal();
    n_edges = 0;
    alarm_init(&a, alarm_cb, NULL);
    val[0] = 160.0f;
    val[1] = 210.0f;
    eval_n(&a, 5, 0x3FFF);
    TST_EQ(alarm_caution_mask(&a), 0x0001);
    TST_EQ(alarm_warning_mask(&a), 0x0002);
    alarm_inhibit(&a); /* CAL mode */
    TST_EQ(alarm_caution_mask(&a), 0);
    TST_EQ(alarm_warning_mask(&a), 0x0002); /* latch survives until ACK */
    TST_EQ(alarm_ack(&a), 0x0002);
    TST_EQ(alarm_warning_mask(&a), 0);
}

static void test_master(void)
{
    TST_EQ(alarm_master(0, 0, 0), REMS_MASTER_NORMAL);
    TST_EQ(alarm_master(0x0004, 0, 0), REMS_MASTER_CAUTION);
    TST_EQ(alarm_master(0, 0x0001, 0), REMS_MASTER_WARNING);
    TST_EQ(alarm_master(0x0004, 0x0001, 0), REMS_MASTER_WARNING);
    /* faults by class */
    TST_EQ(alarm_master(0, 0, FAULT_BIT(REMS_F_STALE)), REMS_MASTER_CAUTION);
    TST_EQ(alarm_master(0, 0, FAULT_BIT(REMS_F_TC2_OPEN)), REMS_MASTER_CAUTION);
    TST_EQ(alarm_master(0, 0, FAULT_BIT(REMS_F_V5_TOL)), REMS_MASTER_WARNING);
    TST_EQ(alarm_master(0, 0, FAULT_BIT(REMS_F_EXC_OC)), REMS_MASTER_WARNING);
    TST_EQ(alarm_master(0x0004, 0, FAULT_BIT(REMS_F_INA_COMM)), REMS_MASTER_WARNING);
    TST_EQ(alarm_master(0, 0, FAULT_BIT(REMS_F_WDG_RESET) | FAULT_BIT(REMS_F_LOG_FULL)),
           REMS_MASTER_CAUTION);
    /* undefined fault bits do not drive the master */
    TST_EQ(alarm_master(0, 0, 0x80000000u), REMS_MASTER_NORMAL);
    /* the golden vector tlm_warning_tc2_open_nan: caution 0x0004,
     * warning 0x0001, faults TC2_OPEN | STALE -> master 2 */
    TST_EQ(alarm_master(0x0004, 0x0001, (1u << 2) | (1u << 22)), 2);
}

int main(void)
{
    TST_RUN(test_fault_classes);
    TST_RUN(test_count_debounce);
    TST_RUN(test_time_debounce);
    TST_RUN(test_force_and_edges);
    TST_RUN(test_alarm_persistence_and_hysteresis);
    TST_RUN(test_alarm_low_limits);
    TST_RUN(test_alarm_latch_and_ack);
    TST_RUN(test_alarm_nan_and_invalid);
    TST_RUN(test_alarm_inhibit);
    TST_RUN(test_master);
    return TST_DONE();
}
