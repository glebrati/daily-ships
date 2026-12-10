/* logger.c : NOR flash logger, see logger.h. */
#include "logger.h"

#include <math.h>
#include <string.h>

#include "crc16.h"
#include "proto.h"

/* ------------------------------------------------- record pack/unpack */
int16_t log_scale_i16(float x, float scale)
{
    if (isnan(x)) {
        return INT16_MIN;
    }
    float v = x * scale;
    if (v >= 32767.0f) {
        return 32767;
    }
    if (v <= -32767.0f) {
        return -32767;
    }
    v = (v >= 0.0f) ? (v + 0.5f) : (v - 0.5f);
    return (int16_t)v;
}

uint16_t log_scale_u16(float x, float scale)
{
    if (isnan(x)) {
        return 0xFFFFu;
    }
    float v = x * scale;
    if (v <= 0.0f) {
        return 0u;
    }
    if (v >= 65534.0f) {
        return 0xFFFEu;
    }
    return (uint16_t)(v + 0.5f);
}

void log_rec_pack(const log_rec_t *r, uint8_t out[REMS_LOG_REC_LEN])
{
    rems_put_u32le(&out[0], r->t_ms);
    rems_put_u16le(&out[4], r->session);
    rems_put_u8(&out[6], r->mode);
    rems_put_u8(&out[7], r->master);
    rems_put_u32le(&out[8], r->fault_mask);
    rems_put_i16le(&out[12], log_scale_i16(r->tc1, 10.0f));
    rems_put_i16le(&out[14], log_scale_i16(r->tc2, 10.0f));
    for (unsigned i = 0; i < 4u; i++) {
        rems_put_i16le(&out[16u + 2u * i], log_scale_i16(r->ain[i], 10.0f));
    }
    rems_put_u16le(&out[24], log_scale_u16(r->vbus, 1000.0f));
    rems_put_i16le(&out[26], log_scale_i16(r->ibus, 1000.0f));
    rems_put_i16le(&out[28], log_scale_i16(r->cj1, 10.0f));
    rems_put_u16le(&out[30], crc16_ccitt(out, 30u));
}

bool log_rec_is_erased(const uint8_t in[REMS_LOG_REC_LEN])
{
    for (unsigned i = 0; i < REMS_LOG_REC_LEN; i++) {
        if (in[i] != 0xFFu) {
            return false;
        }
    }
    return true;
}

static float unscale_i16(int16_t v, float scale)
{
    return (v == INT16_MIN) ? NAN : (float)v / scale;
}

log_rec_status_t log_rec_unpack(const uint8_t in[REMS_LOG_REC_LEN], log_rec_t *r)
{
    if (log_rec_is_erased(in)) {
        memset(r, 0, sizeof *r);
        r->tc1 = r->tc2 = r->vbus = r->ibus = r->cj1 = NAN;
        r->ain[0] = r->ain[1] = r->ain[2] = r->ain[3] = NAN;
        return LOG_REC_ERASED;
    }
    r->t_ms = rems_get_u32le(&in[0]);
    r->session = rems_get_u16le(&in[4]);
    r->mode = rems_get_u8(&in[6]);
    r->master = rems_get_u8(&in[7]);
    r->fault_mask = rems_get_u32le(&in[8]);
    r->tc1 = unscale_i16(rems_get_i16le(&in[12]), 10.0f);
    r->tc2 = unscale_i16(rems_get_i16le(&in[14]), 10.0f);
    for (unsigned i = 0; i < 4u; i++) {
        r->ain[i] = unscale_i16(rems_get_i16le(&in[16u + 2u * i]), 10.0f);
    }
    uint16_t vb = rems_get_u16le(&in[24]);
    r->vbus = (vb == 0xFFFFu) ? NAN : (float)vb / 1000.0f;
    r->ibus = unscale_i16(rems_get_i16le(&in[26]), 1000.0f);
    r->cj1 = unscale_i16(rems_get_i16le(&in[28]), 10.0f);
    bool ok = crc16_ccitt(in, 30u) == rems_get_u16le(&in[30]);
    return ok ? LOG_REC_OK : LOG_REC_BAD_CRC;
}

/* --------------------------------------------------------- helpers */
static uint32_t rec_addr(uint32_t idx) { return LOG_BASE_ADDR + idx * REMS_LOG_REC_LEN; }
static uint32_t sector_of(uint32_t idx) { return idx - (idx % LOG_RECS_PER_SECTOR); }

static bool read_is_erased(const flash_ops_t *fl, uint32_t idx, bool *err)
{
    uint8_t rec[REMS_LOG_REC_LEN];
    if (fl->read(fl->ctx, rec_addr(idx), rec, sizeof rec) != 0) {
        *err = true;
        return false;
    }
    return log_rec_is_erased(rec);
}

/* ------------------------------------------------------------ init */
int log_init(logger_t *lg, const flash_ops_t *fl)
{
    memset(lg, 0, sizeof *lg);
    lg->fl = fl;
    bool err = false;
    uint32_t lo = 0;
    uint32_t hi = LOG_CAPACITY;
    while (lo < hi) {
        uint32_t mid = lo + (hi - lo) / 2u;
        bool erased = read_is_erased(fl, mid, &err);
        if (err) {
            lg->halted = true;
            lg->flash_error = true;
            return -1;
        }
        if (erased) {
            hi = mid;
        } else {
            lo = mid + 1u;
        }
    }
    lg->wp = lo;
    if (lg->wp >= LOG_CAPACITY) {
        lg->wp = LOG_CAPACITY;
        lg->erased_end = LOG_CAPACITY;
        lg->full = true;
        return 0;
    }
    /* The binary search assumes a written prefix. Check that the rest of
     * the current sector really is erased; remember which records are. */
    uint32_t base = sector_of(lg->wp);
    uint32_t end = base + LOG_RECS_PER_SECTOR;
    bool clean = true;
    uint32_t erased_bits[LOG_RECS_PER_SECTOR / 32u] = {0};
    uint8_t buf[FLASH_PAGE_SIZE];
    for (uint32_t idx = lg->wp; idx < end;) {
        uint32_t page_end = idx - (idx % LOG_RECS_PER_PAGE) + LOG_RECS_PER_PAGE;
        uint32_t n = page_end - idx;
        if (fl->read(fl->ctx, rec_addr(idx), buf, n * REMS_LOG_REC_LEN) != 0) {
            lg->halted = true;
            lg->flash_error = true;
            return -1;
        }
        for (uint32_t k = 0; k < n; k++) {
            uint32_t rel = idx + k - base;
            if (log_rec_is_erased(&buf[k * REMS_LOG_REC_LEN])) {
                erased_bits[rel / 32u] |= 1uL << (rel % 32u);
            } else {
                clean = false;
            }
        }
        idx = page_end;
    }
    if (clean) {
        lg->erased_end = end;
        return 0;
    }
    /* Interrupted program or erase: void the erased records of this sector
     * (program them to 0x00, always legal on erased cells) so the prefix
     * stays solid for the next boot, and resume at the next sector, which
     * is erased before use. */
    memcpy(lg->void_bits, erased_bits, sizeof erased_bits);
    lg->void_base = base;
    lg->wp = end;
    lg->erased_end = end;
    if (lg->wp >= LOG_CAPACITY) {
        lg->full = true;
    }
    return 0;
}

/* ------------------------------------------------------------ push */
bool log_push(logger_t *lg, const uint8_t rec[REMS_LOG_REC_LEN])
{
    if (lg->fl == NULL || lg->full || lg->erase_all || lg->halted ||
        lg->r_count >= LOG_RING_LEN) {
        lg->dropped++;
        return false;
    }
    uint16_t slot = (uint16_t)((lg->r_head + lg->r_count) % LOG_RING_LEN);
    memcpy(lg->ring[slot], rec, REMS_LOG_REC_LEN);
    lg->r_count++;
    if (lg->r_count > lg->max_ring) {
        lg->max_ring = lg->r_count;
    }
    return true;
}

bool log_push_rec(logger_t *lg, const log_rec_t *r)
{
    uint8_t rec[REMS_LOG_REC_LEN];
    log_rec_pack(r, rec);
    return log_push(lg, rec);
}

void log_flush(logger_t *lg)
{
    if (lg->r_count > 0u) {
        lg->flush_req = true;
    }
}

/* ------------------------------------------------------------ step */
static void complete_op(logger_t *lg)
{
    const flash_ops_t *fl = lg->fl;
    switch (lg->op) {
    case LOG_OP_PROGRAM: {
        uint8_t back[FLASH_PAGE_SIZE];
        size_t n = (size_t)lg->prog_n * REMS_LOG_REC_LEN;
        lg->programs++;
        if (fl->read(fl->ctx, rec_addr(lg->prog_index), back, n) != 0 ||
            memcmp(back, lg->page, n) != 0) {
            lg->verify_errors++;
            lg->flash_error = true;
        }
        break;
    }
    case LOG_OP_ERASE:
        lg->erases++;
        lg->erased_end += LOG_RECS_PER_SECTOR;
        break;
    case LOG_OP_ERASE_ALL:
        lg->erases++;
        break;
    case LOG_OP_VOID:
    default:
        break;
    }
    lg->op = LOG_OP_NONE;
}

static void issue_program(logger_t *lg, uint32_t n)
{
    for (uint32_t i = 0; i < n; i++) {
        memcpy(&lg->page[i * REMS_LOG_REC_LEN], lg->ring[lg->r_head], REMS_LOG_REC_LEN);
        lg->r_head = (uint16_t)((lg->r_head + 1u) % LOG_RING_LEN);
        lg->r_count--;
    }
    lg->prog_index = lg->wp;
    lg->prog_n = (uint16_t)n;
    if (lg->fl->program_start(lg->fl->ctx, rec_addr(lg->wp), lg->page,
                              (size_t)n * REMS_LOG_REC_LEN) != 0) {
        lg->flash_error = true;
        lg->dropped += n;
    } else {
        lg->op = LOG_OP_PROGRAM;
    }
    /* Advance even on error: the area may be partly programmed. */
    lg->wp += n;
    if (lg->wp >= LOG_CAPACITY) {
        lg->wp = LOG_CAPACITY;
        lg->full = true;
    }
}

static bool issue_erase(logger_t *lg, uint32_t first_rec, uint8_t op)
{
    if (lg->fl->erase_start(lg->fl->ctx, rec_addr(first_rec)) != 0) {
        lg->flash_error = true;
        lg->halted = true;
        return false;
    }
    lg->op = op;
    return true;
}

static bool void_next(logger_t *lg)
{
    static const uint8_t zeros[REMS_LOG_REC_LEN] = {0};
    for (unsigned w = 0; w < LOG_RECS_PER_SECTOR / 32u; w++) {
        if (lg->void_bits[w] == 0u) {
            continue;
        }
        unsigned b = 0;
        while ((lg->void_bits[w] & (1uL << b)) == 0u) {
            b++;
        }
        lg->void_bits[w] &= ~(uint32_t)(1uL << b);
        uint32_t idx = lg->void_base + w * 32u + b;
        if (lg->fl->program_start(lg->fl->ctx, rec_addr(idx), zeros, sizeof zeros) != 0) {
            lg->flash_error = true;
        } else {
            lg->op = LOG_OP_VOID;
        }
        return true;
    }
    return false;
}

static void erase_all_next(logger_t *lg)
{
    if (lg->ea_next > 0u) {
        lg->ea_next--;
        if (!issue_erase(lg, lg->ea_next * LOG_RECS_PER_SECTOR, LOG_OP_ERASE_ALL)) {
            lg->erase_all = false;
            lg->erase_done = true;
        }
        return;
    }
    uint32_t top = lg->ea_total * LOG_RECS_PER_SECTOR;
    if (lg->erased_end < top) {
        lg->erased_end = top;
    }
    lg->wp = 0;
    lg->erase_all = false;
    lg->erase_done = true;
    lg->full = false;
    lg->halted = false;
    lg->flash_error = false;
    memset(lg->void_bits, 0, sizeof lg->void_bits);
}

void log_step(logger_t *lg)
{
    const flash_ops_t *fl = lg->fl;
    if (fl == NULL) {
        return;
    }
    if (fl->busy(fl->ctx)) {
        return;
    }
    if (lg->op != LOG_OP_NONE) {
        complete_op(lg);
    }
    if (lg->erase_all) {
        erase_all_next(lg);
        return;
    }
    if (lg->halted) {
        lg->dropped += lg->r_count;
        lg->r_count = 0;
        return;
    }
    if (void_next(lg)) {
        return;
    }
    if (lg->full) {
        lg->dropped += lg->r_count;
        lg->r_count = 0;
        lg->flush_req = false;
        return;
    }
    if (lg->r_count > 0u && lg->wp < lg->erased_end) {
        uint32_t room = LOG_RECS_PER_PAGE - (lg->wp % LOG_RECS_PER_PAGE);
        if (lg->r_count >= room || lg->flush_req) {
            issue_program(lg, (lg->r_count < room) ? lg->r_count : room);
            return;
        }
    }
    if (lg->r_count == 0u) {
        lg->flush_req = false;
    }
    /* Keep the current sector erased, and the next one too once the
     * current one is half full. */
    uint32_t want = sector_of(lg->wp) + LOG_RECS_PER_SECTOR;
    if ((lg->wp % LOG_RECS_PER_SECTOR) >= LOG_PRE_ERASE_AT) {
        want += LOG_RECS_PER_SECTOR;
    }
    if (want > LOG_CAPACITY) {
        want = LOG_CAPACITY;
    }
    if (lg->erased_end < want) {
        if (lg->r_count > 0u && lg->wp >= lg->erased_end) {
            lg->erase_stalls++;
        }
        (void)issue_erase(lg, lg->erased_end, LOG_OP_ERASE);
    }
}

/* ------------------------------------------------------- erase all */
int log_erase_all_start(logger_t *lg)
{
    if (lg->erase_all || lg->fl == NULL) {
        return -1;
    }
    lg->dropped += lg->r_count;
    lg->r_count = 0;
    lg->r_head = 0;
    lg->flush_req = false;
    lg->ea_total = (lg->wp == 0u) ? 0u : ((lg->wp - 1u) / LOG_RECS_PER_SECTOR + 1u);
    lg->ea_next = lg->ea_total;
    lg->erase_all = true;
    lg->erase_done = false;
    return 0;
}

bool log_erase_all_busy(const logger_t *lg) { return lg->erase_all; }

bool log_take_erase_done(logger_t *lg)
{
    bool d = lg->erase_done;
    lg->erase_done = false;
    return d;
}

/* ------------------------------------------------------------ read */
int log_read(logger_t *lg, uint32_t index, uint8_t n, uint8_t *out)
{
    const flash_ops_t *fl = lg->fl;
    if (fl == NULL || index >= LOG_CAPACITY || n == 0u) {
        return -1;
    }
    if (lg->erase_all || fl->busy(fl->ctx)) {
        return 0;
    }
    if ((uint32_t)n > LOG_CAPACITY - index) {
        n = (uint8_t)(LOG_CAPACITY - index);
    }
    if (fl->read(fl->ctx, rec_addr(index), out, (size_t)n * REMS_LOG_REC_LEN) != 0) {
        return -1;
    }
    return (int)n;
}

uint32_t log_count(const logger_t *lg) { return lg->wp; }

uint16_t log_fill_permille(const logger_t *lg)
{
    return (uint16_t)((lg->wp * 1000u) / LOG_CAPACITY);
}

bool log_idle(const logger_t *lg)
{
    return lg->r_count == 0u && lg->op == LOG_OP_NONE && !lg->erase_all;
}
