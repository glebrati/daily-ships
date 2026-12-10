/* simm_util.c : small deterministic helpers shared by the device models. */
#include "sim_models.h"

uint32_t simm_rand(uint32_t *state)
{
    uint32_t x = *state ? *state : 0x2545F491u;
    x ^= x << 13;
    x ^= x >> 17;
    x ^= x << 5;
    *state = x;
    return x;
}

float simm_gauss(uint32_t *state)
{
    /* Sum of four uniforms has variance 1/3, scaled to unit variance. */
    float s = 0.0f;
    for (int i = 0; i < 4; i++) {
        s += (float)(simm_rand(state) >> 8) * (1.0f / 16777216.0f);
    }
    return (s - 2.0f) * 1.7320508f;
}
