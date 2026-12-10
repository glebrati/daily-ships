/*
 * w25q.c : Winbond W25Q128JV SPI NOR driver (SPI3, mode 0, 20 MHz).
 *
 * Verified: JEDEC id EF 40 18, 256 byte pages, page program 0.4 ms typ /
 * 3 ms max, 4 KiB sector erase 45 ms typ / 400 ms max.
 *
 * From datasheet memory, verify: opcodes AB release power down (tRES1
 * 3 us), 9F JEDEC, 05 read SR1 (BUSY bit 0, WEL bit 1), 06 write enable,
 * 03 read data, 02 page program, 20 sector erase; 24 bit addresses MSB
 * first; instructions other than status reads are ignored while BUSY.
 *
 * Program and erase only start the operation; the caller polls w25q_busy()
 * so the 100 Hz loop never waits for the flash.
 */
#include "w25q.h"
#include "hal.h"

#define OP_WREN   0x06u
#define OP_RDSR1  0x05u
#define OP_READ   0x03u
#define OP_PP     0x02u
#define OP_SE4K   0x20u
#define OP_JEDEC  0x9Fu
#define OP_RPD    0xABu

#define SR1_BUSY  0x01u
#define SR1_WEL   0x02u

#define TRES1_US  5u   /* 3 us from datasheet memory, rounded up */
#define POLL_US   20u

static int cmd(uint8_t op)
{
    if (hal_spi_begin(HAL_SPI_FLASH) != 0) {
        return -1;
    }
    int r = hal_spi_xfer(HAL_SPI_FLASH, &op, NULL, 1u);
    hal_spi_end(HAL_SPI_FLASH);
    return r == 0 ? 0 : -1;
}

static int read_sr1(uint8_t *sr)
{
    const uint8_t tx[2] = {OP_RDSR1, 0xFFu};
    uint8_t rx[2] = {0};
    if (hal_spi_begin(HAL_SPI_FLASH) != 0) {
        return -1;
    }
    int r = hal_spi_xfer(HAL_SPI_FLASH, tx, rx, sizeof tx);
    hal_spi_end(HAL_SPI_FLASH);
    *sr = rx[1];
    return r == 0 ? 0 : -1;
}

static void put_addr(uint8_t *p, uint32_t addr)
{
    p[0] = (uint8_t)(addr >> 16);
    p[1] = (uint8_t)(addr >> 8);
    p[2] = (uint8_t)addr;
}

int w25q_jedec(uint8_t id[3])
{
    const uint8_t tx[4] = {OP_JEDEC, 0xFFu, 0xFFu, 0xFFu};
    uint8_t rx[4] = {0};
    if (hal_spi_begin(HAL_SPI_FLASH) != 0) {
        return -1;
    }
    int r = hal_spi_xfer(HAL_SPI_FLASH, tx, rx, sizeof tx);
    hal_spi_end(HAL_SPI_FLASH);
    id[0] = rx[1];
    id[1] = rx[2];
    id[2] = rx[3];
    return r == 0 ? 0 : -1;
}

int w25q_init(void)
{
    if (cmd(OP_RPD) != 0) {
        return -1;
    }
    hal_delay_us(TRES1_US);
    uint8_t id[3] = {0};
    if (w25q_jedec(id) != 0) {
        return -1;
    }
    if (id[0] != 0xEFu || id[1] != 0x40u || id[2] != 0x18u) {
        return -2;
    }
    return 0;
}

bool w25q_busy(void)
{
    uint8_t sr = 0;
    if (read_sr1(&sr) != 0) {
        return true;
    }
    /* A dead bus reads 0xFF, which also reports busy: callers time out. */
    return (sr & SR1_BUSY) != 0u;
}

int w25q_read(uint32_t addr, uint8_t *buf, size_t len)
{
    if (!buf || addr >= W25Q_SIZE || len > W25Q_SIZE - addr) {
        return -1;
    }
    uint8_t hdr[4] = {OP_READ, 0, 0, 0};
    put_addr(&hdr[1], addr);
    if (hal_spi_begin(HAL_SPI_FLASH) != 0) {
        return -1;
    }
    int r = hal_spi_xfer(HAL_SPI_FLASH, hdr, NULL, sizeof hdr);
    if (r == 0 && len > 0u) {
        r = hal_spi_xfer(HAL_SPI_FLASH, NULL, buf, len);
    }
    hal_spi_end(HAL_SPI_FLASH);
    return r == 0 ? 0 : -1;
}

static int write_enable(void)
{
    if (w25q_busy()) {
        return -2;
    }
    if (cmd(OP_WREN) != 0) {
        return -1;
    }
    uint8_t sr = 0;
    if (read_sr1(&sr) != 0 || (sr & (SR1_WEL | SR1_BUSY)) != SR1_WEL) {
        return -3;
    }
    return 0;
}

int w25q_program_start(uint32_t addr, const uint8_t *buf, size_t len)
{
    if (!buf || len == 0u || len > W25Q_PAGE || addr >= W25Q_SIZE) {
        return -1;
    }
    if ((addr % W25Q_PAGE) + len > W25Q_PAGE) {
        return -1; /* would wrap inside the page on the device */
    }
    int r = write_enable();
    if (r != 0) {
        return r;
    }
    uint8_t hdr[4] = {OP_PP, 0, 0, 0};
    put_addr(&hdr[1], addr);
    if (hal_spi_begin(HAL_SPI_FLASH) != 0) {
        return -1;
    }
    r = hal_spi_xfer(HAL_SPI_FLASH, hdr, NULL, sizeof hdr);
    if (r == 0) {
        r = hal_spi_xfer(HAL_SPI_FLASH, buf, NULL, len);
    }
    hal_spi_end(HAL_SPI_FLASH);
    return r == 0 ? 0 : -1;
}

int w25q_erase4k_start(uint32_t addr)
{
    if (addr >= W25Q_SIZE || (addr % W25Q_SECTOR) != 0u) {
        return -1;
    }
    int r = write_enable();
    if (r != 0) {
        return r;
    }
    uint8_t tx[4] = {OP_SE4K, 0, 0, 0};
    put_addr(&tx[1], addr);
    if (hal_spi_begin(HAL_SPI_FLASH) != 0) {
        return -1;
    }
    r = hal_spi_xfer(HAL_SPI_FLASH, tx, NULL, sizeof tx);
    hal_spi_end(HAL_SPI_FLASH);
    return r == 0 ? 0 : -1;
}

int w25q_wait(uint32_t timeout_ms)
{
    uint32_t t0 = hal_millis();
    while (w25q_busy()) {
        if ((uint32_t)(hal_millis() - t0) > timeout_ms) {
            return -1;
        }
        hal_delay_us(POLL_US);
    }
    return 0;
}
