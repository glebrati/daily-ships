/* proto.h : REMS link protocol (docs/ICD.md sections 2 and 3, byte layouts
 * in include/rems_icd.h).
 *
 * Contents
 *   1. little endian put/get helpers (explicit bytes, never struct memcpy)
 *   2. packet and wire frame builders into caller buffers
 *   3. packet parser (CRC, length per message id) and a byte stream receiver
 *      that counts every dropped frame (HEALTH.rx_errors)
 *   4. encoders and decoders for every payload, in both directions, so the
 *      firmware, the unit tests and any host side C tool share one codec
 *
 * Pure C11, no hal, no driver: links into the core unit tests alone. */
#ifndef REMS_PROTO_H
#define REMS_PROTO_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <string.h>

#include "cobs.h"
#include "rems_icd.h"

/* ------------------------------------------------------ 1. put / get */
static inline void rems_put_u8(uint8_t *p, uint8_t v) { p[0] = v; }
static inline void rems_put_u16le(uint8_t *p, uint16_t v)
{
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)(v >> 8);
}
static inline void rems_put_u32le(uint8_t *p, uint32_t v)
{
    p[0] = (uint8_t)(v & 0xFFu);
    p[1] = (uint8_t)((v >> 8) & 0xFFu);
    p[2] = (uint8_t)((v >> 16) & 0xFFu);
    p[3] = (uint8_t)(v >> 24);
}
static inline void rems_put_i16le(uint8_t *p, int16_t v) { rems_put_u16le(p, (uint16_t)v); }
static inline void rems_put_f32le(uint8_t *p, float v)
{
    uint32_t u;
    memcpy(&u, &v, sizeof u); /* bit copy of one scalar, not a struct */
    rems_put_u32le(p, u);
}
static inline uint8_t rems_get_u8(const uint8_t *p) { return p[0]; }
static inline uint16_t rems_get_u16le(const uint8_t *p)
{
    return (uint16_t)((uint16_t)p[0] | (uint16_t)((uint16_t)p[1] << 8));
}
static inline uint32_t rems_get_u32le(const uint8_t *p)
{
    return (uint32_t)p[0] | ((uint32_t)p[1] << 8) | ((uint32_t)p[2] << 16) | ((uint32_t)p[3] << 24);
}
static inline int16_t rems_get_i16le(const uint8_t *p) { return (int16_t)rems_get_u16le(p); }
static inline float rems_get_f32le(const uint8_t *p)
{
    uint32_t u = rems_get_u32le(p);
    float v;
    memcpy(&v, &u, sizeof v);
    return v;
}

/* ------------------------------------------- 2. packet / frame build */
/* Write header | payload | crc16 into pkt. Returns the packet length, or 0
 * if n > REMS_MAX_PAYLOAD or cap is too small. */
size_t proto_build_packet(uint8_t *pkt, size_t cap, uint8_t msg_id, uint16_t seq,
                          uint32_t t_ms, const uint8_t *payload, size_t n);

/* Same, then COBS encode and append the 0x00 delimiter. cap >= REMS_MAX_WIRE
 * always suffices. Returns the wire length, or 0 on error. */
size_t proto_build_frame(uint8_t *wire, size_t cap, uint8_t msg_id, uint16_t seq,
                         uint32_t t_ms, const uint8_t *payload, size_t n);

/* --------------------------------------------------------- 3. parse */
typedef enum {
    PROTO_OK      = 0,
    PROTO_E_COBS  = -1, /* malformed or overlong COBS frame              */
    PROTO_E_SHORT = -2, /* fewer than header + CRC bytes                 */
    PROTO_E_CRC   = -3, /* CRC mismatch                                  */
    PROTO_E_LEN   = -4, /* payload length does not match the message id  */
} proto_err_t;

typedef struct {
    uint8_t        msg_id;
    uint8_t        flags;
    uint16_t       seq;
    uint32_t       t_ms;
    const uint8_t *payload; /* points into the packet buffer              */
    uint16_t       len;
    bool           len_ok;  /* payload length matches msg_id              */
} proto_pkt_t;

/* Length rule per message id. Known ids must match exactly (LOG_DATA:
 * 5 + 32 n with n <= 7 and n equal to its count byte). Unknown ids are
 * accepted with any length up to REMS_MAX_PAYLOAD so that the receiver can
 * answer them with ACK UNKNOWN. */
bool proto_len_ok(uint8_t msg_id, const uint8_t *payload, size_t len);

/* Validate a decoded packet (no COBS) and split it into fields. Returns
 * PROTO_E_SHORT or PROTO_E_CRC for a damaged packet (out untouched). For an
 * intact packet the fields are always filled in; the result is PROTO_OK,
 * or PROTO_E_LEN with out->len_ok = false when the payload length does not
 * match the message id. */
proto_err_t proto_parse_packet(const uint8_t *pkt, size_t len, proto_pkt_t *out);

/* Byte stream receiver of the device (rems_icd.h, docs/ICD.md section 2).
 * Transport errors (bad COBS, overlong frame, fewer bytes than header and
 * CRC, bad CRC) are dropped and counted in rx_errors (HEALTH.rx_errors) and
 * in their per cause counter. Every intact packet is delivered, including
 * one whose length does not match its id (out->len_ok = false, counted in
 * len_mismatch, not in rx_errors), because an intact command is always
 * answered: ACK BAD_LEN or ACK UNKNOWN. */
typedef struct {
    cobs_stream_t cobs;
    uint8_t       buf[REMS_MAX_PACKET];
    uint32_t      rx_ok;
    uint32_t      rx_errors;
    uint32_t      err_cobs, err_short, err_crc;
    uint32_t      len_mismatch;  /* intact, delivered, not in rx_errors   */
} proto_rx_t;

void proto_rx_init(proto_rx_t *rx);
/* Feed one byte. Returns true when a valid packet is in *out; out->payload
 * stays valid until the next call. */
bool proto_rx_byte(proto_rx_t *rx, uint8_t byte, proto_pkt_t *out);

/* ------------------------------------------------------ 4. payloads */
typedef struct {
    uint8_t  mode;
    uint8_t  master;
    uint16_t caution_mask;
    uint16_t warning_mask;
    uint16_t valid_mask;
    uint32_t fault_mask;
    float    value[REMS_CH_COUNT];
} proto_tlm_t;

typedef struct {
    uint32_t uptime_s;
    uint16_t cpu_load_permille;
    uint16_t loop_overruns;
    uint32_t tx_dropped;
    uint32_t rx_errors;
    uint32_t log_records;
    uint16_t log_fill_permille;
    uint8_t  reset_cause;
    uint8_t  bit_result;
    uint32_t fault_sticky;
    float    vdda_v;
    uint16_t ads_rate_hz;
    uint16_t tc_rate_hz_x10;
    uint16_t boot_count;
} proto_health_t;

typedef struct {
    uint16_t code;
    uint8_t  severity; /* 0 info, 1 caution, 2 warning */
    uint8_t  channel;  /* 0xFF none */
    float    value;
} proto_event_t;

#define PROTO_BUILD_LEN 16u
typedef struct {
    uint8_t  icd_version;
    uint8_t  fw_major, fw_minor, fw_patch;
    uint8_t  hw_rev;
    uint8_t  reset_cause;
    uint16_t boot_count;
    uint32_t uid[3];
    char     build[PROTO_BUILD_LEN + 1u]; /* NUL terminated in RAM, padded on wire */
} proto_info_t;

/* One channel configuration: CONFIG payload minus the channel index. Also
 * the record format of the stored configuration (core/config.c). */
#define REMS_CHCFG_ENABLED 0x01u
#define REMS_CHCFG_ALARMS  0x02u
#define REMS_CHCFG_NAME_LEN 8u
#define REMS_CHCFG_UNIT_LEN 6u
typedef struct {
    uint8_t  flags;                         /* REMS_CHCFG_*            */
    char     name[REMS_CHCFG_NAME_LEN + 1u];
    char     unit[REMS_CHCFG_UNIT_LEN + 1u];
    float    gain, offset;                  /* eng = gain * raw + offset */
    float    caution_lo, caution_hi;        /* NaN = disabled          */
    float    warning_lo, warning_hi;
    float    hyst;                          /* eng units               */
    uint16_t persist;                       /* 100 Hz evaluations      */
    uint16_t stale_ms;
} rems_chcfg_t;

typedef struct {
    uint8_t  cmd_id;
    uint8_t  status;
    uint16_t cmd_seq;
} proto_ack_t;

typedef struct {
    uint8_t ch;
    float   caution_lo, caution_hi, warning_lo, warning_hi;
} proto_set_limits_t;

typedef struct {
    uint8_t ch;
    float   gain, offset;
} proto_set_cal_t;

typedef struct {
    uint32_t first_index;
    uint32_t count;
} proto_log_dump_t;

/* Device to host encoders: write the payload into p (sized for the
 * REMS_*_PAYLOAD_LEN of the message) and return its length. */
size_t proto_enc_tlm(uint8_t *p, const proto_tlm_t *v);
size_t proto_enc_health(uint8_t *p, const proto_health_t *v);
size_t proto_enc_event(uint8_t *p, const proto_event_t *v);
size_t proto_enc_info(uint8_t *p, const proto_info_t *v);
size_t proto_enc_config(uint8_t *p, uint8_t ch, const rems_chcfg_t *v);
size_t proto_enc_ack(uint8_t *p, const proto_ack_t *v);
/* records: n consecutive 32 byte records. Returns 0 if n > 7. */
size_t proto_enc_log_data(uint8_t *p, uint32_t first_index, const uint8_t *records, uint8_t n);

/* Device to host decoders (host tools and tests). false on bad length. */
bool proto_dec_tlm(const uint8_t *p, size_t n, proto_tlm_t *v);
bool proto_dec_health(const uint8_t *p, size_t n, proto_health_t *v);
bool proto_dec_event(const uint8_t *p, size_t n, proto_event_t *v);
bool proto_dec_info(const uint8_t *p, size_t n, proto_info_t *v);
bool proto_dec_config(const uint8_t *p, size_t n, uint8_t *ch, rems_chcfg_t *v);
bool proto_dec_ack(const uint8_t *p, size_t n, proto_ack_t *v);
bool proto_dec_log_data(const uint8_t *p, size_t n, uint32_t *first_index,
                        uint8_t *count, const uint8_t **records);

/* Host to device decoders (firmware). false on bad length. Argument range
 * checks (channel index, magic, mode value) are the command handler's job
 * because they map to ACK BAD_ARG, not to a dropped frame. */
bool proto_dec_cmd_set_mode(const uint8_t *p, size_t n, uint8_t *mode);
bool proto_dec_cmd_set_limits(const uint8_t *p, size_t n, proto_set_limits_t *v);
bool proto_dec_cmd_set_cal(const uint8_t *p, size_t n, proto_set_cal_t *v);
bool proto_dec_cmd_log_dump(const uint8_t *p, size_t n, proto_log_dump_t *v);
bool proto_dec_cmd_log_erase(const uint8_t *p, size_t n, uint32_t *magic);
bool proto_dec_cmd_exc_enable(const uint8_t *p, size_t n, uint8_t *on);

/* Host to device encoders (tests, host tools). Return the payload length. */
size_t proto_enc_cmd_set_mode(uint8_t *p, uint8_t mode);
size_t proto_enc_cmd_set_limits(uint8_t *p, const proto_set_limits_t *v);
size_t proto_enc_cmd_set_cal(uint8_t *p, const proto_set_cal_t *v);
size_t proto_enc_cmd_log_dump(uint8_t *p, const proto_log_dump_t *v);
size_t proto_enc_cmd_log_erase(uint8_t *p, uint32_t magic);
size_t proto_enc_cmd_exc_enable(uint8_t *p, uint8_t on);

/* Expected payload length of a command id, or -1 if the id is unknown. */
int proto_cmd_len(uint8_t msg_id);

#endif
