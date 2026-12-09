/* alarm.h : per channel caution and warning, ICD section 5 rules 1..5.
 *
 *  1. A NaN limit is disabled. A channel that is not valid (valid_mask bit
 *     clear), disabled, or has alarms disabled in its flags raises nothing;
 *     its condition clears at once (its fault or stale bit reports it).
 *  2. Each level (caution, warning) has its own persistence counter. It
 *     sets when the value is beyond a limit (v > hi or v < lo) for persist
 *     consecutive evaluations, and clears when it is back inside both limits
 *     by hyst (v <= hi - hyst and v >= lo + hyst) for persist evaluations.
 *     A value inside the hysteresis band resets the counter.
 *  3. warning implies caution is not reported: the TLM caution mask is
 *     caution & ~warning_mask (the latched view), so a channel shows one
 *     colour only.
 *  4. Warning bits latch in warning_mask. ACK clears the latched bits whose
 *     condition is gone and acknowledges (silences) the rest. Caution does
 *     not latch.
 *  5. master: see alarm_master().
 *
 * Every edge of the reported caution mask and of the latched warning mask
 * is passed to the edge callback (the app sends EVENT 0x03xx..0x06xx). */
#ifndef REMS_ALARM_H
#define REMS_ALARM_H
#include <stdbool.h>
#include <stdint.h>

#include "proto.h"
#include "rems_icd.h"

#define ALARM_LEVEL_CAUTION 1u
#define ALARM_LEVEL_WARNING 2u

typedef void (*alarm_edge_fn)(void *ctx, uint8_t ch, uint8_t level, bool set, float value);

typedef struct {
    uint16_t c_cnt[REMS_CH_COUNT];
    uint16_t w_cnt[REMS_CH_COUNT];
    float    last[REMS_CH_COUNT];  /* last evaluated value (event payload) */
    uint16_t caution_act;          /* debounced caution conditions         */
    uint16_t warning_act;          /* debounced warning conditions         */
    uint16_t warning_latch;        /* TLM warning_mask                     */
    uint16_t warning_unacked;      /* new warning edges since the last ACK */
    uint16_t caution_rep;          /* TLM caution_mask                     */
    uint16_t caution_new;          /* caution edges since last take       */
    alarm_edge_fn cb;
    void         *ctx;
} alarm_t;

void alarm_init(alarm_t *a, alarm_edge_fn cb, void *ctx);

/* One 100 Hz evaluation over all channels. */
void alarm_eval(alarm_t *a, const rems_chcfg_t cfg[REMS_CH_COUNT],
                const float value[REMS_CH_COUNT], uint16_t valid_mask);

/* CAL mode: evaluation inhibited. Clears every active condition and
 * counter (latched warnings stay until ACK, which then clears them). */
void alarm_inhibit(alarm_t *a);

/* ACK_ALARMS / ACK button. Returns the latched bits that were cleared. */
uint16_t alarm_ack(alarm_t *a);

/* Reported masks. */
uint16_t alarm_caution_mask(const alarm_t *a);
uint16_t alarm_warning_mask(const alarm_t *a);
/* True while a latched warning has not been acknowledged. */
bool alarm_warning_unacked(const alarm_t *a);
/* Returns and clears the reported caution set edges (chirp trigger). */
uint16_t alarm_take_new_cautions(alarm_t *a);

/* Rule 5: WARNING if any warning bit or any warning class fault, else
 * CAUTION if any caution bit or any caution class fault, else NORMAL. */
uint8_t alarm_master(uint16_t caution_mask, uint16_t warning_mask, uint32_t fault_word);

#endif
