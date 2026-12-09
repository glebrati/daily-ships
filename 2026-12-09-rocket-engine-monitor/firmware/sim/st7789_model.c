/*
 * st7789_model.c : model of the Sitronix ST7789V display controller with a
 * 240 x 320 RGB565 frame buffer (host SIL only). Write only, as on the
 * board (SPI2 has no MISO).
 *
 * From datasheet memory, verify:
 *   01 SWRESET, 10 SLPIN, 11 SLPOUT, 13 NORON, 20 INVOFF, 21 INVON,
 *   28 DISPOFF, 29 DISPON, 2A CASET (XS, XE as 16 bit big endian),
 *   2B RASET, 2C RAMWR, 36 MADCTL, 3A COLMOD (0x55 = 16 bit RGB565).
 *   After reset the controller is in sleep with the display off.
 *   Wait 5 ms after reset release, SWRESET or SLPOUT before the next
 *   command (120 ms after a hardware reset is the conservative figure the
 *   driver uses).
 *   Pixel data are sent high byte first.
 *
 * Model behaviour
 *   RAMWR fills the CASET/RASET window left to right, top to bottom, and
 *   wraps back to the window start. Only MADCTL = 0x00 (portrait, RGB) and
 *   the BGR bit are honoured; other orientation bits are stored but ignored.
 *   INVON inverts the colours shown, not the frame buffer.
 *   Every byte is counted so tests can check the SPI traffic budget.
 */
#include <stdio.h>
#include <string.h>
#include "sim_models.h"

#define CMD_WAIT_NS 5000000u

void st7789m_init(st7789m_t *m)
{
    memset(m, 0, sizeof *m);
    m->sleeping = true;
    m->colmod = 0x66u;
    m->xe = ST7789M_W - 1u;
    m->ye = ST7789M_H - 1u;
}

static void soft_reset(st7789m_t *m, uint64_t now_ns)
{
    m->sleeping = true;
    m->display_on = false;
    m->inverted = false;
    m->madctl = 0;
    m->colmod = 0x66u;
    m->xs = 0;
    m->xe = ST7789M_W - 1u;
    m->ys = 0;
    m->ye = ST7789M_H - 1u;
    m->ram_write = false;
    m->ready_ns = now_ns + CMD_WAIT_NS;
}

void st7789m_reset_pin(st7789m_t *m, bool held, uint64_t now_ns)
{
    if (held) {
        m->in_reset = true;
    } else if (m->in_reset) {
        m->in_reset = false;
        soft_reset(m, now_ns);
    }
}

void st7789m_cs(st7789m_t *m, bool selected)
{
    m->selected = selected;
    m->have_hi = false;
}

static uint16_t be16(const uint8_t *p) { return (uint16_t)(((unsigned)p[0] << 8) | p[1]); }

static void command(st7789m_t *m, uint8_t c, uint64_t now_ns)
{
    if (now_ns < m->ready_ns) {
        m->n_violations++;
    }
    m->cmd = c;
    m->nparam = 0;
    m->ram_write = false;
    m->have_hi = false;
    switch (c) {
    case 0x01: soft_reset(m, now_ns); break;
    case 0x10: m->sleeping = true; m->ready_ns = now_ns + CMD_WAIT_NS; break;
    case 0x11: m->sleeping = false; m->ready_ns = now_ns + CMD_WAIT_NS; break;
    case 0x20: m->inverted = false; break;
    case 0x21: m->inverted = true; break;
    case 0x28: m->display_on = false; break;
    case 0x29: m->display_on = true; break;
    case 0x2C:
        m->ram_write = true;
        m->x = m->xs;
        m->y = m->ys;
        break;
    default: break;
    }
}

static void param(st7789m_t *m, uint8_t b)
{
    if (m->nparam < (int)sizeof m->param) {
        m->param[m->nparam] = b;
    }
    m->nparam++;
    switch (m->cmd) {
    case 0x2A:
        if (m->nparam == 4) {
            m->xs = be16(&m->param[0]);
            m->xe = be16(&m->param[2]);
        }
        break;
    case 0x2B:
        if (m->nparam == 4) {
            m->ys = be16(&m->param[0]);
            m->ye = be16(&m->param[2]);
        }
        break;
    case 0x36:
        if (m->nparam == 1) { m->madctl = b; }
        break;
    case 0x3A:
        if (m->nparam == 1) { m->colmod = b; }
        break;
    default: break;
    }
}

static void pixel_byte(st7789m_t *m, uint8_t b)
{
    if (!m->have_hi) {
        m->hi = b;
        m->have_hi = true;
        return;
    }
    m->have_hi = false;
    uint16_t px = (uint16_t)(((unsigned)m->hi << 8) | b);
    if (m->x < ST7789M_W && m->y < ST7789M_H) {
        m->fb[(unsigned)m->y * ST7789M_W + m->x] = px;
    } else {
        m->n_clipped++;
    }
    m->pixels++;
    if (m->x >= m->xe) {
        m->x = m->xs;
        m->y = (m->y >= m->ye) ? m->ys : (uint16_t)(m->y + 1u);
    } else {
        m->x++;
    }
}

void st7789m_byte(st7789m_t *m, uint8_t b, bool dc_data, uint64_t now_ns)
{
    if (!m->selected || m->in_reset) {
        return;
    }
    m->bytes++;
    if (!dc_data) {
        command(m, b, now_ns);
    } else if (m->ram_write) {
        pixel_byte(m, b);
    } else {
        param(m, b);
    }
}

uint16_t st7789m_visible(const st7789m_t *m, unsigned x, unsigned y, bool backlight)
{
    if (x >= ST7789M_W || y >= ST7789M_H || !backlight || !m->display_on || m->sleeping || m->in_reset) {
        return 0;
    }
    uint16_t c = m->fb[y * ST7789M_W + x];
    if (m->inverted) {
        c = (uint16_t)~c;
    }
    if (m->madctl & 0x08u) {
        c = (uint16_t)(((c & 0x1Fu) << 11) | (c & 0x07E0u) | (c >> 11));
    }
    return c;
}

int st7789m_dump_ppm(const st7789m_t *m, const char *path, bool backlight)
{
    FILE *f = fopen(path, "wb");
    if (!f) {
        return -1;
    }
    fprintf(f, "P6\n%u %u\n255\n", ST7789M_W, ST7789M_H);
    uint8_t row[ST7789M_W * 3u];
    for (unsigned y = 0; y < ST7789M_H; y++) {
        for (unsigned x = 0; x < ST7789M_W; x++) {
            uint16_t c = st7789m_visible(m, x, y, backlight);
            unsigned r = (c >> 11) & 0x1Fu, g = (c >> 5) & 0x3Fu, b = c & 0x1Fu;
            row[x * 3u + 0u] = (uint8_t)((r << 3) | (r >> 2));
            row[x * 3u + 1u] = (uint8_t)((g << 2) | (g >> 4));
            row[x * 3u + 2u] = (uint8_t)((b << 3) | (b >> 2));
        }
        fwrite(row, 1, sizeof row, f);
    }
    return fclose(f) == 0 ? 0 : -1;
}
