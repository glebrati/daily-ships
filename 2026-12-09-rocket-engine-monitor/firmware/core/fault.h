/* fault.h : debouncers and the fault word of ICD section 6.
 *
 * A debouncer turns a raw condition into a stable state:
 *   count based  set after set_n consecutive raw=true updates, clear after
 *                clr_n consecutive raw=false updates (conversions, samples,
 *                transactions). set_n = 1 means immediate.
 *   time based   set when raw has been true continuously for set_ms, clear
 *                when false continuously for clr_ms (independent of the
 *                sample rate). 0 ms means immediate.
 *
 * The fault manager owns one debouncer per fault bit, configured from the
 * ICD table, keeps the fault word and the sticky word (OR since boot) and
 * reports every set and clear edge to a callback (the app turns it into an
 * EVENT message). */
#ifndef REMS_FAULT_H
#define REMS_FAULT_H
#include <stdbool.h>
#include <stdint.h>

#include "rems_icd.h"

#define FAULT_BITS 26u /* REMS_F_TC1_OPEN .. REMS_F_VDDA_TOL */
#define FAULT_BIT(b) (1uL << (b))

/* Fault class table (ICD section 6): drives the master annunciator. */
#define FAULT_WARNING_MASK                                                        \
    ((uint32_t)(FAULT_BIT(REMS_F_EXC_OC) | FAULT_BIT(REMS_F_V5_TOL) |             \
                FAULT_BIT(REMS_F_VBUS_OV) | FAULT_BIT(REMS_F_IBUS_OC) |           \
                FAULT_BIT(REMS_F_ADS_COMM) | FAULT_BIT(REMS_F_TC1_COMM) |         \
                FAULT_BIT(REMS_F_TC2_COMM) | FAULT_BIT(REMS_F_INA_COMM) |         \
                FAULT_BIT(REMS_F_MCU_OVERT) | FAULT_BIT(REMS_F_VDDA_TOL)))
#define FAULT_CAUTION_MASK                                                        \
    ((uint32_t)(FAULT_BIT(REMS_F_TC1_OPEN) | FAULT_BIT(REMS_F_TC1_RANGE) |        \
                FAULT_BIT(REMS_F_TC2_OPEN) | FAULT_BIT(REMS_F_TC2_RANGE) |        \
                FAULT_BIT(REMS_F_AIN1_RANGE) | FAULT_BIT(REMS_F_AIN2_RANGE) |     \
                FAULT_BIT(REMS_F_AIN3_RANGE) | FAULT_BIT(REMS_F_AIN4_RANGE) |     \
                FAULT_BIT(REMS_F_VEXC_LOW) | FAULT_BIT(REMS_F_VBUS_UV) |          \
                FAULT_BIT(REMS_F_FLASH_COMM) | FAULT_BIT(REMS_F_LOG_FULL) |       \
                FAULT_BIT(REMS_F_CAN_BUSOFF) | FAULT_BIT(REMS_F_STALE) |          \
                FAULT_BIT(REMS_F_CFG_DEFAULT) | FAULT_BIT(REMS_F_WDG_RESET)))
#define FAULT_DEFINED_MASK (FAULT_WARNING_MASK | FAULT_CAUTION_MASK)

/* 0 none (undefined bit), 1 caution, 2 warning: EVENT severity. */
uint8_t fault_severity(uint8_t bit);

/* --------------------------------------------------------- debouncer */
typedef struct {
    uint32_t t0;       /* time based: when raw started to differ        */
    uint16_t set_n;    /* count or ms                                   */
    uint16_t clr_n;
    uint16_t cnt;      /* count based: consecutive differing updates    */
    bool     time_based;
    bool     timing;   /* time based: a differing interval is running   */
    bool     state;
} deb_t;

void deb_init_count(deb_t *d, uint16_t set_n, uint16_t clr_n);
void deb_init_time(deb_t *d, uint16_t set_ms, uint16_t clr_ms);
/* Feed one raw observation; returns the debounced state. now_ms is only
 * used by time based debouncers. */
bool deb_update(deb_t *d, bool raw, uint32_t now_ms);
/* Force the state (no edge counting), e.g. after a reset of the source. */
void deb_force(deb_t *d, bool state);

/* ----------------------------------------------------- fault manager */
typedef void (*fault_edge_fn)(void *ctx, uint8_t bit, bool set);

typedef struct {
    uint32_t      word;   /* current fault bits                          */
    uint32_t      sticky; /* OR of every bit set since boot              */
    deb_t         deb[FAULT_BITS];
    fault_edge_fn cb;
    void         *ctx;
} fault_mgr_t;

/* Configures each debouncer from the ICD section 6 table:
 *   TCn_OPEN/RANGE 3/3 conversions, AINn_RANGE 10/10 samples,
 *   VEXC_LOW, V5_TOL, VBUS_UV, VBUS_OV, IBUS_OC, VDDA_TOL 100/100 ms,
 *   *_COMM 3 errors / 10 good, MCU_OVERT 1 s / 1 s,
 *   EXC_OC, FLASH_COMM, LOG_FULL, CAN_BUSOFF, STALE, CFG_DEFAULT,
 *   WDG_RESET immediate (their set and clear events are app decisions). */
void fault_init(fault_mgr_t *f, fault_edge_fn cb, void *ctx);
/* Feed a raw condition through the bit's debouncer. */
void fault_update(fault_mgr_t *f, uint8_t bit, bool raw, uint32_t now_ms);
/* Set or clear immediately (bypasses and re-syncs the debouncer). */
void fault_force(fault_mgr_t *f, uint8_t bit, bool on);
bool fault_active(const fault_mgr_t *f, uint8_t bit);

#endif
