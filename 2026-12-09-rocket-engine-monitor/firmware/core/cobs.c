/* cobs.c : COBS encoder, one shot decoder and streaming decoder. */
#include "cobs.h"

size_t cobs_encode(const uint8_t *in, size_t len, uint8_t *out, size_t cap)
{
    if (cap < COBS_ENC_MAX(len)) {
        return 0;
    }
    size_t  code_idx = 0;
    size_t  o = 1;
    uint8_t code = 1;
    for (size_t i = 0; i < len; i++) {
        if (in[i] == 0u) {
            out[code_idx] = code;
            code_idx = o++;
            code = 1;
        } else {
            out[o++] = in[i];
            code++;
            if (code == 0xFFu) {
                out[code_idx] = code;
                code_idx = o++;
                code = 1;
            }
        }
    }
    out[code_idx] = code;
    return o;
}

size_t cobs_decode(const uint8_t *in, size_t len, uint8_t *out, size_t cap)
{
    size_t i = 0;
    size_t o = 0;
    while (i < len) {
        uint8_t code = in[i++];
        if (code == 0u) {
            return COBS_ERROR;
        }
        size_t n = (size_t)code - 1u;
        if (n > len - i) {
            return COBS_ERROR;
        }
        if (n > cap - o) {
            return COBS_ERROR;
        }
        for (size_t k = 0; k < n; k++) {
            if (in[i + k] == 0u) {
                return COBS_ERROR;
            }
            out[o++] = in[i + k];
        }
        i += n;
        if (code < 0xFFu && i < len) {
            if (o >= cap) {
                return COBS_ERROR;
            }
            out[o++] = 0u;
        }
    }
    return o;
}

static void stream_reset(cobs_stream_t *s)
{
    s->code = 0;
    s->left = 0;
    s->zero_pending = false;
    s->active = false;
    s->bad = false;
}

void cobs_stream_init(cobs_stream_t *s, uint8_t *buf, size_t cap)
{
    s->buf = buf;
    s->cap = cap;
    s->len = 0;
    s->done = false;
    stream_reset(s);
}

static void stream_put(cobs_stream_t *s, uint8_t b)
{
    if (s->len >= s->cap) {
        s->bad = true;
        return;
    }
    s->buf[s->len++] = b;
}

cobs_stream_result_t cobs_stream_push(cobs_stream_t *s, uint8_t byte)
{
    if (s->done) {
        s->len = 0;
        s->done = false;
    }
    if (byte == 0u) {
        bool had_data = s->active;
        bool bad = s->bad || (s->left != 0u);
        stream_reset(s);
        if (!had_data) {
            return COBS_STREAM_NONE;
        }
        if (bad) {
            s->len = 0;
            return COBS_STREAM_BAD;
        }
        s->done = true;
        return COBS_STREAM_FRAME;
    }
    s->active = true;
    if (s->bad) {
        return COBS_STREAM_NONE;
    }
    if (s->left == 0u) {
        /* code byte: open a new block */
        if (s->zero_pending) {
            stream_put(s, 0u);
        }
        s->code = byte;
        s->left = (uint8_t)(byte - 1u);
        s->zero_pending = (s->left == 0u) && (byte < 0xFFu);
    } else {
        stream_put(s, byte);
        s->left--;
        if (s->left == 0u) {
            s->zero_pending = (s->code < 0xFFu);
        }
    }
    return COBS_STREAM_NONE;
}
