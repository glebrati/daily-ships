/*
 * profile.h : synthetic bench signal profile for the SIL.
 *
 * Purely synthetic numbers on a time axis with neutral phase names:
 *   PRETEST   0..10 s  ambient, pressures at zero, pots constant
 *   RAMP     10..20 s  P1 to 60 kPa, P2 to 40 kPa, TC1 first order to 120
 *   STEADY   20..40 s  plateau with noise
 *   SHUTDOWN 40..50 s  decay
 *   COOLDOWN 50 s ..   slow return to ambient
 * The value of every signal is a pure function of (seed, time, injections),
 * so a run is reproducible whatever the polling pattern of the firmware.
 */
#ifndef SIM_PROFILE_H
#define SIM_PROFILE_H

#include <stdbool.h>
#include <stdint.h>

typedef struct {
    float tc_c[2];        /* thermocouple hot junction, degC              */
    bool  tc_open[2];
    float cj_c[2];        /* converter die (cold junction), degC          */
    float ain_ratio[4];   /* sensor output / excitation                   */
    bool  ain_open[4];    /* connector open: 1M pulldown wins             */
    float vbus_v;
    float ibus_a;
    float v5_v;           /* 5V_SYS, also ADS1220 AVDD and TPS2051 input  */
    float vdda_v;
    float mcu_c;
    bool  exc_oc;         /* overcurrent on the excitation output        */
    float exc_oc_since_s; /* start of the active overcurrent window       */
    bool  ack_btn;
    bool  ina_nack;
    bool  ads_no_drdy;
    bool  tc_stuck[2];
    bool  tc_dead[2];     /* MISO stuck high                              */
    bool  flash_dead;
} sim_signals_t;

#define PROFILE_MAX_INJ 32

typedef struct {
    int    kind;
    double t0, t1;        /* active for t0 <= t < t1                      */
} profile_inj_t;

typedef struct {
    uint32_t      seed;
    int           n_inj;
    profile_inj_t inj[PROFILE_MAX_INJ];
} profile_t;

/* name: "nominal" or "faults". 0 on success. */
int  profile_init(profile_t *p, const char *name, uint32_t seed);
/* "NAME@T" or "NAME@T+D" (seconds). 0 on success, negative if unknown. */
int  profile_add_inject(profile_t *p, const char *spec);
void profile_eval(const profile_t *p, double t_s, sim_signals_t *out);
const char *profile_phase(double t_s);
/* Comma separated list of injection names, for --help. */
const char *profile_inject_names(void);

#endif /* SIM_PROFILE_H */
