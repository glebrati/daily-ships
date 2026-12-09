/* sil_host.c : independent host side ICD codec for the SIL tests. */
#include <string.h>
#include "sil_host.h"

uint16_t sh_crc16(const uint8_t *d, size_t n)
{
    uint16_t crc = 0xFFFFu;
    for (size_t i = 0; i < n; i++) {
        crc ^= (uint16_t)(d[i] << 8);
        for (int b = 0; b < 8; b++) {
            crc = (crc & 0x8000u) ? (uint16_t)((crc << 1) ^ 0x1021u) : (uint16_t)(crc << 1);
        }
    }
    return crc;
}

size_t sh_cobs_encode(const uint8_t *in, size_t n, uint8_t *out)
{
    size_t code_idx = 0, o = 1;
    uint8_t code = 1;
    for (size_t i = 0; i < n; i++) {
        if (in[i] == 0u) {
            out[code_idx] = code;
            code_idx = o++;
            code = 1;
        } else {
            out[o++] = in[i];
            if (++code == 0xFFu) {
                out[code_idx] = code;
                code_idx = o++;
                code = 1;
            }
        }
    }
    out[code_idx] = code;
    return o;
}

long sh_cobs_decode(const uint8_t *in, size_t n, uint8_t *out, size_t cap)
{
    size_t i = 0, o = 0;
    while (i < n) {
        uint8_t code = in[i++];
        if (code == 0u || i + code - 1u > n) {
            return -1;
        }
        for (uint8_t k = 1; k < code; k++) {
            if (o >= cap || in[i] == 0u) {
                return -1;
            }
            out[o++] = in[i++];
        }
        if (code < 0xFFu && i < n) {
            if (o >= cap) {
                return -1;
            }
            out[o++] = 0;
        }
    }
    return (long)o;
}

size_t sh_frame(uint8_t *wire, uint8_t msg_id, uint16_t seq, uint32_t t_ms,
                const uint8_t *payload, size_t n)
{
    uint8_t pkt[REMS_MAX_PACKET];
    if (n > REMS_MAX_PAYLOAD) {
        return 0;
    }
    pkt[0] = msg_id;
    pkt[1] = 0;
    pkt[2] = (uint8_t)seq;
    pkt[3] = (uint8_t)(seq >> 8);
    sh_put_u32(&pkt[4], t_ms);
    if (n) {
        memcpy(&pkt[8], payload, n);
    }
    uint16_t c = sh_crc16(pkt, 8u + n);
    pkt[8u + n] = (uint8_t)c;
    pkt[9u + n] = (uint8_t)(c >> 8);
    size_t w = sh_cobs_encode(pkt, n + 10u, wire);
    wire[w++] = 0;
    return w;
}

uint16_t sh_u16(const uint8_t *p) { return (uint16_t)(p[0] | (p[1] << 8)); }
uint32_t sh_u32(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
int16_t sh_i16(const uint8_t *p) { return (int16_t)sh_u16(p); }

float sh_f32(const uint8_t *p)
{
    uint32_t u = sh_u32(p);
    float f;
    memcpy(&f, &u, sizeof f);
    return f;
}

void sh_put_u32(uint8_t *p, uint32_t v)
{
    for (int i = 0; i < 4; i++) {
        p[i] = (uint8_t)(v >> (8 * i));
    }
}

void sh_put_f32(uint8_t *p, float v)
{
    uint32_t u;
    memcpy(&u, &v, sizeof u);
    sh_put_u32(p, u);
}

static void frame_done(sh_rx_t *rx, sh_pkt_fn fn, void *ctx)
{
    uint8_t pkt[REMS_MAX_PACKET + 8u];
    long n = sh_cobs_decode(rx->buf, rx->len, pkt, sizeof pkt);
    if (n < 0) {
        rx->n_cobs_err++;
        return;
    }
    if (n < 10) {
        rx->n_short++;
        return;
    }
    if (sh_crc16(pkt, (size_t)n - 2u) != sh_u16(&pkt[n - 2])) {
        rx->n_crc_err++;
        return;
    }
    sh_pkt_t p;
    p.msg_id = pkt[0];
    p.seq = sh_u16(&pkt[2]);
    p.t_ms = sh_u32(&pkt[4]);
    p.len = (size_t)n - 10u;
    memcpy(p.payload, &pkt[8], p.len);
    rx->n_ok++;
    if (fn) {
        fn(ctx, &p);
    }
}

void sh_rx_feed(sh_rx_t *rx, const uint8_t *d, size_t n, sh_pkt_fn fn, void *ctx)
{
    for (size_t i = 0; i < n; i++) {
        if (d[i] == 0u) {
            if (rx->overflow) {
                rx->n_cobs_err++;
            } else if (rx->len) {
                frame_done(rx, fn, ctx);
            }
            rx->len = 0;
            rx->overflow = false;
        } else if (rx->len < sizeof rx->buf) {
            rx->buf[rx->len++] = d[i];
        } else {
            rx->overflow = true;
        }
    }
}

bool sh_tlm(const sh_pkt_t *p, sh_tlm_t *o)
{
    if (p->msg_id != REMS_MSG_TLM || p->len != REMS_TLM_PAYLOAD_LEN) {
        return false;
    }
    const uint8_t *b = p->payload;
    o->mode = b[0];
    o->master = b[1];
    o->caution = sh_u16(&b[2]);
    o->warning = sh_u16(&b[4]);
    o->valid = sh_u16(&b[6]);
    o->fault = sh_u32(&b[8]);
    for (int i = 0; i < REMS_CH_COUNT; i++) {
        o->v[i] = sh_f32(&b[12 + 4 * i]);
    }
    return true;
}

bool sh_event(const sh_pkt_t *p, sh_event_t *o)
{
    if (p->msg_id != REMS_MSG_EVENT || p->len != REMS_EVENT_PAYLOAD_LEN) {
        return false;
    }
    o->code = sh_u16(p->payload);
    o->severity = p->payload[2];
    o->channel = p->payload[3];
    o->value = sh_f32(&p->payload[4]);
    return true;
}

bool sh_ack(const sh_pkt_t *p, sh_ack_t *o)
{
    if (p->msg_id != REMS_MSG_ACK || p->len != REMS_ACK_PAYLOAD_LEN) {
        return false;
    }
    o->cmd_id = p->payload[0];
    o->status = p->payload[1];
    o->cmd_seq = sh_u16(&p->payload[2]);
    return true;
}

bool sh_health(const sh_pkt_t *p, sh_health_t *o)
{
    if (p->msg_id != REMS_MSG_HEALTH || p->len != REMS_HEALTH_PAYLOAD_LEN) {
        return false;
    }
    const uint8_t *b = p->payload;
    o->uptime_s = sh_u32(&b[0]);
    o->cpu_load_permille = sh_u16(&b[4]);
    o->loop_overruns = sh_u16(&b[6]);
    o->tx_dropped = sh_u32(&b[8]);
    o->rx_errors = sh_u32(&b[12]);
    o->log_records = sh_u32(&b[16]);
    o->log_fill_permille = sh_u16(&b[20]);
    o->reset_cause = b[22];
    o->bit_result = b[23];
    o->fault_sticky = sh_u32(&b[24]);
    o->vdda_v = sh_f32(&b[28]);
    o->ads_rate_hz = sh_u16(&b[32]);
    o->tc_rate_hz_x10 = sh_u16(&b[34]);
    o->boot_count = sh_u16(&b[36]);
    return true;
}

bool sh_info(const sh_pkt_t *p, sh_info_t *o)
{
    if (p->msg_id != REMS_MSG_INFO || p->len != REMS_INFO_PAYLOAD_LEN) {
        return false;
    }
    const uint8_t *b = p->payload;
    o->icd_version = b[0];
    o->fw[0] = b[1];
    o->fw[1] = b[2];
    o->fw[2] = b[3];
    o->hw_rev = b[4];
    o->reset_cause = b[5];
    o->boot_count = sh_u16(&b[6]);
    for (int i = 0; i < 3; i++) {
        o->uid[i] = sh_u32(&b[8 + 4 * i]);
    }
    memcpy(o->build, &b[20], 16);
    o->build[16] = '\0';
    return true;
}

void sh_log_rec(const uint8_t r[REMS_LOG_REC_LEN], sh_log_rec_t *o)
{
    memset(o, 0, sizeof *o);
    bool erased = true;
    for (unsigned i = 0; i < REMS_LOG_REC_LEN; i++) {
        if (r[i] != 0xFFu) {
            erased = false;
        }
    }
    o->erased = erased;
    o->crc_ok = sh_crc16(r, 30u) == sh_u16(&r[30]);
    o->t_ms = sh_u32(&r[0]);
    o->session = sh_u16(&r[4]);
    o->mode = r[6];
    o->master = r[7];
    o->fault = sh_u32(&r[8]);
    o->tc1 = sh_i16(&r[12]);
    o->tc2 = sh_i16(&r[14]);
    for (int i = 0; i < 4; i++) {
        o->ain[i] = sh_i16(&r[16 + 2 * i]);
    }
    o->vbus = sh_u16(&r[24]);
    o->ibus = sh_i16(&r[26]);
    o->cj1 = sh_i16(&r[28]);
}

bool sh_log_data(const sh_pkt_t *p, uint32_t *first, unsigned *n)
{
    if (p->msg_id != REMS_MSG_LOG_DATA || p->len < 5u) {
        return false;
    }
    *first = sh_u32(p->payload);
    *n = p->payload[4];
    return *n <= REMS_LOG_MAX_PER_MSG && p->len == 5u + (size_t)*n * REMS_LOG_REC_LEN;
}
