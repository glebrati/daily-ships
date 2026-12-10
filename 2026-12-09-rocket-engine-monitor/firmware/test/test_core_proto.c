/* test_core_proto.c : every golden vector of docs/icd_vectors.json is
 * re-encoded byte for byte from its decoded fields (payload and wire), then
 * received through the stream parser and decoded back to the same fields.
 * Also: little endian helpers and command argument codecs. */
#include <math.h>
#include <stdint.h>
#include <string.h>

#include "icd_vectors.h"
#include "logger.h"
#include "proto.h"
#include "tst.h"

static int same_f(float a, float b)
{
    if (isnan(a) || isnan(b)) {
        return isnan(a) && isnan(b);
    }
    return a == b;
}

/* Field to struct conversions */
static void rec_from_vec(const icdv_logrec_t *f, log_rec_t *r)
{
    r->t_ms = f->t_ms;
    r->session = f->session;
    r->mode = f->mode;
    r->master = f->master;
    r->fault_mask = f->fault_mask;
    r->tc1 = f->tc1;
    r->tc2 = f->tc2;
    for (unsigned i = 0; i < 4u; i++) {
        r->ain[i] = f->ain[i];
    }
    r->vbus = f->vbus;
    r->ibus = f->ibus;
    r->cj1 = f->cj1;
}

/* Encode the payload of a vector from its fields. Returns the length. */
static size_t encode_from_fields(const icdv_t *v, uint8_t *p)
{
    switch (v->kind) {
    case ICDV_TLM: {
        const icdv_tlm_t *f = v->fields;
        proto_tlm_t t;
        t.mode = f->mode;
        t.master = f->master;
        t.caution_mask = f->caution_mask;
        t.warning_mask = f->warning_mask;
        t.valid_mask = f->valid_mask;
        t.fault_mask = f->fault_mask;
        for (unsigned i = 0; i < REMS_CH_COUNT; i++) {
            t.value[i] = f->values[i];
        }
        return proto_enc_tlm(p, &t);
    }
    case ICDV_HEALTH: {
        const icdv_health_t *f = v->fields;
        proto_health_t h = {
            .uptime_s = f->uptime_s, .cpu_load_permille = f->cpu_load_permille,
            .loop_overruns = f->loop_overruns, .tx_dropped = f->tx_dropped,
            .rx_errors = f->rx_errors, .log_records = f->log_records,
            .log_fill_permille = f->log_fill_permille, .reset_cause = f->reset_cause,
            .bit_result = f->bit_result, .fault_sticky = f->fault_sticky, .vdda_v = f->vdda_v,
            .ads_rate_hz = f->ads_rate_hz, .tc_rate_hz_x10 = f->tc_rate_hz_x10,
            .boot_count = f->boot_count,
        };
        return proto_enc_health(p, &h);
    }
    case ICDV_EVENT: {
        const icdv_event_t *f = v->fields;
        proto_event_t e = {f->code, f->severity, f->channel, f->value};
        return proto_enc_event(p, &e);
    }
    case ICDV_INFO: {
        const icdv_info_t *f = v->fields;
        proto_info_t in;
        memset(&in, 0, sizeof in);
        in.icd_version = f->icd_version;
        in.fw_major = f->fw[0];
        in.fw_minor = f->fw[1];
        in.fw_patch = f->fw[2];
        in.hw_rev = f->hw_rev;
        in.reset_cause = f->reset_cause;
        in.boot_count = f->boot_count;
        memcpy(in.uid, f->uid, sizeof in.uid);
        strncpy(in.build, f->build, PROTO_BUILD_LEN);
        return proto_enc_info(p, &in);
    }
    case ICDV_CONFIG: {
        const icdv_config_t *f = v->fields;
        rems_chcfg_t c;
        memset(&c, 0, sizeof c);
        c.flags = f->flags;
        strncpy(c.name, f->name, REMS_CHCFG_NAME_LEN);
        strncpy(c.unit, f->unit, REMS_CHCFG_UNIT_LEN);
        c.gain = f->gain;
        c.offset = f->offset;
        c.caution_lo = f->caution_lo;
        c.caution_hi = f->caution_hi;
        c.warning_lo = f->warning_lo;
        c.warning_hi = f->warning_hi;
        c.hyst = f->hysteresis;
        c.persist = f->persist;
        c.stale_ms = f->stale_ms;
        return proto_enc_config(p, f->ch, &c);
    }
    case ICDV_ACK: {
        const icdv_ack_t *f = v->fields;
        proto_ack_t a = {f->cmd_id, f->status, f->cmd_seq};
        return proto_enc_ack(p, &a);
    }
    case ICDV_LOG_DATA: {
        const icdv_log_data_t *f = v->fields;
        uint8_t recs[REMS_LOG_MAX_PER_MSG * REMS_LOG_REC_LEN];
        for (unsigned i = 0; i < f->n; i++) {
            if (f->rec[i].erased) {
                memset(&recs[i * REMS_LOG_REC_LEN], 0xFF, REMS_LOG_REC_LEN);
            } else {
                log_rec_t r;
                rec_from_vec(&f->rec[i], &r);
                log_rec_pack(&r, &recs[i * REMS_LOG_REC_LEN]);
            }
        }
        return proto_enc_log_data(p, f->first_index, recs, f->n);
    }
    case ICDV_CMD_SET_MODE:
        return proto_enc_cmd_set_mode(p, ((const icdv_cmd_set_mode_t *)v->fields)->mode);
    case ICDV_CMD_SET_LIMITS: {
        const icdv_cmd_set_limits_t *f = v->fields;
        proto_set_limits_t l = {f->ch, f->caution_lo, f->caution_hi, f->warning_lo, f->warning_hi};
        return proto_enc_cmd_set_limits(p, &l);
    }
    case ICDV_CMD_SET_CAL: {
        const icdv_cmd_set_cal_t *f = v->fields;
        proto_set_cal_t c = {f->ch, f->gain, f->offset};
        return proto_enc_cmd_set_cal(p, &c);
    }
    case ICDV_CMD_LOG_DUMP: {
        const icdv_cmd_log_dump_t *f = v->fields;
        proto_log_dump_t d = {f->first_index, f->count};
        return proto_enc_cmd_log_dump(p, &d);
    }
    case ICDV_CMD_LOG_ERASE:
        return proto_enc_cmd_log_erase(p, ((const icdv_cmd_log_erase_t *)v->fields)->magic);
    case ICDV_CMD_EXC_ENABLE:
        return proto_enc_cmd_exc_enable(p, ((const icdv_cmd_exc_enable_t *)v->fields)->enable);
    case ICDV_RAW:
    default:
        memcpy(p, v->payload, v->payload_len);
        return v->payload_len;
    }
}

/* Decode the payload and compare with the fields. Returns 1 on match. */
static int decode_matches(const icdv_t *v, const uint8_t *p, size_t n)
{
    switch (v->kind) {
    case ICDV_TLM: {
        const icdv_tlm_t *f = v->fields;
        proto_tlm_t t;
        if (!proto_dec_tlm(p, n, &t)) {
            return 0;
        }
        int ok = t.mode == f->mode && t.master == f->master && t.caution_mask == f->caution_mask &&
                 t.warning_mask == f->warning_mask && t.valid_mask == f->valid_mask &&
                 t.fault_mask == f->fault_mask;
        for (unsigned i = 0; i < REMS_CH_COUNT; i++) {
            ok = ok && same_f(t.value[i], f->values[i]);
        }
        return ok;
    }
    case ICDV_HEALTH: {
        const icdv_health_t *f = v->fields;
        proto_health_t h;
        return proto_dec_health(p, n, &h) && h.uptime_s == f->uptime_s &&
               h.cpu_load_permille == f->cpu_load_permille && h.loop_overruns == f->loop_overruns &&
               h.tx_dropped == f->tx_dropped && h.rx_errors == f->rx_errors &&
               h.log_records == f->log_records && h.log_fill_permille == f->log_fill_permille &&
               h.reset_cause == f->reset_cause && h.bit_result == f->bit_result &&
               h.fault_sticky == f->fault_sticky && same_f(h.vdda_v, f->vdda_v) &&
               h.ads_rate_hz == f->ads_rate_hz && h.tc_rate_hz_x10 == f->tc_rate_hz_x10 &&
               h.boot_count == f->boot_count && f->reserved == 0u;
    }
    case ICDV_EVENT: {
        const icdv_event_t *f = v->fields;
        proto_event_t e;
        return proto_dec_event(p, n, &e) && e.code == f->code && e.severity == f->severity &&
               e.channel == f->channel && same_f(e.value, f->value);
    }
    case ICDV_INFO: {
        const icdv_info_t *f = v->fields;
        proto_info_t in;
        return proto_dec_info(p, n, &in) && in.icd_version == f->icd_version &&
               in.fw_major == f->fw[0] && in.fw_minor == f->fw[1] && in.fw_patch == f->fw[2] &&
               in.hw_rev == f->hw_rev && in.reset_cause == f->reset_cause &&
               in.boot_count == f->boot_count && in.uid[0] == f->uid[0] && in.uid[1] == f->uid[1] &&
               in.uid[2] == f->uid[2] && strcmp(in.build, f->build) == 0;
    }
    case ICDV_CONFIG: {
        const icdv_config_t *f = v->fields;
        rems_chcfg_t c;
        uint8_t ch;
        return proto_dec_config(p, n, &ch, &c) && ch == f->ch && c.flags == f->flags &&
               strcmp(c.name, f->name) == 0 && strcmp(c.unit, f->unit) == 0 &&
               same_f(c.gain, f->gain) && same_f(c.offset, f->offset) &&
               same_f(c.caution_lo, f->caution_lo) && same_f(c.caution_hi, f->caution_hi) &&
               same_f(c.warning_lo, f->warning_lo) && same_f(c.warning_hi, f->warning_hi) &&
               same_f(c.hyst, f->hysteresis) && c.persist == f->persist &&
               c.stale_ms == f->stale_ms;
    }
    case ICDV_ACK: {
        const icdv_ack_t *f = v->fields;
        proto_ack_t a;
        return proto_dec_ack(p, n, &a) && a.cmd_id == f->cmd_id && a.status == f->status &&
               a.cmd_seq == f->cmd_seq;
    }
    case ICDV_LOG_DATA: {
        const icdv_log_data_t *f = v->fields;
        uint32_t first;
        uint8_t cnt;
        const uint8_t *recs;
        if (!proto_dec_log_data(p, n, &first, &cnt, &recs) || first != f->first_index ||
            cnt != f->n) {
            return 0;
        }
        int ok = 1;
        for (unsigned i = 0; i < cnt; i++) {
            const icdv_logrec_t *e = &f->rec[i];
            log_rec_t r;
            log_rec_status_t st = log_rec_unpack(&recs[i * REMS_LOG_REC_LEN], &r);
            if (e->erased) {
                ok = ok && st == LOG_REC_ERASED;
                continue;
            }
            /* the JSON holds the decoded scaled values, so the decode is exact
             * up to float division rounding */
            ok = ok && st == (e->crc_ok ? LOG_REC_OK : LOG_REC_BAD_CRC) && r.t_ms == e->t_ms &&
                 r.session == e->session && r.mode == e->mode && r.master == e->master &&
                 r.fault_mask == e->fault_mask;
            const float got[] = {r.tc1, r.tc2, r.ain[0], r.ain[1], r.ain[2], r.ain[3], r.vbus, r.ibus, r.cj1};
            const float exp[] = {e->tc1, e->tc2, e->ain[0], e->ain[1], e->ain[2], e->ain[3], e->vbus, e->ibus, e->cj1};
            for (unsigned k = 0; k < 9u; k++) {
                ok = ok && ((isnan(got[k]) && isnan(exp[k])) ||
                            (!isnan(got[k]) && !isnan(exp[k]) && fabsf(got[k] - exp[k]) < 1e-4f));
            }
        }
        return ok;
    }
    case ICDV_CMD_SET_MODE: {
        uint8_t m;
        return proto_dec_cmd_set_mode(p, n, &m) && m == ((const icdv_cmd_set_mode_t *)v->fields)->mode;
    }
    case ICDV_CMD_SET_LIMITS: {
        const icdv_cmd_set_limits_t *f = v->fields;
        proto_set_limits_t l;
        return proto_dec_cmd_set_limits(p, n, &l) && l.ch == f->ch &&
               same_f(l.caution_lo, f->caution_lo) && same_f(l.caution_hi, f->caution_hi) &&
               same_f(l.warning_lo, f->warning_lo) && same_f(l.warning_hi, f->warning_hi);
    }
    case ICDV_CMD_SET_CAL: {
        const icdv_cmd_set_cal_t *f = v->fields;
        proto_set_cal_t c;
        return proto_dec_cmd_set_cal(p, n, &c) && c.ch == f->ch && same_f(c.gain, f->gain) &&
               same_f(c.offset, f->offset);
    }
    case ICDV_CMD_LOG_DUMP: {
        const icdv_cmd_log_dump_t *f = v->fields;
        proto_log_dump_t d;
        return proto_dec_cmd_log_dump(p, n, &d) && d.first_index == f->first_index &&
               d.count == f->count;
    }
    case ICDV_CMD_LOG_ERASE: {
        uint32_t m;
        return proto_dec_cmd_log_erase(p, n, &m) &&
               m == ((const icdv_cmd_log_erase_t *)v->fields)->magic;
    }
    case ICDV_CMD_EXC_ENABLE: {
        uint8_t on;
        return proto_dec_cmd_exc_enable(p, n, &on) &&
               on == ((const icdv_cmd_exc_enable_t *)v->fields)->enable;
    }
    case ICDV_RAW:
    default:
        return n == v->payload_len && memcmp(p, v->payload, n) == 0;
    }
}

static void test_golden_vectors(void)
{
    TST_EQ(ICDV_ICD_VERSION, REMS_ICD_VERSION);
    TST_ASSERT(ICDV_COUNT >= 12u);
    int typed = 0;
    for (unsigned i = 0; i < ICDV_COUNT; i++) {
        const icdv_t *v = &icdv_all[i];
        uint8_t p[REMS_MAX_PAYLOAD];
        uint8_t wire[REMS_MAX_WIRE];
        size_t n = encode_from_fields(v, p);
        int ok_payload = n == v->payload_len && memcmp(p, v->payload, n) == 0;
        size_t w = proto_build_frame(wire, sizeof wire, v->msg_id, v->seq, v->t_ms, p, n);
        int ok_wire = w == v->wire_len && memcmp(wire, v->wire, w) == 0;
        /* receive the golden wire bytes */
        proto_rx_t rx;
        proto_rx_init(&rx);
        proto_pkt_t pk;
        int got = 0, ok_rx = 0, ok_dec = 0;
        for (unsigned k = 0; k < v->wire_len; k++) {
            if (proto_rx_byte(&rx, v->wire[k], &pk)) {
                got++;
                ok_rx = pk.msg_id == v->msg_id && pk.seq == v->seq && pk.t_ms == v->t_ms &&
                        pk.flags == 0u && pk.len == v->payload_len &&
                        memcmp(pk.payload, v->payload, pk.len) == 0;
                ok_dec = decode_matches(v, pk.payload, pk.len);
            }
        }
        if (!(ok_payload && ok_wire && got == 1 && ok_rx && ok_dec && rx.rx_errors == 0u)) {
            fprintf(stderr, "vector %s: payload %d wire %d rx %d/%d decode %d\n", v->name,
                    ok_payload, ok_wire, got, ok_rx, ok_dec);
        }
        TST_ASSERT(ok_payload);
        TST_ASSERT(ok_wire);
        TST_EQ(got, 1);
        TST_ASSERT(ok_rx);
        TST_ASSERT(ok_dec);
        typed += v->kind != ICDV_RAW;
    }
    TST_EQ(typed, (int)ICDV_COUNT - 1); /* all but cobs_long_run */
}

static void test_put_get(void)
{
    uint8_t b[8];
    rems_put_u16le(b, 0xBEEF);
    TST_EQ(b[0], 0xEF);
    TST_EQ(b[1], 0xBE);
    TST_EQ(rems_get_u16le(b), 0xBEEF);
    rems_put_u32le(b, 0x12345678u);
    TST_EQ(b[0], 0x78);
    TST_EQ(b[3], 0x12);
    TST_EQ(rems_get_u32le(b), 0x12345678u);
    rems_put_i16le(b, -2);
    TST_EQ(b[0], 0xFE);
    TST_EQ(b[1], 0xFF);
    TST_EQ(rems_get_i16le(b), -2);
    rems_put_f32le(b, 1.0f);
    TST_EQ(b[0], 0x00);
    TST_EQ(b[2], 0x80);
    TST_EQ(b[3], 0x3F);
    TST_ASSERT(rems_get_f32le(b) == 1.0f);
    rems_put_f32le(b, NAN);
    TST_ASSERT(isnan(rems_get_f32le(b)));
}

static void test_command_codecs(void)
{
    uint8_t p[REMS_MAX_PAYLOAD];
    proto_set_cal_t c = {7, 1.25f, -0.5f}, c2;
    TST_EQ(proto_enc_cmd_set_cal(p, &c), 9);
    TST_EQ(proto_cmd_len(REMS_CMD_SET_CAL), 9);
    TST_ASSERT(proto_dec_cmd_set_cal(p, 9, &c2) && c2.ch == 7 && c2.gain == 1.25f && c2.offset == -0.5f);
    TST_ASSERT(!proto_dec_cmd_set_cal(p, 8, &c2));
    proto_log_dump_t d = {100, 50}, d2;
    TST_EQ(proto_enc_cmd_log_dump(p, &d), 8);
    TST_ASSERT(proto_dec_cmd_log_dump(p, 8, &d2) && d2.first_index == 100 && d2.count == 50);
    uint8_t on = 0;
    TST_EQ(proto_enc_cmd_exc_enable(p, 1), 1);
    TST_ASSERT(proto_dec_cmd_exc_enable(p, 1, &on) && on == 1);
    uint32_t magic = 0;
    proto_enc_cmd_log_erase(p, REMS_ERASE_MAGIC);
    TST_ASSERT(memcmp(p, "SARE", 4) == 0); /* 53 41 52 45 */
    TST_ASSERT(proto_dec_cmd_log_erase(p, 4, &magic) && magic == REMS_ERASE_MAGIC);
    /* every command id has a length, others do not */
    const uint8_t cmds[] = {0x80, 0x81, 0x82, 0x83, 0x84, 0x85, 0x86, 0x87, 0x88, 0x89, 0x8A, 0x8B};
    for (unsigned i = 0; i < sizeof cmds; i++) {
        TST_ASSERT(proto_cmd_len(cmds[i]) >= 0);
    }
    TST_EQ(proto_cmd_len(0x8C), -1);
    TST_EQ(proto_cmd_len(REMS_MSG_TLM), -1);
    /* INFO build string: 16 chars exactly, no terminator on the wire */
    proto_info_t in, out;
    memset(&in, 0, sizeof in);
    memcpy(in.build, "0123456789abcdef", 16);
    proto_enc_info(p, &in);
    TST_ASSERT(proto_dec_info(p, REMS_INFO_PAYLOAD_LEN, &out));
    TST_EQ(strlen(out.build), 16);
    /* CONFIG name of 8 chars round trips */
    rems_chcfg_t cc, cd;
    memset(&cc, 0, sizeof cc);
    memcpy(cc.name, "ABCDEFGH", 8);
    memcpy(cc.unit, "degC", 4);
    uint8_t cp[REMS_CONFIG_PAYLOAD_LEN];
    uint8_t ch = 0;
    proto_enc_config(cp, 3, &cc);
    TST_ASSERT(proto_dec_config(cp, sizeof cp, &ch, &cd));
    TST_ASSERT(strcmp(cd.name, "ABCDEFGH") == 0 && strcmp(cd.unit, "degC") == 0 && ch == 3);
}

static void test_log_data_limits(void)
{
    uint8_t p[REMS_MAX_PAYLOAD];
    uint8_t recs[8 * REMS_LOG_REC_LEN];
    memset(recs, 0xFF, sizeof recs);
    TST_EQ(proto_enc_log_data(p, 5, recs, 7), 5 + 7 * 32);
    TST_EQ(proto_enc_log_data(p, 5, recs, 8), 0);
    TST_EQ(proto_enc_log_data(p, 5, recs, 0), 5);
    TST_ASSERT(proto_len_ok(REMS_MSG_LOG_DATA, p, 5));
}

int main(void)
{
    TST_RUN(test_golden_vectors);
    TST_RUN(test_put_get);
    TST_RUN(test_command_codecs);
    TST_RUN(test_log_data_limits);
    return TST_DONE();
}
