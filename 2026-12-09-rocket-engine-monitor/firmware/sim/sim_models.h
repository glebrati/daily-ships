/*
 * sim_models.h : register level device models used by the host SIL.
 *
 * The models know nothing about hal.h. They are driven byte by byte by
 * sim/hal_sim.c, which owns the simulated clock and passes the current sim
 * time (ns) into every call. Analog inputs come from a sample callback so a
 * model never reads the signal profile directly.
 *
 * Register details marked "from datasheet memory, verify" in the .c files
 * were written without access to the vendor datasheets and must be checked
 * before they are trusted for real hardware work.
 */
#ifndef SIM_MODELS_H
#define SIM_MODELS_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include <stdio.h>

/* ------------------------------------------------------------ helpers */
uint32_t simm_rand(uint32_t *state);      /* xorshift32, never returns 0 */
float    simm_gauss(uint32_t *state);     /* approx N(0,1), Irwin Hall 4 */

/* -------------------------------------------------------------- ADS1220 */
typedef struct {
    float ain_v[4];  /* AIN0..AIN3 to AVSS, volts                         */
    float refp0_v;   /* REFP0 to AVSS                                    */
    float refn0_v;   /* REFN0 to AVSS                                    */
    float avdd_v;    /* AVDD to AVSS                                     */
    float die_c;     /* internal temperature sensor                      */
    bool  no_drdy;   /* fault injection: conversions never complete      */
} ads1220m_inputs_t;

typedef void (*ads1220m_sample_fn)(void *ctx, uint64_t t_ns, ads1220m_inputs_t *in);

typedef struct {
    uint8_t  reg[4];
    int      state;          /* command decoder state                     */
    uint8_t  idx, cnt;       /* RREG/WREG register pointer and remaining  */
    uint8_t  out[3];         /* RDATA shift register                      */
    uint8_t  out_idx;
    bool     selected;
    bool     powered_down;
    bool     converting;
    bool     continuous;
    uint64_t conv_done_ns;
    uint64_t period_ns;
    uint64_t reset_ns;       /* last RESET, for the post reset wait check */
    bool     drdy;           /* true = DRDY asserted (pin low)            */
    int32_t  result;
    uint32_t rng;
    float    noise_v_rms;
    ads1220m_sample_fn sample;
    void    *ctx;
    /* statistics for tests */
    uint32_t n_conversions;
    uint32_t n_bad_cmds;
    uint32_t n_timing_violations;
    uint32_t n_overwritten;  /* results replaced before being read        */
} ads1220m_t;

void    ads1220m_init(ads1220m_t *m, uint32_t seed, ads1220m_sample_fn fn, void *ctx);
void    ads1220m_cs(ads1220m_t *m, bool selected, uint64_t now_ns);
uint8_t ads1220m_xfer(ads1220m_t *m, uint8_t mosi, uint64_t now_ns);
bool    ads1220m_drdy(ads1220m_t *m, uint64_t now_ns);
uint64_t ads1220m_conv_time_ns(const ads1220m_t *m);

/* ------------------------------------------------------------- MAX31856 */
typedef struct {
    float tc_c;      /* hot junction temperature the converter would see */
    float cj_c;      /* die / cold junction temperature                  */
    bool  open;      /* thermocouple open circuit                        */
    bool  ovuv;      /* input over or under voltage                      */
    bool  stuck;     /* fault injection: conversions stop                */
} max31856m_inputs_t;

typedef void (*max31856m_sample_fn)(void *ctx, uint64_t t_ns, max31856m_inputs_t *in);

typedef struct {
    uint8_t  reg[16];
    bool     selected;
    int      nbytes;         /* bytes in the current CS frame            */
    uint8_t  addr;
    bool     write;
    bool     conv_active;
    bool     oneshot;
    uint64_t next_conv_ns;
    bool     drdy;           /* true = asserted (pin low)                */
    uint32_t rng;
    max31856m_sample_fn sample;
    void    *ctx;
    uint32_t n_conversions;
    uint64_t last_conv_ns;
} max31856m_t;

void    max31856m_init(max31856m_t *m, uint32_t seed, max31856m_sample_fn fn, void *ctx);
void    max31856m_cs(max31856m_t *m, bool selected, uint64_t now_ns);
uint8_t max31856m_xfer(max31856m_t *m, uint8_t mosi, uint64_t now_ns);
bool    max31856m_drdy(max31856m_t *m, uint64_t now_ns);
bool    max31856m_fault(max31856m_t *m, uint64_t now_ns);
void    max31856m_update(max31856m_t *m, uint64_t now_ns);

/* --------------------------------------------------------------- INA226 */
typedef struct {
    float vbus_v;
    float vshunt_v;  /* across the shunt, positive = load current        */
    bool  nack;      /* fault injection: device does not acknowledge     */
} ina226m_inputs_t;

typedef void (*ina226m_sample_fn)(void *ctx, uint64_t t_ns, ina226m_inputs_t *in);

typedef struct {
    uint16_t cfg, cal, mask_en, alert_lim;
    int16_t  shunt;
    uint16_t bus;
    uint16_t power;
    int16_t  current;
    uint8_t  ptr;
    uint64_t t_start_ns;     /* start of the continuous conversion chain */
    uint64_t n_done;         /* conversions already reflected in regs    */
    uint32_t rng;
    ina226m_sample_fn sample;
    void    *ctx;
    uint32_t n_conversions;
} ina226m_t;

void ina226m_init(ina226m_t *m, uint32_t seed, ina226m_sample_fn fn, void *ctx);
/* 0 = ACK, negative = NACK. A write of one byte only sets the pointer. */
int  ina226m_write(ina226m_t *m, const uint8_t *d, size_t n, uint64_t now_ns);
int  ina226m_read(ina226m_t *m, uint8_t *d, size_t n, uint64_t now_ns);
uint64_t ina226m_period_ns(const ina226m_t *m);

/* ------------------------------------------------------------- W25Q128JV */
#define W25QM_SIZE   (16u * 1024u * 1024u)

typedef struct {
    uint8_t *mem;            /* W25QM_SIZE bytes                          */
    FILE    *fp;             /* optional write through backing file       */
    bool     selected;
    uint8_t  op;
    uint32_t nbytes;
    uint32_t addr;
    uint8_t  page[256];
    bool     touched[256];
    uint32_t n_data;
    bool     wel;
    uint64_t busy_until_ns;
    bool     powered_down;
    bool     reset_enable;
    bool     dead;           /* fault injection: MISO stuck high          */
    bool     worst_case;     /* use max program/erase times               */
    uint64_t t_pp_ns, t_se_ns, t_be_ns, t_ce_ns;
    uint32_t n_programs, n_erases, n_ignored;
} w25qm_t;

int     w25qm_init(w25qm_t *m, const char *backing_file); /* NULL = RAM */
void    w25qm_free(w25qm_t *m);
void    w25qm_set_worst_case(w25qm_t *m, bool on);
void    w25qm_cs(w25qm_t *m, bool selected, uint64_t now_ns);
uint8_t w25qm_xfer(w25qm_t *m, uint8_t mosi, uint64_t now_ns);
bool    w25qm_busy(const w25qm_t *m, uint64_t now_ns);

/* --------------------------------------------------------------- ST7789V */
#define ST7789M_W 240u
#define ST7789M_H 320u

typedef struct {
    uint16_t fb[ST7789M_W * ST7789M_H];
    bool     selected;
    uint8_t  cmd;
    uint8_t  param[8];
    int      nparam;
    uint16_t xs, xe, ys, ye, x, y;
    bool     ram_write;
    bool     have_hi;
    uint8_t  hi;
    bool     in_reset;
    bool     sleeping;
    bool     display_on;
    bool     inverted;
    uint8_t  madctl;
    uint8_t  colmod;
    uint64_t ready_ns;       /* commands before this time are violations */
    uint64_t bytes;          /* every byte clocked in, cmd and data      */
    uint64_t pixels;
    uint32_t n_violations;
    uint32_t n_clipped;
} st7789m_t;

void st7789m_init(st7789m_t *m);
void st7789m_reset_pin(st7789m_t *m, bool held, uint64_t now_ns);
void st7789m_cs(st7789m_t *m, bool selected);
void st7789m_byte(st7789m_t *m, uint8_t b, bool dc_data, uint64_t now_ns);
/* What the panel shows (black when off, sleeping or backlight off). */
uint16_t st7789m_visible(const st7789m_t *m, unsigned x, unsigned y, bool backlight);
int  st7789m_dump_ppm(const st7789m_t *m, const char *path, bool backlight);

#endif /* SIM_MODELS_H */
