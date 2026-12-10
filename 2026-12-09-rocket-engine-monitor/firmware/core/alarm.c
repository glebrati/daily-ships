/* alarm.c : channel alarms and master annunciator, see alarm.h. */
#include "alarm.h"

#include <math.h>
#include <string.h>

#include "fault.h"

void alarm_init(alarm_t *a, alarm_edge_fn cb, void *ctx)
{
    memset(a, 0, sizeof *a);
    for (unsigned i = 0; i < REMS_CH_COUNT; i++) {
        a->last[i] = NAN;
    }
    a->cb = cb;
    a->ctx = ctx;
}

static bool beyond(float v, float lo, float hi)
{
    return (!isnan(hi) && v > hi) || (!isnan(lo) && v < lo);
}

static bool inside_by(float v, float lo, float hi, float h)
{
    return (isnan(hi) || v <= hi - h) && (isnan(lo) || v >= lo + h);
}

/* One persistence step of one level. Returns the new active state. */
static bool level_step(bool active, uint16_t *cnt, bool out, bool in, uint16_t persist)
{
    bool cond = active ? in : out;
    if (!cond) {
        *cnt = 0;
        return active;
    }
    if (*cnt < 0xFFFFu) {
        (*cnt)++;
    }
    if (*cnt >= persist) {
        *cnt = 0;
        return !active;
    }
    return active;
}

static void emit(alarm_t *a, uint16_t mask, uint8_t level, bool set)
{
    if (a->cb == NULL) {
        return;
    }
    for (uint8_t ch = 0; ch < REMS_CH_COUNT; ch++) {
        if ((mask & (1u << ch)) != 0u) {
            a->cb(a->ctx, ch, level, set, a->last[ch]);
        }
    }
}

/* Recompute the reported masks from the conditions and emit edges. */
static void publish(alarm_t *a, uint16_t prev_latch, uint16_t prev_caution)
{
    uint16_t w_set = (uint16_t)(a->warning_latch & ~prev_latch);
    uint16_t w_clr = (uint16_t)(prev_latch & ~a->warning_latch);
    a->caution_rep = (uint16_t)(a->caution_act & ~a->warning_latch);
    uint16_t c_set = (uint16_t)(a->caution_rep & ~prev_caution);
    uint16_t c_clr = (uint16_t)(prev_caution & ~a->caution_rep);
    a->caution_new |= c_set;
    emit(a, w_set, ALARM_LEVEL_WARNING, true);
    emit(a, w_clr, ALARM_LEVEL_WARNING, false);
    emit(a, c_set, ALARM_LEVEL_CAUTION, true);
    emit(a, c_clr, ALARM_LEVEL_CAUTION, false);
}

void alarm_eval(alarm_t *a, const rems_chcfg_t cfg[REMS_CH_COUNT],
                const float value[REMS_CH_COUNT], uint16_t valid_mask)
{
    uint16_t prev_latch = a->warning_latch;
    uint16_t prev_caution = a->caution_rep;
    uint16_t prev_w = a->warning_act;
    for (unsigned ch = 0; ch < REMS_CH_COUNT; ch++) {
        uint16_t bit = (uint16_t)(1u << ch);
        const rems_chcfg_t *c = &cfg[ch];
        float v = value[ch];
        a->last[ch] = v;
        bool usable = (valid_mask & bit) != 0u && !isnan(v) &&
                      (c->flags & REMS_CHCFG_ENABLED) != 0u &&
                      (c->flags & REMS_CHCFG_ALARMS) != 0u;
        if (!usable) {
            a->caution_act &= (uint16_t)~bit;
            a->warning_act &= (uint16_t)~bit;
            a->c_cnt[ch] = 0;
            a->w_cnt[ch] = 0;
            continue;
        }
        float h = (c->hyst > 0.0f) ? c->hyst : 0.0f;
        uint16_t persist = (c->persist > 0u) ? c->persist : 1u;
        bool c_on = (a->caution_act & bit) != 0u;
        bool w_on = (a->warning_act & bit) != 0u;
        c_on = level_step(c_on, &a->c_cnt[ch], beyond(v, c->caution_lo, c->caution_hi),
                          inside_by(v, c->caution_lo, c->caution_hi, h), persist);
        w_on = level_step(w_on, &a->w_cnt[ch], beyond(v, c->warning_lo, c->warning_hi),
                          inside_by(v, c->warning_lo, c->warning_hi, h), persist);
        a->caution_act = c_on ? (uint16_t)(a->caution_act | bit) : (uint16_t)(a->caution_act & ~bit);
        a->warning_act = w_on ? (uint16_t)(a->warning_act | bit) : (uint16_t)(a->warning_act & ~bit);
    }
    uint16_t w_new = (uint16_t)(a->warning_act & ~prev_w);
    a->warning_latch |= w_new;
    a->warning_unacked |= w_new;
    publish(a, prev_latch, prev_caution);
}

void alarm_inhibit(alarm_t *a)
{
    uint16_t prev_latch = a->warning_latch;
    uint16_t prev_caution = a->caution_rep;
    a->caution_act = 0;
    a->warning_act = 0;
    memset(a->c_cnt, 0, sizeof a->c_cnt);
    memset(a->w_cnt, 0, sizeof a->w_cnt);
    publish(a, prev_latch, prev_caution);
}

uint16_t alarm_ack(alarm_t *a)
{
    uint16_t prev_latch = a->warning_latch;
    uint16_t prev_caution = a->caution_rep;
    uint16_t cleared = (uint16_t)(a->warning_latch & ~a->warning_act);
    a->warning_latch = (uint16_t)(a->warning_latch & a->warning_act);
    a->warning_unacked = 0;
    publish(a, prev_latch, prev_caution);
    return cleared;
}

uint16_t alarm_caution_mask(const alarm_t *a) { return a->caution_rep; }
uint16_t alarm_warning_mask(const alarm_t *a) { return a->warning_latch; }

bool alarm_warning_unacked(const alarm_t *a)
{
    return (a->warning_unacked & a->warning_latch) != 0u;
}

uint16_t alarm_take_new_cautions(alarm_t *a)
{
    uint16_t m = a->caution_new;
    a->caution_new = 0;
    return m;
}

uint8_t alarm_master(uint16_t caution_mask, uint16_t warning_mask, uint32_t fault_word)
{
    if (warning_mask != 0u || (fault_word & FAULT_WARNING_MASK) != 0u) {
        return REMS_MASTER_WARNING;
    }
    if (caution_mask != 0u || (fault_word & FAULT_CAUTION_MASK) != 0u) {
        return REMS_MASTER_CAUTION;
    }
    return REMS_MASTER_NORMAL;
}
