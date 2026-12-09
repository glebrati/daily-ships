/* test_core_filter.c : median of 3 spike rejection, IIR step response
 * against the analytic RC curve, moving average window. */
#include <math.h>

#include "filter.h"
#include "tst.h"

static void test_median3(void)
{
    TST_NEAR(med3_of(1.0f, 2.0f, 3.0f), 2.0f, 0);
    TST_NEAR(med3_of(3.0f, 1.0f, 2.0f), 2.0f, 0);
    TST_NEAR(med3_of(2.0f, 3.0f, 1.0f), 2.0f, 0);
    TST_NEAR(med3_of(5.0f, 5.0f, -9.0f), 5.0f, 0);
    med3_t m;
    med3_reset(&m);
    /* first sample primes the window */
    TST_NEAR(med3_push(&m, 10.0f), 10.0f, 0);
    /* a single spike, high or low, never reaches the output */
    TST_NEAR(med3_push(&m, 1000.0f), 10.0f, 0);
    TST_NEAR(med3_push(&m, 10.0f), 10.0f, 0);
    TST_NEAR(med3_push(&m, -500.0f), 10.0f, 0);
    TST_NEAR(med3_push(&m, 10.0f), 10.0f, 0);
    /* a step passes after two samples */
    TST_NEAR(med3_push(&m, 20.0f), 10.0f, 0);
    TST_NEAR(med3_push(&m, 20.0f), 20.0f, 0);
    /* spike right after reset is rejected too (priming) */
    med3_reset(&m);
    med3_push(&m, 1.0f);
    TST_NEAR(med3_push(&m, 99.0f), 1.0f, 0);
}

static void test_iir_step(void)
{
    const float fc = 10.0f, fs = 200.0f;
    iir1_t f;
    iir1_init(&f, fc, fs);
    TST_NEAR(f.a, 1.0f - expf(-2.0f * 3.14159265f * fc / fs), 1e-6);
    TST_NEAR(f.a, 0.2696f, 1e-3);
    /* first sample initialises the state: no start up ramp */
    TST_NEAR(iir1_push(&f, 0.0f), 0.0f, 0);
    /* unit step: y[n] = 1 - (1 - a)^n, exactly the sampled RC response */
    float y = 0.0f;
    int n63 = -1;
    for (int n = 1; n <= 200; n++) {
        y = iir1_push(&f, 1.0f);
        float expect = 1.0f - powf(1.0f - f.a, (float)n);
        if (fabsf(y - expect) > 1e-5f) {
            TST_ASSERT(0);
            break;
        }
        if (n63 < 0 && y >= 0.632f) {
            n63 = n;
        }
    }
    /* tau = 1/(2 pi fc) = 15.9 ms = 3.18 samples at 200 Hz: 63 % after 4 */
    TST_EQ(n63, 4);
    TST_NEAR(y, 1.0f, 1e-6);
    /* monotonic, no overshoot */
    iir1_reset(&f);
    iir1_push(&f, 0.0f);
    float prev = 0.0f;
    int mono = 1;
    for (int n = 0; n < 50; n++) {
        float v = iir1_push(&f, 5.0f);
        mono = mono && v >= prev && v <= 5.0f;
        prev = v;
    }
    TST_ASSERT(mono);
    /* a 50 Hz sine at fs 200 Hz is attenuated (first order, 10 Hz corner:
     * |H| about 0.2) */
    iir1_reset(&f);
    float peak = 0.0f;
    for (int n = 0; n < 400; n++) {
        float x = sinf(2.0f * 3.14159265f * 50.0f * (float)n / fs);
        float v = iir1_push(&f, x);
        if (n > 100 && fabsf(v) > peak) {
            peak = fabsf(v);
        }
    }
    TST_ASSERT(peak < 0.3f && peak > 0.1f);
    /* degenerate parameters fall back to pass through */
    iir1_init(&f, 0.0f, 200.0f);
    iir1_push(&f, 1.0f);
    TST_NEAR(iir1_push(&f, 7.0f), 7.0f, 0);
}

static void test_median_then_iir(void)
{
    /* the AIN chain: a single spike of 1000 on a 1.0 baseline leaves the
     * filtered value untouched */
    med3_t m;
    iir1_t f;
    med3_reset(&m);
    iir1_init(&f, 10.0f, 200.0f);
    float worst = 0.0f;
    for (int n = 0; n < 100; n++) {
        float x = (n == 50) ? 1000.0f : 1.0f;
        float v = iir1_push(&f, med3_push(&m, x));
        if (fabsf(v - 1.0f) > worst) {
            worst = fabsf(v - 1.0f);
        }
    }
    TST_NEAR(worst, 0.0f, 1e-6);
}

static void test_moving_average(void)
{
    mavg_t m;
    mavg_init(&m, 4);
    TST_NEAR(mavg_push(&m, 4.0f), 4.0f, 0);
    TST_NEAR(mavg_push(&m, 8.0f), 6.0f, 0);
    TST_NEAR(mavg_push(&m, 0.0f), 4.0f, 0);
    TST_NEAR(mavg_push(&m, 0.0f), 3.0f, 0);
    TST_NEAR(mavg_push(&m, 0.0f), 2.0f, 0); /* 4 dropped out */
    TST_NEAR(mavg_push(&m, 0.0f), 0.0f, 0);
    /* step response reaches the new value after exactly N samples */
    mavg_reset(&m);
    for (int i = 0; i < 4; i++) {
        mavg_push(&m, 5.0f);
    }
    TST_NEAR(mavg_push(&m, 9.0f), 6.0f, 1e-6);
    mavg_push(&m, 9.0f);
    mavg_push(&m, 9.0f);
    TST_NEAR(mavg_push(&m, 9.0f), 9.0f, 1e-6);
    /* no drift over a long run */
    mavg_init(&m, 4);
    float v = 0.0f;
    for (int i = 0; i < 100000; i++) {
        v = mavg_push(&m, (i % 2 == 0) ? 3.3f : 3.1f);
    }
    TST_NEAR(v, 3.2f, 1e-5);
    /* window clamps */
    mavg_init(&m, 0);
    TST_EQ(m.n, 1);
    mavg_init(&m, 200);
    TST_EQ(m.n, MAVG_MAX);
}

int main(void)
{
    TST_RUN(test_median3);
    TST_RUN(test_iir_step);
    TST_RUN(test_median_then_iir);
    TST_RUN(test_moving_average);
    return TST_DONE();
}
