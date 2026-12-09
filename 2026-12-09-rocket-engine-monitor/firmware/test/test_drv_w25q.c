/* test_drv_w25q.c : W25Q128JV driver against the NOR flash model. */
#include <stdio.h>
#include <string.h>
#include "hal.h"
#include "sim.h"
#include "tst.h"
#include "w25q.h"

#define BACKING "build/test_drv_w25q_flash.bin"

static sim_signals_t sig;

static void setup_file(const char *file)
{
    sim_cfg_t cfg = {.seed = 5u, .flash_file = file};
    TST_ASSERT(sim_init(&cfg) == 0);
    memset(&sig, 0, sizeof sig);
    sig.v5_v = 5.0f;
    sim_override(&sig);
}

static void setup(void) { setup_file(NULL); }

static void raw(const uint8_t *tx, uint8_t *rx, size_t n)
{
    TST_EQ(hal_spi_begin(HAL_SPI_FLASH), 0);
    TST_EQ(hal_spi_xfer(HAL_SPI_FLASH, tx, rx, n), 0);
    hal_spi_end(HAL_SPI_FLASH);
}

static void test_init_jedec(void)
{
    setup();
    TST_EQ(w25q_init(), 0);
    uint8_t id[3] = {0};
    TST_EQ(w25q_jedec(id), 0);
    TST_EQ(id[0], 0xEF);
    TST_EQ(id[1], 0x40);
    TST_EQ(id[2], 0x18);
    TST_ASSERT(!w25q_busy());
}

static void test_program_read(void)
{
    setup();
    TST_EQ(w25q_init(), 0);
    uint8_t buf[256], back[256];
    TST_EQ(w25q_read(0x010000u, back, sizeof back), 0);
    for (int i = 0; i < 256; i++) {
        TST_EQ(back[i], 0xFF);
        buf[i] = (uint8_t)(i * 7 + 3);
    }
    uint64_t t0 = sim_now_ns();
    TST_EQ(w25q_program_start(0x010000u, buf, sizeof buf), 0);
    uint64_t t_issue = sim_now_ns() - t0;
    TST_ASSERT(t_issue < 200000u); /* returns well before the 0.4 ms program */
    TST_ASSERT(w25q_busy());
    TST_EQ(w25q_wait(10u), 0);
    uint64_t t_total = sim_now_ns() - t0;
    TST_ASSERT(t_total >= 400000u && t_total < 700000u);
    TST_EQ(w25q_read(0x010000u, back, sizeof back), 0);
    TST_EQ(memcmp(buf, back, sizeof buf), 0);
    TST_EQ(sim_w25q()->n_programs, 1);
}

static void test_and_semantics(void)
{
    setup();
    TST_EQ(w25q_init(), 0);
    const uint8_t a = 0xF0, b = 0x3C;
    TST_EQ(w25q_program_start(0x020010u, &a, 1u), 0);
    TST_EQ(w25q_wait(10u), 0);
    TST_EQ(w25q_program_start(0x020010u, &b, 1u), 0);
    TST_EQ(w25q_wait(10u), 0);
    uint8_t v = 0;
    TST_EQ(w25q_read(0x020010u, &v, 1u), 0);
    TST_EQ(v, 0x30);
}

static void test_page_rules(void)
{
    setup();
    TST_EQ(w25q_init(), 0);
    uint8_t buf[32];
    memset(buf, 0x55, sizeof buf);
    TST_EQ(w25q_program_start(0x0100F0u, buf, 32u), -1);  /* crosses a page */
    TST_EQ(w25q_program_start(0x010000u, buf, 0u), -1);
    TST_EQ(w25q_erase4k_start(0x010100u), -1);            /* not aligned  */
    TST_EQ(w25q_read(W25Q_SIZE - 4u, buf, 8u), -1);
    /* raw page program at offset 250 with 10 bytes wraps inside the page */
    const uint8_t wren = 0x06;
    raw(&wren, NULL, 1u);
    uint8_t pp[14] = {0x02, 0x03, 0x00, 0xFA};
    for (int i = 0; i < 10; i++) {
        pp[4 + i] = (uint8_t)(0xA0 + i);
    }
    raw(pp, NULL, sizeof pp);
    TST_EQ(w25q_wait(10u), 0);
    uint8_t page[256];
    TST_EQ(w25q_read(0x030000u, page, sizeof page), 0);
    TST_EQ(page[250], 0xA0);
    TST_EQ(page[255], 0xA5);
    TST_EQ(page[0], 0xA6);
    TST_EQ(page[3], 0xA9);
    TST_EQ(page[4], 0xFF);
    uint8_t next = 0;
    TST_EQ(w25q_read(0x030100u, &next, 1u), 0);
    TST_EQ(next, 0xFF);
}

static void test_wel_rules(void)
{
    setup();
    TST_EQ(w25q_init(), 0);
    /* page program without WREN is ignored */
    const uint8_t pp[5] = {0x02, 0x04, 0x00, 0x00, 0x00};
    raw(pp, NULL, sizeof pp);
    TST_ASSERT(!w25q_busy());
    uint8_t v = 0;
    TST_EQ(w25q_read(0x040000u, &v, 1u), 0);
    TST_EQ(v, 0xFF);
    /* WEL is cleared after a completed program */
    const uint8_t one = 0x00;
    TST_EQ(w25q_program_start(0x040000u, &one, 1u), 0);
    uint8_t sr[2] = {0x05, 0xFF}, rx[2];
    raw(sr, rx, 2u);
    TST_EQ(rx[1] & 0x03, 0x03); /* BUSY and WEL while programming */
    TST_EQ(w25q_wait(10u), 0);
    raw(sr, rx, 2u);
    TST_EQ(rx[1] & 0x03, 0x00);
    /* a second program while busy is refused by the driver */
    TST_EQ(w25q_program_start(0x040001u, &one, 1u), 0);
    TST_EQ(w25q_program_start(0x040002u, &one, 1u), -2);
    TST_EQ(w25q_wait(10u), 0);
}

static void test_sector_erase(void)
{
    setup();
    TST_EQ(w25q_init(), 0);
    uint8_t buf[256];
    memset(buf, 0x00, sizeof buf);
    TST_EQ(w25q_program_start(0x011F00u, buf, sizeof buf), 0);
    TST_EQ(w25q_wait(10u), 0);
    TST_EQ(w25q_program_start(0x012000u, buf, sizeof buf), 0); /* next sector */
    TST_EQ(w25q_wait(10u), 0);
    uint64_t t0 = sim_now_ns();
    TST_EQ(w25q_erase4k_start(0x011000u), 0);
    TST_ASSERT(w25q_busy());
    TST_EQ(w25q_wait(1000u), 0);
    uint64_t dt = sim_now_ns() - t0;
    TST_ASSERT(dt >= 45000000u && dt < 46000000u);
    uint8_t v[2];
    TST_EQ(w25q_read(0x011FFFu, v, 2u), 0);
    TST_EQ(v[0], 0xFF);
    TST_EQ(v[1], 0x00); /* the following sector is untouched */
}

static void test_worst_case_timeout(void)
{
    setup();
    TST_EQ(w25q_init(), 0);
    w25qm_set_worst_case(sim_w25q(), true);
    TST_EQ(w25q_erase4k_start(0x100000u), 0);
    TST_EQ(w25q_wait(100u), -1);
    TST_EQ(w25q_wait(400u), 0);
    /* JEDEC is ignored while busy */
    TST_EQ(w25q_erase4k_start(0x101000u), 0);
    uint8_t id[3];
    TST_EQ(w25q_jedec(id), 0);
    TST_EQ(id[0], 0xFF);
    TST_EQ(w25q_wait(500u), 0);
}

static void test_power_down(void)
{
    setup();
    TST_EQ(w25q_init(), 0);
    const uint8_t pd = 0xB9;
    raw(&pd, NULL, 1u);
    uint8_t id[3];
    TST_EQ(w25q_jedec(id), 0);
    TST_EQ(id[0], 0xFF); /* ignored in power down */
    TST_EQ(w25q_init(), 0); /* releases power down first */
}

static void test_dead_bus(void)
{
    setup();
    sig.flash_dead = true;
    sim_override(&sig);
    TST_EQ(w25q_init(), -2);
    TST_ASSERT(w25q_busy());
}

static void test_file_backing(void)
{
    remove(BACKING);
    setup_file(BACKING);
    TST_EQ(w25q_init(), 0);
    const uint8_t rec[4] = {0xDE, 0xAD, 0xBE, 0xEF};
    TST_EQ(w25q_program_start(0x010020u, rec, 4u), 0);
    TST_EQ(w25q_wait(10u), 0);
    sim_shutdown();
    setup_file(BACKING);
    TST_EQ(w25q_init(), 0);
    uint8_t back[4] = {0};
    TST_EQ(w25q_read(0x010020u, back, 4u), 0);
    TST_EQ(memcmp(rec, back, 4u), 0);
    sim_shutdown();
    FILE *f = fopen(BACKING, "rb");
    TST_ASSERT(f != NULL);
    if (f) {
        TST_EQ(fseek(f, 0, SEEK_END), 0);
        TST_EQ(ftell(f), (long)W25Q_SIZE);
        fclose(f);
    }
    remove(BACKING);
}

int main(void)
{
    TST_RUN(test_init_jedec);
    TST_RUN(test_program_read);
    TST_RUN(test_and_semantics);
    TST_RUN(test_page_rules);
    TST_RUN(test_wel_rules);
    TST_RUN(test_sector_erase);
    TST_RUN(test_worst_case_timeout);
    TST_RUN(test_power_down);
    TST_RUN(test_dead_bus);
    TST_RUN(test_file_backing);
    sim_shutdown();
    return TST_DONE();
}
