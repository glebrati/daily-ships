/* test_drv_st7789.c : ST7789V driver against the display model. */
#include <stdio.h>
#include <string.h>
#include "hal.h"
#include "sim.h"
#include "st7789.h"
#include "tst.h"

#define PPM "build/test_drv_st7789.ppm"
#define RED   RGB565(255, 0, 0)
#define GREEN RGB565(0, 255, 0)
#define WHITE RGB565(255, 255, 255)

static void setup(void)
{
    sim_cfg_t cfg = {.seed = 9u};
    TST_ASSERT(sim_init(&cfg) == 0);
    sim_signals_t sig;
    memset(&sig, 0, sizeof sig);
    sig.v5_v = 5.0f;
    sim_override(&sig);
    TST_EQ(st7789_init(), 0);
}

static void test_init(void)
{
    setup();
    st7789m_t *m = sim_st7789();
    TST_ASSERT(m->display_on);
    TST_ASSERT(!m->sleeping);
    TST_EQ(m->colmod, 0x55);
    TST_EQ(m->madctl, 0x00);
    TST_EQ(m->n_violations, 0);
    TST_ASSERT(sim_out_state(HAL_OUT_LCD_BL));
    TST_ASSERT(!sim_out_state(HAL_OUT_LCD_RST));
    TST_EQ(sim_lcd_pixel(0, 0), 0);
    TST_EQ(sim_lcd_pixel(239, 319), 0);
    TST_EQ(sim_spi_errors(), 0);
}

static void test_fill_and_cost(void)
{
    setup();
    uint64_t b0 = sim_lcd_bytes();
    uint64_t t0 = sim_now_ns();
    st7789_fill(10, 20, 30, 40, RED);
    TST_EQ(sim_lcd_bytes() - b0, 11 + 30 * 40 * 2);
    TST_EQ(sim_lcd_pixel(10, 20), RED);
    TST_EQ(sim_lcd_pixel(39, 59), RED);
    TST_EQ(sim_lcd_pixel(40, 59), 0);
    TST_EQ(sim_lcd_pixel(39, 60), 0);
    TST_EQ(sim_lcd_pixel(9, 20), 0);
    /* 0.4 us per byte at 20 MHz */
    TST_NEAR((double)(sim_now_ns() - t0), (11 + 2400) * 400.0, 20000.0);
    /* full frame: about 61 ms, the reason ui.c only redraws what changed */
    b0 = sim_lcd_bytes();
    t0 = sim_now_ns();
    st7789_fill(0, 0, ST7789_W, ST7789_H, GREEN);
    TST_EQ(sim_lcd_bytes() - b0, 11 + 240 * 320 * 2);
    TST_NEAR((double)(sim_now_ns() - t0) * 1e-6, 61.4, 0.5);
}

static void test_clipping(void)
{
    setup();
    st7789_fill(230, 310, 50, 50, RED);
    TST_EQ(sim_lcd_pixel(239, 319), RED);
    TST_EQ(sim_lcd_pixel(229, 319), 0);
    TST_EQ(sim_st7789()->n_clipped, 0);
    st7789_fill(240, 0, 10, 10, RED); /* fully off screen: nothing sent */
    TST_EQ(sim_st7789()->n_clipped, 0);
    /* text: only whole characters that fit */
    uint64_t b0 = sim_lcd_bytes();
    st7789_text(228, 0, "ABC", WHITE, 0, 1);
    TST_EQ(sim_lcd_bytes() - b0, 11 + 2 * 6 * 8 * 2);
}

static void test_text_glyph(void)
{
    setup();
    /* 'A' = {0x7E, 0x11, 0x11, 0x11, 0x7E}: column 0 rows 1..6 set */
    st7789_text(0, 0, "A", WHITE, RED, 1);
    TST_EQ(sim_lcd_pixel(0, 0), RED);
    for (unsigned y = 1; y <= 6; y++) {
        TST_EQ(sim_lcd_pixel(0, y), WHITE);
    }
    TST_EQ(sim_lcd_pixel(0, 7), RED);
    TST_EQ(sim_lcd_pixel(2, 0), WHITE); /* top bar of the A */
    TST_EQ(sim_lcd_pixel(5, 3), RED);   /* spacing column */
    TST_EQ(sim_lcd_pixel(6, 3), 0);     /* outside the cell */
    /* scale 3: each font pixel becomes 3 x 3 */
    st7789_text(0, 100, "A", WHITE, RED, 3);
    TST_EQ(sim_lcd_pixel(0, 100 + 3), WHITE);
    TST_EQ(sim_lcd_pixel(2, 100 + 5), WHITE);
    TST_EQ(sim_lcd_pixel(0, 100 + 2), RED);
    TST_EQ(sim_lcd_pixel(17, 100 + 23), RED);
    TST_EQ(sim_lcd_pixel(18, 100 + 10), 0);
    /* out of range characters are drawn as '?' */
    uint64_t b0 = sim_lcd_bytes();
    st7789_text(0, 200, "\x01", WHITE, 0, 1);
    TST_EQ(sim_lcd_bytes() - b0, 11 + 6 * 8 * 2);
}

static void test_blit(void)
{
    setup();
    const uint16_t px[6] = {RED, GREEN, WHITE, 1, 2, 3};
    st7789_blit(100, 100, 3, 2, px);
    TST_EQ(sim_lcd_pixel(100, 100), RED);
    TST_EQ(sim_lcd_pixel(102, 100), WHITE);
    TST_EQ(sim_lcd_pixel(100, 101), 1);
    TST_EQ(sim_lcd_pixel(102, 101), 3);
    TST_EQ(sim_lcd_pixel(103, 101), 0);
}

static void test_ppm_dump(void)
{
    setup();
    st7789_fill(0, 0, 1, 1, RGB565(255, 128, 0));
    TST_EQ(sim_lcd_dump_ppm(PPM), 0);
    FILE *f = fopen(PPM, "rb");
    TST_ASSERT(f != NULL);
    if (!f) {
        return;
    }
    char hdr[16] = {0};
    TST_ASSERT(fread(hdr, 1, 15, f) == 15);
    TST_EQ(memcmp(hdr, "P6\n240 320\n255\n", 15), 0);
    unsigned char rgb[3];
    TST_ASSERT(fread(rgb, 1, 3, f) == 3);
    TST_EQ(rgb[0], 255);
    TST_EQ(rgb[1], 130); /* 6 bit green 32 expanded */
    TST_EQ(rgb[2], 0);
    TST_EQ(fseek(f, 0, SEEK_END), 0);
    TST_EQ(ftell(f), 15 + 240 * 320 * 3);
    fclose(f);
    remove(PPM);
    /* backlight off shows a black panel */
    hal_out(HAL_OUT_LCD_BL, false);
    TST_EQ(sim_lcd_pixel(0, 0), 0);
}

int main(void)
{
    TST_RUN(test_init);
    TST_RUN(test_fill_and_cost);
    TST_RUN(test_clipping);
    TST_RUN(test_text_glyph);
    TST_RUN(test_blit);
    TST_RUN(test_ppm_dump);
    sim_shutdown();
    return TST_DONE();
}
