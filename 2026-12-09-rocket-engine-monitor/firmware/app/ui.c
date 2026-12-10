/*
 * ui.c : ground station style status page on the 240 x 320 ST7789V.
 *
 * Layout (portrait, 6 x 8 font cell scaled 1, 2 or 3)
 *   y   0..23   top bar: mode (left), master annunciator box (right),
 *               green NORMAL, amber CAUTION, red WARNING
 *   y  30..45   fault word in hex, amber for caution class, red when a
 *               warning class fault is present
 *   y  56..153  large readouts TC1, TC2, P1, P2 (scale 3)
 *   y 168..283  smaller readouts AIN3, AIN4, VBUS, IBUS, V5, VEXC, CJ1, CJ2
 *   y 300..307  uptime and valid mask
 *   Value colour: white normal, amber caution, red warning, grey "----"
 *   when the channel is not valid.
 *
 * SPI budget
 *   SPI2 runs at 20 MHz, 0.4 us per byte. A full frame is 153600 bytes,
 *   about 61 ms, far too slow for the 100 Hz loop. ui_render() therefore
 *   keeps a copy of what is on the glass and only redraws characters
 *   that changed, each run of changed characters as one window (11 bytes
 *   of CASET/RASET/RAMWR plus 2 bytes per pixel). Each call stops before
 *   UI_BUDGET_BYTES (7500 bytes = 3.0 ms of SPI traffic); fields that did
 *   not fit are drawn on the next call, resuming where it stopped, so
 *   every field is refreshed within a few 5 Hz frames even when all of
 *   them change. The largest single item (a full 6 character scale 3
 *   readout, 5195 bytes) fits the budget, so the bound holds for every
 *   call after ui_init(). The annunciator and the mode are checked first
 *   on every call so a new WARNING is never delayed by numeric updates.
 *   ui_init() runs once at boot: st7789_init() (130 ms of reset and sleep
 *   out waits plus a 61 ms clear, 192 ms in the SIL) and the static frame
 *   with placeholders (about 33 ms). Together that is about 225 ms, too
 *   close to the 250 ms IWDG, so ui_init() kicks the watchdog once between
 *   the two bounded phases; the longest unkicked stretch is then the
 *   192 ms panel init. The caller kicks before and after ui_init().
 */
#include <stdbool.h>
#include <stdint.h>
#include <string.h>

#include "app.h"
#include "hal.h"
#include "rems_icd.h"
#include "st7789.h"

#define UI_BUDGET_BYTES 7500u
#define WIN_COST        11u

#define C_BG    RGB565(0, 0, 0)
#define C_BAR   RGB565(24, 32, 48)
#define C_LINE  RGB565(48, 60, 84)
#define C_LABEL RGB565(120, 150, 180)
#define C_TEXT  RGB565(235, 235, 235)
#define C_DIM   RGB565(96, 96, 96)
#define C_OK    RGB565(0, 170, 70)
#define C_AMBER RGB565(255, 176, 0)
#define C_RED   RGB565(230, 20, 20)
#define C_BLUE  RGB565(90, 160, 255)
#define C_BLACK RGB565(0, 0, 0)
#define C_WHITE RGB565(255, 255, 255)

/* Warning class faults, ICD section 6. */
#define FAULT_WARNING_CLASS ((1ul << REMS_F_EXC_OC) | (1ul << REMS_F_V5_TOL) | \
    (1ul << REMS_F_VBUS_OV) | (1ul << REMS_F_IBUS_OC) | (1ul << REMS_F_ADS_COMM) | \
    (1ul << REMS_F_TC1_COMM) | (1ul << REMS_F_TC2_COMM) | (1ul << REMS_F_INA_COMM) | \
    (1ul << REMS_F_MCU_OVERT) | (1ul << REMS_F_VDDA_TOL))

#define BOX_X 132u
#define BOX_W 108u
#define BOX_H 24u

enum {
    F_MASTER, F_MODE, F_FAULT,
    F_TC1, F_TC2, F_P1, F_P2,
    F_AIN3, F_AIN4, F_VBUS, F_IBUS, F_V5, F_VEXC, F_CJ1, F_CJ2,
    F_STATUS, F_COUNT
};
#define F_FIRST_RR F_FAULT

typedef struct {
    uint16_t x, y;
    uint8_t  scale;
    uint8_t  width;     /* characters                         */
    int8_t   ch;        /* channel index, -1 for text fields  */
    uint8_t  decimals;
    uint16_t bg;
} field_t;

static const field_t k_field[F_COUNT] = {
    [F_MASTER] = {BOX_X, 0, 2, 7, -1, 0, C_BG},
    [F_MODE]   = {4, 4, 2, 7, -1, 0, C_BAR},
    [F_FAULT]  = {76, 30, 2, 8, -1, 0, C_BG},
    [F_TC1]    = {6, 76, 3, 6, REMS_CH_TC1, 1, C_BG},
    [F_TC2]    = {126, 76, 3, 6, REMS_CH_TC2, 1, C_BG},
    [F_P1]     = {6, 130, 3, 6, REMS_CH_AIN1, 1, C_BG},
    [F_P2]     = {126, 130, 3, 6, REMS_CH_AIN2, 1, C_BG},
    [F_AIN3]   = {4, 178, 2, 7, REMS_CH_AIN3, 1, C_BG},
    [F_AIN4]   = {124, 178, 2, 7, REMS_CH_AIN4, 1, C_BG},
    [F_VBUS]   = {4, 208, 2, 7, REMS_CH_VBUS, 2, C_BG},
    [F_IBUS]   = {124, 208, 2, 7, REMS_CH_IBUS, 3, C_BG},
    [F_V5]     = {4, 238, 2, 7, REMS_CH_V5, 2, C_BG},
    [F_VEXC]   = {124, 238, 2, 7, REMS_CH_VEXC, 2, C_BG},
    [F_CJ1]    = {4, 268, 2, 7, REMS_CH_CJ1, 1, C_BG},
    [F_CJ2]    = {124, 268, 2, 7, REMS_CH_CJ2, 1, C_BG},
    [F_STATUS] = {4, 300, 1, 24, -1, 0, C_BG},
};

typedef struct {
    char     text[32];
    uint16_t fg, bg;
} shown_t;

static shown_t  s_shown[F_COUNT];
static unsigned s_rr = F_FIRST_RR;

/* ------------------------------------------------------- formatting */
static void pad_right_align(char *out, unsigned width, const char *s)
{
    unsigned n = (unsigned)strlen(s);
    if (n > width) {
        n = width;
    }
    unsigned pad = width - n;
    memset(out, ' ', pad);
    memcpy(out + pad, s, n);
    out[width] = '\0';
}

static void pad_left_align(char *out, unsigned width, const char *s)
{
    unsigned n = (unsigned)strlen(s);
    if (n > width) {
        n = width;
    }
    memcpy(out, s, n);
    memset(out + n, ' ', width - n);
    out[width] = '\0';
}

/* Fixed point formatting without printf (no double on the target). */
static unsigned fmt_fixed(char *buf, float v, unsigned dec)
{
    static const float k_pow10[4] = {1.0f, 10.0f, 100.0f, 1000.0f};
    float a = v * k_pow10[dec];
    bool neg = a < 0.0f;
    if (neg) {
        a = -a;
    }
    uint32_t n = (uint32_t)(a + 0.5f);
    char tmp[16];
    unsigned k = 0;
    for (unsigned d = 0; d < dec; d++) {
        tmp[k++] = (char)('0' + n % 10u);
        n /= 10u;
    }
    if (dec) {
        tmp[k++] = '.';
    }
    do {
        tmp[k++] = (char)('0' + n % 10u);
        n /= 10u;
    } while (n && k < sizeof tmp - 1u);
    if (neg) {
        bool zero = true;
        for (unsigned i = 0; i < k; i++) {
            if (tmp[i] != '0' && tmp[i] != '.') {
                zero = false;
            }
        }
        if (!zero) {
            tmp[k++] = '-';
        }
    }
    for (unsigned i = 0; i < k; i++) {
        buf[i] = tmp[k - 1u - i];
    }
    buf[k] = '\0';
    return k;
}

static void fmt_value(char *out, unsigned width, float v, unsigned dec, bool valid)
{
    char tmp[24];
    if (!valid || !(v == v)) {
        pad_right_align(out, width, "----");
        return;
    }
    if (v > 999999.0f || v < -99999.0f) {
        pad_right_align(out, width, v > 0.0f ? "+OVR" : "-OVR");
        return;
    }
    for (int d = (int)dec; d >= 0; d--) {
        if (fmt_fixed(tmp, v, (unsigned)d) <= width) {
            pad_right_align(out, width, tmp);
            return;
        }
    }
    pad_right_align(out, width, v > 0.0f ? "+OVR" : "-OVR");
}

static void fmt_hex32(char *out, uint32_t v)
{
    static const char k_hex[] = "0123456789ABCDEF";
    for (int i = 7; i >= 0; i--) {
        out[i] = k_hex[v & 0xFu];
        v >>= 4;
    }
    out[8] = '\0';
}

static const char *mode_name(uint8_t m)
{
    static const char *const k_names[] = {"BOOT", "BIT", "MONITOR", "RECORD", "CAL", "SAFE"};
    return m < sizeof k_names / sizeof k_names[0] ? k_names[m] : "MODE?";
}

/* ------------------------------------------------- desired content */
typedef struct {
    char     text[32];
    uint16_t fg, bg;
} want_t;

static uint16_t value_colour(const rems_snapshot_t *s, int ch)
{
    uint16_t bit = (uint16_t)(1u << ch);
    if (!(s->valid_mask & bit)) {
        return C_DIM;
    }
    if (s->warning_mask & bit) {
        return C_RED;
    }
    if (s->caution_mask & bit) {
        return C_AMBER;
    }
    return C_TEXT;
}

static void wanted(const rems_snapshot_t *s, unsigned f, want_t *w)
{
    const field_t *fd = &k_field[f];
    w->bg = fd->bg;
    switch (f) {
    case F_MASTER:
        if (s->master == REMS_MASTER_WARNING) {
            strcpy(w->text, "WARNING");
            w->fg = C_WHITE;
            w->bg = C_RED;
        } else if (s->master == REMS_MASTER_CAUTION) {
            strcpy(w->text, "CAUTION");
            w->fg = C_BLACK;
            w->bg = C_AMBER;
        } else {
            strcpy(w->text, "NORMAL");
            w->fg = C_BLACK;
            w->bg = C_OK;
        }
        break;
    case F_MODE:
        pad_left_align(w->text, fd->width, mode_name(s->mode));
        w->fg = s->mode == REMS_MODE_SAFE ? C_RED : (s->mode == REMS_MODE_RECORD ? C_BLUE : C_WHITE);
        break;
    case F_FAULT:
        fmt_hex32(w->text, s->fault_mask);
        w->fg = (s->fault_mask & FAULT_WARNING_CLASS) ? C_RED : (s->fault_mask ? C_AMBER : C_OK);
        break;
    case F_STATUS: {
        char t[16], line[32];
        uint32_t ds = s->t_ms / 100u; /* tenths of a second, integer only */
        unsigned k = 0;
        t[k++] = (char)('0' + ds % 10u);
        t[k++] = '.';
        ds /= 10u;
        do {
            t[k++] = (char)('0' + ds % 10u);
            ds /= 10u;
        } while (ds && k < sizeof t - 1u);
        strcpy(line, "T+");
        for (unsigned i = 0; i < k; i++) {
            line[2u + i] = t[k - 1u - i];
        }
        line[2u + k] = '\0';
        strcat(line, "s  VALID ");
        char hx[9];
        fmt_hex32(hx, s->valid_mask);
        strcat(line, hx + 4);
        pad_left_align(w->text, fd->width, line);
        w->fg = C_LABEL;
        break;
    }
    default: {
        int ch = fd->ch;
        bool valid = (s->valid_mask >> ch) & 1u;
        fmt_value(w->text, fd->width, s->value[ch], fd->decimals, valid);
        w->fg = value_colour(s, ch);
        break;
    }
    }
}

/* --------------------------------------------------------- drawing */
static uint32_t text_cost(unsigned nchars, unsigned scale)
{
    return WIN_COST + (uint32_t)nchars * 6u * scale * 8u * scale * 2u;
}

static uint32_t box_cost(void)
{
    return 5u * WIN_COST + (uint32_t)BOX_W * BOX_H * 2u;
}

static bool same_colours(const shown_t *sh, const want_t *w)
{
    return sh->fg == w->fg && sh->bg == w->bg;
}

/* SPI bytes needed to bring field f from what is shown to w. */
static uint32_t pending_cost(unsigned f, const want_t *w)
{
    const shown_t *sh = &s_shown[f];
    if (f == F_MASTER) {
        return (strcmp(sh->text, w->text) == 0 && same_colours(sh, w)) ? 0u : box_cost();
    }
    const field_t *fd = &k_field[f];
    if (!same_colours(sh, w)) {
        return text_cost(fd->width, fd->scale);
    }
    uint32_t cost = 0;
    unsigned i = 0;
    while (i < fd->width) {
        if (sh->text[i] == w->text[i]) {
            i++;
            continue;
        }
        unsigned j = i;
        while (j < fd->width && sh->text[j] != w->text[j]) {
            j++;
        }
        cost += text_cost(j - i, fd->scale);
        i = j;
    }
    return cost;
}

static void draw_master(const want_t *w)
{
    unsigned len = (unsigned)strlen(w->text);
    unsigned tw = len * 12u;
    unsigned lx = (BOX_W - tw) / 2u;
    uint16_t y0 = 4u;
    st7789_fill(BOX_X, 0, BOX_W, y0, w->bg);
    st7789_fill(BOX_X, (uint16_t)(y0 + 16u), BOX_W, (uint16_t)(BOX_H - y0 - 16u), w->bg);
    st7789_fill(BOX_X, y0, (uint16_t)lx, 16u, w->bg);
    st7789_fill((uint16_t)(BOX_X + lx + tw), y0, (uint16_t)(BOX_W - lx - tw), 16u, w->bg);
    st7789_text((uint16_t)(BOX_X + lx), y0, w->text, w->fg, w->bg, 2);
}

static void draw_field(unsigned f, const want_t *w)
{
    shown_t *sh = &s_shown[f];
    if (f == F_MASTER) {
        draw_master(w);
    } else {
        const field_t *fd = &k_field[f];
        unsigned cw = 6u * fd->scale;
        bool all = !same_colours(sh, w);
        unsigned i = 0;
        while (i < fd->width) {
            if (!all && sh->text[i] == w->text[i]) {
                i++;
                continue;
            }
            unsigned j = i;
            while (j < fd->width && (all || sh->text[j] != w->text[j])) {
                j++;
            }
            char run[32];
            memcpy(run, &w->text[i], j - i);
            run[j - i] = '\0';
            st7789_text((uint16_t)(fd->x + i * cw), fd->y, run, w->fg, w->bg, fd->scale);
            i = j;
        }
    }
    memcpy(sh->text, w->text, sizeof sh->text);
    sh->fg = w->fg;
    sh->bg = w->bg;
}

/* Draws f if it fits the remaining budget. Returns false if it was
 * pending but did not fit. */
static bool try_field(const rems_snapshot_t *s, unsigned f, uint32_t *spent)
{
    want_t w;
    memset(&w, 0, sizeof w);
    wanted(s, f, &w);
    uint32_t cost = pending_cost(f, &w);
    if (cost == 0u) {
        return true;
    }
    if (*spent > 0u && *spent + cost > UI_BUDGET_BYTES) {
        return false;
    }
    draw_field(f, &w);
    *spent += cost;
    return true;
}

/* ------------------------------------------------------- public API */
static void label(uint16_t x, uint16_t y, const char *t, uint8_t scale)
{
    st7789_text(x, y, t, C_LABEL, C_BG, scale);
}

void ui_init(void)
{
    (void)st7789_init(); /* also clears the screen to black (C_BG) */
    hal_wdg_kick(); /* see the timing note at the top of this file */
    st7789_fill(0, 0, BOX_X, BOX_H, C_BAR);
    st7789_fill(0, 50, ST7789_W, 1, C_LINE);
    st7789_fill(0, 162, ST7789_W, 1, C_LINE);
    st7789_fill(0, 292, ST7789_W, 1, C_LINE);
    st7789_fill(119, 51, 1, 241, C_LINE);
    label(4, 30, "FLT 0x", 2);
    label(6, 56, "TC1 degC", 2);
    label(126, 56, "TC2 degC", 2);
    label(6, 110, "P1 kPa", 2);
    label(126, 110, "P2 kPa", 2);
    label(4, 168, "AIN3 %", 1);
    label(124, 168, "AIN4 %", 1);
    label(4, 198, "VBUS V", 1);
    label(124, 198, "IBUS A", 1);
    label(4, 228, "V5 V", 1);
    label(124, 228, "VEXC V", 1);
    label(4, 258, "CJ1 degC", 1);
    label(124, 258, "CJ2 degC", 1);

    /* Placeholders: every channel invalid, mode BOOT, master NORMAL. */
    rems_snapshot_t blank;
    memset(&blank, 0, sizeof blank);
    for (unsigned f = 0; f < F_COUNT; f++) {
        want_t w;
        memset(&w, 0, sizeof w);
        wanted(&blank, f, &w);
        memset(&s_shown[f], 0, sizeof s_shown[f]);
        s_shown[f].fg = (uint16_t)~w.fg; /* force a full draw */
        draw_field(f, &w);
    }
    s_rr = F_FIRST_RR;
}

void ui_render(const rems_snapshot_t *s)
{
    if (!s) {
        return;
    }
    uint32_t spent = 0;
    (void)try_field(s, F_MASTER, &spent);
    (void)try_field(s, F_MODE, &spent);
    const unsigned n = F_COUNT - F_FIRST_RR;
    for (unsigned k = 0; k < n; k++) {
        unsigned f = F_FIRST_RR + (s_rr - F_FIRST_RR + k) % n;
        if (!try_field(s, f, &spent)) {
            s_rr = f; /* resume here next call */
            return;
        }
    }
    s_rr = F_FIRST_RR + (s_rr - F_FIRST_RR + 1u) % n; /* rotate for fairness */
}
