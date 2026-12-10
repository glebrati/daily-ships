/* app.c : REMS application core: boot, super loop scheduler, mode machine
 * (ICD section 4), built in test, and the 100 Hz processing chain
 * (ICD section 7): engineering units, valid and stale, alarms, master,
 * TLM, log records, then the 10 Hz CAN, 5 Hz display and 1 Hz HEALTH.
 *
 * Scheduling: cooperative super loop. app_step() polls every task; each
 * task does at most one short piece of work (one bus transaction, one
 * flash operation start, one LOG_DATA) and returns. Time comes from
 * hal_millis()/hal_micros() only, so the same code runs on the board and
 * in the SIL. Init may block (LCD reset, BIT, boot counter save), always
 * through hal_delay_us() with bounded iteration counts and watchdog kicks.
 */
#include <math.h>
#include <string.h>

#include "ads1220.h"
#include "app_int.h"
#include "hal.h"
#include "ina226.h"
#include "max31856.h"
#include "w25q.h"

app_t g_app;
#define G g_app

/* ------------------------------------------------------- callbacks */
static void on_fault_edge(void *ctx, uint8_t bit, bool set)
{
    (void)ctx;
    uint8_t sev = fault_severity(bit);
    link_event((uint16_t)((set ? REMS_EV_FAULT_SET : REMS_EV_FAULT_CLR) + bit),
               set ? sev : 0u, 0xFFu, 0.0f);
    if (set && sev == 2u) {
        G.fault_warn_unacked |= (uint32_t)FAULT_BIT(bit);
    } else if (set && sev == 1u) {
        G.chirp_until_ms = G.now_ms + APP_CHIRP_MS;
    }
}

static void on_alarm_edge(void *ctx, uint8_t ch, uint8_t level, bool set, float value)
{
    (void)ctx;
    uint16_t base;
    if (level == ALARM_LEVEL_WARNING) {
        base = set ? REMS_EV_WARNING_SET : REMS_EV_WARNING_CLR;
    } else {
        base = set ? REMS_EV_CAUTION_SET : REMS_EV_CAUTION_CLR;
    }
    link_event((uint16_t)(base + ch), set ? level : 0u, ch, value);
}

/* ------------------------------------------------------- modes */
bool app_mode_streaming(void)
{
    return G.mode == REMS_MODE_MONITOR || G.mode == REMS_MODE_RECORD ||
           G.mode == REMS_MODE_CAL || G.mode == REMS_MODE_SAFE;
}

void app_set_mode(uint8_t mode)
{
    uint8_t old = G.mode;
    if (mode == old) {
        return;
    }
    G.mode = mode;
    link_event(REMS_EV_MODE, 0u, 0xFFu, (float)mode);
    if (old == REMS_MODE_RECORD) {
        log_flush(&G.log);
        link_event(REMS_EV_LOG_STOP, 0u, 0xFFu, (float)G.rec_count);
    }
    if (mode == REMS_MODE_RECORD) {
        G.rec_count = 0;
        link_event(REMS_EV_LOG_START, 0u, 0xFFu, (float)log_count(&G.log));
    }
    if (mode == REMS_MODE_CAL) {
        alarm_inhibit(&G.alarms);
    }
    if (mode == REMS_MODE_SAFE) {
        exc_apply(false);
        G.exc_retry_pending = false;
    }
}

void app_ack_alarms(void)
{
    uint16_t cleared = alarm_ack(&G.alarms);
    G.fault_warn_unacked = 0;
    if (fault_active(&G.faults, REMS_F_WDG_RESET)) {
        fault_force(&G.faults, REMS_F_WDG_RESET, false);
    }
    link_event(REMS_EV_ALARM_ACK, 0u, 0xFFu, (float)cleared);
}

/* ------------------------------------------------------- BIT */
enum {
    BIT_ADS_INIT = 0,
    BIT_AVDD_START,
    BIT_AVDD_WAIT,
    BIT_TC1,
    BIT_TC2,
    BIT_INA,
    BIT_FLASH_WAIT,
    BIT_FLASH,
    BIT_CFG,
    BIT_RAILS,
    BIT_FINISH,
    BIT_IDLE,
};

#define BIT_AVDD_TIMEOUT_MS  20u
#define BIT_FLASH_TIMEOUT_MS 1000u
#define BIT_MAX_POLLS        200000u /* guard if time stood still */

void app_bit_begin(bool boot)
{
    G.bit.step = BIT_ADS_INIT;
    G.bit.result = 0;
    G.bit.boot = boot;
    G.bit.polls = 0;
    G.bit.t0_ms = hal_millis();
    G.ads.converting = false;
    app_set_mode(REMS_MODE_BIT);
}

static void bit_finish(void)
{
    uint8_t r = G.bit.result;
    G.bit_result = r;
    G.bit.step = BIT_IDLE;
    if (r == 0u) {
        link_event(REMS_EV_BIT_PASS, 0u, 0xFFu, 0.0f);
    } else {
        link_event(REMS_EV_BIT_FAIL, (r & REMS_BIT_CRITICAL) ? 2u : 1u, 0xFFu, (float)r);
    }
    if ((r & REMS_BIT_FLASH) != 0u) {
        fault_force(&G.faults, REMS_F_FLASH_COMM, true);
    }
    acq_reset();
    if ((r & REMS_BIT_CRITICAL) != 0u) {
        app_set_mode(REMS_MODE_SAFE);
        return;
    }
    app_set_mode(REMS_MODE_MONITOR);
    G.exc_retry_used = false;
    G.exc_retry_pending = false;
    if (G.exc_user) {
        exc_apply(true);
    }
}

/* One BIT item per call; returns true when something was done. */
static bool bit_step(void)
{
    uint32_t now = hal_millis();
    switch (G.bit.step) {
    case BIT_ADS_INIT:
        if (ads1220_init() != 0) {
            G.bit.result |= REMS_BIT_ADS_REG | REMS_BIT_ADS_AVDD;
            G.bit.step = BIT_TC1;
        } else {
            G.bit.step = BIT_AVDD_START;
        }
        return true;
    case BIT_AVDD_START:
        if (ads1220_start(ADS1220_IN_AVDD_MON) != 0) {
            G.bit.result |= REMS_BIT_ADS_AVDD;
            G.bit.step = BIT_TC1;
        } else {
            G.bit.t0_ms = now;
            G.bit.polls = 0;
            G.bit.step = BIT_AVDD_WAIT;
        }
        return true;
    case BIT_AVDD_WAIT:
        if (ads1220_ready()) {
            int32_t code = 0;
            if (ads1220_read(&code) != 0) {
                G.bit.result |= REMS_BIT_ADS_AVDD;
            } else {
                G.avdd_v = ads1220_code_to_monitor_v(code);
                if (!(G.avdd_v >= APP_AVDD_MIN_V && G.avdd_v <= APP_AVDD_MAX_V)) {
                    G.bit.result |= REMS_BIT_ADS_AVDD;
                }
            }
            G.bit.step = BIT_TC1;
            return true;
        }
        if ((uint32_t)(now - G.bit.t0_ms) > BIT_AVDD_TIMEOUT_MS || ++G.bit.polls > BIT_MAX_POLLS) {
            G.bit.result |= REMS_BIT_ADS_AVDD;
            G.bit.step = BIT_TC1;
            return true;
        }
        return false;
    case BIT_TC1:
        if (max31856_init(HAL_SPI_TC1) != 0) {
            G.bit.result |= REMS_BIT_TC1;
        }
        G.bit.step = BIT_TC2;
        return true;
    case BIT_TC2:
        if (max31856_init(HAL_SPI_TC2) != 0) {
            G.bit.result |= REMS_BIT_TC2;
        }
        G.bit.step = BIT_INA;
        return true;
    case BIT_INA:
        if (ina226_init() != 0) {
            G.bit.result |= REMS_BIT_INA;
        }
        G.bit.step = BIT_FLASH_WAIT;
        G.bit.t0_ms = now;
        G.bit.polls = 0;
        return true;
    case BIT_FLASH_WAIT:
        /* at boot the flash was checked before the config load */
        if (G.bit.boot || !w25q_busy()) {
            G.bit.step = BIT_FLASH;
            return true;
        }
        if ((uint32_t)(now - G.bit.t0_ms) > BIT_FLASH_TIMEOUT_MS || ++G.bit.polls > BIT_MAX_POLLS) {
            G.bit.result |= REMS_BIT_FLASH;
            G.bit.step = BIT_CFG;
            return true;
        }
        return false;
    case BIT_FLASH:
        if (!G.bit.boot) {
            bool was_ok = G.flash_ok;
            G.flash_ok = (w25q_init() == 0);
            if (G.flash_ok && !was_ok) {
                /* flash came back: find the log write pointer again
                 * (about 20 short reads, the only multi ms step of a
                 * commanded BIT, and only after a flash failure) */
                G.log_ok = (log_init(&G.log, &g_flash_ops) == 0);
            }
        }
        if (!G.flash_ok) {
            G.bit.result |= REMS_BIT_FLASH;
        }
        G.bit.step = BIT_CFG;
        return true;
    case BIT_CFG:
        if (G.bit.boot) {
            if (!G.cfg_loaded) {
                G.bit.result |= REMS_BIT_CFG;
            }
        } else if (!G.flash_ok || cfg_count_valid(&g_flash_ops) == 0) {
            G.bit.result |= REMS_BIT_CFG;
        }
        G.bit.step = BIT_RAILS;
        return true;
    case BIT_RAILS: {
        float v5 = 0.0f, vdda = 0.0f;
        bool ok = hal_adc_read(HAL_ADC_V5_SENSE, &v5) == 0 && hal_adc_read(HAL_ADC_VDDA, &vdda) == 0;
        v5 *= 2.0f; /* 10k/10k divider, fixed for BIT (independent of cal) */
        if (!ok || !(v5 >= APP_V5_MIN_V && v5 <= APP_V5_MAX_V) ||
            !(vdda >= APP_VDDA_MIN_V && vdda <= APP_VDDA_MAX_V)) {
            G.bit.result |= REMS_BIT_RAILS;
        }
        G.vdda_v = vdda;
        G.bit.step = BIT_FINISH;
        return true;
    }
    case BIT_FINISH:
        bit_finish();
        return true;
    default:
        return false;
    }
}

/* ------------------------------------------------------- 100 Hz chain */
static void process_tick(void)
{
    uint32_t now = G.now_ms;
    bool streaming = app_mode_streaming();
    uint16_t valid = 0;
    bool stale = false;
    for (uint8_t ch = 0; ch < REMS_CH_COUNT; ch++) {
        const rems_chcfg_t *c = &G.cfg.ch[ch];
        if ((c->flags & REMS_CHCFG_ENABLED) == 0u || !streaming || !acq_channel_expected(ch)) {
            continue;
        }
        bool fresh = (uint32_t)(now - G.upd_ms[ch]) <= c->stale_ms;
        if (!fresh) {
            stale = true;
        }
        if (G.have[ch] && fresh && !acq_channel_fault(ch)) {
            float eng = c->gain * G.raw[ch] + c->offset;
            if (!isnan(eng)) {
                valid |= (uint16_t)(1u << ch);
                G.snap.value[ch] = eng; /* NaN until first valid, then last valid */
            }
        }
    }
    if (streaming) {
        fault_force(&G.faults, REMS_F_STALE, stale);
    }
    if (G.mode == REMS_MODE_CAL) {
        alarm_inhibit(&G.alarms);
    } else if (streaming) {
        alarm_eval(&G.alarms, G.cfg.ch, G.snap.value, valid);
    }
    if (alarm_take_new_cautions(&G.alarms) != 0u) {
        G.chirp_until_ms = now + APP_CHIRP_MS;
    }
    G.snap.t_ms = now;
    G.snap.mode = G.mode;
    G.snap.caution_mask = alarm_caution_mask(&G.alarms);
    G.snap.warning_mask = alarm_warning_mask(&G.alarms);
    G.snap.valid_mask = valid;
    G.snap.fault_mask = G.faults.word;
    G.master = alarm_master(G.snap.caution_mask, G.snap.warning_mask, G.faults.word);
    if (G.fault_warn_unacked != 0u) {
        /* a warning class fault that came and went keeps the master
         * WARNING until it is acknowledged, like a latched channel warning */
        G.master = REMS_MASTER_WARNING;
    }
    G.snap.master = G.master;

    link_send_tlm();

    if (G.mode == REMS_MODE_RECORD && G.log_ok) {
        log_rec_t r;
        const float *v = G.snap.value;
#define VV(ch) (((valid >> (ch)) & 1u) ? v[(ch)] : NAN)
        r.t_ms = now;
        r.session = G.cfg.boot_count;
        r.mode = G.mode;
        r.master = G.master;
        r.fault_mask = G.faults.word;
        r.tc1 = VV(REMS_CH_TC1);
        r.tc2 = VV(REMS_CH_TC2);
        r.ain[0] = VV(REMS_CH_AIN1);
        r.ain[1] = VV(REMS_CH_AIN2);
        r.ain[2] = VV(REMS_CH_AIN3);
        r.ain[3] = VV(REMS_CH_AIN4);
        r.vbus = VV(REMS_CH_VBUS);
        r.ibus = VV(REMS_CH_IBUS);
        r.cj1 = VV(REMS_CH_CJ1);
#undef VV
        if (log_push_rec(&G.log, &r)) {
            G.rec_count++;
        }
    }

    link_new_tick();
    G.tick++;
    if (G.tick % APP_CAN_TICKS == 0u) {
        can_send_frames();
    }
    if (G.tick % APP_UI_TICKS == 0u) {
        ui_render(&G.snap);
    }
    if (G.tick % APP_HEALTH_TICKS == 0u) {
        link_send_health();
    }
}

/* ------------------------------------------------------- storage */
static void storage_ms_step(void)
{
    if (G.log_ok && G.mode != REMS_MODE_BIT) {
        log_step(&G.log);
        if (log_take_erase_done(&G.log)) {
            link_event(REMS_EV_LOG_ERASED, 0u, 0xFFu, 0.0f);
            if (!G.log.flash_error) {
                fault_force(&G.faults, REMS_F_FLASH_COMM, false);
            }
        }
        fault_force(&G.faults, REMS_F_LOG_FULL, G.log.full);
        if (G.log.flash_error) {
            fault_force(&G.faults, REMS_F_FLASH_COMM, true);
        }
    }
    if (cfg_save_active(&G.saver) && G.mode != REMS_MODE_BIT) {
        cfg_save_state_t st = cfg_save_poll(&G.saver);
        if (st == CFG_SAVE_OK) {
            G.cfg_slot = G.saver.slot;
            G.saver.state = CFG_SAVE_IDLE;
            fault_force(&G.faults, REMS_F_CFG_DEFAULT, false);
            link_event(REMS_EV_CFG_SAVED, 0u, 0xFFu, (float)G.cfg.seq);
        } else if (st == CFG_SAVE_FAIL) {
            G.saver.state = CFG_SAVE_IDLE;
            fault_force(&G.faults, REMS_F_FLASH_COMM, true);
        }
    }
}

/* Blocking save for init: kicks the watchdog, bounded. */
static bool cfg_save_at_boot(void)
{
    cfg_save_begin(&G.saver, &g_flash_ops, &G.cfg, G.cfg_slot);
    for (unsigned i = 0; i < 4000u && cfg_save_active(&G.saver); i++) {
        hal_wdg_kick();
        if (cfg_save_poll(&G.saver) == CFG_SAVE_OK) {
            break;
        }
        hal_delay_us(250);
    }
    bool ok = G.saver.state == CFG_SAVE_OK;
    if (ok) {
        G.cfg_slot = G.saver.slot;
    }
    G.saver.state = CFG_SAVE_IDLE;
    return ok;
}

/* ------------------------------------------------------- public API */
void app_init(void)
{
    memset(&G, 0, sizeof G);
    io_init_outputs();
    hal_wdg_kick();
    G.mode = REMS_MODE_BOOT;
    G.now_ms = hal_millis();
    G.reset_cause = hal_reset_cause();
    G.cfg_slot = CFG_SLOT_NONE;
    G.exc_user = true;
    fault_init(&G.faults, on_fault_edge, NULL);
    alarm_init(&G.alarms, on_alarm_edge, NULL);
    proto_rx_init(&G.rx);
    deb_init_time(&G.ack_btn, APP_BTN_DEBOUNCE_MS, APP_BTN_DEBOUNCE_MS);
    for (unsigned i = 0; i < REMS_CH_COUNT; i++) {
        G.snap.value[i] = NAN;
    }
    link_event(REMS_EV_BOOT, 0u, 0xFFu, (float)G.reset_cause); /* first EVENT */

    /* display: clears the panel and draws the frame (boot only) */
    ui_init();
    hal_wdg_kick();

    /* flash, stored configuration, boot counter */
    G.flash_ok = (w25q_init() == 0);
    if (G.flash_ok) {
        (void)w25q_wait(500);
        G.cfg_loaded = cfg_load(&G.cfg, &g_flash_ops, &G.cfg_slot) == CFG_LOAD_OK;
    } else {
        cfg_defaults(&G.cfg);
    }
    if (!G.cfg_loaded) {
        fault_force(&G.faults, REMS_F_CFG_DEFAULT, true);
    }
    G.cfg.boot_count++;
    if (G.flash_ok && !cfg_save_at_boot()) {
        fault_force(&G.faults, REMS_F_FLASH_COMM, true);
    }
    if ((G.reset_cause & REMS_RST_IWDG) != 0u) {
        fault_force(&G.faults, REMS_F_WDG_RESET, true);
    }
    G.info_pending = true;

    /* built in test, blocking at boot */
    app_bit_begin(true);
    for (unsigned i = 0; i < 100000u && G.bit.step != BIT_FINISH; i++) {
        hal_wdg_kick();
        if (!bit_step()) {
            hal_delay_us(100);
        }
    }
    /* logger write pointer before the first record can arrive */
    if (G.flash_ok) {
        (void)w25q_wait(500);
        G.log_ok = (log_init(&G.log, &g_flash_ops) == 0);
        if (!G.log_ok) {
            G.bit.result |= REMS_BIT_FLASH;
        }
    }
    G.now_ms = hal_millis();
    bit_step(); /* BIT_FINISH: events, MONITOR or SAFE, excitation */
    hal_wdg_kick();

    G.now_ms = hal_millis();
    G.last_ms_task = G.now_ms;
    G.next_tick_ms = G.now_ms + APP_TICK_MS;
    G.health_t0_ms = G.now_ms;
    G.win_t0_us = hal_micros();
    G.now_us = G.win_t0_us;
    acq_reset();
    (void)link_tx_step();
}

void app_step(void)
{
    uint32_t t0 = hal_micros();
    hal_wdg_kick();
    G.now_us = t0;
    G.now_ms = hal_millis();
    G.worked = false;

    if (link_rx_step()) {
        G.worked = true;
    }
    if (G.mode == REMS_MODE_BIT) {
        G.worked |= bit_step();
    } else {
        G.worked |= acq_step();
    }
    if (G.now_ms != G.last_ms_task) {
        G.last_ms_task = G.now_ms;
        G.worked |= acq_ms_step();
        G.worked |= exc_ms_step();
        G.worked |= button_ms_step();
        storage_ms_step();
        annun_ms_step();
    }
    int32_t late = (int32_t)(G.now_ms - G.next_tick_ms);
    if (late >= 0) {
        if (late >= (int32_t)APP_TICK_MS) {
            G.loop_overruns++;
            G.next_tick_ms = G.now_ms + APP_TICK_MS;
        } else {
            G.next_tick_ms += APP_TICK_MS;
        }
        process_tick();
        G.worked = true;
    }
    G.worked |= link_tx_step();

    uint32_t dt = hal_micros() - t0;
    if (G.worked) {
        G.busy_us += dt;
    }
    if (dt > G.max_step_us) {
        G.max_step_us = dt;
    }
}

const rems_snapshot_t *app_snapshot(void)
{
    return &G.snap;
}
