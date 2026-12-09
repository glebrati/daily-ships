/* config.c : defaults, storage format, A/B slots, non blocking save. */
#include "config.h"

#include <math.h>
#include <string.h>

#include "crc16.h"

/* ---------------------------------------------------------- defaults
 * ICD section 5 table. P1/P2: MPX5100GP class gauge, P = (ratio - 0.04) /
 * 0.009, so gain = 1/0.009 and offset = -0.04/0.009 rounded to binary32
 * (bit patterns 0x42DE38E4 and 0xC08E38E4, as in the config_p1 golden
 * vector). V5 and VEXC: gain 2.0 for the 10k/10k divider. */
#define OFF NAN
typedef struct {
    const char *name;
    const char *unit;
    float gain, offset, cl, chh, wl, wh, hyst;
    uint16_t stale_ms;
} cfg_default_row_t;

static const cfg_default_row_t k_defaults[REMS_CH_COUNT] = {
    /*            name    unit   gain         offset       caution lo/hi   warning lo/hi   hyst   stale */
    [REMS_CH_TC1]  = {"TC1",  "degC", 1.0f,        0.0f,        OFF,   150.0f,  OFF,    200.0f,  2.0f,  300},
    [REMS_CH_TC2]  = {"TC2",  "degC", 1.0f,        0.0f,        OFF,   150.0f,  OFF,    200.0f,  2.0f,  300},
    [REMS_CH_AIN1] = {"P1",   "kPa",  111.111115f, -4.44444466f, OFF,  80.0f,   OFF,    95.0f,   1.0f,  50},
    [REMS_CH_AIN2] = {"P2",   "kPa",  111.111115f, -4.44444466f, OFF,  80.0f,   OFF,    95.0f,   1.0f,  50},
    [REMS_CH_AIN3] = {"AIN3", "%",    100.0f,      0.0f,        OFF,   80.0f,   OFF,    95.0f,   1.0f,  50},
    [REMS_CH_AIN4] = {"AIN4", "%",    100.0f,      0.0f,        OFF,   80.0f,   OFF,    95.0f,   1.0f,  50},
    [REMS_CH_VBUS] = {"VBUS", "V",    1.0f,        0.0f,        10.0f, 25.0f,   9.0f,   26.5f,   0.2f,  100},
    [REMS_CH_IBUS] = {"IBUS", "A",    1.0f,        0.0f,        OFF,   0.40f,   OFF,    0.45f,   0.01f, 100},
    [REMS_CH_PBUS] = {"PBUS", "W",    1.0f,        0.0f,        OFF,   5.0f,    OFF,    6.0f,    0.1f,  100},
    [REMS_CH_V5]   = {"V5",   "V",    2.0f,        0.0f,        4.75f, 5.25f,   4.60f,  5.40f,   0.03f, 200},
    [REMS_CH_VEXC] = {"VEXC", "V",    2.0f,        0.0f,        4.75f, 5.25f,   4.60f,  5.40f,   0.03f, 200},
    [REMS_CH_CJ1]  = {"CJ1",  "degC", 1.0f,        0.0f,        0.0f,  50.0f,   -10.0f, 60.0f,   1.0f,  300},
    [REMS_CH_CJ2]  = {"CJ2",  "degC", 1.0f,        0.0f,        0.0f,  50.0f,   -10.0f, 60.0f,   1.0f,  300},
    [REMS_CH_MCU]  = {"MCU",  "degC", 1.0f,        0.0f,        OFF,   85.0f,   OFF,    100.0f,  2.0f,  500},
};

static void copy_str(char *dst, const char *src, size_t n)
{
    size_t i = 0;
    for (; i < n && src[i] != '\0'; i++) {
        dst[i] = src[i];
    }
    for (; i <= n; i++) {
        dst[i] = '\0';
    }
}

void cfg_defaults(cfg_t *c)
{
    memset(c, 0, sizeof *c);
    for (unsigned i = 0; i < REMS_CH_COUNT; i++) {
        const cfg_default_row_t *r = &k_defaults[i];
        rems_chcfg_t *ch = &c->ch[i];
        ch->flags = REMS_CHCFG_ENABLED | REMS_CHCFG_ALARMS;
        copy_str(ch->name, r->name, REMS_CHCFG_NAME_LEN);
        copy_str(ch->unit, r->unit, REMS_CHCFG_UNIT_LEN);
        ch->gain = r->gain;
        ch->offset = r->offset;
        ch->caution_lo = r->cl;
        ch->caution_hi = r->chh;
        ch->warning_lo = r->wl;
        ch->warning_hi = r->wh;
        ch->hyst = r->hyst;
        ch->persist = 5u;
        ch->stale_ms = r->stale_ms;
    }
}

/* ------------------------------------------------------------ format */
static bool finite_or_nan(float x) { return isnan(x) || isfinite(x); }

bool cfg_ch_sane(const rems_chcfg_t *ch)
{
    if ((ch->flags & (uint8_t)~(REMS_CHCFG_ENABLED | REMS_CHCFG_ALARMS)) != 0u) {
        return false;
    }
    if (!isfinite(ch->gain) || !isfinite(ch->offset)) {
        return false;
    }
    if (!isfinite(ch->hyst) || ch->hyst < 0.0f) {
        return false;
    }
    if (!finite_or_nan(ch->caution_lo) || !finite_or_nan(ch->caution_hi) ||
        !finite_or_nan(ch->warning_lo) || !finite_or_nan(ch->warning_hi)) {
        return false;
    }
    if (ch->persist < 1u || ch->persist > CFG_PERSIST_MAX || ch->stale_ms == 0u) {
        return false;
    }
    return true;
}

size_t cfg_serialize(const cfg_t *c, uint8_t *buf, size_t cap)
{
    if (cap < CFG_BLOB_LEN) {
        return 0;
    }
    rems_put_u32le(&buf[0], CFG_MAGIC);
    rems_put_u16le(&buf[4], CFG_FORMAT);
    rems_put_u16le(&buf[6], REMS_CH_COUNT);
    rems_put_u32le(&buf[8], c->seq);
    rems_put_u16le(&buf[12], c->boot_count);
    rems_put_u16le(&buf[14], 0u);
    for (unsigned i = 0; i < REMS_CH_COUNT; i++) {
        proto_enc_config(&buf[CFG_HDR_LEN + i * REMS_CONFIG_PAYLOAD_LEN], (uint8_t)i, &c->ch[i]);
    }
    size_t body = CFG_BLOB_LEN - 2u;
    rems_put_u16le(&buf[body], crc16_ccitt(buf, body));
    return CFG_BLOB_LEN;
}

int cfg_deserialize(cfg_t *c, const uint8_t *buf, size_t len)
{
    if (len < CFG_BLOB_LEN) {
        return -1;
    }
    if (rems_get_u32le(&buf[0]) != CFG_MAGIC || rems_get_u16le(&buf[4]) != CFG_FORMAT ||
        rems_get_u16le(&buf[6]) != REMS_CH_COUNT) {
        return -2;
    }
    size_t body = CFG_BLOB_LEN - 2u;
    if (crc16_ccitt(buf, body) != rems_get_u16le(&buf[body])) {
        return -3;
    }
    cfg_t tmp;
    memset(&tmp, 0, sizeof tmp);
    tmp.seq = rems_get_u32le(&buf[8]);
    tmp.boot_count = rems_get_u16le(&buf[12]);
    for (unsigned i = 0; i < REMS_CH_COUNT; i++) {
        uint8_t ch = 0xFFu;
        if (!proto_dec_config(&buf[CFG_HDR_LEN + i * REMS_CONFIG_PAYLOAD_LEN],
                              REMS_CONFIG_PAYLOAD_LEN, &ch, &tmp.ch[i]) ||
            ch != i || !cfg_ch_sane(&tmp.ch[i])) {
            return -4;
        }
    }
    *c = tmp;
    return 0;
}

int cfg_select(bool a_ok, uint32_t a_seq, bool b_ok, uint32_t b_seq)
{
    if (a_ok && b_ok) {
        return ((int32_t)(b_seq - a_seq) > 0) ? 1 : 0;
    }
    if (a_ok) {
        return 0;
    }
    if (b_ok) {
        return 1;
    }
    return -1;
}

/* ---------------------------------------------------------- load */
static uint8_t s_scratch[CFG_BLOB_LEN];

static int read_slot(const flash_ops_t *fl, uint32_t addr, cfg_t *out, bool *io_err)
{
    if (fl->read(fl->ctx, addr, s_scratch, sizeof s_scratch) != 0) {
        *io_err = true;
        return -1;
    }
    return cfg_deserialize(out, s_scratch, sizeof s_scratch);
}

cfg_load_result_t cfg_load(cfg_t *c, const flash_ops_t *fl, uint8_t *slot)
{
    static cfg_t a, b;
    bool io_err = false;
    bool a_ok = read_slot(fl, CFG_SLOT_A_ADDR, &a, &io_err) == 0;
    bool b_ok = read_slot(fl, CFG_SLOT_B_ADDR, &b, &io_err) == 0;
    int sel = cfg_select(a_ok, a.seq, b_ok, b.seq);
    if (sel == 0) {
        *c = a;
        *slot = 0u;
        return CFG_LOAD_OK;
    }
    if (sel == 1) {
        *c = b;
        *slot = 1u;
        return CFG_LOAD_OK;
    }
    cfg_defaults(c);
    *slot = CFG_SLOT_NONE;
    return io_err ? CFG_LOAD_IO_ERROR : CFG_LOAD_DEFAULTS;
}

int cfg_count_valid(const flash_ops_t *fl)
{
    static cfg_t tmp;
    bool io_err = false;
    int n = 0;
    if (read_slot(fl, CFG_SLOT_A_ADDR, &tmp, &io_err) == 0) {
        n++;
    }
    if (read_slot(fl, CFG_SLOT_B_ADDR, &tmp, &io_err) == 0) {
        n++;
    }
    return n;
}

/* ---------------------------------------------------------- save */
void cfg_save_begin(cfg_saver_t *s, const flash_ops_t *fl, cfg_t *c, uint8_t cur_slot)
{
    c->seq++;
    s->fl = fl;
    (void)cfg_serialize(c, s->blob, sizeof s->blob);
    s->slot = (cur_slot == 0u) ? 1u : 0u;
    s->addr = (s->slot == 0u) ? CFG_SLOT_A_ADDR : CFG_SLOT_B_ADDR;
    s->off = 0;
    s->chunk = 0;
    s->op_started = false;
    s->state = CFG_SAVE_ERASE;
}

bool cfg_save_active(const cfg_saver_t *s)
{
    return s->state == CFG_SAVE_ERASE || s->state == CFG_SAVE_PROGRAM ||
           s->state == CFG_SAVE_VERIFY;
}

static cfg_save_state_t save_verify(cfg_saver_t *s)
{
    uint8_t tmp[64];
    for (size_t off = 0; off < CFG_BLOB_LEN; off += sizeof tmp) {
        size_t n = CFG_BLOB_LEN - off;
        if (n > sizeof tmp) {
            n = sizeof tmp;
        }
        if (s->fl->read(s->fl->ctx, s->addr + (uint32_t)off, tmp, n) != 0 ||
            memcmp(tmp, &s->blob[off], n) != 0) {
            return CFG_SAVE_FAIL;
        }
    }
    return CFG_SAVE_OK;
}

cfg_save_state_t cfg_save_poll(cfg_saver_t *s)
{
    if (!cfg_save_active(s)) {
        return (cfg_save_state_t)s->state;
    }
    if (s->fl->busy(s->fl->ctx)) {
        return (cfg_save_state_t)s->state;
    }
    /* The chip is idle: the operation started last time (if any) is done. */
    if (s->state == CFG_SAVE_ERASE) {
        if (!s->op_started) {
            if (s->fl->erase_start(s->fl->ctx, s->addr) != 0) {
                s->state = CFG_SAVE_FAIL;
            } else {
                s->op_started = true;
            }
            return (cfg_save_state_t)s->state;
        }
        s->op_started = false;
        s->state = CFG_SAVE_PROGRAM;
    }
    if (s->state == CFG_SAVE_PROGRAM) {
        if (s->op_started) {
            s->off = (uint16_t)(s->off + s->chunk);
            s->op_started = false;
        }
        if (s->off < CFG_BLOB_LEN) {
            uint32_t a = s->addr + s->off;
            uint32_t room = FLASH_PAGE_SIZE - (a % FLASH_PAGE_SIZE);
            uint32_t n = CFG_BLOB_LEN - s->off;
            s->chunk = (uint16_t)((n < room) ? n : room);
            if (s->fl->program_start(s->fl->ctx, a, &s->blob[s->off], s->chunk) != 0) {
                s->state = CFG_SAVE_FAIL;
            } else {
                s->op_started = true;
            }
            return (cfg_save_state_t)s->state;
        }
        s->state = CFG_SAVE_VERIFY;
    }
    if (s->state == CFG_SAVE_VERIFY) {
        s->state = (uint8_t)save_verify(s);
    }
    return (cfg_save_state_t)s->state;
}
