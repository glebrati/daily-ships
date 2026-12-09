/* st7789.h : Sitronix ST7789V display, 240 x 320, RGB565, write only
 * (SPI2, mode 0). Off board module on J6 (2.0 inch IPS class). */
#ifndef ST7789_DRV_H
#define ST7789_DRV_H
#include <stdint.h>

#define ST7789_W 240u
#define ST7789_H 320u
#define RGB565(r, g, b) (uint16_t)((((r) & 0xF8u) << 8) | (((g) & 0xFCu) << 3) | ((b) >> 3))

int  st7789_init(void);                       /* reset, sleep out, colmod, on */
void st7789_fill(uint16_t x, uint16_t y, uint16_t w, uint16_t h, uint16_t c);
void st7789_blit(uint16_t x, uint16_t y, uint16_t w, uint16_t h, const uint16_t *px);
void st7789_text(uint16_t x, uint16_t y, const char *s, uint16_t fg, uint16_t bg, uint8_t scale);
#endif
