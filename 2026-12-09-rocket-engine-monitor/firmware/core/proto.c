/* proto.c : REMS link protocol, see proto.h. */
#include "proto.h"

#include "crc16.h"

/* ------------------------------------------------------------ build */
size_t proto_build_packet(uint8_t *pkt, size_t cap, uint8_t msg_id, uint16_t seq,
                          uint32_t t_ms, const uint8_t *payload, size_t n)
{
    if (n > REMS_MAX_PAYLOAD || cap < REMS_HDR_LEN + n + REMS_CRC_LEN) {
        return 0;
    }
    if (n > 0u && payload == NULL) {
        return 0;
    }
    rems_put_u8(&pkt[0], msg_id);
    rems_put_u8(&pkt[1], 0u);
    rems_put_u16le(&pkt[2], seq);
    rems_put_u32le(&pkt[4], t_ms);
    if (n > 0u) {
        memcpy(&pkt[REMS_HDR_LEN], payload, n);
    }
    size_t len = REMS_HDR_LEN + n;
    rems_put_u16le(&pkt[len], crc16_ccitt(pkt, len));
    return len + REMS_CRC_LEN;
}

size_t proto_build_frame(uint8_t *wire, size_t cap, uint8_t msg_id, uint16_t seq,
                         uint32_t t_ms, const uint8_t *payload, size_t n)
{
    uint8_t pkt[REMS_MAX_PACKET];
    size_t len = proto_build_packet(pkt, sizeof pkt, msg_id, seq, t_ms, payload, n);
    if (len == 0u || cap < 1u) {
        return 0;
    }
    size_t w = cobs_encode(pkt, len, wire, cap - 1u);
    if (w == 0u) {
        return 0;
    }
    wire[w] = 0u;
    return w + 1u;
}

/* ------------------------------------------------------------ parse */
int proto_cmd_len(uint8_t msg_id)
{
    switch (msg_id) {
    case REMS_CMD_PING:        return 0;
    case REMS_CMD_GET_INFO:    return 0;
    case REMS_CMD_SET_MODE:    return 1;
    case REMS_CMD_ACK_ALARMS:  return 0;
    case REMS_CMD_SET_LIMITS:  return 17;
    case REMS_CMD_SET_CAL:     return 9;
    case REMS_CMD_GET_CONFIG:  return 0;
    case REMS_CMD_LOG_DUMP:    return 8;
    case REMS_CMD_LOG_ERASE:   return 4;
    case REMS_CMD_EXC_ENABLE:  return 1;
    case REMS_CMD_RUN_BIT:     return 0;
    case REMS_CMD_SAVE_CONFIG: return 0;
    default:                   return -1;
    }
}

bool proto_len_ok(uint8_t msg_id, const uint8_t *payload, size_t len)
{
    if (len > REMS_MAX_PAYLOAD) {
        return false;
    }
    int cl = proto_cmd_len(msg_id);
    if (cl >= 0) {
        return len == (size_t)cl;
    }
    switch (msg_id) {
    case REMS_MSG_INFO:   return len == REMS_INFO_PAYLOAD_LEN;
    case REMS_MSG_TLM:    return len == REMS_TLM_PAYLOAD_LEN;
    case REMS_MSG_HEALTH: return len == REMS_HEALTH_PAYLOAD_LEN;
    case REMS_MSG_EVENT:  return len == REMS_EVENT_PAYLOAD_LEN;
    case REMS_MSG_CONFIG: return len == REMS_CONFIG_PAYLOAD_LEN;
    case REMS_MSG_ACK:    return len == REMS_ACK_PAYLOAD_LEN;
    case REMS_MSG_LOG_DATA: {
        if (len < 5u || ((len - 5u) % REMS_LOG_REC_LEN) != 0u) {
            return false;
        }
        size_t n = (len - 5u) / REMS_LOG_REC_LEN;
        return n <= REMS_LOG_MAX_PER_MSG && payload != NULL && payload[4] == n;
    }
    default:
        return true; /* unknown id: the command handler answers UNKNOWN */
    }
}

proto_err_t proto_parse_packet(const uint8_t *pkt, size_t len, proto_pkt_t *out)
{
    if (len < REMS_HDR_LEN + REMS_CRC_LEN) {
        return PROTO_E_SHORT;
    }
    size_t body = len - REMS_CRC_LEN;
    if (crc16_ccitt(pkt, body) != rems_get_u16le(&pkt[body])) {
        return PROTO_E_CRC;
    }
    size_t n = body - REMS_HDR_LEN;
    const uint8_t *payload = &pkt[REMS_HDR_LEN];
    out->msg_id = pkt[0];
    out->flags = pkt[1];
    out->seq = rems_get_u16le(&pkt[2]);
    out->t_ms = rems_get_u32le(&pkt[4]);
    out->payload = payload;
    out->len = (uint16_t)n;
    out->len_ok = proto_len_ok(pkt[0], payload, n);
    return out->len_ok ? PROTO_OK : PROTO_E_LEN;
}

void proto_rx_init(proto_rx_t *rx)
{
    memset(rx, 0, sizeof *rx);
    cobs_stream_init(&rx->cobs, rx->buf, sizeof rx->buf);
}

bool proto_rx_byte(proto_rx_t *rx, uint8_t byte, proto_pkt_t *out)
{
    cobs_stream_result_t r = cobs_stream_push(&rx->cobs, byte);
    if (r == COBS_STREAM_NONE) {
        return false;
    }
    if (r == COBS_STREAM_BAD) {
        rx->rx_errors++;
        rx->err_cobs++;
        return false;
    }
    proto_err_t e = proto_parse_packet(rx->cobs.buf, rx->cobs.len, out);
    switch (e) {
    case PROTO_OK:
        rx->rx_ok++;
        return true;
    case PROTO_E_LEN: /* intact: delivered so the app can ACK BAD_LEN */
        rx->rx_ok++;
        rx->len_mismatch++;
        return true;
    case PROTO_E_SHORT: rx->err_short++; break;
    case PROTO_E_CRC:   rx->err_crc++; break;
    default:            rx->err_cobs++; break;
    }
    rx->rx_errors++;
    return false;
}

/* ------------------------------------------------------- strings */
static void put_padded(uint8_t *p, const char *s, size_t n)
{
    size_t i = 0;
    for (; i < n && s[i] != '\0'; i++) {
        p[i] = (uint8_t)s[i];
    }
    for (; i < n; i++) {
        p[i] = 0u;
    }
}

static void get_padded(char *dst, const uint8_t *p, size_t n)
{
    size_t i = 0;
    for (; i < n && p[i] != 0u; i++) {
        dst[i] = (char)p[i];
    }
    for (; i <= n; i++) {
        dst[i] = '\0';
    }
}

/* ------------------------------------------------- device to host */
size_t proto_enc_tlm(uint8_t *p, const proto_tlm_t *v)
{
    rems_put_u8(&p[0], v->mode);
    rems_put_u8(&p[1], v->master);
    rems_put_u16le(&p[2], v->caution_mask);
    rems_put_u16le(&p[4], v->warning_mask);
    rems_put_u16le(&p[6], v->valid_mask);
    rems_put_u32le(&p[8], v->fault_mask);
    for (unsigned i = 0; i < REMS_CH_COUNT; i++) {
        rems_put_f32le(&p[12u + 4u * i], v->value[i]);
    }
    return REMS_TLM_PAYLOAD_LEN;
}

bool proto_dec_tlm(const uint8_t *p, size_t n, proto_tlm_t *v)
{
    if (n != REMS_TLM_PAYLOAD_LEN) {
        return false;
    }
    v->mode = rems_get_u8(&p[0]);
    v->master = rems_get_u8(&p[1]);
    v->caution_mask = rems_get_u16le(&p[2]);
    v->warning_mask = rems_get_u16le(&p[4]);
    v->valid_mask = rems_get_u16le(&p[6]);
    v->fault_mask = rems_get_u32le(&p[8]);
    for (unsigned i = 0; i < REMS_CH_COUNT; i++) {
        v->value[i] = rems_get_f32le(&p[12u + 4u * i]);
    }
    return true;
}

size_t proto_enc_health(uint8_t *p, const proto_health_t *v)
{
    rems_put_u32le(&p[0], v->uptime_s);
    rems_put_u16le(&p[4], v->cpu_load_permille);
    rems_put_u16le(&p[6], v->loop_overruns);
    rems_put_u32le(&p[8], v->tx_dropped);
    rems_put_u32le(&p[12], v->rx_errors);
    rems_put_u32le(&p[16], v->log_records);
    rems_put_u16le(&p[20], v->log_fill_permille);
    rems_put_u8(&p[22], v->reset_cause);
    rems_put_u8(&p[23], v->bit_result);
    rems_put_u32le(&p[24], v->fault_sticky);
    rems_put_f32le(&p[28], v->vdda_v);
    rems_put_u16le(&p[32], v->ads_rate_hz);
    rems_put_u16le(&p[34], v->tc_rate_hz_x10);
    rems_put_u16le(&p[36], v->boot_count);
    rems_put_u16le(&p[38], 0u);
    return REMS_HEALTH_PAYLOAD_LEN;
}

bool proto_dec_health(const uint8_t *p, size_t n, proto_health_t *v)
{
    if (n != REMS_HEALTH_PAYLOAD_LEN) {
        return false;
    }
    v->uptime_s = rems_get_u32le(&p[0]);
    v->cpu_load_permille = rems_get_u16le(&p[4]);
    v->loop_overruns = rems_get_u16le(&p[6]);
    v->tx_dropped = rems_get_u32le(&p[8]);
    v->rx_errors = rems_get_u32le(&p[12]);
    v->log_records = rems_get_u32le(&p[16]);
    v->log_fill_permille = rems_get_u16le(&p[20]);
    v->reset_cause = rems_get_u8(&p[22]);
    v->bit_result = rems_get_u8(&p[23]);
    v->fault_sticky = rems_get_u32le(&p[24]);
    v->vdda_v = rems_get_f32le(&p[28]);
    v->ads_rate_hz = rems_get_u16le(&p[32]);
    v->tc_rate_hz_x10 = rems_get_u16le(&p[34]);
    v->boot_count = rems_get_u16le(&p[36]);
    return true;
}

size_t proto_enc_event(uint8_t *p, const proto_event_t *v)
{
    rems_put_u16le(&p[0], v->code);
    rems_put_u8(&p[2], v->severity);
    rems_put_u8(&p[3], v->channel);
    rems_put_f32le(&p[4], v->value);
    return REMS_EVENT_PAYLOAD_LEN;
}

bool proto_dec_event(const uint8_t *p, size_t n, proto_event_t *v)
{
    if (n != REMS_EVENT_PAYLOAD_LEN) {
        return false;
    }
    v->code = rems_get_u16le(&p[0]);
    v->severity = rems_get_u8(&p[2]);
    v->channel = rems_get_u8(&p[3]);
    v->value = rems_get_f32le(&p[4]);
    return true;
}

size_t proto_enc_info(uint8_t *p, const proto_info_t *v)
{
    rems_put_u8(&p[0], v->icd_version);
    rems_put_u8(&p[1], v->fw_major);
    rems_put_u8(&p[2], v->fw_minor);
    rems_put_u8(&p[3], v->fw_patch);
    rems_put_u8(&p[4], v->hw_rev);
    rems_put_u8(&p[5], v->reset_cause);
    rems_put_u16le(&p[6], v->boot_count);
    for (unsigned i = 0; i < 3u; i++) {
        rems_put_u32le(&p[8u + 4u * i], v->uid[i]);
    }
    put_padded(&p[20], v->build, PROTO_BUILD_LEN);
    return REMS_INFO_PAYLOAD_LEN;
}

bool proto_dec_info(const uint8_t *p, size_t n, proto_info_t *v)
{
    if (n != REMS_INFO_PAYLOAD_LEN) {
        return false;
    }
    v->icd_version = rems_get_u8(&p[0]);
    v->fw_major = rems_get_u8(&p[1]);
    v->fw_minor = rems_get_u8(&p[2]);
    v->fw_patch = rems_get_u8(&p[3]);
    v->hw_rev = rems_get_u8(&p[4]);
    v->reset_cause = rems_get_u8(&p[5]);
    v->boot_count = rems_get_u16le(&p[6]);
    for (unsigned i = 0; i < 3u; i++) {
        v->uid[i] = rems_get_u32le(&p[8u + 4u * i]);
    }
    get_padded(v->build, &p[20], PROTO_BUILD_LEN);
    return true;
}

size_t proto_enc_config(uint8_t *p, uint8_t ch, const rems_chcfg_t *v)
{
    rems_put_u8(&p[0], ch);
    rems_put_u8(&p[1], v->flags);
    put_padded(&p[2], v->name, REMS_CHCFG_NAME_LEN);
    put_padded(&p[10], v->unit, REMS_CHCFG_UNIT_LEN);
    rems_put_f32le(&p[16], v->gain);
    rems_put_f32le(&p[20], v->offset);
    rems_put_f32le(&p[24], v->caution_lo);
    rems_put_f32le(&p[28], v->caution_hi);
    rems_put_f32le(&p[32], v->warning_lo);
    rems_put_f32le(&p[36], v->warning_hi);
    rems_put_f32le(&p[40], v->hyst);
    rems_put_u16le(&p[44], v->persist);
    rems_put_u16le(&p[46], v->stale_ms);
    rems_put_u16le(&p[48], 0u);
    return REMS_CONFIG_PAYLOAD_LEN;
}

bool proto_dec_config(const uint8_t *p, size_t n, uint8_t *ch, rems_chcfg_t *v)
{
    if (n != REMS_CONFIG_PAYLOAD_LEN) {
        return false;
    }
    *ch = rems_get_u8(&p[0]);
    v->flags = rems_get_u8(&p[1]);
    get_padded(v->name, &p[2], REMS_CHCFG_NAME_LEN);
    get_padded(v->unit, &p[10], REMS_CHCFG_UNIT_LEN);
    v->gain = rems_get_f32le(&p[16]);
    v->offset = rems_get_f32le(&p[20]);
    v->caution_lo = rems_get_f32le(&p[24]);
    v->caution_hi = rems_get_f32le(&p[28]);
    v->warning_lo = rems_get_f32le(&p[32]);
    v->warning_hi = rems_get_f32le(&p[36]);
    v->hyst = rems_get_f32le(&p[40]);
    v->persist = rems_get_u16le(&p[44]);
    v->stale_ms = rems_get_u16le(&p[46]);
    return true;
}

size_t proto_enc_ack(uint8_t *p, const proto_ack_t *v)
{
    rems_put_u8(&p[0], v->cmd_id);
    rems_put_u8(&p[1], v->status);
    rems_put_u16le(&p[2], v->cmd_seq);
    return REMS_ACK_PAYLOAD_LEN;
}

bool proto_dec_ack(const uint8_t *p, size_t n, proto_ack_t *v)
{
    if (n != REMS_ACK_PAYLOAD_LEN) {
        return false;
    }
    v->cmd_id = rems_get_u8(&p[0]);
    v->status = rems_get_u8(&p[1]);
    v->cmd_seq = rems_get_u16le(&p[2]);
    return true;
}

size_t proto_enc_log_data(uint8_t *p, uint32_t first_index, const uint8_t *records, uint8_t n)
{
    if (n > REMS_LOG_MAX_PER_MSG) {
        return 0;
    }
    rems_put_u32le(&p[0], first_index);
    rems_put_u8(&p[4], n);
    if (n > 0u) {
        memcpy(&p[5], records, (size_t)n * REMS_LOG_REC_LEN);
    }
    return 5u + (size_t)n * REMS_LOG_REC_LEN;
}

bool proto_dec_log_data(const uint8_t *p, size_t n, uint32_t *first_index,
                        uint8_t *count, const uint8_t **records)
{
    if (!proto_len_ok(REMS_MSG_LOG_DATA, p, n)) {
        return false;
    }
    *first_index = rems_get_u32le(&p[0]);
    *count = rems_get_u8(&p[4]);
    *records = &p[5];
    return true;
}

/* ------------------------------------------------- host to device */
bool proto_dec_cmd_set_mode(const uint8_t *p, size_t n, uint8_t *mode)
{
    if (n != 1u) {
        return false;
    }
    *mode = p[0];
    return true;
}

bool proto_dec_cmd_set_limits(const uint8_t *p, size_t n, proto_set_limits_t *v)
{
    if (n != 17u) {
        return false;
    }
    v->ch = p[0];
    v->caution_lo = rems_get_f32le(&p[1]);
    v->caution_hi = rems_get_f32le(&p[5]);
    v->warning_lo = rems_get_f32le(&p[9]);
    v->warning_hi = rems_get_f32le(&p[13]);
    return true;
}

bool proto_dec_cmd_set_cal(const uint8_t *p, size_t n, proto_set_cal_t *v)
{
    if (n != 9u) {
        return false;
    }
    v->ch = p[0];
    v->gain = rems_get_f32le(&p[1]);
    v->offset = rems_get_f32le(&p[5]);
    return true;
}

bool proto_dec_cmd_log_dump(const uint8_t *p, size_t n, proto_log_dump_t *v)
{
    if (n != 8u) {
        return false;
    }
    v->first_index = rems_get_u32le(&p[0]);
    v->count = rems_get_u32le(&p[4]);
    return true;
}

bool proto_dec_cmd_log_erase(const uint8_t *p, size_t n, uint32_t *magic)
{
    if (n != 4u) {
        return false;
    }
    *magic = rems_get_u32le(p);
    return true;
}

bool proto_dec_cmd_exc_enable(const uint8_t *p, size_t n, uint8_t *on)
{
    if (n != 1u) {
        return false;
    }
    *on = p[0];
    return true;
}

size_t proto_enc_cmd_set_mode(uint8_t *p, uint8_t mode)
{
    p[0] = mode;
    return 1u;
}

size_t proto_enc_cmd_set_limits(uint8_t *p, const proto_set_limits_t *v)
{
    p[0] = v->ch;
    rems_put_f32le(&p[1], v->caution_lo);
    rems_put_f32le(&p[5], v->caution_hi);
    rems_put_f32le(&p[9], v->warning_lo);
    rems_put_f32le(&p[13], v->warning_hi);
    return 17u;
}

size_t proto_enc_cmd_set_cal(uint8_t *p, const proto_set_cal_t *v)
{
    p[0] = v->ch;
    rems_put_f32le(&p[1], v->gain);
    rems_put_f32le(&p[5], v->offset);
    return 9u;
}

size_t proto_enc_cmd_log_dump(uint8_t *p, const proto_log_dump_t *v)
{
    rems_put_u32le(&p[0], v->first_index);
    rems_put_u32le(&p[4], v->count);
    return 8u;
}

size_t proto_enc_cmd_log_erase(uint8_t *p, uint32_t magic)
{
    rems_put_u32le(p, magic);
    return 4u;
}

size_t proto_enc_cmd_exc_enable(uint8_t *p, uint8_t on)
{
    p[0] = on;
    return 1u;
}
