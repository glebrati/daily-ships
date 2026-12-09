/*
 * sil_host.h : host side view of the REMS link for the SIL tests.
 *
 * A second, independent implementation of the ICD framing and payload
 * decoding (COBS, CRC-16/CCITT-FALSE, TLM, EVENT, ACK, HEALTH, INFO,
 * LOG_DATA records) written from docs/ICD.md and rems_icd.h only. The
 * firmware uses core/proto.c; the tests decode its output with this code so
 * a misunderstanding shared by one code base cannot hide.
 */
#ifndef SIL_HOST_H
#define SIL_HOST_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "rems_icd.h"

uint16_t sh_crc16(const uint8_t *d, size_t n);
/* out needs n + n / 254 + 2 bytes. Returns the encoded length (no 0x00). */
size_t   sh_cobs_encode(const uint8_t *in, size_t n, uint8_t *out);
/* Returns the decoded length or -1 when the frame is malformed. */
long     sh_cobs_decode(const uint8_t *in, size_t n, uint8_t *out, size_t cap);
/* Whole wire frame including the trailing 0x00. wire needs REMS_MAX_WIRE. */
size_t   sh_frame(uint8_t *wire, uint8_t msg_id, uint16_t seq, uint32_t t_ms,
                  const uint8_t *payload, size_t n);

uint16_t sh_u16(const uint8_t *p);
uint32_t sh_u32(const uint8_t *p);
int16_t  sh_i16(const uint8_t *p);
float    sh_f32(const uint8_t *p);
void     sh_put_u32(uint8_t *p, uint32_t v);
void     sh_put_f32(uint8_t *p, float v);

typedef struct {
    uint8_t  msg_id;
    uint16_t seq;
    uint32_t t_ms;
    uint8_t  payload[REMS_MAX_PAYLOAD];
    size_t   len;
} sh_pkt_t;

typedef void (*sh_pkt_fn)(void *ctx, const sh_pkt_t *p);

typedef struct {
    uint8_t  buf[REMS_MAX_WIRE + 8u];
    size_t   len;
    bool     overflow;
    uint32_t n_ok;
    uint32_t n_cobs_err;
    uint32_t n_crc_err;
    uint32_t n_short;
} sh_rx_t;

/* Splits on 0x00, checks COBS and CRC, calls fn for every good packet. */
void sh_rx_feed(sh_rx_t *rx, const uint8_t *d, size_t n, sh_pkt_fn fn, void *ctx);

typedef struct {
    uint8_t  mode, master;
    uint16_t caution, warning, valid;
    uint32_t fault;
    float    v[REMS_CH_COUNT];
} sh_tlm_t;

typedef struct {
    uint16_t code;
    uint8_t  severity, channel;
    float    value;
} sh_event_t;

typedef struct {
    uint8_t  cmd_id, status;
    uint16_t cmd_seq;
} sh_ack_t;

typedef struct {
    uint32_t uptime_s;
    uint16_t cpu_load_permille, loop_overruns;
    uint32_t tx_dropped, rx_errors, log_records;
    uint16_t log_fill_permille;
    uint8_t  reset_cause, bit_result;
    uint32_t fault_sticky;
    float    vdda_v;
    uint16_t ads_rate_hz, tc_rate_hz_x10, boot_count;
} sh_health_t;

typedef struct {
    uint8_t  icd_version, fw[3], hw_rev, reset_cause;
    uint16_t boot_count;
    uint32_t uid[3];
    char     build[17];
} sh_info_t;

typedef struct {
    bool     erased;
    bool     crc_ok;
    uint32_t t_ms;
    uint16_t session;
    uint8_t  mode, master;
    uint32_t fault;
    int16_t  tc1, tc2, ain[4];
    uint16_t vbus;
    int16_t  ibus, cj1;
} sh_log_rec_t;

/* Each returns false when the payload length does not match the ICD. */
bool sh_tlm(const sh_pkt_t *p, sh_tlm_t *o);
bool sh_event(const sh_pkt_t *p, sh_event_t *o);
bool sh_ack(const sh_pkt_t *p, sh_ack_t *o);
bool sh_health(const sh_pkt_t *p, sh_health_t *o);
bool sh_info(const sh_pkt_t *p, sh_info_t *o);
void sh_log_rec(const uint8_t rec[REMS_LOG_REC_LEN], sh_log_rec_t *o);
/* LOG_DATA: first index and record count, records start at payload + 5. */
bool sh_log_data(const sh_pkt_t *p, uint32_t *first, unsigned *n);

#endif /* SIL_HOST_H */
