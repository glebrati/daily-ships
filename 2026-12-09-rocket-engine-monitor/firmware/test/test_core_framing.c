/* test_core_framing.c : CRC-16, COBS (one shot and streaming) and the packet
 * receiver: check value, golden COBS vector with a 254 byte run, seeded
 * fuzz round trips, garbage, overlong and truncated frames, resync. */
#include <stdint.h>
#include <string.h>

#include "cobs.h"
#include "crc16.h"
#include "icd_vectors.h"
#include "proto.h"
#include "tst.h"

/* xorshift32, fixed seed: reproducible fuzz */
static uint32_t rng_state = 0x2026C0DEu;
static uint32_t rng(void)
{
    uint32_t x = rng_state;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    rng_state = x;
    return x;
}

static const icdv_t *vec(const char *name)
{
    for (unsigned i = 0; i < ICDV_COUNT; i++) {
        if (strcmp(icdv_all[i].name, name) == 0) {
            return &icdv_all[i];
        }
    }
    return NULL;
}

static void test_crc_check_value(void)
{
    TST_EQ(crc16_ccitt((const uint8_t *)"123456789", 9), 0x29B1);
    TST_EQ(crc16_ccitt((const uint8_t *)icdv_crc_input, strlen(icdv_crc_input)), ICDV_CRC_CHECK);
    TST_EQ(crc16_ccitt(NULL, 0), 0xFFFF);
    /* incremental == one shot */
    const uint8_t *s = (const uint8_t *)"123456789";
    uint16_t c = crc16_ccitt_update(CRC16_CCITT_INIT, s, 4);
    c = crc16_ccitt_update(c, s + 4, 5);
    TST_EQ(c, 0x29B1);
    /* a single flipped bit always changes the CRC */
    uint8_t buf[64];
    for (unsigned i = 0; i < sizeof buf; i++) {
        buf[i] = (uint8_t)rng();
    }
    uint16_t ref = crc16_ccitt(buf, sizeof buf);
    int changed = 0;
    for (unsigned bit = 0; bit < sizeof buf * 8u; bit++) {
        buf[bit / 8u] ^= (uint8_t)(1u << (bit % 8u));
        changed += crc16_ccitt(buf, sizeof buf) != ref;
        buf[bit / 8u] ^= (uint8_t)(1u << (bit % 8u));
    }
    TST_EQ(changed, (int)(sizeof buf * 8u));
}

static void test_cobs_known(void)
{
    uint8_t out[300];
    uint8_t dec[300];
    /* classic examples */
    const uint8_t z1[] = {0x00};
    TST_EQ(cobs_encode(z1, 1, out, sizeof out), 2);
    TST_EQ(out[0], 0x01);
    TST_EQ(out[1], 0x01);
    const uint8_t a[] = {0x11, 0x22, 0x00, 0x33};
    TST_EQ(cobs_encode(a, 4, out, sizeof out), 5);
    const uint8_t a_enc[] = {0x03, 0x11, 0x22, 0x02, 0x33};
    TST_ASSERT(memcmp(out, a_enc, 5) == 0);
    TST_EQ(cobs_decode(a_enc, 5, dec, sizeof dec), 4);
    TST_ASSERT(memcmp(dec, a, 4) == 0);
    /* empty input */
    TST_EQ(cobs_encode(a, 0, out, sizeof out), 1);
    TST_EQ(out[0], 0x01);
    TST_EQ(cobs_decode(out, 1, dec, sizeof dec), 0);
    /* 254 non zero bytes: FF <254> 01, like tools/icd_ref.py */
    uint8_t run[254];
    for (unsigned i = 0; i < sizeof run; i++) {
        run[i] = (uint8_t)(i + 1u);
    }
    TST_EQ(cobs_encode(run, 254, out, sizeof out), 256);
    TST_EQ(out[0], 0xFF);
    TST_EQ(out[255], 0x01);
    TST_EQ(cobs_decode(out, 256, dec, sizeof dec), 254);
    TST_ASSERT(memcmp(dec, run, 254) == 0);
    /* the short form (no trailing 01) is accepted too */
    TST_EQ(cobs_decode(out, 255, dec, sizeof dec), 254);
    /* capacity checks */
    TST_EQ(cobs_encode(run, 254, out, 255), 0);
    TST_EQ(cobs_decode(out, 256, dec, 253), COBS_ERROR);
    /* malformed: zero inside, code past the end */
    const uint8_t bad1[] = {0x03, 0x11, 0x00};
    TST_EQ(cobs_decode(bad1, 3, dec, sizeof dec), COBS_ERROR);
    const uint8_t bad2[] = {0x05, 0x11, 0x22};
    TST_EQ(cobs_decode(bad2, 3, dec, sizeof dec), COBS_ERROR);
}

static void test_cobs_long_run_vector(void)
{
    const icdv_t *v = vec("cobs_long_run");
    TST_ASSERT(v != NULL);
    if (v == NULL) {
        return;
    }
    /* frame built from the payload equals the golden wire bytes */
    uint8_t wire[REMS_MAX_WIRE];
    size_t w = proto_build_frame(wire, sizeof wire, v->msg_id, v->seq, v->t_ms, v->payload,
                                 v->payload_len);
    TST_EQ(w, v->wire_len);
    TST_ASSERT(w == v->wire_len && memcmp(wire, v->wire, w) == 0);
    /* one shot decode of the wire (without delimiter) gives the packet */
    uint8_t pkt[REMS_MAX_PACKET];
    size_t n = cobs_decode(v->wire, v->wire_len - 1u, pkt, sizeof pkt);
    TST_EQ(n, REMS_HDR_LEN + v->payload_len + REMS_CRC_LEN);
    TST_ASSERT(memcmp(&pkt[REMS_HDR_LEN], v->payload, v->payload_len) == 0);
    /* streaming receiver accepts it (unknown id 0x3F, any length) */
    proto_rx_t rx;
    proto_rx_init(&rx);
    proto_pkt_t p;
    int got = 0;
    for (unsigned i = 0; i < v->wire_len; i++) {
        if (proto_rx_byte(&rx, v->wire[i], &p)) {
            got++;
            TST_EQ(p.msg_id, 0x3F);
            TST_EQ(p.seq, v->seq);
            TST_EQ(p.t_ms, v->t_ms);
            TST_EQ(p.len, v->payload_len);
            TST_ASSERT(memcmp(p.payload, v->payload, p.len) == 0);
        }
    }
    TST_EQ(got, 1);
    TST_EQ(rx.rx_errors, 0);
}

static void test_cobs_fuzz_roundtrip(void)
{
    static uint8_t in[600], enc[COBS_ENC_MAX(600u)], dec[600], sbuf[600];
    int ok = 0;
    for (int iter = 0; iter < 3000; iter++) {
        size_t len = rng() % 600u;
        unsigned zero_pct = rng() % 4u == 0u ? 0u : (rng() % 60u);
        for (size_t i = 0; i < len; i++) {
            in[i] = (rng() % 100u < zero_pct) ? 0u : (uint8_t)(1u + rng() % 255u);
        }
        size_t e = cobs_encode(in, len, enc, sizeof enc);
        int good = e >= 1u && e <= COBS_ENC_MAX(len) && memchr(enc, 0, e) == NULL;
        size_t d = cobs_decode(enc, e, dec, sizeof dec);
        good = good && d == len && memcmp(dec, in, len) == 0;
        /* streaming decoder sees the same frame */
        cobs_stream_t s;
        cobs_stream_init(&s, sbuf, sizeof sbuf);
        int frames = 0;
        for (size_t i = 0; i < e; i++) {
            frames += cobs_stream_push(&s, enc[i]) != COBS_STREAM_NONE;
        }
        cobs_stream_result_t r = cobs_stream_push(&s, 0);
        good = good && frames == 0 && r == COBS_STREAM_FRAME && s.len == len &&
               memcmp(s.buf, in, len) == 0;
        ok += good;
    }
    TST_EQ(ok, 3000);
}

static void test_stream_garbage_and_resync(void)
{
    uint8_t buf[REMS_MAX_PACKET];
    cobs_stream_t s;
    cobs_stream_init(&s, buf, sizeof buf);
    /* idle delimiters produce nothing */
    TST_EQ(cobs_stream_push(&s, 0), COBS_STREAM_NONE);
    TST_EQ(cobs_stream_push(&s, 0), COBS_STREAM_NONE);
    /* truncated block: code 5 but only 2 bytes before the delimiter */
    cobs_stream_push(&s, 5);
    cobs_stream_push(&s, 0x11);
    cobs_stream_push(&s, 0x22);
    TST_EQ(cobs_stream_push(&s, 0), COBS_STREAM_BAD);
    /* overlong frame: more than REMS_MAX_PACKET decoded bytes */
    for (unsigned i = 0; i < 400u; i++) {
        TST_EQ(cobs_stream_push(&s, (uint8_t)(i % 254u == 0u ? 0xFF : 0x5A)), COBS_STREAM_NONE);
    }
    TST_EQ(cobs_stream_push(&s, 0), COBS_STREAM_BAD);
    /* next good frame after the bad one decodes */
    const uint8_t good[] = {0x03, 0x11, 0x22, 0x02, 0x33};
    for (unsigned i = 0; i < sizeof good; i++) {
        TST_EQ(cobs_stream_push(&s, good[i]), COBS_STREAM_NONE);
    }
    TST_EQ(cobs_stream_push(&s, 0), COBS_STREAM_FRAME);
    TST_EQ(s.len, 4);
    TST_EQ(s.buf[2], 0x00);
    TST_EQ(s.buf[3], 0x33);
}

/* Build a wire frame with a payload of any length (bypassing the builder
 * length rules) and an optional CRC corruption. */
static size_t raw_frame(uint8_t *wire, uint8_t id, const uint8_t *pl, size_t n, uint16_t crc_xor)
{
    uint8_t pkt[REMS_MAX_PACKET + 8];
    pkt[0] = id;
    pkt[1] = 0;
    rems_put_u16le(&pkt[2], 77);
    rems_put_u32le(&pkt[4], 1234);
    memcpy(&pkt[8], pl, n);
    rems_put_u16le(&pkt[8 + n], (uint16_t)(crc16_ccitt(pkt, 8 + n) ^ crc_xor));
    size_t w = cobs_encode(pkt, 10 + n, wire, REMS_MAX_WIRE + 8);
    wire[w] = 0;
    return w + 1;
}

static int feed(proto_rx_t *rx, const uint8_t *w, size_t n, proto_pkt_t *last)
{
    int got = 0;
    for (size_t i = 0; i < n; i++) {
        got += proto_rx_byte(rx, w[i], last);
    }
    return got;
}

static void test_parser_rejects(void)
{
    proto_rx_t rx;
    proto_rx_init(&rx);
    proto_pkt_t p;
    uint8_t wire[REMS_MAX_WIRE + 16];
    uint8_t pl[300];
    memset(pl, 0xA5, sizeof pl);

    /* good command: SET_MODE with 1 byte */
    size_t w = raw_frame(wire, REMS_CMD_SET_MODE, pl, 1, 0);
    TST_EQ(feed(&rx, wire, w, &p), 1);
    TST_EQ(p.msg_id, REMS_CMD_SET_MODE);
    TST_EQ(p.seq, 77);
    TST_EQ(p.t_ms, 1234);
    TST_EQ(rx.rx_errors, 0);

    /* bad CRC */
    w = raw_frame(wire, REMS_CMD_SET_MODE, pl, 1, 0x0100);
    TST_EQ(feed(&rx, wire, w, &p), 0);
    TST_EQ(rx.err_crc, 1);
    /* a single flipped wire byte (non zero, non code) */
    w = raw_frame(wire, REMS_CMD_PING, pl, 0, 0);
    wire[3] ^= 0x40; /* a data byte (0x4D, low byte of seq) */
    TST_EQ(feed(&rx, wire, w, &p), 0);
    TST_EQ(rx.err_crc, 2);

    /* bad length per id, correct CRC: the packet is intact, so it is
     * delivered flagged (the app answers ACK BAD_LEN or UNKNOWN) and is not
     * a receive error (rems_icd.h, ICD section 2) */
    uint32_t err0 = rx.rx_errors;
    w = raw_frame(wire, REMS_CMD_SET_MODE, pl, 2, 0);
    TST_EQ(feed(&rx, wire, w, &p), 1);
    TST_EQ(p.msg_id, REMS_CMD_SET_MODE);
    TST_EQ(p.len, 2);
    TST_ASSERT(!p.len_ok);
    w = raw_frame(wire, REMS_CMD_SET_MODE, pl, 0, 0);
    TST_EQ(feed(&rx, wire, w, &p), 1);
    TST_ASSERT(!p.len_ok);
    w = raw_frame(wire, REMS_CMD_PING, pl, 1, 0);
    TST_EQ(feed(&rx, wire, w, &p), 1);
    TST_ASSERT(!p.len_ok);
    w = raw_frame(wire, REMS_CMD_SET_LIMITS, pl, 16, 0);
    TST_EQ(feed(&rx, wire, w, &p), 1);
    TST_ASSERT(!p.len_ok);
    w = raw_frame(wire, REMS_MSG_TLM, pl, REMS_TLM_PAYLOAD_LEN - 1u, 0);
    TST_EQ(feed(&rx, wire, w, &p), 1);
    TST_ASSERT(!p.len_ok);
    pl[4] = 2; /* LOG_DATA count byte says 2, body holds 1 record */
    w = raw_frame(wire, REMS_MSG_LOG_DATA, pl, 5 + 32, 0);
    TST_EQ(feed(&rx, wire, w, &p), 1);
    TST_ASSERT(!p.len_ok);
    TST_EQ(rx.len_mismatch, 6);
    TST_EQ(rx.rx_errors, err0);
    TST_EQ(proto_parse_packet(rx.cobs.buf, rx.cobs.len, &p), PROTO_E_LEN);
    /* the same command with the right length */
    w = raw_frame(wire, REMS_CMD_SET_MODE, pl, 1, 0);
    TST_EQ(feed(&rx, wire, w, &p), 1);
    TST_EQ(p.msg_id, REMS_CMD_SET_MODE);
    TST_ASSERT(p.len_ok);
    /* LOG_DATA consistent: accepted */
    pl[4] = 1;
    w = raw_frame(wire, REMS_MSG_LOG_DATA, pl, 5 + 32, 0);
    TST_EQ(feed(&rx, wire, w, &p), 1);
    TST_ASSERT(p.len_ok);
    /* payload above 256 bytes is rejected even for an unknown id */
    w = raw_frame(wire, 0x3E, pl, 257, 0);
    TST_EQ(feed(&rx, wire, w, &p), 0);

    /* short packet: header only, no CRC */
    uint8_t shortp[] = {0x80, 0, 1, 0, 0, 0, 0};
    uint8_t enc[16];
    size_t e = cobs_encode(shortp, sizeof shortp, enc, sizeof enc);
    enc[e++] = 0;
    TST_EQ(feed(&rx, enc, e, &p), 0);
    TST_EQ(rx.err_short, 1);

    /* Garbage with no delimiter merges with the next frame, which is
     * therefore lost (counted); the receiver is in sync again after that
     * frame's 0x00 and the following frame is received. */
    uint32_t before_ok = rx.rx_ok;
    uint32_t before_err = rx.rx_errors;
    uint8_t junk[500];
    for (unsigned i = 0; i < sizeof junk; i++) {
        junk[i] = (uint8_t)(1u + rng() % 255u);
    }
    TST_EQ(feed(&rx, junk, sizeof junk, &p), 0);
    w = raw_frame(wire, REMS_CMD_GET_INFO, pl, 0, 0);
    TST_EQ(feed(&rx, wire, w, &p), 0);
    TST_EQ(rx.rx_errors, before_err + 1u);
    TST_EQ(feed(&rx, wire, w, &p), 1);
    TST_EQ(p.msg_id, REMS_CMD_GET_INFO);
    TST_EQ(rx.rx_ok, before_ok + 1u);
    /* short garbage then a delimiter (line noise): next frame is clean */
    const uint8_t noise[] = {0x13, 0x37, 0x42, 0x00};
    TST_EQ(feed(&rx, noise, sizeof noise, &p), 0);
    TST_EQ(feed(&rx, wire, w, &p), 1);
    /* every rejection was counted exactly once */
    TST_EQ(rx.rx_errors, rx.err_cobs + rx.err_short + rx.err_crc);
    TST_ASSERT(rx.err_cobs >= 2u); /* oversize unknown id + junk frame */
}

static void test_receiver_fuzz(void)
{
    /* Random streams with a valid frame every so often: every valid frame
     * must come out, nothing may crash (ASan/UBSan), counts must add up. */
    proto_rx_t rx;
    proto_rx_init(&rx);
    proto_pkt_t p;
    uint8_t wire[REMS_MAX_WIRE + 16];
    uint8_t pl[8] = {0};
    int sent = 0, got = 0;
    for (int iter = 0; iter < 2000; iter++) {
        unsigned junk = rng() % 64u;
        for (unsigned i = 0; i < junk; i++) {
            uint8_t b = (uint8_t)rng();
            got += proto_rx_byte(&rx, b, &p) && p.msg_id == REMS_CMD_RUN_BIT && p.seq == 77;
        }
        proto_rx_byte(&rx, 0, &p); /* sender always starts with a delimiter */
        size_t w = raw_frame(wire, REMS_CMD_RUN_BIT, pl, 0, 0);
        sent++;
        got += feed(&rx, wire, w, &p) == 1 && p.msg_id == REMS_CMD_RUN_BIT;
    }
    TST_EQ(got, sent);
    TST_EQ(rx.rx_errors, rx.err_cobs + rx.err_short + rx.err_crc);
}

static void test_builder_limits(void)
{
    uint8_t wire[REMS_MAX_WIRE];
    uint8_t pl[REMS_MAX_PAYLOAD + 1];
    memset(pl, 0, sizeof pl); /* all zeros: worst case is fine too */
    TST_ASSERT(proto_build_frame(wire, sizeof wire, 0x3F, 1, 2, pl, REMS_MAX_PAYLOAD) > 0u);
    TST_EQ(proto_build_frame(wire, sizeof wire, 0x3F, 1, 2, pl, REMS_MAX_PAYLOAD + 1u), 0);
    memset(pl, 0x55, sizeof pl); /* no zeros: COBS worst case */
    size_t w = proto_build_frame(wire, sizeof wire, 0x3F, 0x5555, 0x55555555u, pl, REMS_MAX_PAYLOAD);
    TST_ASSERT(w > 0u && w <= REMS_MAX_WIRE);
    TST_EQ(proto_build_frame(wire, 20, 0x3F, 1, 2, pl, 100), 0);
}

int main(void)
{
    TST_RUN(test_crc_check_value);
    TST_RUN(test_cobs_known);
    TST_RUN(test_cobs_long_run_vector);
    TST_RUN(test_cobs_fuzz_roundtrip);
    TST_RUN(test_stream_garbage_and_resync);
    TST_RUN(test_parser_rejects);
    TST_RUN(test_receiver_fuzz);
    TST_RUN(test_builder_limits);
    return TST_DONE();
}
