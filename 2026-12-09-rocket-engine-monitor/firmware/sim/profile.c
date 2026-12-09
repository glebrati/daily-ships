/*
 * profile.c : synthetic bench signal profile and scripted injections.
 *
 * Everything here is an invented, smooth test signal for exercising the
 * firmware. Phase names are neutral (PRETEST, RAMP, STEADY, SHUTDOWN,
 * COOLDOWN); the numbers do not model any physical process.
 *
 * Nominal profile
 *   TC1: 22 degC, first order toward 120 degC from 10 s (tau 5 s), decays
 *        toward ambient from 40 s (tau 12 s).
 *   TC2: 22 degC, first order toward 65 degC from 10 s (tau 8 s), decays
 *        from 40 s (tau 15 s).
 *   P1/P2: 0 kPa (ratio 0.04), linear ramp to 60/40 kPa over 10..20 s,
 *        plateau with a small 0.7 Hz ripple, exponential decay from 40 s
 *        (tau 1.5 s). Ratio = 0.04 + 0.009 P (ICD section 5).
 *   AIN3/AIN4: potentiometers at 35 % and 62 %.
 *   Bus 12.0 V, 0.20 A. V5 5.02 V, VDDA 3.30 V, die 33 degC rising to 37.
 *   Noise: gaussian, larger in STEADY, drawn from a hash of (seed, signal,
 *   millisecond), so it does not depend on how often the firmware polls.
 *
 * "faults" profile = nominal plus
 *   TC2_OPEN@25  TC1_HOT@32+3  AIN4_OPEN@36  EXC_OC@45+1  VBUS_SAG@52+3
 *   ACK@58+0.2
 */
#include <math.h>
#include <stdlib.h>
#include <string.h>
#include "profile.h"

enum {
    I_TC1_OPEN, I_TC2_OPEN, I_TC1_HOT, I_TC2_HOT,
    I_AIN1_OPEN, I_AIN2_OPEN, I_AIN3_OPEN, I_AIN4_OPEN,
    I_AIN1_SHORT, I_AIN2_SHORT, I_AIN3_SHORT, I_AIN4_SHORT,
    I_EXC_OC, I_VBUS_SAG, I_VBUS_UV, I_VBUS_OV, I_IBUS_HIGH,
    I_V5_LOW, I_VDDA_LOW, I_MCU_HOT, I_ACK,
    I_INA_NACK, I_ADS_NODRDY, I_TC1_STUCK, I_TC2_STUCK,
    I_TC1_DEAD, I_TC2_DEAD, I_FLASH_DEAD,
    I_COUNT
};

static const struct {
    const char *name;
    double      dur;   /* default duration in s, negative = until the end */
} k_inj[I_COUNT] = {
    {"TC1_OPEN", -1}, {"TC2_OPEN", -1}, {"TC1_HOT", 3}, {"TC2_HOT", 3},
    {"AIN1_OPEN", -1}, {"AIN2_OPEN", -1}, {"AIN3_OPEN", -1}, {"AIN4_OPEN", -1},
    {"AIN1_SHORT", -1}, {"AIN2_SHORT", -1}, {"AIN3_SHORT", -1}, {"AIN4_SHORT", -1},
    {"EXC_OC", 1}, {"VBUS_SAG", 3}, {"VBUS_UV", 3}, {"VBUS_OV", 3}, {"IBUS_HIGH", 3},
    {"V5_LOW", 3}, {"VDDA_LOW", 3}, {"MCU_HOT", 5}, {"ACK", 0.2},
    {"INA_NACK", -1}, {"ADS_NODRDY", -1}, {"TC1_STUCK", -1}, {"TC2_STUCK", -1},
    {"TC1_DEAD", -1}, {"TC2_DEAD", -1}, {"FLASH_DEAD", -1},
};

#define T_END 1e30
#define AMBIENT 22.0
#define HOT_TARGET 215.0

/* ---------------------------------------------------------------- noise */
static uint64_t mix64(uint64_t z)
{
    z += 0x9E3779B97F4A7C15ull;
    z = (z ^ (z >> 30)) * 0xBF58476D1CE4E5B9ull;
    z = (z ^ (z >> 27)) * 0x94D049BB133111EBull;
    return z ^ (z >> 31);
}

static double gauss(uint32_t seed, unsigned stream, double t_s)
{
    uint64_t k = (uint64_t)(t_s * 1000.0);
    uint64_t h = mix64(((uint64_t)seed << 32) ^ ((uint64_t)stream << 56) ^ k);
    double s = 0.0;
    for (int i = 0; i < 4; i++) {
        s += (double)((h >> (16 * i)) & 0xFFFFu) / 65535.0;
    }
    return (s - 2.0) * 1.7320508;
}

/* --------------------------------------------------------------- phases */
const char *profile_phase(double t)
{
    if (t < 10.0) { return "PRETEST"; }
    if (t < 20.0) { return "RAMP"; }
    if (t < 40.0) { return "STEADY"; }
    if (t < 50.0) { return "SHUTDOWN"; }
    return "COOLDOWN";
}

static double phase_scale(double t, double quiet, double ramp, double steady)
{
    if (t < 10.0) { return quiet; }
    if (t < 20.0) { return ramp; }
    if (t < 40.0) { return steady; }
    if (t < 50.0) { return ramp; }
    return quiet;
}

static double first_order(double t, double target, double tau_up, double tau_down)
{
    if (t < 10.0) {
        return AMBIENT;
    }
    double up = AMBIENT + (target - AMBIENT) * (1.0 - exp(-(fmin(t, 40.0) - 10.0) / tau_up));
    if (t < 40.0) {
        return up;
    }
    return AMBIENT + (up - AMBIENT) * exp(-(t - 40.0) / tau_down);
}

static double pressure(double t, double pmax)
{
    if (t < 10.0) {
        return 0.0;
    }
    if (t < 20.0) {
        return pmax * (t - 10.0) / 10.0;
    }
    if (t < 40.0) {
        return pmax * (1.0 + 0.005 * sin(2.0 * 3.14159265358979 * 0.7 * (t - 20.0)));
    }
    return pmax * exp(-(t - 40.0) / 1.5);
}

/* ---------------------------------------------------------- injections */
static int find_kind(const char *name, size_t len)
{
    for (int i = 0; i < I_COUNT; i++) {
        if (strlen(k_inj[i].name) == len && strncmp(k_inj[i].name, name, len) == 0) {
            return i;
        }
    }
    return -1;
}

int profile_add_inject(profile_t *p, const char *spec)
{
    const char *at = strchr(spec, '@');
    if (!at || p->n_inj >= PROFILE_MAX_INJ) {
        return -1;
    }
    int kind = find_kind(spec, (size_t)(at - spec));
    if (kind < 0) {
        return -2;
    }
    char *end = NULL;
    double t0 = strtod(at + 1, &end);
    if (end == at + 1 || t0 < 0.0) {
        return -3;
    }
    double dur = k_inj[kind].dur;
    if (*end == '+') {
        const char *ds = end + 1;
        dur = strtod(ds, &end);
        if (end == ds || dur <= 0.0) {
            return -4;
        }
    }
    if (*end != '\0') {
        return -5;
    }
    profile_inj_t *in = &p->inj[p->n_inj++];
    in->kind = kind;
    in->t0 = t0;
    in->t1 = dur < 0.0 ? T_END : t0 + dur;
    return 0;
}

const char *profile_inject_names(void)
{
    return "TC1_OPEN TC2_OPEN TC1_HOT TC2_HOT AIN1..4_OPEN AIN1..4_SHORT EXC_OC "
           "VBUS_SAG VBUS_UV VBUS_OV IBUS_HIGH V5_LOW VDDA_LOW MCU_HOT ACK "
           "INA_NACK ADS_NODRDY TC1_STUCK TC2_STUCK TC1_DEAD TC2_DEAD FLASH_DEAD";
}

int profile_init(profile_t *p, const char *name, uint32_t seed)
{
    memset(p, 0, sizeof *p);
    p->seed = seed;
    if (!name || strcmp(name, "nominal") == 0) {
        return 0;
    }
    if (strcmp(name, "faults") == 0) {
        static const char *const script[] = {
            "TC2_OPEN@25", "TC1_HOT@32+3", "AIN4_OPEN@36", "EXC_OC@45+1",
            "VBUS_SAG@52+3", "ACK@58+0.2",
        };
        for (size_t i = 0; i < sizeof script / sizeof script[0]; i++) {
            if (profile_add_inject(p, script[i]) != 0) {
                return -1;
            }
        }
        return 0;
    }
    return -1;
}

/* Hot excursion on top of the base curve: first order rise toward
 * HOT_TARGET (tau 0.4 s) while active, first order decay (tau 0.8 s). */
static double excursion(double t, double t0, double t1, double base)
{
    if (t < t0) {
        return 0.0;
    }
    if (t < t1) {
        return (HOT_TARGET - base) * (1.0 - exp(-(t - t0) / 0.4));
    }
    double e1 = (HOT_TARGET - base) * (1.0 - exp(-(t1 - t0) / 0.4));
    return e1 * exp(-(t - t1) / 0.8);
}

void profile_eval(const profile_t *p, double t, sim_signals_t *o)
{
    memset(o, 0, sizeof *o);
    uint32_t sd = p->seed;
    double tc_base[2] = {first_order(t, 120.0, 5.0, 12.0), first_order(t, 65.0, 8.0, 15.0)};
    double tc_n = phase_scale(t, 0.05, 0.15, 0.30);
    double p_n = phase_scale(t, 0.05, 0.20, 0.40);
    double tc[2] = {tc_base[0], tc_base[1]};
    double pr[2] = {pressure(t, 60.0), pressure(t, 40.0)};
    double ratio[4];
    for (int i = 0; i < 2; i++) {
        ratio[i] = 0.04 + 0.009 * (pr[i] + p_n * gauss(sd, 10u + (unsigned)i, t));
    }
    ratio[2] = 0.350 + 0.0003 * gauss(sd, 12u, t);
    ratio[3] = 0.620 + 0.0003 * gauss(sd, 13u, t);
    double vbus = 12.0 + 0.004 * gauss(sd, 20u, t);
    double ibus = 0.200 + 0.002 * gauss(sd, 21u, t);
    double v5 = 5.02 + 0.003 * gauss(sd, 22u, t);
    double vdda = 3.30 + 0.002 * gauss(sd, 23u, t);
    double mcu = 33.0 + 4.0 * (1.0 - exp(-t / 90.0)) + 0.2 * gauss(sd, 24u, t);
    double cj0 = 24.0 + 1.5 * (1.0 - exp(-t / 120.0));

    for (int i = 0; i < p->n_inj; i++) {
        const profile_inj_t *in = &p->inj[i];
        bool on = t >= in->t0 && t < in->t1;
        switch (in->kind) {
        case I_TC1_HOT: case I_TC2_HOT: {
            int ch = in->kind - I_TC1_HOT;
            tc[ch] += excursion(t, in->t0, in->t1, tc_base[ch]);
            break;
        }
        default: break;
        }
        if (!on) {
            continue;
        }
        switch (in->kind) {
        case I_TC1_OPEN: case I_TC2_OPEN: o->tc_open[in->kind - I_TC1_OPEN] = true; break;
        case I_AIN1_OPEN: case I_AIN2_OPEN: case I_AIN3_OPEN: case I_AIN4_OPEN:
            o->ain_open[in->kind - I_AIN1_OPEN] = true;
            break;
        case I_AIN1_SHORT: case I_AIN2_SHORT: case I_AIN3_SHORT: case I_AIN4_SHORT:
            ratio[in->kind - I_AIN1_SHORT] = 0.995;
            break;
        case I_EXC_OC: o->exc_oc = true; o->exc_oc_since_s = (float)in->t0; break;
        case I_VBUS_SAG: vbus = 8.5 + 0.004 * gauss(sd, 20u, t); break;
        case I_VBUS_UV: vbus = 7.5; break;
        case I_VBUS_OV: vbus = 29.0; break;
        case I_IBUS_HIGH: ibus = 0.70; break;
        case I_V5_LOW: v5 = 4.40; break;
        case I_VDDA_LOW: vdda = 3.12; break;
        case I_MCU_HOT: mcu = 105.0; break;
        case I_ACK: o->ack_btn = true; break;
        case I_INA_NACK: o->ina_nack = true; break;
        case I_ADS_NODRDY: o->ads_no_drdy = true; break;
        case I_TC1_STUCK: case I_TC2_STUCK: o->tc_stuck[in->kind - I_TC1_STUCK] = true; break;
        case I_TC1_DEAD: case I_TC2_DEAD: o->tc_dead[in->kind - I_TC1_DEAD] = true; break;
        case I_FLASH_DEAD: o->flash_dead = true; break;
        default: break;
        }
    }
    for (int i = 0; i < 2; i++) {
        o->tc_c[i] = (float)(tc[i] + tc_n * gauss(sd, 1u + (unsigned)i, t));
        o->cj_c[i] = (float)(cj0 + 0.3 * i + 0.02 * gauss(sd, 3u + (unsigned)i, t));
    }
    for (int i = 0; i < 4; i++) {
        o->ain_ratio[i] = (float)ratio[i];
    }
    o->vbus_v = (float)vbus;
    o->ibus_a = (float)ibus;
    o->v5_v = (float)v5;
    o->vdda_v = (float)vdda;
    o->mcu_c = (float)mcu;
}
