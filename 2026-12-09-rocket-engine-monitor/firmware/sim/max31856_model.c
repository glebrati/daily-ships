/*
 * max31856_model.c : register level model of the MAX31856 thermocouple
 * converter (host SIL only).
 *
 * Verified facts used: SPI address byte with bit 7 set for writes (0x80),
 * SR at 0x0F with OPEN in bit 0, linearised TC result 19 bit two's
 * complement with 0.0078125 degC LSB, cold junction 0.015625 degC LSB,
 * automatic conversion every ~100 ms with 50 Hz rejection after a longer
 * first conversion, OCFAULT = 01 for sources below 5 kOhm.
 *
 * From datasheet memory, verify:
 *   Register map 00 CR0, 01 CR1, 02 MASK, 03 CJHF, 04 CJLF, 05/06 LTHFT,
 *   07/08 LTLFT, 09 CJTO, 0A/0B CJTH/CJTL, 0C..0E LTCBH/M/L, 0F SR.
 *   Reset values CR0 00, CR1 03, MASK FF, CJHF 7F, CJLF C0, LTHFT 7FFF,
 *   LTLFT 8000, others 00.
 *   CR0: CMODE[7] 1SHOT[6] OCFAULT[5:4] CJ disable[3] FAULT mode[2]
 *        FAULTCLR[1] 50/60[0] (1 = 50 Hz).
 *   CR1: AVGSEL[6:4] TC type[3:0] (K = 0011).
 *   SR:  CJ range[7] TC range[6] CJHIGH[5] CJLOW[4] TCHIGH[3] TCLOW[2]
 *        OVUV[1] OPEN[0]. MASK bits 5..0 mask the same faults on the FAULT
 *        pin (1 = masked). Range bits do not drive the FAULT pin.
 *   LTCB: 19 bits left justified in 24 (low 5 bits unused).
 *   CJTH/CJTL: 14 bits left justified in 16 (low 2 bits unused).
 *   Thresholds: LTHFT/LTLFT 0.0625 degC LSB, CJHF/CJLF 1 degC LSB,
 *   CJTO 0.0625 degC LSB.
 *   Timing at 50 Hz: first conversion 169 ms, then every 98 ms; at 60 Hz
 *   143 ms then 82 ms. Each extra averaged sample adds 40 ms (50 Hz) or
 *   33.33 ms (60 Hz).
 *   DRDY is asserted when a conversion completes and released when the
 *   LTCB registers are read. Comparator fault mode (CR0.FAULT = 0): SR
 *   follows the latest conversion. Interrupt mode: SR bits latch until
 *   FAULTCLR. Read and write addresses auto increment and wrap at 0x0F.
 *   With an open thermocouple the LTCB value keeps the last good reading
 *   (model choice, the real part reports a meaningless value).
 */
#include <math.h>
#include "sim_models.h"

enum {
    R_CR0 = 0x0, R_CR1, R_MASK, R_CJHF, R_CJLF, R_LTHFTH, R_LTHFTL, R_LTLFTH,
    R_LTLFTL, R_CJTO, R_CJTH, R_CJTL, R_LTCBH, R_LTCBM, R_LTCBL, R_SR
};

#define CR0_CMODE    0x80u
#define CR0_1SHOT    0x40u
#define CR0_OCFAULT  0x30u
#define CR0_CJDIS    0x08u
#define CR0_INTMODE  0x04u
#define CR0_FAULTCLR 0x02u
#define CR0_50HZ     0x01u

static const uint8_t k_reset[16] = {
    0x00, 0x03, 0xFF, 0x7F, 0xC0, 0x7F, 0xFF, 0x80, 0x00, 0x00, 0, 0, 0, 0, 0, 0
};

void max31856m_init(max31856m_t *m, uint32_t seed, max31856m_sample_fn fn, void *ctx)
{
    *m = (max31856m_t){0};
    for (int i = 0; i < 16; i++) {
        m->reg[i] = k_reset[i];
    }
    m->rng = seed ? seed : 7u;
    m->sample = fn;
    m->ctx = ctx;
}

static bool is_50hz(const max31856m_t *m) { return (m->reg[R_CR0] & CR0_50HZ) != 0u; }

static uint64_t avg_extra_ns(const max31856m_t *m)
{
    static const unsigned n_avg[8] = {1, 2, 4, 8, 16, 16, 16, 16};
    unsigned n = n_avg[(m->reg[R_CR1] >> 4) & 7u];
    uint64_t per = is_50hz(m) ? 40000000u : 33333333u;
    return (uint64_t)(n - 1u) * per;
}

static uint64_t first_ns(const max31856m_t *m)
{
    return (is_50hz(m) ? 169000000u : 143000000u) + avg_extra_ns(m);
}

static uint64_t period_ns(const max31856m_t *m)
{
    return (is_50hz(m) ? 98000000u : 82000000u) + avg_extra_ns(m);
}

static int16_t s16(uint8_t hi, uint8_t lo)
{
    int32_t v = (int32_t)(((uint32_t)hi << 8) | lo);
    return (int16_t)(v >= 32768 ? v - 65536 : v);
}

static void conversion(max31856m_t *m, uint64_t t_ns)
{
    max31856m_inputs_t in = {0};
    if (m->sample) {
        m->sample(m->ctx, t_ns, &in);
    }
    uint8_t cr0 = m->reg[R_CR0];
    float cj = in.cj_c + 0.01f * simm_gauss(&m->rng);
    if (!(cr0 & CR0_CJDIS)) {
        cj += (float)(int8_t)m->reg[R_CJTO] * 0.0625f;
        int32_t c = (int32_t)lrintf(cj * 64.0f);
        if (c > 8191) { c = 8191; }
        if (c < -8192) { c = -8192; }
        uint32_t u = ((uint32_t)c << 2) & 0xFFFFu;
        m->reg[R_CJTH] = (uint8_t)(u >> 8);
        m->reg[R_CJTL] = (uint8_t)u;
    } else {
        cj = (float)s16(m->reg[R_CJTH], m->reg[R_CJTL]) / 256.0f;
    }
    uint8_t flt = 0;
    bool open = in.open && (cr0 & CR0_OCFAULT) != 0u;
    float tc = in.tc_c + 0.03f * simm_gauss(&m->rng);
    if (open) {
        flt |= 0x01u;
    } else {
        int32_t c = (int32_t)lrintf(tc * 128.0f);
        if (c > 262143) { c = 262143; }
        if (c < -262144) { c = -262144; }
        uint32_t u = ((uint32_t)c << 5) & 0xFFFFFFu;
        m->reg[R_LTCBH] = (uint8_t)(u >> 16);
        m->reg[R_LTCBM] = (uint8_t)(u >> 8);
        m->reg[R_LTCBL] = (uint8_t)u;
        if (tc < -210.0f || tc > 1372.0f) { flt |= 0x40u; }
        float hi = (float)s16(m->reg[R_LTHFTH], m->reg[R_LTHFTL]) * 0.0625f;
        float lo = (float)s16(m->reg[R_LTLFTH], m->reg[R_LTLFTL]) * 0.0625f;
        if (tc > hi) { flt |= 0x08u; }
        if (tc < lo) { flt |= 0x04u; }
    }
    if (in.ovuv) { flt |= 0x02u; }
    if (cj < -55.0f || cj > 125.0f) { flt |= 0x80u; }
    if (cj > (float)(int8_t)m->reg[R_CJHF]) { flt |= 0x20u; }
    if (cj < (float)(int8_t)m->reg[R_CJLF]) { flt |= 0x10u; }
    if (cr0 & CR0_INTMODE) {
        m->reg[R_SR] |= flt;
    } else {
        m->reg[R_SR] = flt;
    }
    m->drdy = true;
    m->n_conversions++;
    m->last_conv_ns = t_ns;
}

void max31856m_update(max31856m_t *m, uint64_t now_ns)
{
    int guard = 0;
    while (m->conv_active && now_ns >= m->next_conv_ns && guard++ < 100000) {
        max31856m_inputs_t probe = {0};
        if (m->sample) {
            m->sample(m->ctx, m->next_conv_ns, &probe);
        }
        uint64_t t = m->next_conv_ns;
        if (probe.stuck) {
            /* Fault injection: converter hangs, no result, no DRDY. */
            m->next_conv_ns = t + period_ns(m);
            continue;
        }
        conversion(m, t);
        if (m->oneshot) {
            m->oneshot = false;
            m->conv_active = false;
            m->reg[R_CR0] = (uint8_t)(m->reg[R_CR0] & ~CR0_1SHOT);
        } else {
            m->next_conv_ns = t + period_ns(m);
        }
    }
}

bool max31856m_drdy(max31856m_t *m, uint64_t now_ns)
{
    max31856m_update(m, now_ns);
    return m->drdy;
}

bool max31856m_fault(max31856m_t *m, uint64_t now_ns)
{
    max31856m_update(m, now_ns);
    return (m->reg[R_SR] & 0x3Fu & (uint8_t)~m->reg[R_MASK]) != 0u;
}

void max31856m_cs(max31856m_t *m, bool selected, uint64_t now_ns)
{
    max31856m_update(m, now_ns);
    m->selected = selected;
    m->nbytes = 0;
}

static void write_reg(max31856m_t *m, uint8_t a, uint8_t v, uint64_t now_ns)
{
    if (a > R_CJTL) {
        return; /* read only */
    }
    if ((a == R_CJTH || a == R_CJTL) && !(m->reg[R_CR0] & CR0_CJDIS)) {
        return; /* only writable with the internal CJ sensor disabled */
    }
    if (a != R_CR0) {
        m->reg[a] = v;
        return;
    }
    uint8_t old = m->reg[R_CR0];
    if (v & CR0_FAULTCLR) {
        m->reg[R_SR] = 0;
    }
    v = (uint8_t)(v & ~CR0_FAULTCLR);
    m->reg[R_CR0] = v;
    bool was_auto = (old & CR0_CMODE) != 0u;
    bool now_auto = (v & CR0_CMODE) != 0u;
    if (now_auto && !was_auto) {
        m->conv_active = true;
        m->oneshot = false;
        m->next_conv_ns = now_ns + first_ns(m);
    } else if (!now_auto && was_auto) {
        m->conv_active = false;
    }
    if (!now_auto && (v & CR0_1SHOT) && !m->conv_active) {
        m->conv_active = true;
        m->oneshot = true;
        m->next_conv_ns = now_ns + first_ns(m);
    }
}

uint8_t max31856m_xfer(max31856m_t *m, uint8_t mosi, uint64_t now_ns)
{
    max31856m_update(m, now_ns);
    if (!m->selected) {
        return 0xFFu;
    }
    uint8_t miso = 0xFFu;
    if (m->nbytes == 0) {
        m->addr = (uint8_t)(mosi & 0x0Fu);
        m->write = (mosi & 0x80u) != 0u;
    } else if (m->write) {
        write_reg(m, m->addr, mosi, now_ns);
        m->addr = (uint8_t)((m->addr + 1u) & 0x0Fu);
    } else {
        miso = m->reg[m->addr];
        if (m->addr >= R_LTCBH && m->addr <= R_LTCBL) {
            m->drdy = false;
        }
        m->addr = (uint8_t)((m->addr + 1u) & 0x0Fu);
    }
    m->nbytes++;
    return miso;
}
