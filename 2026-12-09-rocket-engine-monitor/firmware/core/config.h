/* config.h : channel configuration table (ICD section 5), its storage in
 * two NOR sectors (ICD section 8: slots A and B, sequence number + CRC, the
 * newer valid slot wins) and a non blocking save state machine.
 *
 * Stored blob (little endian, CFG_BLOB_LEN = 718 bytes, at slot offset 0):
 *    0  u32 magic      CFG_MAGIC ("RCFG")
 *    4  u16 format     CFG_FORMAT
 *    6  u16 n_ch       REMS_CH_COUNT
 *    8  u32 seq        incremented on every save (wrap aware compare)
 *   12  u16 boot_count
 *   14  u16 reserved   0
 *   16  14 x 50 B      one CONFIG payload per channel (rems_icd.h layout)
 *  716  u16 crc16      CRC-16/CCITT-FALSE over bytes 0..715
 * Reusing the CONFIG wire layout means one serialiser, already checked
 * against the golden vectors, and a dump of the sector is readable with
 * tools/icd_ref.py dec_config(). */
#ifndef REMS_CONFIG_H
#define REMS_CONFIG_H
#include <stdbool.h>
#include <stdint.h>

#include "flash_ops.h"
#include "proto.h"

#define CFG_SLOT_A_ADDR 0x000000u
#define CFG_SLOT_B_ADDR 0x001000u
#define CFG_MAGIC       0x47464352u /* "RCFG" little endian */
#define CFG_FORMAT      1u
#define CFG_HDR_LEN     16u
#define CFG_BLOB_LEN    (CFG_HDR_LEN + REMS_CH_COUNT * REMS_CONFIG_PAYLOAD_LEN + 2u)
#define CFG_SLOT_NONE   0xFFu

#define CFG_PERSIST_MAX 1000u

typedef struct {
    uint32_t     seq;
    uint16_t     boot_count;
    rems_chcfg_t ch[REMS_CH_COUNT];
} cfg_t;

/* ICD section 5 defaults: names, units, gains, offsets, limits (NaN = off),
 * hysteresis, persist 5, stale_ms, flags = enabled | alarms. seq and
 * boot_count are zero. */
void cfg_defaults(cfg_t *c);

/* Sanity of one channel record: finite gain/offset/hysteresis >= 0, limits
 * finite or NaN, persist 1..CFG_PERSIST_MAX, stale_ms > 0, known flags. */
bool cfg_ch_sane(const rems_chcfg_t *ch);

/* Serialise into buf (cap >= CFG_BLOB_LEN). Returns CFG_BLOB_LEN or 0. */
size_t cfg_serialize(const cfg_t *c, uint8_t *buf, size_t cap);
/* Returns 0 if magic, format, size, CRC and every channel are good. On
 * failure *c is left untouched. */
int cfg_deserialize(cfg_t *c, const uint8_t *buf, size_t len);

/* A/B arbitration: 0 = A, 1 = B, -1 = none valid. The newer sequence
 * number wins, compared modulo 2^32. Equal numbers pick A. */
int cfg_select(bool a_ok, uint32_t a_seq, bool b_ok, uint32_t b_seq);

typedef enum {
    CFG_LOAD_OK       = 0,  /* loaded from *slot                           */
    CFG_LOAD_DEFAULTS = 1,  /* no valid slot: defaults, *slot = NONE       */
    CFG_LOAD_IO_ERROR = -1, /* flash read failed: defaults, *slot = NONE   */
} cfg_load_result_t;

/* Blocking reads, for init only (flash must be idle). Not reentrant: uses
 * a static scratch buffer. */
cfg_load_result_t cfg_load(cfg_t *c, const flash_ops_t *fl, uint8_t *slot);
/* Number of valid stored slots (0..2), for BIT on command. */
int cfg_count_valid(const flash_ops_t *fl);

/* Non blocking save: erase the other slot, program it page by page, read it
 * back. Each poll issues at most one flash operation and returns at once
 * while the chip is busy, so a save never stalls the 100 Hz loop. */
typedef enum {
    CFG_SAVE_IDLE = 0,
    CFG_SAVE_ERASE,
    CFG_SAVE_PROGRAM,
    CFG_SAVE_VERIFY,
    CFG_SAVE_OK,
    CFG_SAVE_FAIL,
} cfg_save_state_t;

typedef struct {
    const flash_ops_t *fl;
    uint8_t  blob[CFG_BLOB_LEN];
    uint32_t addr;
    uint16_t off;
    uint16_t chunk;
    uint8_t  state;  /* cfg_save_state_t */
    uint8_t  slot;   /* target slot, valid once state == CFG_SAVE_OK */
    bool     op_started;
} cfg_saver_t;

/* Increments c->seq, snapshots *c and targets the slot other than
 * cur_slot (A when cur_slot is CFG_SLOT_NONE). */
void cfg_save_begin(cfg_saver_t *s, const flash_ops_t *fl, cfg_t *c, uint8_t cur_slot);
cfg_save_state_t cfg_save_poll(cfg_saver_t *s);
bool cfg_save_active(const cfg_saver_t *s);

#endif
