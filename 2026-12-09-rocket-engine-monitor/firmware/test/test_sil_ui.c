/* test_sil_ui.c : display page (app/ui.c) on the ST7789 model: content,
 * colours, "----" for invalid channels and the per call SPI budget. */
#include <math.h>
#include <string.h>
#include "app.h"
#include "hal.h"
#include "sim.h"
#include "st7789.h"
#include "tst.h"

/* Mirrors of the ui.c palette and layout (the test checks the contract
 * described in its header comment). */
#define C_BG    RGB565(0, 0, 0)
#define C_BAR   RGB565(24, 32, 48)
#define C_TEXT  RGB565(235, 235, 235)
#define C_DIM   RGB565(96, 96, 96)
#define C_OK    RGB565(0, 170, 70)
#define C_AMBER RGB565(255, 176, 0)
#define C_RED   RGB565(230, 20, 20)
#define C_BLACK RGB565(0, 0, 0)
#define C_WHITE RGB565(255, 255, 255)
#define BUDGET  7500u

static uint64_t worst;

static void setup(void)
{
    sim_cfg_t cfg = {.seed = 4u};
    TST_ASSERT(sim_init(&cfg) == 0);
    sim_signals_t sig;
    memset(&sig, 0, sizeof sig);
    sim_override(&sig);
    ui_init();
}

static uint64_t render(const rems_snapshot_t *s)
{
    uint64_t b0 = sim_lcd_bytes();
    ui_render(s);
    uint64_t d = sim_lcd_bytes() - b0;
    if (d > worst) {
        worst = d;
    }
    return d;
}

/* Renders until nothing is left to draw. Returns the number of calls. */
static int settle(const rems_snapshot_t *s)
{
    for (int i = 1; i <= 50; i++) {
        if (render(s) == 0u) {
            return i;
        }
    }
    return -1;
}

/* True if the glass already shows exactly this text at (x, y): drawing it
 * again must not change a single pixel. */
static bool shows(uint16_t x, uint16_t y, const char *t, uint16_t fg, uint16_t bg, uint8_t scale)
{
    static uint16_t before[240 * 32];
    unsigned w = (unsigned)strlen(t) * 6u * scale, h = 8u * scale;
    for (unsigned j = 0; j < h; j++) {
        for (unsigned i = 0; i < w; i++) {
            before[j * w + i] = sim_lcd_pixel(x + i, y + j);
        }
    }
    st7789_text(x, y, t, fg, bg, scale);
    bool same = true;
    for (unsigned j = 0; j < h; j++) {
        for (unsigned i = 0; i < w; i++) {
            if (sim_lcd_pixel(x + i, y + j) != before[j * w + i]) {
                same = false;
            }
        }
    }
    return same;
}

static void nominal(rems_snapshot_t *s)
{
    memset(s, 0, sizeof *s);
    s->t_ms = 27800;
    s->mode = REMS_MODE_MONITOR;
    s->master = REMS_MASTER_NORMAL;
    s->valid_mask = 0x3FFF;
    const float v[REMS_CH_COUNT] = {120.06f, 64.2f, 60.12f, -4.44f, 35.0f, 62.0f, 12.0f,
                                    0.2013f, 2.41f, 5.02f, 4.99f, 25.1f, 25.4f, 36.5f};
    memcpy(s->value, v, sizeof v);
}

static void test_boot_screen(void)
{
    setup();
    TST_ASSERT(sim_st7789()->display_on);
    TST_ASSERT(sim_out_state(HAL_OUT_LCD_BL));
    TST_EQ(sim_lcd_pixel(134, 1), C_OK);              /* annunciator box */
    TST_EQ(sim_lcd_pixel(2, 2), C_BAR);               /* top bar         */
    TST_ASSERT(shows(4, 4, "BOOT   ", C_WHITE, C_BAR, 2));
    TST_ASSERT(shows(6, 76, "  ----", C_DIM, C_BG, 3));
    TST_ASSERT(shows(76, 30, "00000000", C_OK, C_BG, 2));
}

static void test_nominal_page(void)
{
    setup();
    rems_snapshot_t s;
    nominal(&s);
    int calls = settle(&s);
    TST_ASSERT(calls > 1 && calls < 20);  /* spread over several 5 Hz frames */
    TST_ASSERT(shows(4, 4, "MONITOR", C_WHITE, C_BAR, 2));
    TST_ASSERT(shows(6, 76, " 120.1", C_TEXT, C_BG, 3));
    TST_ASSERT(shows(126, 76, "  64.2", C_TEXT, C_BG, 3));
    TST_ASSERT(shows(6, 130, "  60.1", C_TEXT, C_BG, 3));
    TST_ASSERT(shows(126, 130, "  -4.4", C_TEXT, C_BG, 3));
    TST_ASSERT(shows(4, 208, "  12.00", C_TEXT, C_BG, 2));
    TST_ASSERT(shows(124, 208, "  0.201", C_TEXT, C_BG, 2));
    TST_ASSERT(shows(4, 238, "   5.02", C_TEXT, C_BG, 2));
    TST_ASSERT(shows(4, 300, "T+27.8s  VALID 3FFF     ", RGB565(120, 150, 180), C_BG, 1));
    TST_EQ(render(&s), 0);                 /* nothing changed: no traffic */
    /* one digit changes: one character window only */
    s.value[REMS_CH_TC1] = 120.24f;
    TST_EQ(render(&s), 11 + 18 * 24 * 2);
    TST_ASSERT(shows(6, 76, " 120.2", C_TEXT, C_BG, 3));
}

static void test_invalid_and_formats(void)
{
    setup();
    rems_snapshot_t s;
    nominal(&s);
    s.valid_mask = (uint16_t)(0x3FFF & ~(1u << REMS_CH_TC2) & ~(1u << REMS_CH_AIN4));
    s.value[REMS_CH_TC2] = NAN;
    s.value[REMS_CH_AIN1] = NAN;           /* valid bit but NaN: still "----" */
    s.value[REMS_CH_AIN2] = 1234567.0f;
    s.value[REMS_CH_TC1] = -1234.5f;
    s.value[REMS_CH_VBUS] = -0.004f;
    TST_ASSERT(settle(&s) > 0);
    TST_ASSERT(shows(126, 76, "  ----", C_DIM, C_BG, 3));
    TST_ASSERT(shows(124, 178, "   ----", C_DIM, C_BG, 2));
    TST_ASSERT(shows(6, 130, "  ----", C_TEXT, C_BG, 3));
    TST_ASSERT(shows(126, 130, "  +OVR", C_TEXT, C_BG, 3));
    TST_ASSERT(shows(6, 76, " -1235", C_TEXT, C_BG, 3));
    TST_ASSERT(shows(4, 208, "   0.00", C_TEXT, C_BG, 2));
    TST_ASSERT(shows(4, 300, "T+27.8s  VALID 3FDD     ", RGB565(120, 150, 180), C_BG, 1));
}

static void test_annunciator_priority_and_colours(void)
{
    setup();
    rems_snapshot_t s;
    nominal(&s);
    TST_ASSERT(settle(&s) > 0);
    /* WARNING plus every numeric field changing at once: the box must
     * turn red on the very first call. */
    s.master = REMS_MASTER_WARNING;
    s.mode = REMS_MODE_RECORD;
    s.warning_mask = (uint16_t)((1u << REMS_CH_TC1) | (1u << REMS_CH_VBUS));
    s.caution_mask = (uint16_t)(1u << REMS_CH_AIN3);
    s.fault_mask = (1u << REMS_F_TC2_OPEN) | (1u << REMS_F_EXC_OC);
    for (int i = 0; i < REMS_CH_COUNT; i++) {
        s.value[i] += 11.11f;
    }
    uint64_t b = render(&s);
    TST_ASSERT(b <= BUDGET);
    TST_EQ(sim_lcd_pixel(134, 1), C_RED);
    TST_ASSERT(shows(132 + 12, 4, "WARNING", C_WHITE, C_RED, 2));
    TST_ASSERT(settle(&s) > 0);
    TST_ASSERT(shows(6, 76, " 131.2", C_RED, C_BG, 3));    /* warning: red   */
    TST_ASSERT(shows(4, 178, "   46.1", C_AMBER, C_BG, 2)); /* caution: amber */
    TST_ASSERT(shows(76, 30, "00000104", C_RED, C_BG, 2));  /* EXC_OC is warning class */
    TST_ASSERT(shows(4, 4, "RECORD ", RGB565(90, 160, 255), C_BAR, 2));
    s.master = REMS_MASTER_CAUTION;
    s.warning_mask = 0;
    s.fault_mask = 1u << REMS_F_TC2_OPEN;
    TST_ASSERT(settle(&s) > 0);
    TST_EQ(sim_lcd_pixel(134, 1), C_AMBER);
    TST_ASSERT(shows(132 + 12, 4, "CAUTION", C_BLACK, C_AMBER, 2));
    TST_ASSERT(shows(76, 30, "00000004", C_AMBER, C_BG, 2));
    TST_ASSERT(shows(6, 76, " 131.2", C_TEXT, C_BG, 3));
    s.master = REMS_MASTER_NORMAL;
    TST_ASSERT(settle(&s) > 0);
    TST_ASSERT(shows(132 + 18, 4, "NORMAL", C_BLACK, C_OK, 2));
}

static void test_budget_worst_case(void)
{
    setup();
    worst = 0;
    rems_snapshot_t s;
    nominal(&s);
    uint32_t x = 12345u;
    for (int k = 0; k < 200; k++) {
        /* every value, mask and the mode change on every call */
        for (int i = 0; i < REMS_CH_COUNT; i++) {
            x = x * 1103515245u + 12345u;
            s.value[i] = (float)(x % 200000u) * 0.01f - 999.0f;
        }
        s.t_ms += 200;
        s.mode = (uint8_t)(k % 6);
        s.master = (uint8_t)(k % 3);
        s.fault_mask = x;
        s.valid_mask = (uint16_t)(x >> 7);
        s.warning_mask = (uint16_t)(x >> 3);
        s.caution_mask = (uint16_t)(x >> 5);
        render(&s);
    }
    TST_ASSERT(worst <= BUDGET); /* 3.0 ms at 20 MHz */
    TST_ASSERT(worst > BUDGET / 2u);
    /* and it catches up once the data stop changing */
    nominal(&s);
    TST_ASSERT(settle(&s) > 0);
    TST_ASSERT(shows(6, 76, " 120.1", C_TEXT, C_BG, 3));
    TST_ASSERT(shows(124, 208, "  0.201", C_TEXT, C_BG, 2));
    ui_render(NULL); /* tolerated */
    TST_EQ(sim_st7789()->n_violations, 0);
    TST_EQ(sim_st7789()->n_clipped, 0);
    TST_EQ(sim_spi_errors(), 0);
}

int main(void)
{
    TST_RUN(test_boot_screen);
    TST_RUN(test_nominal_page);
    TST_RUN(test_invalid_and_formats);
    TST_RUN(test_annunciator_priority_and_colours);
    TST_RUN(test_budget_worst_case);
    printf("  worst ui_render SPI traffic %llu bytes (%.2f ms at 20 MHz)\n",
           (unsigned long long)worst, (double)worst * 0.4e-3);
    sim_shutdown();
    return TST_DONE();
}
