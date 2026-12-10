/*
 * sil_run.h : whole application runner for the test_sil_* tests.
 *
 * Header only (static inline) because it calls app_init()/app_step(),
 * which only exist in the SIL link set; the driver tests never include it.
 *
 * Usage
 *   static sil_t h;              (large: keep it static)
 *   sil_start(&h, "faults", 1);  sim_init + app_init
 *   sil_run_until(&h, 25.0);     app_step loop, decodes every packet
 *   sil_send(&h, REMS_CMD_PING, NULL, 0);
 *   h.tlm, h.fault_union, h.ev[], h.ack[], h.log[] ...
 */
#ifndef SIL_RUN_H
#define SIL_RUN_H

#include <stdio.h>
#include <string.h>

#include "app.h"
#include "sil_host.h"
#include "sim.h"

#define SIL_MAX_EV   1024
#define SIL_MAX_ACK  128
#define SIL_MAX_LOG  4096

typedef struct {
    uint32_t   t_ms;     /* packet header time */
    sh_event_t e;
} sil_event_t;

typedef struct sil sil_t;
typedef void (*sil_tlm_fn)(sil_t *h, const sh_tlm_t *t, uint32_t t_ms);

struct sil {
    sh_rx_t      rx;
    uint32_t     n_pkts;
    uint32_t     n_unknown;
    uint32_t     n_bad_len;
    /* telemetry */
    bool         have_tlm;
    sh_tlm_t     tlm;
    uint32_t     tlm_t_ms;
    uint32_t     n_tlm;
    uint32_t     fault_union;
    uint16_t     warning_union;
    uint16_t     caution_union;
    uint32_t     max_tlm_gap_ms;
    sil_tlm_fn   on_tlm;
    void        *user;
    /* other messages */
    sil_event_t  ev[SIL_MAX_EV];
    int          n_ev;
    sh_ack_t     ack[SIL_MAX_ACK];
    uint32_t     ack_t_ms[SIL_MAX_ACK];
    int          n_ack;
    bool         have_health;
    sh_health_t  health;
    uint32_t     n_health;
    bool         have_info;
    sh_info_t    info;
    uint32_t     n_info;
    uint32_t     n_config;
    uint8_t      log[SIL_MAX_LOG][REMS_LOG_REC_LEN];
    uint32_t     log_index[SIL_MAX_LOG];
    int          n_log;
    /* device to host sequence numbers */
    bool         have_seq;
    uint16_t     last_seq;
    uint32_t     seq_gaps;
    /* host to device */
    uint16_t     host_seq;
    /* display traffic */
    uint64_t     lcd_max_step_bytes;
    double       lcd_max_step_t;
    uint64_t     steps;
};

static inline void sil__on_pkt(void *ctx, const sh_pkt_t *p)
{
    sil_t *h = (sil_t *)ctx;
    h->n_pkts++;
    if (h->have_seq && p->seq != (uint16_t)(h->last_seq + 1u)) {
        h->seq_gaps++;
    }
    h->have_seq = true;
    h->last_seq = p->seq;
    switch (p->msg_id) {
    case REMS_MSG_TLM: {
        sh_tlm_t t;
        if (!sh_tlm(p, &t)) {
            h->n_bad_len++;
            break;
        }
        if (h->have_tlm && p->t_ms - h->tlm_t_ms > h->max_tlm_gap_ms) {
            h->max_tlm_gap_ms = p->t_ms - h->tlm_t_ms;
        }
        h->tlm = t;
        h->tlm_t_ms = p->t_ms;
        h->have_tlm = true;
        h->n_tlm++;
        h->fault_union |= t.fault;
        h->warning_union |= t.warning;
        h->caution_union |= t.caution;
        if (h->on_tlm) {
            h->on_tlm(h, &t, p->t_ms);
        }
        break;
    }
    case REMS_MSG_EVENT:
        if (h->n_ev < SIL_MAX_EV && sh_event(p, &h->ev[h->n_ev].e)) {
            h->ev[h->n_ev].t_ms = p->t_ms;
            h->n_ev++;
        } else if (p->len != REMS_EVENT_PAYLOAD_LEN) {
            h->n_bad_len++;
        }
        break;
    case REMS_MSG_ACK:
        if (h->n_ack < SIL_MAX_ACK && sh_ack(p, &h->ack[h->n_ack])) {
            h->ack_t_ms[h->n_ack] = p->t_ms;
            h->n_ack++;
        } else if (p->len != REMS_ACK_PAYLOAD_LEN) {
            h->n_bad_len++;
        }
        break;
    case REMS_MSG_HEALTH:
        if (sh_health(p, &h->health)) {
            h->have_health = true;
            h->n_health++;
        } else {
            h->n_bad_len++;
        }
        break;
    case REMS_MSG_INFO:
        if (sh_info(p, &h->info)) {
            h->have_info = true;
            h->n_info++;
        } else {
            h->n_bad_len++;
        }
        break;
    case REMS_MSG_CONFIG:
        if (p->len == REMS_CONFIG_PAYLOAD_LEN) {
            h->n_config++;
        } else {
            h->n_bad_len++;
        }
        break;
    case REMS_MSG_LOG_DATA: {
        uint32_t first = 0;
        unsigned n = 0;
        if (!sh_log_data(p, &first, &n)) {
            h->n_bad_len++;
            break;
        }
        for (unsigned i = 0; i < n && h->n_log < SIL_MAX_LOG; i++) {
            memcpy(h->log[h->n_log], &p->payload[5u + i * REMS_LOG_REC_LEN], REMS_LOG_REC_LEN);
            h->log_index[h->n_log] = first + i;
            h->n_log++;
        }
        break;
    }
    default:
        h->n_unknown++;
        break;
    }
}

static inline void sil_pump(sil_t *h)
{
    uint8_t buf[4096];
    size_t n;
    while ((n = sim_link_take(buf, sizeof buf)) > 0u) {
        sh_rx_feed(&h->rx, buf, n, sil__on_pkt, h);
    }
}

static inline int sil_start_cfg(sil_t *h, const sim_cfg_t *cfg)
{
    memset(h, 0, sizeof *h);
    if (sim_init(cfg) != 0) {
        return -1;
    }
    app_init();
    sil_pump(h);
    return 0;
}

static inline int sil_start(sil_t *h, const char *profile, uint32_t seed)
{
    sim_cfg_t cfg = {.seed = seed, .profile = profile, .link = SIM_LINK_CAPTURE};
    return sil_start_cfg(h, &cfg);
}

static inline void sil_step(sil_t *h)
{
    uint64_t b0 = sim_lcd_bytes();
    app_step();
    sim_step_done();
    uint64_t d = sim_lcd_bytes() - b0;
    if (d > h->lcd_max_step_bytes) {
        h->lcd_max_step_bytes = d;
        h->lcd_max_step_t = sim_now_s();
    }
    h->steps++;
    sil_pump(h);
}

static inline void sil_run_until(sil_t *h, double t_s)
{
    while (sim_now_s() < t_s) {
        sil_step(h);
    }
}

/* Queues one host command. Returns the sequence number it used. */
static inline uint16_t sil_send(sil_t *h, uint8_t cmd, const uint8_t *payload, size_t n)
{
    uint8_t wire[REMS_MAX_WIRE];
    uint16_t seq = h->host_seq++;
    size_t w = sh_frame(wire, cmd, seq, 0u, payload, n);
    sim_link_send(wire, w);
    return seq;
}

/* Runs until the ACK for (cmd, seq) arrives. Returns its status, or -1. */
static inline int sil_wait_ack(sil_t *h, uint8_t cmd, uint16_t seq, double timeout_s)
{
    double end = sim_now_s() + timeout_s;
    for (;;) {
        for (int i = 0; i < h->n_ack; i++) {
            if (h->ack[i].cmd_id == cmd && h->ack[i].cmd_seq == seq) {
                return h->ack[i].status;
            }
        }
        if (sim_now_s() >= end) {
            return -1;
        }
        sil_step(h);
    }
}

static inline int sil_count_acks(const sil_t *h, uint8_t cmd, uint16_t seq)
{
    int n = 0;
    for (int i = 0; i < h->n_ack; i++) {
        if (h->ack[i].cmd_id == cmd && h->ack[i].cmd_seq == seq) {
            n++;
        }
    }
    return n;
}

/* Index of the first EVENT with this code at or after t_ms, or -1. */
static inline int sil_find_event(const sil_t *h, uint16_t code, uint32_t from_ms)
{
    for (int i = 0; i < h->n_ev; i++) {
        if (h->ev[i].e.code == code && h->ev[i].t_ms >= from_ms) {
            return i;
        }
    }
    return -1;
}

static inline void sil_print_events(const sil_t *h, FILE *f)
{
    for (int i = 0; i < h->n_ev; i++) {
        fprintf(f, "    t=%7.3f code=0x%04X sev=%u ch=%u value=%g\n", (double)h->ev[i].t_ms * 1e-3,
                (unsigned)h->ev[i].e.code, (unsigned)h->ev[i].e.severity,
                (unsigned)h->ev[i].e.channel, (double)h->ev[i].e.value);
    }
}

#endif /* SIL_RUN_H */
