/*
 * st7789.c : Sitronix ST7789V driver, 240 x 320 RGB565, SPI2 write only.
 *
 * From datasheet memory, verify: 01 SWRESET, 11 SLPOUT, 13 NORON,
 * 21 INVON, 29 DISPON, 2A CASET, 2B RASET, 2C RAMWR, 36 MADCTL,
 * 3A COLMOD (0x55 = RGB565). Hardware reset low pulse >= 10 us, then
 * 120 ms before commands; 5 ms after SLPOUT before the next command.
 * Pixel data high byte first. Many IPS modules also need INVON (and some
 * MADCTL BGR) for correct colours; that is module dependent, so both are
 * compile time options here and must be checked on the actual module.
 *
 * SPI cost model used by app/ui.c: every window costs 11 command and
 * parameter bytes (CASET 5, RASET 5, RAMWR 1) plus 2 bytes per pixel.
 * At 20 MHz one byte takes 0.4 us, so a full 240 x 320 frame (153600
 * bytes) takes about 61 ms.
 *
 * Text uses a built in 5 x 7 ASCII font (32..126) in a 6 x 8 cell, scaled
 * by an integer factor. Characters outside the range draw as '?'.
 */
#include "st7789.h"
#include "hal.h"

#ifndef ST7789_INVERT
#define ST7789_INVERT 0  /* set to 1 if the module shows inverted colours */
#endif
#ifndef ST7789_MADCTL
#define ST7789_MADCTL 0x00u /* portrait, RGB order; 0x08 for BGR modules  */
#endif

#define C_SWRESET 0x01u
#define C_SLPOUT  0x11u
#define C_NORON   0x13u
#define C_INVOFF  0x20u
#define C_INVON   0x21u
#define C_DISPON  0x29u
#define C_CASET   0x2Au
#define C_RASET   0x2Bu
#define C_RAMWR   0x2Cu
#define C_MADCTL  0x36u
#define C_COLMOD  0x3Au

#define CHUNK_PX  64u

/* Classic 5 x 7 font, column major, bit 0 = top row. Bit 7 (the spacing
 * row of the 6 x 8 cell) carries the descenders of g, j, p, q and y. */
static const uint8_t k_font[95][5] = {
    {0x00, 0x00, 0x00, 0x00, 0x00}, /* ' ' */
    {0x00, 0x00, 0x5F, 0x00, 0x00}, /* !   */
    {0x00, 0x07, 0x00, 0x07, 0x00}, /* "   */
    {0x14, 0x7F, 0x14, 0x7F, 0x14}, /* #   */
    {0x24, 0x2A, 0x7F, 0x2A, 0x12}, /* $   */
    {0x23, 0x13, 0x08, 0x64, 0x62}, /* %   */
    {0x36, 0x49, 0x55, 0x22, 0x50}, /* &   */
    {0x00, 0x05, 0x03, 0x00, 0x00}, /* '   */
    {0x00, 0x1C, 0x22, 0x41, 0x00}, /* (   */
    {0x00, 0x41, 0x22, 0x1C, 0x00}, /* )   */
    {0x14, 0x08, 0x3E, 0x08, 0x14}, /* *   */
    {0x08, 0x08, 0x3E, 0x08, 0x08}, /* +   */
    {0x00, 0x50, 0x30, 0x00, 0x00}, /* ,   */
    {0x08, 0x08, 0x08, 0x08, 0x08}, /* -   */
    {0x00, 0x60, 0x60, 0x00, 0x00}, /* .   */
    {0x20, 0x10, 0x08, 0x04, 0x02}, /* /   */
    {0x3E, 0x51, 0x49, 0x45, 0x3E}, /* 0   */
    {0x00, 0x42, 0x7F, 0x40, 0x00}, /* 1   */
    {0x42, 0x61, 0x51, 0x49, 0x46}, /* 2   */
    {0x21, 0x41, 0x45, 0x4B, 0x31}, /* 3   */
    {0x18, 0x14, 0x12, 0x7F, 0x10}, /* 4   */
    {0x27, 0x45, 0x45, 0x45, 0x39}, /* 5   */
    {0x3C, 0x4A, 0x49, 0x49, 0x30}, /* 6   */
    {0x01, 0x71, 0x09, 0x05, 0x03}, /* 7   */
    {0x36, 0x49, 0x49, 0x49, 0x36}, /* 8   */
    {0x06, 0x49, 0x49, 0x29, 0x1E}, /* 9   */
    {0x00, 0x36, 0x36, 0x00, 0x00}, /* :   */
    {0x00, 0x56, 0x36, 0x00, 0x00}, /* ;   */
    {0x08, 0x14, 0x22, 0x41, 0x00}, /* <   */
    {0x14, 0x14, 0x14, 0x14, 0x14}, /* =   */
    {0x00, 0x41, 0x22, 0x14, 0x08}, /* >   */
    {0x02, 0x01, 0x51, 0x09, 0x06}, /* ?   */
    {0x32, 0x49, 0x79, 0x41, 0x3E}, /* @   */
    {0x7E, 0x11, 0x11, 0x11, 0x7E}, /* A   */
    {0x7F, 0x49, 0x49, 0x49, 0x36}, /* B   */
    {0x3E, 0x41, 0x41, 0x41, 0x22}, /* C   */
    {0x7F, 0x41, 0x41, 0x22, 0x1C}, /* D   */
    {0x7F, 0x49, 0x49, 0x49, 0x41}, /* E   */
    {0x7F, 0x09, 0x09, 0x09, 0x01}, /* F   */
    {0x3E, 0x41, 0x49, 0x49, 0x7A}, /* G   */
    {0x7F, 0x08, 0x08, 0x08, 0x7F}, /* H   */
    {0x00, 0x41, 0x7F, 0x41, 0x00}, /* I   */
    {0x20, 0x40, 0x41, 0x3F, 0x01}, /* J   */
    {0x7F, 0x08, 0x14, 0x22, 0x41}, /* K   */
    {0x7F, 0x40, 0x40, 0x40, 0x40}, /* L   */
    {0x7F, 0x02, 0x0C, 0x02, 0x7F}, /* M   */
    {0x7F, 0x04, 0x08, 0x10, 0x7F}, /* N   */
    {0x3E, 0x41, 0x41, 0x41, 0x3E}, /* O   */
    {0x7F, 0x09, 0x09, 0x09, 0x06}, /* P   */
    {0x3E, 0x41, 0x51, 0x21, 0x5E}, /* Q   */
    {0x7F, 0x09, 0x19, 0x29, 0x46}, /* R   */
    {0x46, 0x49, 0x49, 0x49, 0x31}, /* S   */
    {0x01, 0x01, 0x7F, 0x01, 0x01}, /* T   */
    {0x3F, 0x40, 0x40, 0x40, 0x3F}, /* U   */
    {0x1F, 0x20, 0x40, 0x20, 0x1F}, /* V   */
    {0x3F, 0x40, 0x38, 0x40, 0x3F}, /* W   */
    {0x63, 0x14, 0x08, 0x14, 0x63}, /* X   */
    {0x07, 0x08, 0x70, 0x08, 0x07}, /* Y   */
    {0x61, 0x51, 0x49, 0x45, 0x43}, /* Z   */
    {0x00, 0x7F, 0x41, 0x41, 0x00}, /* [   */
    {0x02, 0x04, 0x08, 0x10, 0x20}, /* \   */
    {0x00, 0x41, 0x41, 0x7F, 0x00}, /* ]   */
    {0x04, 0x02, 0x01, 0x02, 0x04}, /* ^   */
    {0x40, 0x40, 0x40, 0x40, 0x40}, /* _   */
    {0x00, 0x01, 0x02, 0x04, 0x00}, /* `   */
    {0x20, 0x54, 0x54, 0x54, 0x78}, /* a   */
    {0x7F, 0x48, 0x44, 0x44, 0x38}, /* b   */
    {0x38, 0x44, 0x44, 0x44, 0x20}, /* c   */
    {0x38, 0x44, 0x44, 0x48, 0x7F}, /* d   */
    {0x38, 0x54, 0x54, 0x54, 0x18}, /* e   */
    {0x08, 0x7E, 0x09, 0x01, 0x02}, /* f   */
    {0x18, 0xA4, 0xA4, 0xA4, 0x7C}, /* g   */
    {0x7F, 0x08, 0x04, 0x04, 0x78}, /* h   */
    {0x00, 0x44, 0x7D, 0x40, 0x00}, /* i   */
    {0x40, 0x80, 0x84, 0x7D, 0x00}, /* j   */
    {0x7F, 0x10, 0x28, 0x44, 0x00}, /* k   */
    {0x00, 0x41, 0x7F, 0x40, 0x00}, /* l   */
    {0x7C, 0x04, 0x18, 0x04, 0x78}, /* m   */
    {0x7C, 0x08, 0x04, 0x04, 0x78}, /* n   */
    {0x38, 0x44, 0x44, 0x44, 0x38}, /* o   */
    {0xFC, 0x24, 0x24, 0x24, 0x18}, /* p   */
    {0x18, 0x24, 0x24, 0x18, 0xFC}, /* q   */
    {0x7C, 0x08, 0x04, 0x04, 0x08}, /* r   */
    {0x48, 0x54, 0x54, 0x54, 0x20}, /* s   */
    {0x04, 0x3F, 0x44, 0x40, 0x20}, /* t   */
    {0x3C, 0x40, 0x40, 0x20, 0x7C}, /* u   */
    {0x1C, 0x20, 0x40, 0x20, 0x1C}, /* v   */
    {0x3C, 0x40, 0x30, 0x40, 0x3C}, /* w   */
    {0x44, 0x28, 0x10, 0x28, 0x44}, /* x   */
    {0x1C, 0xA0, 0xA0, 0xA0, 0x7C}, /* y   */
    {0x44, 0x64, 0x54, 0x4C, 0x44}, /* z   */
    {0x00, 0x08, 0x36, 0x41, 0x00}, /* {   */
    {0x00, 0x00, 0x7F, 0x00, 0x00}, /* |   */
    {0x00, 0x41, 0x36, 0x08, 0x00}, /* }   */
    {0x08, 0x04, 0x08, 0x10, 0x08}, /* ~   */
};

static void dc(bool data) { hal_out(HAL_OUT_LCD_DC, data); }

static void send(const uint8_t *b, size_t n) { (void)hal_spi_xfer(HAL_SPI_LCD, b, NULL, n); }

/* Within an open CS frame: command byte then parameters. */
static void cmd(uint8_t c, const uint8_t *p, size_t n)
{
    dc(false);
    send(&c, 1u);
    if (n) {
        dc(true);
        send(p, n);
    }
}

static void cmd1(uint8_t c)
{
    if (hal_spi_begin(HAL_SPI_LCD) != 0) {
        return;
    }
    cmd(c, NULL, 0u);
    hal_spi_end(HAL_SPI_LCD);
}

/* Opens a CS frame, sets the window and leaves the bus in RAMWR data mode.
 * Returns false (and nothing open) when the window is empty or off screen. */
static bool window(uint16_t x, uint16_t y, uint16_t w, uint16_t h)
{
    if (w == 0u || h == 0u || x >= ST7789_W || y >= ST7789_H) {
        return false;
    }
    uint16_t x1 = (uint16_t)(x + w - 1u), y1 = (uint16_t)(y + h - 1u);
    const uint8_t ca[4] = {(uint8_t)(x >> 8), (uint8_t)x, (uint8_t)(x1 >> 8), (uint8_t)x1};
    const uint8_t ra[4] = {(uint8_t)(y >> 8), (uint8_t)y, (uint8_t)(y1 >> 8), (uint8_t)y1};
    if (hal_spi_begin(HAL_SPI_LCD) != 0) {
        return false;
    }
    cmd(C_CASET, ca, 4u);
    cmd(C_RASET, ra, 4u);
    cmd(C_RAMWR, NULL, 0u);
    dc(true);
    return true;
}

static uint16_t clip_w(uint16_t x, uint16_t w)
{
    if (x >= ST7789_W) {
        return 0;
    }
    return (uint16_t)(w > ST7789_W - x ? ST7789_W - x : w);
}

static uint16_t clip_h(uint16_t y, uint16_t h)
{
    if (y >= ST7789_H) {
        return 0;
    }
    return (uint16_t)(h > ST7789_H - y ? ST7789_H - y : h);
}

int st7789_init(void)
{
    hal_out(HAL_OUT_LCD_BL, false);
    hal_out(HAL_OUT_LCD_DC, false);
    hal_out(HAL_OUT_LCD_RST, true);
    hal_delay_us(20u);
    hal_out(HAL_OUT_LCD_RST, false);
    hal_delay_us(120000u);

    cmd1(C_SLPOUT);
    hal_delay_us(10000u);
    if (hal_spi_begin(HAL_SPI_LCD) != 0) {
        return -1;
    }
    const uint8_t colmod = 0x55u;
    const uint8_t madctl = (uint8_t)ST7789_MADCTL;
    cmd(C_COLMOD, &colmod, 1u);
    cmd(C_MADCTL, &madctl, 1u);
    cmd(ST7789_INVERT ? C_INVON : C_INVOFF, NULL, 0u);
    cmd(C_NORON, NULL, 0u);
    hal_spi_end(HAL_SPI_LCD);
    st7789_fill(0, 0, ST7789_W, ST7789_H, 0x0000u);
    cmd1(C_DISPON);
    hal_out(HAL_OUT_LCD_BL, true);
    return 0;
}

void st7789_fill(uint16_t x, uint16_t y, uint16_t w, uint16_t h, uint16_t c)
{
    w = clip_w(x, w);
    h = clip_h(y, h);
    if (!window(x, y, w, h)) {
        return;
    }
    uint8_t buf[CHUNK_PX * 2u];
    for (unsigned i = 0; i < CHUNK_PX; i++) {
        buf[2u * i] = (uint8_t)(c >> 8);
        buf[2u * i + 1u] = (uint8_t)c;
    }
    uint32_t left = (uint32_t)w * h;
    while (left) {
        uint32_t n = left < CHUNK_PX ? left : CHUNK_PX;
        send(buf, (size_t)n * 2u);
        left -= n;
    }
    hal_spi_end(HAL_SPI_LCD);
}

void st7789_blit(uint16_t x, uint16_t y, uint16_t w, uint16_t h, const uint16_t *px)
{
    uint16_t cw = clip_w(x, w), ch = clip_h(y, h);
    if (!px || !window(x, y, cw, ch)) {
        return;
    }
    uint8_t buf[CHUNK_PX * 2u];
    for (uint16_t r = 0; r < ch; r++) {
        const uint16_t *row = px + (uint32_t)r * w;
        uint16_t c0 = 0;
        while (c0 < cw) {
            unsigned n = (unsigned)(cw - c0) < CHUNK_PX ? (unsigned)(cw - c0) : CHUNK_PX;
            for (unsigned i = 0; i < n; i++) {
                buf[2u * i] = (uint8_t)(row[c0 + i] >> 8);
                buf[2u * i + 1u] = (uint8_t)row[c0 + i];
            }
            send(buf, (size_t)n * 2u);
            c0 = (uint16_t)(c0 + n);
        }
    }
    hal_spi_end(HAL_SPI_LCD);
}

static const uint8_t *glyph(char ch)
{
    unsigned c = (unsigned char)ch;
    if (c < 32u || c > 126u) {
        c = '?';
    }
    return k_font[c - 32u];
}

void st7789_text(uint16_t x, uint16_t y, const char *s, uint16_t fg, uint16_t bg, uint8_t scale)
{
    if (!s || scale == 0u) {
        return;
    }
    unsigned cw = 6u * scale, chh = 8u * scale;
    unsigned n = 0;
    while (s[n]) {
        n++;
    }
    if (x >= ST7789_W || y >= ST7789_H || n == 0u) {
        return;
    }
    unsigned fit = (ST7789_W - x) / cw;  /* whole characters only */
    if (n > fit) {
        n = fit;
    }
    if (n == 0u) {
        return;
    }
    uint16_t w = (uint16_t)(n * cw);
    uint16_t h = clip_h(y, (uint16_t)chh);
    if (!window(x, y, w, h)) {
        return;
    }
    const uint8_t fh = (uint8_t)(fg >> 8), fl = (uint8_t)fg;
    const uint8_t bh = (uint8_t)(bg >> 8), bl = (uint8_t)bg;
    uint8_t line[ST7789_W * 2u];
    for (unsigned py = 0; py < h; py++) {
        unsigned gy = py / scale;
        unsigned k = 0;
        for (unsigned i = 0; i < n; i++) {
            const uint8_t *g = glyph(s[i]);
            for (unsigned gx = 0; gx < 6u; gx++) {
                bool on = gx < 5u && ((g[gx] >> gy) & 1u);
                for (unsigned r = 0; r < scale; r++) {
                    line[k++] = on ? fh : bh;
                    line[k++] = on ? fl : bl;
                }
            }
        }
        send(line, k);
    }
    hal_spi_end(HAL_SPI_LCD);
}
