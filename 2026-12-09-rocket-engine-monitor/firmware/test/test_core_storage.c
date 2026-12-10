/* test_core_storage.c : configuration storage (defaults vs ICD section 5,
 * serialise round trip, A/B slot selection, corrupted slot fallback,
 * non blocking save) and the NOR logger (record pack/unpack and saturation,
 * page assembly, pre erase ordering, binary search pointer recovery,
 * unclean boot, LOG_FULL, erase all, dump reader, program verify).
 *
 * Fake flash: 16 MiB RAM with W25Q128JV semantics.
 *   * program can only clear bits (new = old & data), max 256 bytes, never
 *     across a page boundary;
 *   * program and erase make the chip busy for a simulated time
 *     (3 ms per page program, 400 ms per sector erase: datasheet maxima);
 *   * any read, program or erase while busy is a violation;
 *   * each sector has a provenance: ERASED (by an erase op in this run),
 *     CLEAN (declared erased by the test setup) or UNKNOWN. A program into
 *     an UNKNOWN sector, or onto bytes that are not 0xFF, is a violation:
 *     that is the "never program into a non erased sector" rule. */
#include <math.h>
#include <stdlib.h>
#include <string.h>

#include "config.h"
#include "crc16.h"
#include "icd_vectors.h"
#include "logger.h"
#include "tst.h"

/* ---------------------------------------------------------- fake flash */
#define FF_SIZE    (16u * 1024u * 1024u)
#define FF_SECTORS (FF_SIZE / FLASH_SECTOR_SIZE)
enum { SEC_UNKNOWN = 0, SEC_CLEAN, SEC_ERASED };

typedef struct {
    uint8_t *mem;
    uint8_t  sec[FF_SECTORS];
    uint32_t now_us, busy_until;
    uint32_t prog_us, erase_us;
    uint32_t violations;
    uint32_t reads, programs, erases, busy_polls;
    uint32_t op_log[4096]; /* erase addresses in order, programs as addr|1 */
    unsigned n_log;
    int      fail_program, corrupt_next_program, fail_read;
} fake_t;

static fake_t ff;

static bool ff_busy_now(void) { return (int32_t)(ff.busy_until - ff.now_us) > 0; }

static void ff_reset(void)
{
    if (ff.mem == NULL) {
        ff.mem = malloc(FF_SIZE);
    }
    memset(ff.mem, 0xFF, FF_SIZE);
    uint8_t *m = ff.mem;
    memset(&ff, 0, sizeof ff);
    ff.mem = m;
    ff.prog_us = 3000;
    ff.erase_us = 400000;
}

static void ff_mark(uint32_t addr, uint32_t len, uint8_t state)
{
    for (uint32_t s = addr / FLASH_SECTOR_SIZE; s <= (addr + len - 1u) / FLASH_SECTOR_SIZE; s++) {
        ff.sec[s] = state;
    }
}

static int ff_read(void *ctx, uint32_t addr, uint8_t *buf, size_t len)
{
    (void)ctx;
    ff.reads++;
    if (ff_busy_now()) {
        ff.violations++;
    }
    if (ff.fail_read) {
        return -1;
    }
    if (addr + len > FF_SIZE) {
        ff.violations++;
        return -1;
    }
    memcpy(buf, &ff.mem[addr], len);
    return 0;
}

static int ff_program(void *ctx, uint32_t addr, const uint8_t *buf, size_t len)
{
    (void)ctx;
    if (ff_busy_now()) {
        ff.violations++;
    }
    if (ff.fail_program) {
        return -1;
    }
    if (len == 0u || len > FLASH_PAGE_SIZE ||
        (addr / FLASH_PAGE_SIZE) != ((addr + (uint32_t)len - 1u) / FLASH_PAGE_SIZE)) {
        ff.violations++;
        return -1;
    }
    if (ff.sec[addr / FLASH_SECTOR_SIZE] == SEC_UNKNOWN) {
        ff.violations++;
    }
    for (size_t i = 0; i < len; i++) {
        if (ff.mem[addr + i] != 0xFFu) {
            ff.violations++;
            break;
        }
    }
    for (size_t i = 0; i < len; i++) {
        ff.mem[addr + i] &= buf[i];
    }
    if (ff.corrupt_next_program) {
        ff.corrupt_next_program = 0;
        ff.mem[addr] &= 0x7Fu;
        ff.mem[addr] ^= 0x01u;
    }
    ff.programs++;
    if (ff.n_log < 4096u) {
        ff.op_log[ff.n_log++] = addr | 1u;
    }
    ff.busy_until = ff.now_us + ff.prog_us;
    return 0;
}

static int ff_erase(void *ctx, uint32_t addr)
{
    (void)ctx;
    if (ff_busy_now() || (addr % FLASH_SECTOR_SIZE) != 0u || addr >= FF_SIZE) {
        ff.violations++;
        return -1;
    }
    memset(&ff.mem[addr], 0xFF, FLASH_SECTOR_SIZE);
    ff.sec[addr / FLASH_SECTOR_SIZE] = SEC_ERASED;
    ff.erases++;
    if (ff.n_log < 4096u) {
        ff.op_log[ff.n_log++] = addr;
    }
    ff.busy_until = ff.now_us + ff.erase_us;
    return 0;
}

static bool ff_busy(void *ctx)
{
    (void)ctx;
    ff.busy_polls++;
    return ff_busy_now();
}

static const flash_ops_t ops = {NULL, ff_read, ff_program, ff_erase, ff_busy};

static void ff_advance(uint32_t us) { ff.now_us += us; }

/* Write n "already logged" records (non erased content) at the log start. */
static void ff_prefill_log(uint32_t n)
{
    for (uint32_t i = 0; i < n; i++) {
        log_rec_t r;
        memset(&r, 0, sizeof r);
        r.t_ms = i;
        r.tc1 = r.tc2 = r.vbus = r.ibus = r.cj1 = 1.0f;
        r.ain[0] = r.ain[1] = r.ain[2] = r.ain[3] = 1.0f;
        log_rec_pack(&r, &ff.mem[LOG_BASE_ADDR + i * REMS_LOG_REC_LEN]);
    }
}

/* ================================================================ config */
static const icdv_t *vec(const char *name)
{
    for (unsigned i = 0; i < ICDV_COUNT; i++) {
        if (strcmp(icdv_all[i].name, name) == 0) {
            return &icdv_all[i];
        }
    }
    return NULL;
}

static int same_f(float a, float b) { return (isnan(a) && isnan(b)) || a == b; }

static void test_cfg_defaults_match_icd(void)
{
    /* ICD section 5 table, transcribed independently of core/config.c */
    static const struct {
        const char *name, *unit;
        float gain, offset, cl, chh, wl, wh, hyst;
        uint16_t stale;
    } icd[REMS_CH_COUNT] = {
        {"TC1", "degC", 1, 0, NAN, 150, NAN, 200, 2.0f, 300},
        {"TC2", "degC", 1, 0, NAN, 150, NAN, 200, 2.0f, 300},
        {"P1", "kPa", 111.111f, -4.444f, NAN, 80, NAN, 95, 1.0f, 50},
        {"P2", "kPa", 111.111f, -4.444f, NAN, 80, NAN, 95, 1.0f, 50},
        {"AIN3", "%", 100, 0, NAN, 80, NAN, 95, 1.0f, 50},
        {"AIN4", "%", 100, 0, NAN, 80, NAN, 95, 1.0f, 50},
        {"VBUS", "V", 1, 0, 10.0f, 25.0f, 9.0f, 25.5f, 0.2f, 100},
        {"IBUS", "A", 1, 0, NAN, 0.40f, NAN, 0.45f, 0.01f, 100},
        {"PBUS", "W", 1, 0, NAN, 5.0f, NAN, 6.0f, 0.1f, 100},
        {"V5", "V", 2, 0, 4.75f, 5.25f, 4.60f, 5.40f, 0.03f, 200},
        {"VEXC", "V", 2, 0, 4.75f, 5.25f, 4.60f, 5.40f, 0.03f, 200},
        {"CJ1", "degC", 1, 0, 0, 50, -10, 60, 1.0f, 300},
        {"CJ2", "degC", 1, 0, 0, 50, -10, 60, 1.0f, 300},
        {"MCU", "degC", 1, 0, NAN, 85, NAN, 100, 2.0f, 500},
    };
    cfg_t c;
    cfg_defaults(&c);
    TST_EQ(c.seq, 0);
    TST_EQ(c.boot_count, 0);
    int ok = 0;
    for (unsigned i = 0; i < REMS_CH_COUNT; i++) {
        const rems_chcfg_t *ch = &c.ch[i];
        int row = strcmp(ch->name, icd[i].name) == 0 && strcmp(ch->unit, icd[i].unit) == 0 &&
                  fabsf(ch->gain - icd[i].gain) < 1e-3f && fabsf(ch->offset - icd[i].offset) < 1e-3f &&
                  same_f(ch->caution_lo, icd[i].cl) && same_f(ch->caution_hi, icd[i].chh) &&
                  same_f(ch->warning_lo, icd[i].wl) && same_f(ch->warning_hi, icd[i].wh) &&
                  ch->hyst == icd[i].hyst && ch->persist == 5u && ch->stale_ms == icd[i].stale &&
                  ch->flags == (REMS_CHCFG_ENABLED | REMS_CHCFG_ALARMS) && cfg_ch_sane(ch);
        if (!row) {
            fprintf(stderr, "default row %u (%s) differs from ICD\n", i, ch->name);
        }
        ok += row;
    }
    TST_EQ(ok, REMS_CH_COUNT);
    /* P1 default encodes exactly to the config_p1 golden payload */
    const icdv_t *v = vec("config_p1");
    TST_ASSERT(v != NULL);
    if (v != NULL) {
        uint8_t p[REMS_CONFIG_PAYLOAD_LEN];
        proto_enc_config(p, REMS_CH_AIN1, &c.ch[REMS_CH_AIN1]);
        TST_ASSERT(v->payload_len == sizeof p && memcmp(p, v->payload, sizeof p) == 0);
    }
}

static void test_cfg_serialise_roundtrip(void)
{
    cfg_t a, b;
    uint8_t blob[CFG_BLOB_LEN];
    cfg_defaults(&a);
    a.seq = 0xDEADBEEFu;
    a.boot_count = 4242;
    a.ch[3].gain = 98.7f;
    a.ch[3].offset = -1.25f;
    a.ch[0].caution_hi = NAN;
    a.ch[13].warning_lo = -40.0f;
    a.ch[7].flags = REMS_CHCFG_ENABLED;
    TST_EQ(cfg_serialize(&a, blob, sizeof blob), CFG_BLOB_LEN);
    TST_EQ(CFG_BLOB_LEN, 718);
    TST_EQ(cfg_serialize(&a, blob, CFG_BLOB_LEN - 1u), 0);
    memset(&b, 0, sizeof b);
    TST_EQ(cfg_deserialize(&b, blob, sizeof blob), 0);
    TST_EQ(b.seq, 0xDEADBEEFu);
    TST_EQ(b.boot_count, 4242);
    int same = 1;
    for (unsigned i = 0; i < REMS_CH_COUNT; i++) {
        const rems_chcfg_t *x = &a.ch[i], *y = &b.ch[i];
        same = same && x->flags == y->flags && strcmp(x->name, y->name) == 0 &&
               strcmp(x->unit, y->unit) == 0 && same_f(x->gain, y->gain) &&
               same_f(x->offset, y->offset) && same_f(x->caution_lo, y->caution_lo) &&
               same_f(x->caution_hi, y->caution_hi) && same_f(x->warning_lo, y->warning_lo) &&
               same_f(x->warning_hi, y->warning_hi) && same_f(x->hyst, y->hyst) &&
               x->persist == y->persist && x->stale_ms == y->stale_ms;
    }
    TST_ASSERT(same);
    /* every single byte corruption is detected and leaves *c untouched */
    int detected = 0;
    for (unsigned i = 0; i < CFG_BLOB_LEN; i++) {
        blob[i] ^= 0x10u;
        cfg_t t;
        t.seq = 7;
        detected += cfg_deserialize(&t, blob, sizeof blob) != 0 && t.seq == 7u;
        blob[i] ^= 0x10u;
    }
    TST_EQ(detected, CFG_BLOB_LEN);
    /* a well formed blob with an insane value is rejected */
    a.ch[5].persist = 0;
    cfg_serialize(&a, blob, sizeof blob);
    TST_ASSERT(cfg_deserialize(&b, blob, sizeof blob) != 0);
    a.ch[5].persist = 5;
    a.ch[5].gain = INFINITY;
    cfg_serialize(&a, blob, sizeof blob);
    TST_ASSERT(cfg_deserialize(&b, blob, sizeof blob) != 0);
    TST_ASSERT(cfg_deserialize(&b, blob, 100) != 0);
}

static void test_cfg_select(void)
{
    TST_EQ(cfg_select(false, 0, false, 0), -1);
    TST_EQ(cfg_select(true, 5, false, 9), 0);
    TST_EQ(cfg_select(false, 5, true, 1), 1);
    TST_EQ(cfg_select(true, 5, true, 6), 1);
    TST_EQ(cfg_select(true, 6, true, 5), 0);
    TST_EQ(cfg_select(true, 5, true, 5), 0);
    /* sequence wrap: 0 is newer than 0xFFFFFFFF */
    TST_EQ(cfg_select(true, 0xFFFFFFFFu, true, 0u), 1);
    TST_EQ(cfg_select(true, 1u, true, 0xFFFFFFFEu), 0);
}

static cfg_save_state_t save_blocking(cfg_saver_t *s, unsigned *polls, unsigned *busy_returns)
{
    cfg_save_state_t st = CFG_SAVE_IDLE;
    for (unsigned i = 0; i < 100000u; i++) {
        uint32_t before = ff.programs + ff.erases;
        st = cfg_save_poll(s);
        (*polls)++;
        /* at most one flash operation per poll */
        TST_ASSERT(ff.programs + ff.erases - before <= 1u);
        if (st == CFG_SAVE_OK || st == CFG_SAVE_FAIL) {
            break;
        }
        if (ff_busy_now()) {
            (*busy_returns)++;
        }
        ff_advance(1000);
    }
    return st;
}

static void test_cfg_flash_ab(void)
{
    ff_reset();
    cfg_t c;
    uint8_t slot = 0;
    /* blank flash: defaults, no slot */
    TST_EQ(cfg_load(&c, &ops, &slot), CFG_LOAD_DEFAULTS);
    TST_EQ(slot, CFG_SLOT_NONE);
    TST_EQ(cfg_count_valid(&ops), 0);
    /* first save goes to A with seq 1 */
    cfg_saver_t s;
    unsigned polls = 0, busy = 0;
    c.boot_count = 1;
    cfg_save_begin(&s, &ops, &c, slot);
    TST_ASSERT(cfg_save_active(&s));
    TST_EQ(save_blocking(&s, &polls, &busy), CFG_SAVE_OK);
    TST_EQ(s.slot, 0);
    TST_ASSERT(busy > 300u); /* the 400 ms erase was polled, not waited */
    TST_EQ(ff.erases, 1);
    TST_EQ(ff.programs, 3); /* 718 bytes = 256 + 256 + 206 */
    slot = s.slot;
    /* second save goes to B with seq 2 */
    c.ch[0].caution_hi = 123.0f;
    c.boot_count = 2;
    cfg_save_begin(&s, &ops, &c, slot);
    TST_EQ(save_blocking(&s, &polls, &busy), CFG_SAVE_OK);
    TST_EQ(s.slot, 1);
    TST_EQ(ff.violations, 0);
    TST_EQ(cfg_count_valid(&ops), 2);
    cfg_t l;
    TST_EQ(cfg_load(&l, &ops, &slot), CFG_LOAD_OK);
    TST_EQ(slot, 1);
    TST_EQ(l.seq, 2);
    TST_EQ(l.boot_count, 2);
    TST_NEAR(l.ch[0].caution_hi, 123.0f, 0);
    /* corrupt the newer slot (B): fall back to A */
    ff.mem[CFG_SLOT_B_ADDR + 100] ^= 0x01u;
    TST_EQ(cfg_load(&l, &ops, &slot), CFG_LOAD_OK);
    TST_EQ(slot, 0);
    TST_EQ(l.seq, 1);
    TST_EQ(l.boot_count, 1);
    TST_NEAR(l.ch[0].caution_hi, 150.0f, 0);
    TST_EQ(cfg_count_valid(&ops), 1);
    /* next save overwrites B (the slot not in use) */
    cfg_save_begin(&s, &ops, &l, slot);
    TST_EQ(save_blocking(&s, &polls, &busy), CFG_SAVE_OK);
    TST_EQ(s.slot, 1);
    TST_EQ(cfg_load(&l, &ops, &slot), CFG_LOAD_OK);
    TST_EQ(slot, 1);
    TST_EQ(l.seq, 2);
    /* corrupt both: defaults */
    ff.mem[CFG_SLOT_A_ADDR + 20] ^= 0x01u;
    ff.mem[CFG_SLOT_B_ADDR + 20] ^= 0x01u;
    TST_EQ(cfg_load(&l, &ops, &slot), CFG_LOAD_DEFAULTS);
    TST_EQ(slot, CFG_SLOT_NONE);
    /* read error reported */
    ff.fail_read = 1;
    TST_EQ(cfg_load(&l, &ops, &slot), CFG_LOAD_IO_ERROR);
    ff.fail_read = 0;
    /* a failing program ends in FAIL, not in a hang */
    ff.fail_program = 1;
    cfg_save_begin(&s, &ops, &l, CFG_SLOT_NONE);
    TST_EQ(save_blocking(&s, &polls, &busy), CFG_SAVE_FAIL);
    ff.fail_program = 0;
    /* a corrupted program is caught by the read back */
    ff_advance(1000000);
    ff.corrupt_next_program = 1;
    cfg_save_begin(&s, &ops, &l, CFG_SLOT_NONE);
    TST_EQ(save_blocking(&s, &polls, &busy), CFG_SAVE_FAIL);
    TST_EQ(ff.violations, 0);
}

/* ================================================================ logger */
static void run_steps(logger_t *lg, unsigned n, uint32_t us_per_step)
{
    for (unsigned i = 0; i < n; i++) {
        log_step(lg);
        ff_advance(us_per_step);
    }
}

static void test_record_pack_saturation(void)
{
    log_rec_t r, u;
    memset(&r, 0, sizeof r);
    r.t_ms = 0x01020304u;
    r.session = 17;
    r.mode = REMS_MODE_RECORD;
    r.master = REMS_MASTER_CAUTION;
    r.fault_mask = 0x00400004u;
    r.tc1 = 23.5f;
    r.tc2 = -12.34f;
    r.ain[0] = 45.0f;
    r.ain[1] = 0.0f;
    r.ain[2] = 50.0f;
    r.ain[3] = 99.9f;
    r.vbus = 12.03f;
    r.ibus = -0.215f;
    r.cj1 = 24.1f;
    uint8_t b[REMS_LOG_REC_LEN];
    log_rec_pack(&r, b);
    TST_EQ(rems_get_u32le(&b[0]), 0x01020304u);
    TST_EQ(rems_get_i16le(&b[12]), 235);
    TST_EQ(rems_get_i16le(&b[14]), -123);
    TST_EQ(rems_get_i16le(&b[22]), 999);
    TST_EQ(rems_get_u16le(&b[24]), 12030);
    TST_EQ(rems_get_i16le(&b[26]), -215);
    TST_EQ(rems_get_u16le(&b[30]), crc16_ccitt(b, 30));
    TST_EQ(log_rec_unpack(b, &u), LOG_REC_OK);
    TST_EQ(u.session, 17);
    TST_EQ(u.fault_mask, 0x00400004u);
    TST_NEAR(u.tc2, -12.3f, 1e-5);
    TST_NEAR(u.vbus, 12.03f, 1e-5);
    TST_NEAR(u.ibus, -0.215f, 1e-6);
    /* saturation and invalid codes */
    TST_EQ(log_scale_i16(5000.0f, 10.0f), 32767);
    TST_EQ(log_scale_i16(-5000.0f, 10.0f), -32767); /* never INT16_MIN */
    TST_EQ(log_scale_i16(INFINITY, 10.0f), 32767);
    TST_EQ(log_scale_i16(-INFINITY, 10.0f), -32767);
    TST_EQ(log_scale_i16(NAN, 10.0f), INT16_MIN);
    TST_EQ(log_scale_i16(3276.7f, 10.0f), 32767);
    TST_EQ(log_scale_i16(-0.05f, 10.0f), -1); /* half away from zero */
    TST_EQ(log_scale_i16(0.04f, 10.0f), 0);
    TST_EQ(log_scale_u16(70.0f, 1000.0f), 0xFFFE); /* never 0xFFFF */
    TST_EQ(log_scale_u16(-1.0f, 1000.0f), 0);
    TST_EQ(log_scale_u16(NAN, 1000.0f), 0xFFFF);
    TST_EQ(log_scale_u16(65.5339f, 1000.0f), 65534);
    r.tc1 = NAN;
    r.vbus = NAN;
    r.ibus = 40.0f;
    r.ain[1] = -1e9f;
    log_rec_pack(&r, b);
    TST_EQ(rems_get_u16le(&b[12]), 0x8000);
    TST_EQ(rems_get_u16le(&b[24]), 0xFFFF);
    TST_EQ(rems_get_i16le(&b[26]), 32767);
    TST_EQ(rems_get_i16le(&b[18]), -32767);
    TST_EQ(log_rec_unpack(b, &u), LOG_REC_OK);
    TST_ASSERT(isnan(u.tc1) && isnan(u.vbus));
    b[5] ^= 1u;
    TST_EQ(log_rec_unpack(b, &u), LOG_REC_BAD_CRC);
    memset(b, 0xFF, sizeof b);
    TST_EQ(log_rec_unpack(b, &u), LOG_REC_ERASED);
    TST_ASSERT(isnan(u.tc1));
}

static void mkrec(uint32_t t, uint8_t out[REMS_LOG_REC_LEN])
{
    log_rec_t r;
    memset(&r, 0, sizeof r);
    r.t_ms = t;
    r.session = 3;
    r.mode = REMS_MODE_RECORD;
    r.tc1 = (float)(t % 1000u) * 0.1f;
    r.tc2 = r.cj1 = r.vbus = r.ibus = 1.0f;
    r.ain[0] = r.ain[1] = r.ain[2] = r.ain[3] = 2.0f;
    log_rec_pack(&r, out);
}

static logger_t lg; /* 4 KiB ring: keep it off the stack */

static void test_page_assembly(void)
{
    ff_reset();
    ff_mark(LOG_BASE_ADDR, FLASH_SECTOR_SIZE, SEC_CLEAN);
    TST_EQ(log_init(&lg, &ops), 0);
    TST_EQ(log_count(&lg), 0);
    TST_EQ(lg.erased_end, LOG_RECS_PER_SECTOR);
    uint8_t rec[REMS_LOG_REC_LEN];
    for (uint32_t i = 0; i < 7; i++) {
        mkrec(i, rec);
        TST_ASSERT(log_push(&lg, rec));
    }
    run_steps(&lg, 20, 1000);
    TST_EQ(ff.programs, 0); /* waits for a full page */
    mkrec(7, rec);
    log_push(&lg, rec);
    run_steps(&lg, 1, 1000);
    TST_EQ(ff.programs, 1);
    TST_EQ(ff.op_log[0], LOG_BASE_ADDR | 1u);
    run_steps(&lg, 10, 1000);
    TST_EQ(lg.verify_errors, 0);
    TST_EQ(log_count(&lg), 8);
    for (uint32_t i = 0; i < 8; i++) {
        mkrec(i, rec);
        TST_ASSERT(memcmp(&ff.mem[LOG_BASE_ADDR + i * 32u], rec, 32) == 0);
    }
    /* flush writes a partial page; the next records complete the same
     * page without crossing it */
    for (uint32_t i = 8; i < 11; i++) {
        mkrec(i, rec);
        log_push(&lg, rec);
    }
    log_flush(&lg);
    run_steps(&lg, 10, 1000);
    TST_EQ(ff.programs, 2);
    TST_EQ(log_count(&lg), 11);
    for (uint32_t i = 11; i < 16; i++) {
        mkrec(i, rec);
        log_push(&lg, rec);
    }
    run_steps(&lg, 10, 1000);
    TST_EQ(ff.programs, 3);
    TST_EQ(ff.op_log[2], (LOG_BASE_ADDR + 11u * 32u) | 1u);
    TST_EQ(log_count(&lg), 16);
    TST_ASSERT(log_idle(&lg));
    TST_EQ(ff.violations, 0);
    /* dump reader */
    uint8_t out[7 * REMS_LOG_REC_LEN];
    TST_EQ(log_read(&lg, 9, 7, out), 7);
    log_rec_t r;
    TST_EQ(log_rec_unpack(&out[0], &r), LOG_REC_OK);
    TST_EQ(r.t_ms, 9);
    TST_EQ(log_rec_unpack(&out[6 * 32], &r), LOG_REC_OK);
    TST_EQ(r.t_ms, 15);
    TST_EQ(log_read(&lg, 16, 1, out), 1);
    TST_EQ(log_rec_unpack(out, &r), LOG_REC_ERASED);
    TST_EQ(log_read(&lg, LOG_CAPACITY, 1, out), -1);
    TST_EQ(log_read(&lg, LOG_CAPACITY - 2u, 7, out), 2);
    TST_EQ(log_read(&lg, 0, 0, out), -1);
    /* while the chip is busy the reader asks to retry */
    mkrec(99, rec);
    for (int i = 0; i < 8; i++) {
        log_push(&lg, rec);
    }
    log_step(&lg);
    TST_ASSERT(ff_busy_now());
    TST_EQ(log_read(&lg, 0, 1, out), 0);
}

static void test_pre_erase_ordering(void)
{
    /* Simulated recording at 100 Hz with a 1 kHz super loop, worst case
     * erase (400 ms) and program (3 ms) times, for 6 sectors. Only the first
     * log sector is known clean; every other sector must be erased by the
     * logger before its first program (the fake flags it otherwise). */
    ff_reset();
    ff_mark(LOG_BASE_ADDR, FLASH_SECTOR_SIZE, SEC_CLEAN);
    TST_EQ(log_init(&lg, &ops), 0);
    uint8_t rec[REMS_LOG_REC_LEN];
    unsigned max_fill = 0;
    uint32_t n = 6u * LOG_RECS_PER_SECTOR;
    for (uint32_t t = 0; t < n; t++) {
        mkrec(t, rec);
        TST_ASSERT(log_push(&lg, rec));
        if (lg.r_count > max_fill) {
            max_fill = lg.r_count;
        }
        run_steps(&lg, 10, 1000);
    }
    log_flush(&lg);
    run_steps(&lg, 1000, 1000);
    TST_EQ(ff.violations, 0);
    TST_EQ(lg.dropped, 0);
    TST_EQ(log_count(&lg), n);
    /* no record ever waited for an erase of its own sector (the pre erase
     * was always early enough); records only queue while the chip is busy
     * with a pre erase of the next sector: 400 ms = 40 records + one page */
    TST_EQ(lg.erase_stalls, 0);
    TST_ASSERT(max_fill <= 40u + LOG_RECS_PER_PAGE + 2u);
    TST_EQ(lg.max_ring, max_fill);
    /* sectors 1..6 erased, each erase issued while the previous sector was
     * still being written (pre erase), in ascending order */
    uint32_t last = 0;
    int ordered = 1, n_erase = 0;
    for (unsigned i = 0; i < ff.n_log; i++) {
        if ((ff.op_log[i] & 1u) == 0u) {
            ordered = ordered && ff.op_log[i] > last;
            last = ff.op_log[i];
            n_erase++;
        }
    }
    TST_ASSERT(ordered);
    TST_ASSERT(n_erase >= 6);
    /* every record readable and in order */
    int good = 1;
    for (uint32_t i = 0; i < n; i++) {
        log_rec_t r;
        good = good && log_rec_unpack(&ff.mem[LOG_BASE_ADDR + i * 32u], &r) == LOG_REC_OK &&
               r.t_ms == i;
    }
    TST_ASSERT(good);
    TST_EQ(log_fill_permille(&lg), (n * 1000u) / LOG_CAPACITY);
}

static void test_stall_when_erase_pending(void)
{
    /* With the current sector unknown (boot found it not erased), records
     * wait in RAM until the erase is done, then go out: no violation. */
    ff_reset();
    ff_prefill_log(200);
    ff.mem[LOG_BASE_ADDR + 230u * 32u + 5u] = 0x00; /* garbage after the written prefix */
    ff_mark(LOG_BASE_ADDR, 2u * FLASH_SECTOR_SIZE, SEC_CLEAN);
    TST_EQ(log_init(&lg, &ops), 0);
    TST_EQ(log_count(&lg), 256); /* skipped to the next sector */
    TST_EQ(lg.erased_end, 256);
    uint8_t rec[REMS_LOG_REC_LEN];
    for (uint32_t i = 0; i < 20; i++) {
        mkrec(1000 + i, rec);
        log_push(&lg, rec);
    }
    run_steps(&lg, 2000, 1000);
    TST_EQ(ff.violations, 0);
    TST_EQ(log_count(&lg), 272); /* 2 pages, 4 records still waiting */
    TST_EQ(lg.erase_stalls, 1);  /* this one had to wait, by design */
    /* the hole was voided: the next boot sees a solid prefix */
    log_flush(&lg);
    run_steps(&lg, 100, 1000);
    logger_t *again = malloc(sizeof *again);
    TST_EQ(log_init(again, &ops), 0);
    TST_EQ(log_count(again), 276);
    free(again);
    TST_EQ(ff.violations, 0);
}

static void test_binary_search_recovery(void)
{
    const uint32_t counts[] = {0, 1, 7, 8, 9, 127, 128, 129, 1000, 4096, 100003,
                               LOG_CAPACITY - 129u, LOG_CAPACITY - 1u, LOG_CAPACITY};
    int ok = 0;
    for (unsigned k = 0; k < sizeof counts / sizeof counts[0]; k++) {
        ff_reset();
        uint32_t n = counts[k];
        memset(&ff.mem[LOG_BASE_ADDR], 0x5A, (size_t)n * REMS_LOG_REC_LEN);
        uint32_t reads0 = ff.reads;
        int r = log_init(&lg, &ops);
        uint32_t reads = ff.reads - reads0;
        int good = r == 0 && log_count(&lg) == n && lg.full == (n == LOG_CAPACITY) &&
                   reads <= 20u + 16u; /* log2(522240) < 20, plus sector check */
        if (!good) {
            fprintf(stderr, "recovery n=%u got %u reads %u\n", (unsigned)n,
                    (unsigned)log_count(&lg), (unsigned)reads);
        }
        ok += good;
    }
    TST_EQ(ok, (int)(sizeof counts / sizeof counts[0]));
    /* read error at boot: logger refuses records */
    ff_reset();
    ff.fail_read = 1;
    TST_EQ(log_init(&lg, &ops), -1);
    uint8_t rec[REMS_LOG_REC_LEN] = {0};
    TST_ASSERT(!log_push(&lg, rec));
    ff.fail_read = 0;
}

static void test_log_full(void)
{
    ff_reset();
    uint32_t start = LOG_CAPACITY - 10u;
    memset(&ff.mem[LOG_BASE_ADDR], 0x5A, (size_t)start * REMS_LOG_REC_LEN);
    ff_mark(LOG_END_ADDR - FLASH_SECTOR_SIZE, FLASH_SECTOR_SIZE, SEC_CLEAN);
    TST_EQ(log_init(&lg, &ops), 0);
    TST_EQ(log_count(&lg), start);
    TST_ASSERT(!lg.full);
    uint8_t rec[REMS_LOG_REC_LEN];
    for (uint32_t i = 0; i < 20; i++) {
        mkrec(i, rec);
        log_push(&lg, rec);
    }
    run_steps(&lg, 100, 1000);
    TST_ASSERT(lg.full);
    TST_EQ(log_count(&lg), LOG_CAPACITY);
    TST_EQ(lg.dropped, 10);
    TST_EQ(log_fill_permille(&lg), 1000);
    TST_ASSERT(!log_push(&lg, rec));
    TST_EQ(lg.dropped, 11);
    TST_EQ(ff.violations, 0);
    /* the last record landed at the very end of the chip */
    log_rec_t r;
    TST_EQ(log_rec_unpack(&ff.mem[LOG_END_ADDR - 32u], &r), LOG_REC_OK);
    TST_EQ(r.t_ms, 9);
    /* no erase was attempted beyond the end */
    for (unsigned i = 0; i < ff.n_log; i++) {
        TST_ASSERT((ff.op_log[i] & ~1u) < LOG_END_ADDR);
    }
}

static void test_erase_all(void)
{
    ff_reset();
    ff_prefill_log(300);
    TST_EQ(log_init(&lg, &ops), 0);
    TST_EQ(log_count(&lg), 300);
    run_steps(&lg, 1000, 1000); /* lets the init pre erase finish */
    ff.n_log = 0;
    uint8_t rec[REMS_LOG_REC_LEN];
    mkrec(1, rec);
    log_push(&lg, rec); /* pending RAM record is discarded */
    TST_EQ(log_erase_all_start(&lg), 0);
    TST_EQ(log_erase_all_start(&lg), -1);
    TST_ASSERT(log_erase_all_busy(&lg));
    TST_ASSERT(!log_push(&lg, rec));
    uint8_t out[32];
    TST_EQ(log_read(&lg, 0, 1, out), 0);
    TST_ASSERT(!log_take_erase_done(&lg));
    /* one erase at a time, never blocking: step until done */
    unsigned steps = 0;
    while (log_erase_all_busy(&lg) && steps < 100000u) {
        log_step(&lg);
        ff_advance(1000);
        steps++;
    }
    TST_ASSERT(!log_erase_all_busy(&lg));
    TST_ASSERT(log_take_erase_done(&lg));
    TST_ASSERT(!log_take_erase_done(&lg));
    TST_EQ(log_count(&lg), 0);
    /* sectors 2, 1, 0 (records 0..299) erased top down */
    TST_EQ(ff.n_log, 3);
    TST_EQ(ff.op_log[0], LOG_BASE_ADDR + 2u * FLASH_SECTOR_SIZE);
    TST_EQ(ff.op_log[1], LOG_BASE_ADDR + 1u * FLASH_SECTOR_SIZE);
    TST_EQ(ff.op_log[2], LOG_BASE_ADDR);
    int blank = 1;
    for (uint32_t i = 0; i < 4u * FLASH_SECTOR_SIZE; i++) {
        blank = blank && ff.mem[LOG_BASE_ADDR + i] == 0xFFu;
    }
    TST_ASSERT(blank);
    /* logging resumes at 0 without a further erase (sectors known erased) */
    ff.n_log = 0;
    for (int i = 0; i < 8; i++) {
        log_push(&lg, rec);
    }
    run_steps(&lg, 5, 1000);
    TST_EQ(log_count(&lg), 8);
    TST_EQ(ff.op_log[0], LOG_BASE_ADDR | 1u);
    TST_EQ(ff.violations, 0);

    /* power loss in the middle of an erase all: the top down order keeps a
     * written prefix, so the binary search still finds a valid pointer */
    ff_reset();
    ff_prefill_log(1000); /* sectors 0..7 */
    TST_EQ(log_init(&lg, &ops), 0);
    run_steps(&lg, 1000, 1000);
    log_erase_all_start(&lg);
    for (int i = 0; i < 3; i++) { /* three sectors (7, 6, 5) erased */
        log_step(&lg);
        ff_advance(500000);
    }
    logger_t *again = malloc(sizeof *again);
    TST_EQ(log_init(again, &ops), 0);
    TST_EQ(log_count(again), 5u * LOG_RECS_PER_SECTOR);
    free(again);
}

static void test_verify_and_errors(void)
{
    ff_reset();
    ff_mark(LOG_BASE_ADDR, FLASH_SECTOR_SIZE, SEC_CLEAN);
    TST_EQ(log_init(&lg, &ops), 0);
    uint8_t rec[REMS_LOG_REC_LEN];
    mkrec(5, rec);
    ff.corrupt_next_program = 1;
    for (int i = 0; i < 8; i++) {
        log_push(&lg, rec);
    }
    run_steps(&lg, 10, 1000);
    TST_EQ(lg.verify_errors, 1);
    TST_ASSERT(lg.flash_error);
    /* ring overflow is counted, not fatal */
    lg.flash_error = false;
    ff.busy_until = ff.now_us + 10000000u; /* chip stuck busy for 10 s */
    for (unsigned i = 0; i < LOG_RING_LEN + 5u; i++) {
        log_push(&lg, rec);
    }
    TST_EQ(lg.dropped, 5);
    TST_EQ(ff.violations, 0);
}

static void test_shared_flash_logger_and_config(void)
{
    /* Logger recording at 100 Hz while a config save runs on the same chip:
     * both finish, nothing is lost, no operation starts while busy. */
    ff_reset();
    ff_mark(LOG_BASE_ADDR, FLASH_SECTOR_SIZE, SEC_CLEAN);
    TST_EQ(log_init(&lg, &ops), 0);
    cfg_t c;
    cfg_defaults(&c);
    static cfg_saver_t s;
    uint8_t rec[REMS_LOG_REC_LEN];
    cfg_save_state_t st = CFG_SAVE_IDLE;
    for (uint32_t t = 0; t < 400; t++) {
        if (t == 30) {
            cfg_save_begin(&s, &ops, &c, CFG_SLOT_NONE);
        }
        mkrec(t, rec);
        TST_ASSERT(log_push(&lg, rec));
        for (int k = 0; k < 10; k++) {
            log_step(&lg);
            if (t >= 30) {
                st = cfg_save_poll(&s);
            }
            ff_advance(1000);
        }
    }
    log_flush(&lg);
    run_steps(&lg, 1000, 1000);
    TST_EQ(st, CFG_SAVE_OK);
    TST_EQ(lg.dropped, 0);
    TST_EQ(log_count(&lg), 400);
    TST_EQ(ff.violations, 0);
    uint8_t slot;
    cfg_t l;
    TST_EQ(cfg_load(&l, &ops, &slot), CFG_LOAD_OK);
    TST_EQ(slot, 0);
}

int main(void)
{
    TST_RUN(test_cfg_defaults_match_icd);
    TST_RUN(test_cfg_serialise_roundtrip);
    TST_RUN(test_cfg_select);
    TST_RUN(test_cfg_flash_ab);
    TST_RUN(test_record_pack_saturation);
    TST_RUN(test_page_assembly);
    TST_RUN(test_pre_erase_ordering);
    TST_RUN(test_stall_when_erase_pending);
    TST_RUN(test_binary_search_recovery);
    TST_RUN(test_log_full);
    TST_RUN(test_erase_all);
    TST_RUN(test_verify_and_errors);
    TST_RUN(test_shared_flash_logger_and_config);
    free(ff.mem);
    return TST_DONE();
}
