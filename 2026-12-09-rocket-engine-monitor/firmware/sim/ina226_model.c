/*
 * ina226_model.c : register level model of the TI INA226 (host SIL only).
 *
 * Verified facts used: MFG id 0x5449, DIE id 0x2260, bus voltage LSB
 * 1.25 mV, shunt voltage LSB 2.5 uV, CAL = 0.00512 / (Current_LSB * Rshunt).
 *
 * From datasheet memory, verify:
 *   Pointer register then 16 bit registers MSB first. 00 CONFIG (reset
 *   0x4127), 01 SHUNT, 02 BUS, 03 POWER, 04 CURRENT, 05 CAL, 06 MASK/ENABLE,
 *   07 ALERT LIMIT, FE MFG ID, FF DIE ID. CONFIG: RST[15], AVG[11:9]
 *   (1, 4, 16, 64, 128, 256, 512, 1024), VBUSCT[8:6], VSHCT[5:3]
 *   (140, 204, 332, 588, 1100, 2116, 4156, 8244 us), MODE[2:0].
 *   Current = Shunt * CAL / 2048 (integer), Power = Current * Bus / 20000.
 *   MASK/ENABLE bit 3 CVRF is set when a conversion completes and cleared
 *   when MASK/ENABLE is read.
 *
 * Model: results update at the end of every AVG * (VBUSCT + VSHCT) period
 * in continuous mode 7 (5 and 6 are treated the same way). Triggered modes
 * 1..3 perform one conversion after a CONFIG write. Averaging is folded
 * into the input noise. The ALERT pin is not modelled.
 */
#include <math.h>
#include "sim_models.h"

#define CFG_RESET 0x4127u

static const uint32_t k_avg[8] = {1, 4, 16, 64, 128, 256, 512, 1024};
static const uint32_t k_ct_us[8] = {140, 204, 332, 588, 1100, 2116, 4156, 8244};

static void defaults(ina226m_t *m)
{
    m->cfg = CFG_RESET;
    m->cal = 0;
    m->mask_en = 0;
    m->alert_lim = 0;
    m->shunt = 0;
    m->bus = 0;
    m->power = 0;
    m->current = 0;
}

void ina226m_init(ina226m_t *m, uint32_t seed, ina226m_sample_fn fn, void *ctx)
{
    *m = (ina226m_t){0};
    defaults(m);
    m->rng = seed ? seed : 11u;
    m->sample = fn;
    m->ctx = ctx;
}

uint64_t ina226m_period_ns(const ina226m_t *m)
{
    uint32_t avg = k_avg[(m->cfg >> 9) & 7u];
    uint32_t mode = m->cfg & 7u;
    uint32_t bus = (mode & 2u) ? k_ct_us[(m->cfg >> 6) & 7u] : 0u;
    uint32_t sh = (mode & 1u) ? k_ct_us[(m->cfg >> 3) & 7u] : 0u;
    return (uint64_t)avg * (uint64_t)(bus + sh) * 1000u;
}

static void recompute(ina226m_t *m)
{
    int32_t cur = ((int32_t)m->shunt * (int32_t)m->cal) / 2048;
    if (cur > 32767) { cur = 32767; }
    if (cur < -32768) { cur = -32768; }
    m->current = (int16_t)cur;
    int32_t a = cur < 0 ? -cur : cur;
    uint32_t p = (uint32_t)(((int64_t)a * (int64_t)m->bus) / 20000);
    m->power = (uint16_t)(p > 0xFFFFu ? 0xFFFFu : p);
}

static void convert(ina226m_t *m, uint64_t t_ns)
{
    ina226m_inputs_t in = {0};
    if (m->sample) {
        m->sample(m->ctx, t_ns, &in);
    }
    uint32_t mode = m->cfg & 7u;
    if (mode & 1u) {
        float sh = (in.vshunt_v + 1.0e-6f * simm_gauss(&m->rng)) / 2.5e-6f;
        long v = lrintf(sh);
        if (v > 32767) { v = 32767; }
        if (v < -32768) { v = -32768; }
        m->shunt = (int16_t)v;
    }
    if (mode & 2u) {
        float b = (in.vbus_v + 0.5e-3f * simm_gauss(&m->rng)) / 1.25e-3f;
        long v = lrintf(b);
        if (v > 0x7FFF) { v = 0x7FFF; }
        if (v < 0) { v = 0; }
        m->bus = (uint16_t)v;
    }
    recompute(m);
    m->mask_en |= 0x0008u;
    m->n_conversions++;
}

static void update(ina226m_t *m, uint64_t now_ns)
{
    uint32_t mode = m->cfg & 7u;
    if (mode == 0u || mode == 4u) {
        return;
    }
    uint64_t per = ina226m_period_ns(m);
    if (per == 0u || now_ns < m->t_start_ns) {
        return;
    }
    uint64_t n = (now_ns - m->t_start_ns) / per;
    if (mode < 4u) {
        n = n >= 1u ? 1u : 0u; /* triggered: single conversion */
    }
    if (n > m->n_done) {
        convert(m, m->t_start_ns + n * per);
        m->n_done = n;
    }
}

static bool nacked(ina226m_t *m, uint64_t now_ns)
{
    ina226m_inputs_t in = {0};
    if (m->sample) {
        m->sample(m->ctx, now_ns, &in);
    }
    return in.nack;
}

int ina226m_write(ina226m_t *m, const uint8_t *d, size_t n, uint64_t now_ns)
{
    if (nacked(m, now_ns)) {
        return -1;
    }
    update(m, now_ns);
    if (n == 0u) {
        return 0;
    }
    m->ptr = d[0];
    if (n < 3u) {
        return 0;
    }
    uint16_t v = (uint16_t)(((unsigned)d[1] << 8) | d[2]);
    switch (m->ptr) {
    case 0x00:
        if (v & 0x8000u) {
            defaults(m);
        } else {
            m->cfg = (uint16_t)((v & 0x0FFFu) | 0x4000u);
        }
        m->t_start_ns = now_ns;
        m->n_done = 0;
        break;
    case 0x05:
        m->cal = (uint16_t)(v & 0x7FFFu);
        recompute(m);
        break;
    case 0x06:
        m->mask_en = (uint16_t)((m->mask_en & 0x001Fu) | (v & 0xFC03u));
        break;
    case 0x07:
        m->alert_lim = v;
        break;
    default:
        break; /* read only or unknown: ignored */
    }
    return 0;
}

int ina226m_read(ina226m_t *m, uint8_t *d, size_t n, uint64_t now_ns)
{
    if (nacked(m, now_ns)) {
        return -1;
    }
    update(m, now_ns);
    uint16_t v;
    switch (m->ptr) {
    case 0x00: v = m->cfg; break;
    case 0x01: v = (uint16_t)m->shunt; break;
    case 0x02: v = m->bus; break;
    case 0x03: v = m->power; break;
    case 0x04: v = (uint16_t)m->current; break;
    case 0x05: v = m->cal; break;
    case 0x06: v = m->mask_en; m->mask_en = (uint16_t)(m->mask_en & ~0x0008u); break;
    case 0x07: v = m->alert_lim; break;
    case 0xFE: v = 0x5449u; break;
    case 0xFF: v = 0x2260u; break;
    default: v = 0; break;
    }
    for (size_t i = 0; i < n; i++) {
        d[i] = (i & 1u) ? (uint8_t)v : (uint8_t)(v >> 8);
    }
    return 0;
}
