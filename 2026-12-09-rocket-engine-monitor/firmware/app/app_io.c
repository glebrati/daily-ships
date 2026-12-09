/* app_io.c : board level outputs and inputs of the application:
 *   flash ops binding (core/logger.c and core/config.c reach the W25Q
 *   through g_flash_ops), sensor excitation with its overcurrent handling,
 *   annunciators (LEDs, buzzer), the ACK push button and the CAN frames.
 *
 * Annunciators (1 ms task)
 *   LED_RUN      MONITOR and CAL: 1 Hz blink, RECORD: steady, SAFE: 4 Hz
 *                blink, BOOT and BIT: steady.
 *   LED_LOG      on in RECORD.
 *   LED_CAUTION  on while any caution condition is present (master
 *                CAUTION, or cautions behind a WARNING master).
 *   LED_WARNING  on while the master is WARNING; blinks at 2 Hz while a
 *                warning is unacknowledged.
 *   BUZZER       2 Hz pattern while a warning is unacknowledged, else a
 *                100 ms chirp on each new caution.
 *   At boot every LED is on until the first annunciator update (lamp test).
 *
 * Excitation (TPS2051, ICD section 6 bit 8)
 *   FLT while EXC_EN is on: EXC_OC set at once, EXC_EN dropped, one retry
 *   1 s later. EXC_OC clears after 100 ms of clean operation; the retry is
 *   re-armed after 10 s of clean operation. CMD_EXC_ENABLE 0 turns the
 *   excitation off and clears EXC_OC; 1 turns it on again (new retry). */
#include <math.h>
#include <string.h>

#include "app_int.h"
#include "hal.h"
#include "logger.h"
#include "w25q.h"

#define G g_app

/* ---------------------------------------------------------- flash ops */
static int fl_read(void *ctx, uint32_t addr, uint8_t *buf, size_t len)
{
    (void)ctx;
    return w25q_read(addr, buf, len);
}

static int fl_program(void *ctx, uint32_t addr, const uint8_t *buf, size_t len)
{
    (void)ctx;
    return w25q_program_start(addr, buf, len);
}

static int fl_erase(void *ctx, uint32_t addr)
{
    (void)ctx;
    return w25q_erase4k_start(addr);
}

static bool fl_busy(void *ctx)
{
    (void)ctx;
    return w25q_busy();
}

const flash_ops_t g_flash_ops = {NULL, fl_read, fl_program, fl_erase, fl_busy};

/* ------------------------------------------------------------ outputs */
void io_out(hal_out_t pin, bool on)
{
    uint16_t bit = (uint16_t)(1u << (unsigned)pin);
    bool cur = (G.out_cache & bit) != 0u;
    if ((G.out_known & bit) != 0u && cur == on) {
        return;
    }
    hal_out(pin, on);
    G.out_known |= bit;
    if (on) {
        G.out_cache |= bit;
    } else {
        G.out_cache &= (uint16_t)~bit;
    }
}

void io_init_outputs(void)
{
    G.out_cache = 0;
    G.out_known = 0;
    io_out(HAL_OUT_EXC_EN, false);
    io_out(HAL_OUT_CAN_STBY, false);
    io_out(HAL_OUT_BUZZER, false);
    /* lamp test until the first annunciator update */
    io_out(HAL_OUT_LED_RUN, true);
    io_out(HAL_OUT_LED_CAUTION, true);
    io_out(HAL_OUT_LED_WARNING, true);
    io_out(HAL_OUT_LED_LOG, true);
}

/* --------------------------------------------------------- excitation */
void exc_apply(bool on)
{
    if (on == G.exc_on && (G.out_known & (1u << HAL_OUT_EXC_EN)) != 0u) {
        return;
    }
    G.exc_on = on;
    io_out(HAL_OUT_EXC_EN, on);
    G.exc_on_since_ms = G.now_ms;
    acq_exc_changed(on);
}

void exc_request(bool on)
{
    G.exc_user = on;
    G.exc_retry_pending = false;
    if (!on) {
        exc_apply(false);
        fault_force(&G.faults, REMS_F_EXC_OC, false);
        return;
    }
    G.exc_retry_used = false;
    if (G.mode != REMS_MODE_SAFE && G.mode != REMS_MODE_BIT) {
        exc_apply(true);
    }
}

bool exc_ms_step(void)
{
    uint32_t now = G.now_ms;
    if (G.exc_on) {
        if (hal_in(HAL_IN_EXC_FAULT)) {
            fault_force(&G.faults, REMS_F_EXC_OC, true);
            exc_apply(false);
            if (!G.exc_retry_used) {
                G.exc_retry_used = true;
                G.exc_retry_pending = true;
                G.exc_retry_at_ms = now + APP_EXC_RETRY_MS;
            }
            return true;
        }
        uint32_t on_for = now - G.exc_on_since_ms;
        if (on_for >= APP_EXC_CLEAR_MS && fault_active(&G.faults, REMS_F_EXC_OC)) {
            fault_force(&G.faults, REMS_F_EXC_OC, false);
        }
        if (on_for >= APP_EXC_STABLE_MS) {
            G.exc_retry_used = false;
        }
        return false;
    }
    if (G.exc_retry_pending && (int32_t)(now - G.exc_retry_at_ms) >= 0) {
        G.exc_retry_pending = false;
        if (G.exc_user && G.mode != REMS_MODE_SAFE && G.mode != REMS_MODE_BIT) {
            exc_apply(true);
        }
        return true;
    }
    return false;
}

/* ------------------------------------------------------- annunciators */
void annun_ms_step(void)
{
    uint32_t now = G.now_ms;
    bool run;
    switch (G.mode) {
    case REMS_MODE_MONITOR:
    case REMS_MODE_CAL:
        run = (now % 1000u) < 500u;
        break;
    case REMS_MODE_SAFE:
        run = (now % 250u) < 125u;
        break;
    default: /* RECORD, BOOT, BIT */
        run = true;
        break;
    }
    io_out(HAL_OUT_LED_RUN, run);
    io_out(HAL_OUT_LED_LOG, G.mode == REMS_MODE_RECORD);

    bool unacked = alarm_warning_unacked(&G.alarms) || G.fault_warn_unacked != 0u;
    bool blink2 = (now % 500u) < 250u;
    bool caution = G.master == REMS_MASTER_CAUTION || G.snap.caution_mask != 0u ||
                   (G.faults.word & FAULT_CAUTION_MASK) != 0u;
    bool warning = G.master == REMS_MASTER_WARNING;
    io_out(HAL_OUT_LED_CAUTION, caution);
    io_out(HAL_OUT_LED_WARNING, warning && (!unacked || blink2));

    bool buzz;
    if (unacked) {
        buzz = blink2;
    } else {
        buzz = (int32_t)(G.chirp_until_ms - now) > 0;
    }
    io_out(HAL_OUT_BUZZER, buzz);
}

/* ---------------------------------------------------------- ACK button */
bool button_ms_step(void)
{
    bool st = deb_update(&G.ack_btn, hal_in(HAL_IN_ACK_BTN), G.now_ms);
    bool press = st && !G.ack_btn_state;
    G.ack_btn_state = st;
    if (press) {
        /* local acknowledge: works in every mode, like CMD_ACK_ALARMS */
        app_ack_alarms();
    }
    return press;
}

/* ----------------------------------------------------------------- CAN */
static float cv(uint8_t ch)
{
    /* invalid channels map to the invalid codes of the log scaling */
    return ((G.snap.valid_mask >> ch) & 1u) ? G.snap.value[ch] : NAN;
}

static void can_tx(uint16_t id, const uint8_t d[8])
{
    if (hal_can_send(id, d, 8u) != 0) {
        G.can_errors++;
    }
}

void can_send_frames(void)
{
    uint8_t d[8];
    fault_force(&G.faults, REMS_F_CAN_BUSOFF, hal_can_bus_off());

    rems_put_i16le(&d[0], log_scale_i16(cv(REMS_CH_TC1), 10.0f));
    rems_put_i16le(&d[2], log_scale_i16(cv(REMS_CH_TC2), 10.0f));
    rems_put_i16le(&d[4], log_scale_i16(cv(REMS_CH_CJ1), 10.0f));
    d[6] = G.snap.mode;
    d[7] = G.snap.master;
    can_tx(0x101u, d);

    for (unsigned i = 0; i < 4u; i++) {
        rems_put_i16le(&d[2u * i], log_scale_i16(cv((uint8_t)(REMS_CH_AIN1 + i)), 10.0f));
    }
    can_tx(0x102u, d);

    rems_put_u16le(&d[0], log_scale_u16(cv(REMS_CH_VBUS), 1000.0f));
    rems_put_i16le(&d[2], log_scale_i16(cv(REMS_CH_IBUS), 1000.0f));
    rems_put_u16le(&d[4], log_scale_u16(cv(REMS_CH_V5), 1000.0f));
    rems_put_u16le(&d[6], log_scale_u16(cv(REMS_CH_VEXC), 1000.0f));
    can_tx(0x103u, d);

    rems_put_u32le(&d[0], G.snap.fault_mask);
    rems_put_u16le(&d[4], G.snap.caution_mask);
    rems_put_u16le(&d[6], G.snap.warning_mask);
    can_tx(0x104u, d);
}
