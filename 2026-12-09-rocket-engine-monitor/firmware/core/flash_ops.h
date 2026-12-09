/* flash_ops.h : injected NOR flash interface for core/config.c and
 * core/logger.c. The firmware wraps drivers/w25q.h; the unit tests use a RAM
 * model with W25Q semantics (program only clears bits, busy for a while
 * after every program or erase).
 *
 * Rules every user of this struct follows:
 *   - program_start / erase_start / read are only called when busy() is
 *     false, so whoever finds the chip idle may start an operation and every
 *     earlier operation (of any user) is known to be complete;
 *   - program_start never crosses a 256 byte page and copies the data before
 *     it returns (the SPI transfer is done, only the cell programming runs);
 *   - erase_start takes a 4 KiB aligned address. */
#ifndef REMS_FLASH_OPS_H
#define REMS_FLASH_OPS_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define FLASH_PAGE_SIZE   256u
#define FLASH_SECTOR_SIZE 4096u

typedef struct {
    void *ctx;
    int  (*read)(void *ctx, uint32_t addr, uint8_t *buf, size_t len);
    int  (*program_start)(void *ctx, uint32_t addr, const uint8_t *buf, size_t len);
    int  (*erase_start)(void *ctx, uint32_t addr);
    bool (*busy)(void *ctx);
} flash_ops_t;

#endif
