/* filter.h : the three filters of ICD section 7, single precision only.
 *   median of 3   spike rejection on ADS1220 samples
 *   IIR 1st order low pass, fc 10 Hz at the AIN sample rate
 *   moving avg N  MCU ADC channels (N = 4 at 10 Hz)
 * None of them accept NaN: the caller drops invalid samples and resets the
 * filter when a channel comes back. */
#ifndef REMS_FILTER_H
#define REMS_FILTER_H
#include <stdbool.h>
#include <stdint.h>

/* ---------------------------------------------------------- median 3
 * The first sample primes all three taps, so a spike as second sample is
 * already rejected and there is no start up transient. */
typedef struct {
    float   s[3];
    uint8_t idx;
    bool    primed;
} med3_t;

void  med3_reset(med3_t *m);
float med3_push(med3_t *m, float x);
float med3_of(float a, float b, float c);

/* ---------------------------------------------- first order IIR (EMA)
 * y += a (x - y) with a = 1 - exp(-2 pi fc / fs): the step invariant
 * discretisation of an RC low pass, so after fs / (2 pi fc) samples a step
 * has reached 1 - 1/e (63.2 %). The first sample initialises y. */
typedef struct {
    float a;
    float y;
    bool  primed;
} iir1_t;

void  iir1_init(iir1_t *f, float fc_hz, float fs_hz);
void  iir1_reset(iir1_t *f);
float iir1_push(iir1_t *f, float x);

/* ------------------------------------------------ moving average N */
#define MAVG_MAX 16u
typedef struct {
    float   buf[MAVG_MAX];
    uint8_t n;     /* window length, 1..MAVG_MAX */
    uint8_t count; /* samples held, <= n         */
    uint8_t idx;
} mavg_t;

void  mavg_init(mavg_t *m, uint8_t n);
void  mavg_reset(mavg_t *m);
/* Mean of the last min(count, n) samples. Recomputed from the window each
 * call (N <= 16) so no running sum can drift. */
float mavg_push(mavg_t *m, float x);

#endif
