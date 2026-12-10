/* filter.c : median of 3, first order IIR, moving average. */
#include "filter.h"

#include <math.h>

#define FILTER_TWO_PI 6.28318530718f

float med3_of(float a, float b, float c)
{
    float lo = (a < b) ? a : b;
    float hi = (a < b) ? b : a;
    float m = (hi < c) ? hi : c;
    return (lo > m) ? lo : m;
}

void med3_reset(med3_t *m)
{
    m->s[0] = m->s[1] = m->s[2] = 0.0f;
    m->idx = 0;
    m->primed = false;
}

float med3_push(med3_t *m, float x)
{
    if (!m->primed) {
        m->s[0] = m->s[1] = m->s[2] = x;
        m->idx = 0;
        m->primed = true;
        return x;
    }
    m->s[m->idx] = x;
    m->idx = (uint8_t)((m->idx + 1u) % 3u);
    return med3_of(m->s[0], m->s[1], m->s[2]);
}

void iir1_init(iir1_t *f, float fc_hz, float fs_hz)
{
    float a = 1.0f;
    if (fc_hz > 0.0f && fs_hz > 0.0f) {
        a = 1.0f - expf(-FILTER_TWO_PI * fc_hz / fs_hz);
    }
    if (!(a > 0.0f)) {
        a = 1.0f;
    }
    if (a > 1.0f) {
        a = 1.0f;
    }
    f->a = a;
    iir1_reset(f);
}

void iir1_reset(iir1_t *f)
{
    f->y = 0.0f;
    f->primed = false;
}

float iir1_push(iir1_t *f, float x)
{
    if (!f->primed) {
        f->y = x;
        f->primed = true;
    } else {
        f->y += f->a * (x - f->y);
    }
    return f->y;
}

void mavg_init(mavg_t *m, uint8_t n)
{
    if (n < 1u) {
        n = 1u;
    }
    if (n > MAVG_MAX) {
        n = (uint8_t)MAVG_MAX;
    }
    m->n = n;
    mavg_reset(m);
}

void mavg_reset(mavg_t *m)
{
    for (unsigned i = 0; i < MAVG_MAX; i++) {
        m->buf[i] = 0.0f;
    }
    m->count = 0;
    m->idx = 0;
}

float mavg_push(mavg_t *m, float x)
{
    m->buf[m->idx] = x;
    m->idx = (uint8_t)((m->idx + 1u) % m->n);
    if (m->count < m->n) {
        m->count++;
    }
    float sum = 0.0f;
    for (unsigned i = 0; i < m->count; i++) {
        sum += m->buf[i];
    }
    return sum / (float)m->count;
}
