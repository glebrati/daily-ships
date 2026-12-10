/* fault.c : debouncers and the fault word, see fault.h. */
#include "fault.h"

#include <string.h>

uint8_t fault_severity(uint8_t bit)
{
    if (bit >= 32u) {
        return 0;
    }
    uint32_t m = (uint32_t)FAULT_BIT(bit);
    if ((FAULT_WARNING_MASK & m) != 0u) {
        return 2;
    }
    if ((FAULT_CAUTION_MASK & m) != 0u) {
        return 1;
    }
    return 0;
}

/* --------------------------------------------------------- debouncer */
void deb_init_count(deb_t *d, uint16_t set_n, uint16_t clr_n)
{
    memset(d, 0, sizeof *d);
    d->set_n = set_n;
    d->clr_n = clr_n;
    d->time_based = false;
}

void deb_init_time(deb_t *d, uint16_t set_ms, uint16_t clr_ms)
{
    memset(d, 0, sizeof *d);
    d->set_n = set_ms;
    d->clr_n = clr_ms;
    d->time_based = true;
}

void deb_force(deb_t *d, bool state)
{
    d->state = state;
    d->cnt = 0;
    d->timing = false;
}

bool deb_update(deb_t *d, bool raw, uint32_t now_ms)
{
    if (raw == d->state) {
        d->cnt = 0;
        d->timing = false;
        return d->state;
    }
    uint16_t need = raw ? d->set_n : d->clr_n;
    if (d->time_based) {
        if (!d->timing) {
            d->timing = true;
            d->t0 = now_ms;
        }
        if ((uint32_t)(now_ms - d->t0) >= need) {
            d->state = raw;
            d->timing = false;
        }
    } else {
        if (d->cnt < 0xFFFFu) {
            d->cnt++;
        }
        if (d->cnt >= need) {
            d->state = raw;
            d->cnt = 0;
        }
    }
    return d->state;
}

/* ----------------------------------------------------- fault manager */
typedef struct {
    uint8_t  time_based;
    uint16_t set_n, clr_n;
} fault_deb_row_t;

#define CNT(s, c) {0u, (s), (c)}
#define TIM(s, c) {1u, (s), (c)}

static const fault_deb_row_t k_fault_deb[FAULT_BITS] = {
    [REMS_F_TC1_OPEN]    = CNT(3, 3),
    [REMS_F_TC1_RANGE]   = CNT(3, 3),
    [REMS_F_TC2_OPEN]    = CNT(3, 3),
    [REMS_F_TC2_RANGE]   = CNT(3, 3),
    [REMS_F_AIN1_RANGE]  = CNT(10, 10),
    [REMS_F_AIN2_RANGE]  = CNT(10, 10),
    [REMS_F_AIN3_RANGE]  = CNT(10, 10),
    [REMS_F_AIN4_RANGE]  = CNT(10, 10),
    [REMS_F_EXC_OC]      = CNT(1, 1),
    [REMS_F_VEXC_LOW]    = TIM(100, 100),
    [REMS_F_V5_TOL]      = TIM(100, 100),
    [REMS_F_VBUS_UV]     = TIM(100, 100),
    [REMS_F_VBUS_OV]     = TIM(100, 100),
    [REMS_F_IBUS_OC]     = TIM(100, 100),
    [REMS_F_ADS_COMM]    = CNT(3, 10),
    [REMS_F_TC1_COMM]    = CNT(3, 10),
    [REMS_F_TC2_COMM]    = CNT(3, 10),
    [REMS_F_INA_COMM]    = CNT(3, 10),
    [REMS_F_FLASH_COMM]  = CNT(1, 1),
    [REMS_F_LOG_FULL]    = CNT(1, 1),
    [REMS_F_CAN_BUSOFF]  = CNT(1, 1),
    [REMS_F_MCU_OVERT]   = TIM(1000, 1000),
    [REMS_F_STALE]       = CNT(1, 1),
    [REMS_F_CFG_DEFAULT] = CNT(1, 1),
    [REMS_F_WDG_RESET]   = CNT(1, 1),
    [REMS_F_VDDA_TOL]    = TIM(100, 100),
};

void fault_init(fault_mgr_t *f, fault_edge_fn cb, void *ctx)
{
    memset(f, 0, sizeof *f);
    f->cb = cb;
    f->ctx = ctx;
    for (unsigned i = 0; i < FAULT_BITS; i++) {
        const fault_deb_row_t *r = &k_fault_deb[i];
        if (r->time_based != 0u) {
            deb_init_time(&f->deb[i], r->set_n, r->clr_n);
        } else {
            deb_init_count(&f->deb[i], r->set_n, r->clr_n);
        }
    }
}

static void apply(fault_mgr_t *f, uint8_t bit, bool on)
{
    uint32_t m = (uint32_t)FAULT_BIT(bit);
    bool was = (f->word & m) != 0u;
    if (on == was) {
        return;
    }
    if (on) {
        f->word |= m;
        f->sticky |= m;
    } else {
        f->word &= ~m;
    }
    if (f->cb != NULL) {
        f->cb(f->ctx, bit, on);
    }
}

void fault_update(fault_mgr_t *f, uint8_t bit, bool raw, uint32_t now_ms)
{
    if (bit >= FAULT_BITS) {
        return;
    }
    apply(f, bit, deb_update(&f->deb[bit], raw, now_ms));
}

void fault_force(fault_mgr_t *f, uint8_t bit, bool on)
{
    if (bit >= FAULT_BITS) {
        return;
    }
    deb_force(&f->deb[bit], on);
    apply(f, bit, on);
}

bool fault_active(const fault_mgr_t *f, uint8_t bit)
{
    return bit < 32u && (f->word & (uint32_t)FAULT_BIT(bit)) != 0u;
}
