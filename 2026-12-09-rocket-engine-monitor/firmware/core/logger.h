/* logger.h : NOR flash data logger (ICD section 8, record layout in
 * rems_icd.h).
 *
 *  * 32 byte records, 8 per 256 byte page, 128 per 4 KiB sector, linear fill
 *    of 0x010000..0xFFFFFF (LOG_CAPACITY = 522240 records), no wrap.
 *  * Records are packed at push time into a RAM ring (LOG_RING_LEN) and
 *    programmed one page at a time (a partial page only on flush).
 *  * Invariant: records [wp, erased_end) are known erased. Nothing is
 *    programmed at or beyond erased_end, so no program ever lands in a non
 *    erased sector. The next sector is pre erased as soon as the current one
 *    is half full (64 records = 640 ms at 100 Hz, more than the 400 ms
 *    worst case sector erase of the W25Q128JV datasheet), so in steady state
 *    no record ever waits for an erase of the sector it goes to. The chip
 *    cannot program while it erases (the driver has no erase suspend), so
 *    records queue in the RAM ring during a pre erase: 400 ms worst case is
 *    40 records, the ring holds 128.
 *  * Boot: binary search for the first erased record (about 20 reads), then
 *    the rest of that sector is checked to be really erased; if not (an
 *    interrupted erase or program), writing resumes at the next sector,
 *    which gets erased first.
 *  * Erase all walks from the highest used sector down to the first one, so
 *    an interruption (power loss) still leaves a written prefix followed by
 *    erased space and the binary search stays valid.
 *  * Every flash access goes through flash_ops_t and starts only when the
 *    chip is idle; log_step() never waits, it returns at once if busy. */
#ifndef REMS_LOGGER_H
#define REMS_LOGGER_H
#include <stdbool.h>
#include <stdint.h>

#include "flash_ops.h"
#include "rems_icd.h"

#define LOG_BASE_ADDR       0x010000u
#define LOG_END_ADDR        0x1000000u
#define LOG_CAPACITY        ((LOG_END_ADDR - LOG_BASE_ADDR) / REMS_LOG_REC_LEN)
#define LOG_RECS_PER_PAGE   (FLASH_PAGE_SIZE / REMS_LOG_REC_LEN)
#define LOG_RECS_PER_SECTOR (FLASH_SECTOR_SIZE / REMS_LOG_REC_LEN)
#define LOG_PRE_ERASE_AT    (LOG_RECS_PER_SECTOR / 2u)
#define LOG_RING_LEN        128u /* 4 KiB, 1.28 s at 100 Hz: covers a
                                    400 ms log erase plus a config save */

/* ------------------------------------------------- record pack/unpack */
typedef struct {
    uint32_t t_ms;
    uint16_t session;
    uint8_t  mode;
    uint8_t  master;
    uint32_t fault_mask;
    float    tc1, tc2;     /* degC, NaN = invalid */
    float    ain[4];       /* eng units           */
    float    vbus, ibus;   /* V, A                */
    float    cj1;          /* degC                */
} log_rec_t;

/* Scaled integer with saturation (rems_icd.h: "Saturate on overflow.
 * Invalid value -> INT16_MIN (0x8000) / 0xFFFF"). Signed results are
 * clamped to -32767..32767 so INT16_MIN only ever means invalid; unsigned
 * to 0..0xFFFE. Rounding is half away from zero. NaN gives the invalid
 * code. Shared by the CAN frames ("same scaling as the log record"). */
int16_t  log_scale_i16(float x, float scale);
uint16_t log_scale_u16(float x, float scale);

void log_rec_pack(const log_rec_t *r, uint8_t out[REMS_LOG_REC_LEN]);

typedef enum {
    LOG_REC_OK = 0,      /* CRC good                         */
    LOG_REC_ERASED = 1,  /* all 0xFF                         */
    LOG_REC_BAD_CRC = 2, /* fields decoded, CRC mismatch     */
} log_rec_status_t;
/* Invalid codes decode to NaN. */
log_rec_status_t log_rec_unpack(const uint8_t in[REMS_LOG_REC_LEN], log_rec_t *r);
bool log_rec_is_erased(const uint8_t in[REMS_LOG_REC_LEN]);

/* --------------------------------------------------------- logger */
typedef enum {
    LOG_OP_NONE = 0,
    LOG_OP_PROGRAM,
    LOG_OP_ERASE,      /* one sector at erased_end   */
    LOG_OP_ERASE_ALL,  /* one sector of an erase all */
    LOG_OP_VOID,       /* one record zeroed after an unclean boot */
} log_op_t;

typedef struct {
    const flash_ops_t *fl;
    uint32_t wp;          /* next record index to program               */
    uint32_t erased_end;  /* [wp, erased_end) known erased, sector multiple */
    uint8_t  ring[LOG_RING_LEN][REMS_LOG_REC_LEN];
    uint16_t r_head;      /* oldest record                              */
    uint16_t r_count;
    uint8_t  page[FLASH_PAGE_SIZE]; /* data of the program in flight    */
    uint32_t prog_index;
    uint16_t prog_n;
    uint8_t  op;          /* log_op_t in flight                         */
    bool     flush_req;
    bool     full;
    bool     flash_error; /* program verify mismatch or flash op error  */
    bool     halted;      /* read or erase error: refuse records until an
                             erase all succeeds                          */
    bool     erase_all;
    bool     erase_done;  /* one shot completion flag for the app       */
    uint32_t ea_next;     /* erase all: sectors still to erase (top down) */
    uint32_t ea_total;
    uint32_t void_bits[LOG_RECS_PER_SECTOR / 32u]; /* records to zero    */
    uint32_t void_base;   /* first record of the sector being voided    */
    uint32_t dropped;     /* records lost: ring full or log full        */
    uint32_t verify_errors;
    uint32_t erase_stalls; /* records waited for an erase of their own
                              sector (pre erase too late): 0 in steady state */
    uint32_t max_ring;     /* high water mark of the RAM ring            */
    uint32_t programs, erases;
} logger_t;

/* Boot: blocking reads (flash idle). Returns 0, or -1 on a read error
 * (logger then refuses records). */
int  log_init(logger_t *lg, const flash_ops_t *fl);
/* Queue one packed record. false (and dropped++) if the log is full, an
 * erase all is running or the RAM ring is full. */
bool log_push(logger_t *lg, const uint8_t rec[REMS_LOG_REC_LEN]);
bool log_push_rec(logger_t *lg, const log_rec_t *r);
/* Program buffered records even if the page is not full (RECORD stop). */
void log_flush(logger_t *lg);
/* Advance the state machine: at most one flash operation per call. */
void log_step(logger_t *lg);
/* Start erasing every used sector (non blocking). Pending RAM records are
 * discarded. Returns 0, or -1 if an erase all is already running. */
int  log_erase_all_start(logger_t *lg);
bool log_erase_all_busy(const logger_t *lg);
/* Returns true once when an erase all has completed. */
bool log_take_erase_done(logger_t *lg);
/* Dump reader: read n records from index. Returns the number read (> 0),
 * 0 if the chip is busy or an erase all runs (retry later), -1 on a bad
 * index or read error. Reads flash only (records still in the RAM ring
 * read as erased). */
int  log_read(logger_t *lg, uint32_t index, uint8_t n, uint8_t *out);
uint32_t log_count(const logger_t *lg);         /* records in flash     */
uint16_t log_fill_permille(const logger_t *lg);
bool log_idle(const logger_t *lg);              /* nothing pending      */

#endif
