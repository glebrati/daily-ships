/*
 * w25q_model.c : model of the Winbond W25Q128JV 16 MiB SPI NOR (host SIL).
 *
 * Verified facts used: JEDEC id EF 40 18, 256 byte page, page program
 * 0.4 ms typ / 3 ms max, 4 KiB sector erase 45 ms typ / 400 ms max.
 *
 * From datasheet memory, verify:
 *   Opcodes 06 WREN, 04 WRDI, 05 RDSR1, 35 RDSR2, 15 RDSR3, 03 READ,
 *   0B FAST READ (one dummy byte), 02 PAGE PROGRAM, 20 SECTOR ERASE 4K,
 *   52 BLOCK ERASE 32K, D8 BLOCK ERASE 64K, C7/60 CHIP ERASE, 9F JEDEC,
 *   90 MFR/DEVICE ID (EF 17), AB RELEASE POWER DOWN (device id 17 after
 *   three dummy bytes), B9 POWER DOWN, 66/99 RESET.
 *   SR1: BUSY bit 0, WEL bit 1. WEL is cleared when a program or erase
 *   completes. While BUSY only the status reads are accepted. In power
 *   down only AB is accepted. Program and erase run only if CS rises on a
 *   byte boundary after the full command. Block erase 64K 150 ms typ, 32K
 *   120 ms typ, chip erase 40 s typ (worst case values not modelled
 *   beyond the verified page and sector numbers).
 *   READ wraps from the last address to 0.
 *
 * Model behaviour
 *   Page program uses AND semantics (bits only go 1 to 0) and the address
 *   wraps inside the 256 byte page; if more than 256 data bytes are sent
 *   the last ones win. With a backing file every program and erase is
 *   written through, so the file survives a crash of the simulator.
 */
#include <stdlib.h>
#include <string.h>
#include "sim_models.h"

#define SR1_BUSY 0x01u
#define SR1_WEL  0x02u

int w25qm_init(w25qm_t *m, const char *backing_file)
{
    *m = (w25qm_t){0};
    m->mem = malloc(W25QM_SIZE);
    if (!m->mem) {
        return -1;
    }
    memset(m->mem, 0xFF, W25QM_SIZE);
    w25qm_set_worst_case(m, false);
    if (backing_file) {
        m->fp = fopen(backing_file, "r+b");
        if (m->fp) {
            size_t got = fread(m->mem, 1, W25QM_SIZE, m->fp);
            if (got < W25QM_SIZE) {
                /* short file: pad with erased bytes on disk too */
                if (fseek(m->fp, (long)got, SEEK_SET) == 0) {
                    fwrite(m->mem + got, 1, W25QM_SIZE - got, m->fp);
                }
            }
        } else {
            m->fp = fopen(backing_file, "w+b");
            if (!m->fp) {
                return -2;
            }
            fwrite(m->mem, 1, W25QM_SIZE, m->fp);
        }
        fflush(m->fp);
    }
    return 0;
}

void w25qm_free(w25qm_t *m)
{
    if (m->fp) {
        fclose(m->fp);
        m->fp = NULL;
    }
    free(m->mem);
    m->mem = NULL;
}

void w25qm_set_worst_case(w25qm_t *m, bool on)
{
    m->worst_case = on;
    m->t_pp_ns = on ? 3000000u : 400000u;
    m->t_se_ns = on ? 400000000u : 45000000u;
    m->t_be_ns = 150000000u;
    m->t_ce_ns = 40000000000ull;
}

bool w25qm_busy(const w25qm_t *m, uint64_t now_ns)
{
    return now_ns < m->busy_until_ns;
}

static void persist(w25qm_t *m, uint32_t addr, uint32_t len)
{
    if (!m->fp) {
        return;
    }
    if (fseek(m->fp, (long)addr, SEEK_SET) == 0) {
        fwrite(m->mem + addr, 1, len, m->fp);
        fflush(m->fp);
    }
}

static void erase(w25qm_t *m, uint32_t addr, uint32_t size, uint64_t t_ns, uint64_t now_ns)
{
    addr &= ~(size - 1u);
    addr &= (W25QM_SIZE - 1u);
    memset(m->mem + addr, 0xFF, size);
    persist(m, addr, size);
    m->busy_until_ns = now_ns + t_ns;
    m->n_erases++;
}

static void finish_op(w25qm_t *m, uint64_t now_ns)
{
    if (m->op == 0x02u && m->wel && m->nbytes >= 5u) {
        uint32_t base = m->addr & ~0xFFu & (W25QM_SIZE - 1u);
        for (unsigned i = 0; i < 256u; i++) {
            if (m->touched[i]) {
                m->mem[base + i] &= m->page[i];
            }
        }
        persist(m, base, 256u);
        m->busy_until_ns = now_ns + m->t_pp_ns;
        m->n_programs++;
    } else if (m->op == 0x20u && m->wel && m->nbytes == 4u) {
        erase(m, m->addr, 4096u, m->t_se_ns, now_ns);
    } else if (m->op == 0x52u && m->wel && m->nbytes == 4u) {
        erase(m, m->addr, 32768u, m->t_be_ns * 4u / 5u, now_ns);
    } else if (m->op == 0xD8u && m->wel && m->nbytes == 4u) {
        erase(m, m->addr, 65536u, m->t_be_ns, now_ns);
    } else if ((m->op == 0xC7u || m->op == 0x60u) && m->wel && m->nbytes == 1u) {
        erase(m, 0, W25QM_SIZE, m->t_ce_ns, now_ns);
    } else if (m->op == 0xB9u && m->nbytes == 1u) {
        m->powered_down = true;
        return;
    } else {
        return;
    }
    /* WEL drops when the operation completes; reading it while busy still
     * shows 1, which the status read handles. */
}

void w25qm_cs(w25qm_t *m, bool selected, uint64_t now_ns)
{
    if (selected) {
        m->selected = true;
        m->nbytes = 0;
        m->n_data = 0;
        m->op = 0;
        m->addr = 0;
        memset(m->touched, 0, sizeof m->touched);
        return;
    }
    if (m->selected && m->nbytes > 0u && !m->dead) {
        bool was_wel = m->wel;
        uint64_t before = m->busy_until_ns;
        finish_op(m, now_ns);
        if (was_wel && m->busy_until_ns != before) {
            m->wel = false; /* reported as WEL=1 until busy ends, see RDSR */
        }
    }
    m->selected = false;
}

static uint8_t status1(const w25qm_t *m, uint64_t now_ns)
{
    bool busy = w25qm_busy(m, now_ns);
    /* WEL stays visible while the operation that consumed it runs. */
    return (uint8_t)((busy ? (SR1_BUSY | SR1_WEL) : 0u) | (m->wel ? SR1_WEL : 0u));
}

uint8_t w25qm_xfer(w25qm_t *m, uint8_t mosi, uint64_t now_ns)
{
    if (!m->selected || m->dead) {
        return 0xFFu;
    }
    uint32_t i = m->nbytes++;
    if (i == 0u) {
        m->op = mosi;
        bool busy = w25qm_busy(m, now_ns);
        bool status_op = (mosi == 0x05u || mosi == 0x35u || mosi == 0x15u);
        if (m->powered_down && mosi != 0xABu) {
            m->op = 0;
            m->n_ignored++;
            return 0xFFu;
        }
        if (busy && !status_op) {
            m->op = 0;
            m->n_ignored++;
            return 0xFFu;
        }
        switch (mosi) {
        case 0x06u: m->wel = true; break;
        case 0x04u: m->wel = false; break;
        case 0xABu: m->powered_down = false; break;
        case 0x66u: m->reset_enable = true; break;
        case 0x99u:
            if (m->reset_enable) {
                m->wel = false;
                m->powered_down = false;
            }
            m->reset_enable = false;
            break;
        default: break;
        }
        if (mosi != 0x66u) {
            m->reset_enable = false;
        }
        return 0xFFu;
    }
    switch (m->op) {
    case 0x05u:
        return status1(m, now_ns);
    case 0x35u:
    case 0x15u:
        return 0x00u;
    case 0x9Fu: {
        static const uint8_t id[3] = {0xEFu, 0x40u, 0x18u};
        return i <= 3u ? id[i - 1u] : 0xFFu;
    }
    case 0x90u:
        if (i < 4u) {
            return 0xFFu;
        }
        return ((i - 4u) & 1u) ? 0x17u : 0xEFu;
    case 0xABu:
        return i >= 4u ? 0x17u : 0xFFu;
    case 0x03u:
    case 0x0Bu: {
        if (i <= 3u) {
            m->addr = (m->addr << 8 | mosi) & (W25QM_SIZE - 1u);
            return 0xFFu;
        }
        uint32_t first = (m->op == 0x0Bu) ? 5u : 4u;
        if (i < first) {
            return 0xFFu;
        }
        uint8_t v = m->mem[m->addr];
        m->addr = (m->addr + 1u) & (W25QM_SIZE - 1u);
        return v;
    }
    case 0x02u:
        if (i <= 3u) {
            m->addr = (m->addr << 8 | mosi) & (W25QM_SIZE - 1u);
        } else {
            unsigned off = (unsigned)((m->addr + m->n_data) & 0xFFu);
            m->page[off] = mosi;
            m->touched[off] = true;
            m->n_data++;
        }
        return 0xFFu;
    case 0x20u:
    case 0x52u:
    case 0xD8u:
        if (i <= 3u) {
            m->addr = (m->addr << 8 | mosi) & (W25QM_SIZE - 1u);
        }
        return 0xFFu;
    default:
        return 0xFFu;
    }
}
