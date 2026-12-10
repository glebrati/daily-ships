/* w25q.h : Winbond W25Q128JV 16 MiB SPI NOR (SPI3, mode 0).
 * Program and erase are split into start + poll so the 100 Hz loop never
 * blocks on a 3 ms page program or a 400 ms sector erase. */
#ifndef W25Q_H
#define W25Q_H
#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>

#define W25Q_SIZE        (16u * 1024u * 1024u)
#define W25Q_PAGE        256u
#define W25Q_SECTOR      4096u

/* Release power down, read JEDEC id, expect EF 40 18. 0 = ok. */
int  w25q_init(void);
int  w25q_jedec(uint8_t id[3]);
bool w25q_busy(void);                        /* SR1.BUSY */
int  w25q_read(uint32_t addr, uint8_t *buf, size_t len);
/* len <= 256 and must not cross a page boundary. Returns immediately. */
int  w25q_program_start(uint32_t addr, const uint8_t *buf, size_t len);
int  w25q_erase4k_start(uint32_t addr);      /* addr sector aligned */
/* Blocking helpers for init and tests only. */
int  w25q_wait(uint32_t timeout_ms);
#endif
