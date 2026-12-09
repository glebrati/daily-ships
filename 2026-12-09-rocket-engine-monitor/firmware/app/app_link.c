/* app_link.c : host link (ICD sections 2 and 3).
 *
 * TX priority, highest first:
 *   TLM and HEALTH  sent directly from the 100 Hz tick; if the link buffer
 *                   has no room the packet is dropped and counted
 *                   (HEALTH.tx_dropped). The sequence number still advances
 *                   so the host sees the gap.
 *   ACK             queued, one per command, never dropped.
 *   EVENT           queued (32 deep); dropped and counted only on overflow.
 *   INFO, CONFIG    deferred flags, sent when there is room.
 *   LOG_DATA        at most APP_DUMP_PER_TICK per 10 ms tick.
 * Queued packets wait in RAM until the link buffer can take the whole
 * frame; the low priority ones also leave room for two TLM frames, so a
 * dump never starves telemetry.
 *
 * RX: bytes are fed to the frame receiver (core/proto.c); every valid
 * command gets exactly one ACK, queued before the action is applied, so
 * its EVENTs (mode change, ...) follow it on the wire. */
#include <math.h>
#include <string.h>

#include "app_int.h"
#include "hal.h"

#define G g_app

#define TX_FRAMES_PER_STEP 4u
#define TLM_WIRE_LEN       (REMS_HDR_LEN + REMS_TLM_PAYLOAD_LEN + REMS_CRC_LEN + 2u)
#define TX_RESERVE         (2u * TLM_WIRE_LEN)

static uint8_t s_wire[REMS_MAX_WIRE];
static uint8_t s_pay[REMS_MAX_PAYLOAD];
static uint8_t s_rx[64];
static size_t  s_rx_len, s_rx_pos;

/* ------------------------------------------------------------ TX core */
typedef enum { TX_SENT, TX_NO_ROOM } tx_res_t;

/* Frames and writes one packet if the link can take reserve + frame bytes. */
static tx_res_t tx_frame(uint8_t id, const uint8_t *p, size_t n, size_t reserve)
{
    size_t len = proto_build_frame(s_wire, sizeof s_wire, id, G.tx_seq, G.now_ms, p, n);
    if (len == 0u) { /* cannot happen with valid payload sizes */
        G.tx_dropped++;
        G.tx_seq++;
        return TX_SENT;
    }
    if (hal_link_tx_free() < len + reserve) {
        return TX_NO_ROOM;
    }
    size_t w = hal_link_write(s_wire, len);
    G.tx_seq++;
    if (w != len) {
        G.tx_dropped++;
    }
    return TX_SENT;
}

/* Periodic packets: send now or drop. */
static void tx_now(uint8_t id, const uint8_t *p, size_t n)
{
    if (tx_frame(id, p, n, 0u) == TX_NO_ROOM) {
        G.tx_dropped++;
        G.tx_seq++;
    }
}

void link_event(uint16_t code, uint8_t severity, uint8_t channel, float value)
{
    if (G.evq_count >= APP_EVQ_LEN) {
        G.tx_dropped++;
        return;
    }
    uint8_t i = (uint8_t)((G.evq_head + G.evq_count) % APP_EVQ_LEN);
    G.evq[i].code = code;
    G.evq[i].severity = severity;
    G.evq[i].channel = channel;
    G.evq[i].value = value;
    G.evq_count++;
}

static void ack_push(uint8_t cmd, uint16_t seq, uint8_t status)
{
    /* link_rx_step only consumes a packet while there is room */
    uint8_t i = (uint8_t)((G.ackq_head + G.ackq_count) % APP_ACKQ_LEN);
    G.ackq[i].cmd_id = cmd;
    G.ackq[i].status = status;
    G.ackq[i].cmd_seq = seq;
    G.ackq_count++;
}

/* "Mmm dd yyyy" (__DATE__) to "yyyy-mm-dd". */
static void build_id(char out[PROTO_BUILD_LEN + 1u])
{
    static const char months[] = "JanFebMarAprMayJunJulAugSepOctNovDec";
    const char *d = __DATE__;
    unsigned m = 0;
    for (unsigned i = 0; i < 12u; i++) {
        if (memcmp(d, &months[3u * i], 3u) == 0) {
            m = i + 1u;
            break;
        }
    }
    memset(out, 0, PROTO_BUILD_LEN + 1u);
    memcpy(out, &d[7], 4u);
    out[4] = '-';
    out[5] = (char)('0' + m / 10u);
    out[6] = (char)('0' + m % 10u);
    out[7] = '-';
    out[8] = (d[4] == ' ') ? '0' : d[4];
    out[9] = d[5];
}

static bool tx_info(void)
{
    proto_info_t v;
    memset(&v, 0, sizeof v);
    v.icd_version = (uint8_t)REMS_ICD_VERSION;
    v.fw_major = REMS_FW_MAJOR;
    v.fw_minor = REMS_FW_MINOR;
    v.fw_patch = REMS_FW_PATCH;
    v.hw_rev = hal_hw_rev();
    v.reset_cause = G.reset_cause;
    v.boot_count = G.cfg.boot_count;
    hal_uid(v.uid);
    build_id(v.build);
    size_t n = proto_enc_info(s_pay, &v);
    return tx_frame(REMS_MSG_INFO, s_pay, n, TX_RESERVE) == TX_SENT;
}

static bool tx_dump(void)
{
    static uint8_t recs[REMS_LOG_MAX_PER_MSG * REMS_LOG_REC_LEN];
    uint32_t left = G.dump.end - G.dump.next;
    uint8_t n = (uint8_t)(left < REMS_LOG_MAX_PER_MSG ? left : REMS_LOG_MAX_PER_MSG);
    int r = log_read(&G.log, G.dump.next, n, recs);
    if (r == 0) {
        return false; /* chip busy: next loop */
    }
    if (r < 0) {
        G.dump.active = false;
        return true;
    }
    size_t len = proto_enc_log_data(s_pay, G.dump.next, recs, (uint8_t)r);
    if (tx_frame(REMS_MSG_LOG_DATA, s_pay, len, TX_RESERVE) != TX_SENT) {
        return false;
    }
    G.dump.next += (uint32_t)r;
    G.dump.budget--;
    if (G.dump.next >= G.dump.end) {
        G.dump.active = false;
    }
    return true;
}

bool link_tx_step(void)
{
    bool worked = false;
    for (unsigned k = 0; k < TX_FRAMES_PER_STEP; k++) {
        if (G.ackq_count > 0u) {
            size_t n = proto_enc_ack(s_pay, &G.ackq[G.ackq_head]);
            if (tx_frame(REMS_MSG_ACK, s_pay, n, 0u) != TX_SENT) {
                break;
            }
            G.ackq_head = (uint8_t)((G.ackq_head + 1u) % APP_ACKQ_LEN);
            G.ackq_count--;
        } else if (G.evq_count > 0u) {
            size_t n = proto_enc_event(s_pay, &G.evq[G.evq_head]);
            if (tx_frame(REMS_MSG_EVENT, s_pay, n, 0u) != TX_SENT) {
                break;
            }
            G.evq_head = (uint8_t)((G.evq_head + 1u) % APP_EVQ_LEN);
            G.evq_count--;
        } else if (G.info_pending) {
            if (!tx_info()) {
                break;
            }
            G.info_pending = false;
        } else if (G.config_pending != 0u) {
            uint8_t ch = 0;
            while (((G.config_pending >> ch) & 1u) == 0u) {
                ch++;
            }
            size_t n = proto_enc_config(s_pay, ch, &G.cfg.ch[ch]);
            if (tx_frame(REMS_MSG_CONFIG, s_pay, n, TX_RESERVE) != TX_SENT) {
                break;
            }
            G.config_pending &= (uint16_t)~(1u << ch);
        } else if (G.dump.active && G.dump.budget > 0u && G.mode != REMS_MODE_BIT) {
            if (!tx_dump()) {
                break;
            }
        } else {
            break;
        }
        worked = true;
    }
    return worked;
}

void link_new_tick(void)
{
    G.dump.budget = APP_DUMP_PER_TICK;
}

void link_send_tlm(void)
{
    proto_tlm_t t;
    t.mode = G.snap.mode;
    t.master = G.snap.master;
    t.caution_mask = G.snap.caution_mask;
    t.warning_mask = G.snap.warning_mask;
    t.valid_mask = G.snap.valid_mask;
    t.fault_mask = G.snap.fault_mask;
    memcpy(t.value, G.snap.value, sizeof t.value);
    size_t n = proto_enc_tlm(s_pay, &t);
    tx_now(REMS_MSG_TLM, s_pay, n);
}

static uint16_t sat_u16(uint32_t v)
{
    return (uint16_t)(v > 0xFFFFu ? 0xFFFFu : v);
}

void link_send_health(void)
{
    proto_health_t h;
    memset(&h, 0, sizeof h);
    uint32_t now = G.now_ms;
    uint32_t now_us = hal_micros();

    uint32_t win_us = now_us - G.win_t0_us;
    if (win_us > 0u) {
        uint64_t load = ((uint64_t)G.busy_us * 1000u) / win_us;
        G.cpu_load_permille = (uint16_t)(load > 1000u ? 1000u : load);
    }
    G.busy_us = 0;
    G.win_t0_us = now_us;

    uint32_t win_ms = now - G.health_t0_ms;
    uint16_t ads_rate = 0;
    if (win_ms > 0u) {
        ads_rate = sat_u16((uint32_t)(((uint64_t)G.ads.n_ain * 1000u) / ((uint64_t)win_ms * 4u)));
    }
    G.ads.n_ain = 0;
    G.health_t0_ms = now;

    uint32_t sum = 0, k = 0;
    for (unsigned i = 0; i < 2u; i++) {
        if (G.tc[i].n >= 2u && G.tc[i].t_last != G.tc[i].t_first) {
            sum += (uint32_t)(((uint64_t)(G.tc[i].n - 1u) * 10000u) / (G.tc[i].t_last - G.tc[i].t_first));
            k++;
        }
        if (G.tc[i].n > 0u) { /* next window starts at the last conversion */
            G.tc[i].n = 1u;
            G.tc[i].t_first = G.tc[i].t_last;
        }
    }

    h.uptime_s = now / 1000u;
    h.cpu_load_permille = G.cpu_load_permille;
    h.loop_overruns = G.loop_overruns;
    h.tx_dropped = G.tx_dropped;
    h.rx_errors = G.rx.rx_errors;
    h.log_records = G.log_ok ? log_count(&G.log) : 0u;
    h.log_fill_permille = G.log_ok ? log_fill_permille(&G.log) : 0u;
    h.reset_cause = G.reset_cause;
    h.bit_result = G.bit_result;
    h.fault_sticky = G.faults.sticky;
    h.vdda_v = G.vdda_v;
    h.ads_rate_hz = ads_rate;
    h.tc_rate_hz_x10 = (uint16_t)(k > 0u ? sum / k : 0u);
    h.boot_count = G.cfg.boot_count;
    size_t n = proto_enc_health(s_pay, &h);
    tx_now(REMS_MSG_HEALTH, s_pay, n);
}

/* ------------------------------------------------------------ commands */
static bool limit_ok(float x)
{
    return isnan(x) || isfinite(x);
}

/* a <= b when both limits are enabled (NaN = disabled) */
static bool ordered(float a, float b)
{
    return isnan(a) || isnan(b) || a <= b;
}

static bool limits_ordered(const proto_set_limits_t *v)
{
    return ordered(v->caution_lo, v->caution_hi) && ordered(v->warning_lo, v->warning_hi) &&
           ordered(v->warning_lo, v->caution_lo) && ordered(v->caution_hi, v->warning_hi) &&
           ordered(v->warning_lo, v->caution_hi) && ordered(v->caution_lo, v->warning_hi);
}

static uint8_t cmd_set_mode(const proto_pkt_t *p)
{
    uint8_t m = 0;
    (void)proto_dec_cmd_set_mode(p->payload, p->len, &m);
    if (m != REMS_MODE_MONITOR && m != REMS_MODE_RECORD && m != REMS_MODE_CAL) {
        return REMS_ACK_BAD_ARG;
    }
    if (m == G.mode) {
        return REMS_ACK_OK;
    }
    /* MONITOR <-> RECORD, MONITOR <-> CAL */
    if (G.mode != REMS_MODE_MONITOR && m != REMS_MODE_MONITOR) {
        return REMS_ACK_BAD_STATE;
    }
    if (m == REMS_MODE_RECORD) {
        if (!G.log_ok || G.log.full || G.log.halted) {
            return REMS_ACK_BAD_STATE;
        }
        if (log_erase_all_busy(&G.log)) {
            return REMS_ACK_BUSY;
        }
    }
    ack_push(p->msg_id, p->seq, REMS_ACK_OK);
    app_set_mode(m);
    return 0xFFu; /* already acknowledged */
}

static uint8_t cmd_set_limits(const proto_pkt_t *p)
{
    proto_set_limits_t v;
    (void)proto_dec_cmd_set_limits(p->payload, p->len, &v);
    if (v.ch >= REMS_CH_COUNT || !limit_ok(v.caution_lo) || !limit_ok(v.caution_hi) ||
        !limit_ok(v.warning_lo) || !limit_ok(v.warning_hi) || !limits_ordered(&v)) {
        return REMS_ACK_BAD_ARG;
    }
    rems_chcfg_t c = G.cfg.ch[v.ch];
    c.caution_lo = v.caution_lo;
    c.caution_hi = v.caution_hi;
    c.warning_lo = v.warning_lo;
    c.warning_hi = v.warning_hi;
    if (!cfg_ch_sane(&c)) {
        return REMS_ACK_BAD_ARG;
    }
    G.cfg.ch[v.ch] = c;
    return REMS_ACK_OK;
}

static uint8_t cmd_set_cal(const proto_pkt_t *p)
{
    if (G.mode != REMS_MODE_CAL) {
        return REMS_ACK_BAD_STATE;
    }
    proto_set_cal_t v;
    (void)proto_dec_cmd_set_cal(p->payload, p->len, &v);
    if (v.ch >= REMS_CH_COUNT || !isfinite(v.gain) || !isfinite(v.offset) || v.gain == 0.0f) {
        return REMS_ACK_BAD_ARG;
    }
    rems_chcfg_t c = G.cfg.ch[v.ch];
    c.gain = v.gain;
    c.offset = v.offset;
    if (!cfg_ch_sane(&c)) {
        return REMS_ACK_BAD_ARG;
    }
    G.cfg.ch[v.ch] = c;
    return REMS_ACK_OK;
}

static uint8_t cmd_log_dump(const proto_pkt_t *p)
{
    proto_log_dump_t v;
    (void)proto_dec_cmd_log_dump(p->payload, p->len, &v);
    if (!G.log_ok) {
        return REMS_ACK_BAD_STATE;
    }
    if (G.dump.active || log_erase_all_busy(&G.log)) {
        return REMS_ACK_BUSY;
    }
    uint32_t n = log_count(&G.log);
    if (v.count == 0u || v.first_index >= n) {
        return REMS_ACK_BAD_ARG;
    }
    uint32_t avail = n - v.first_index;
    G.dump.next = v.first_index;
    G.dump.end = v.first_index + (v.count < avail ? v.count : avail);
    G.dump.active = true;
    return REMS_ACK_OK;
}

static uint8_t cmd_log_erase(const proto_pkt_t *p)
{
    uint32_t magic = 0;
    (void)proto_dec_cmd_log_erase(p->payload, p->len, &magic);
    if (G.mode != REMS_MODE_MONITOR && G.mode != REMS_MODE_CAL) {
        return REMS_ACK_BAD_STATE;
    }
    if (magic != REMS_ERASE_MAGIC) {
        return REMS_ACK_BAD_ARG;
    }
    if (!G.log_ok) {
        return REMS_ACK_BAD_STATE;
    }
    if (G.dump.active || log_erase_all_busy(&G.log)) {
        return REMS_ACK_BUSY;
    }
    return log_erase_all_start(&G.log) == 0 ? REMS_ACK_OK : REMS_ACK_BUSY;
}

static uint8_t cmd_exc_enable(const proto_pkt_t *p)
{
    uint8_t on = 0;
    (void)proto_dec_cmd_exc_enable(p->payload, p->len, &on);
    if (on > 1u) {
        return REMS_ACK_BAD_ARG;
    }
    ack_push(p->msg_id, p->seq, REMS_ACK_OK);
    exc_request(on != 0u);
    return 0xFFu;
}

static uint8_t cmd_run_bit(const proto_pkt_t *p)
{
    if (G.mode == REMS_MODE_RECORD) {
        return REMS_ACK_BAD_STATE;
    }
    if (G.dump.active || cfg_save_active(&G.saver) || (G.log_ok && log_erase_all_busy(&G.log))) {
        return REMS_ACK_BUSY;
    }
    ack_push(p->msg_id, p->seq, REMS_ACK_OK);
    app_bit_begin(false);
    return 0xFFu;
}

static uint8_t cmd_save_config(void)
{
    if (!G.flash_ok) {
        return REMS_ACK_BAD_STATE;
    }
    if (cfg_save_active(&G.saver)) {
        return REMS_ACK_BUSY;
    }
    cfg_save_begin(&G.saver, &g_flash_ops, &G.cfg, G.cfg_slot);
    return REMS_ACK_OK;
}

/* Commands accepted in SAFE (ICD section 4) and during BIT. ACK_ALARMS is
 * accepted in SAFE like the front panel ACK button, which works in every mode. */
static bool allowed_in_safe(uint8_t id)
{
    return id == REMS_CMD_PING || id == REMS_CMD_GET_INFO || id == REMS_CMD_GET_CONFIG ||
           id == REMS_CMD_RUN_BIT || id == REMS_CMD_LOG_DUMP || id == REMS_CMD_ACK_ALARMS;
}

static bool allowed_in_bit(uint8_t id)
{
    return id == REMS_CMD_PING || id == REMS_CMD_GET_INFO || id == REMS_CMD_GET_CONFIG;
}

static void handle_command(const proto_pkt_t *p)
{
    uint8_t id = p->msg_id;
    uint8_t st;
    if (proto_cmd_len(id) < 0) {
        st = REMS_ACK_UNKNOWN; /* any length, device ids included */
    } else if (!p->len_ok) {
        st = REMS_ACK_BAD_LEN; /* intact command: one ACK, no rx_error */
    } else if (G.mode == REMS_MODE_BIT && !allowed_in_bit(id)) {
        st = (id == REMS_CMD_RUN_BIT) ? REMS_ACK_BUSY : REMS_ACK_BAD_STATE;
    } else if (G.mode == REMS_MODE_SAFE && !allowed_in_safe(id)) {
        st = REMS_ACK_BAD_STATE;
    } else {
        switch (id) {
        case REMS_CMD_PING:
            st = REMS_ACK_OK;
            break;
        case REMS_CMD_GET_INFO:
            G.info_pending = true;
            st = REMS_ACK_OK;
            break;
        case REMS_CMD_GET_CONFIG:
            G.config_pending = (uint16_t)((1u << REMS_CH_COUNT) - 1u);
            st = REMS_ACK_OK;
            break;
        case REMS_CMD_SET_MODE:
            st = cmd_set_mode(p);
            break;
        case REMS_CMD_ACK_ALARMS:
            ack_push(id, p->seq, REMS_ACK_OK);
            app_ack_alarms();
            st = 0xFFu;
            break;
        case REMS_CMD_SET_LIMITS:
            st = cmd_set_limits(p);
            break;
        case REMS_CMD_SET_CAL:
            st = cmd_set_cal(p);
            break;
        case REMS_CMD_LOG_DUMP:
            st = cmd_log_dump(p);
            break;
        case REMS_CMD_LOG_ERASE:
            st = cmd_log_erase(p);
            break;
        case REMS_CMD_EXC_ENABLE:
            st = cmd_exc_enable(p);
            break;
        case REMS_CMD_RUN_BIT:
            st = cmd_run_bit(p);
            break;
        case REMS_CMD_SAVE_CONFIG:
            st = cmd_save_config();
            break;
        default:
            st = REMS_ACK_UNKNOWN;
            break;
        }
    }
    if (st != 0xFFu) {
        ack_push(id, p->seq, st);
    }
}

bool link_rx_step(void)
{
    if (s_rx_pos >= s_rx_len) {
        s_rx_pos = 0;
        s_rx_len = hal_link_read(s_rx, sizeof s_rx);
        if (s_rx_len == 0u) {
            return false;
        }
    }
    /* stop at a complete command while the ACK queue is full; the rest of
     * the bytes wait for the next loop */
    while (s_rx_pos < s_rx_len && G.ackq_count < APP_ACKQ_LEN) {
        proto_pkt_t pkt;
        if (proto_rx_byte(&G.rx, s_rx[s_rx_pos++], &pkt)) {
            handle_command(&pkt);
        }
    }
    return true;
}
