/* cobs.h : Consistent Overhead Byte Stuffing (Cheshire and Baker, 1999).
 *
 * The encoder is byte for byte identical to tools/icd_ref.py cobs_encode():
 * a block that reaches 254 data bytes is closed with code 0xFF and a new
 * block is opened, even at the very end of the input (so 254 non zero bytes
 * encode to FF <254 bytes> 01). Decoders accept both forms.
 *
 * Encoded output never contains 0x00; the caller appends the 0x00 frame
 * delimiter. */
#ifndef REMS_COBS_H
#define REMS_COBS_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

/* Worst case encoded size of n input bytes, without the delimiter. */
#define COBS_ENC_MAX(n) ((n) + ((n) / 254u) + 1u)

/* Returned by cobs_decode() on malformed input or lack of space. */
#define COBS_ERROR ((size_t)-1)

/* Encode len bytes. Returns the encoded length (>= 1), or 0 if cap is
 * smaller than COBS_ENC_MAX(len). in and out must not overlap. */
size_t cobs_encode(const uint8_t *in, size_t len, uint8_t *out, size_t cap);

/* Decode one complete frame (delimiter already removed). Returns the
 * decoded length or COBS_ERROR (0x00 inside the frame, a code byte that
 * points past the end, or more than cap output bytes). */
size_t cobs_decode(const uint8_t *in, size_t len, uint8_t *out, size_t cap);

/* Streaming decoder: feed one byte at a time from an unreliable link.
 * * 0x00 always ends the current frame, so the decoder resynchronises on
 *   the next delimiter whatever garbage came before.
 * * Empty frames (consecutive 0x00) are ignored silently.
 * * A frame that would decode to more than cap bytes is marked bad and its
 *   remaining bytes are discarded up to the next 0x00.
 * * A frame that ends inside a block (truncated) is bad. */
typedef enum {
    COBS_STREAM_NONE  = 0, /* byte consumed, no frame boundary            */
    COBS_STREAM_FRAME = 1, /* frame complete: buf[0..len) valid until the
                              next cobs_stream_push() call                 */
    COBS_STREAM_BAD   = 2, /* malformed or overlong frame dropped          */
} cobs_stream_result_t;

typedef struct {
    uint8_t *buf;
    size_t   cap;
    size_t   len;          /* decoded bytes in the current frame          */
    uint8_t  code;         /* code byte of the current block              */
    uint8_t  left;         /* data bytes still expected in this block     */
    bool     zero_pending; /* a finished block owes a 0x00 if more follows */
    bool     active;       /* at least one non zero byte since delimiter  */
    bool     bad;          /* frame already known bad, skip to delimiter  */
    bool     done;         /* last push returned FRAME                    */
} cobs_stream_t;

void cobs_stream_init(cobs_stream_t *s, uint8_t *buf, size_t cap);
cobs_stream_result_t cobs_stream_push(cobs_stream_t *s, uint8_t byte);

#endif
