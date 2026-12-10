/*
 * sim.h : control interface of the host SIL (sim/hal_sim.c).
 *
 * Time model
 *   One global simulated clock in nanoseconds. It only moves when
 *     1. the firmware calls hal_delay_us(),
 *     2. a bus transfer happens: every SPI byte costs 8 bit times at the
 *        bus clock (SPI1 4 MHz: 2 us, SPI2/SPI3 20 MHz: 0.4 us), every I2C
 *        transaction costs (bytes + 1) * 9 bit times at 400 kHz,
 *     3. small fixed costs for polling: hal_in(), hal_millis(),
 *        hal_micros(), hal_adc_read() each cost 0.1 to 2 us, so a busy
 *        wait on any of them always makes progress,
 *     4. the runner calls sim_step_done() after every app_step(): a fixed
 *        SIM_STEP_COST_NS for the code that the model does not see,
 *     5. a test calls sim_advance_ns() explicitly.
 *   hal_millis() and hal_micros() are derived from that clock, so the
 *   firmware sees a consistent timeline: a slow bus transfer delays its
 *   own loop exactly as it would on the board.
 *
 * Nothing in this header depends on the application, so the driver tests
 * link it without the application sources.
 */
#ifndef REMS_SIM_H
#define REMS_SIM_H

#include <stdbool.h>
#include <stddef.h>
#include <stdint.h>
#include "hal.h"
#include "profile.h"
#include "sim_models.h"

#define SIM_STEP_COST_NS 20000u   /* 20 us per app_step() call            */
#define SIM_LINK_FIFO    2048u    /* emulated USB CDC IN buffer, bytes    */
#define SIM_LINK_RATE    1000000u /* drain rate, bytes per second         */

typedef enum {
    SIM_LINK_CAPTURE = 0,  /* device output kept in memory (tests)        */
    SIM_LINK_STDIO   = 1,  /* device output to stdout, commands on stdin  */
} sim_link_mode_t;

typedef struct {
    uint32_t        seed;
    const char     *profile;     /* "nominal" (NULL) or "faults"          */
    const char     *flash_file;  /* NULL = RAM only                       */
    const char     *can_log;     /* NULL = CAN frames are not logged      */
    sim_link_mode_t link;
} sim_cfg_t;

int      sim_init(const sim_cfg_t *cfg);   /* 0 = ok                       */
void     sim_shutdown(void);
int      sim_inject(const char *spec);     /* "NAME@T" or "NAME@T+D"       */

uint64_t sim_now_ns(void);
double   sim_now_s(void);
void     sim_advance_ns(uint64_t ns);
void     sim_step_done(void);

/* Driver tests: replace the profile by fixed signals (NULL = profile). */
void     sim_override(const sim_signals_t *s);
void     sim_current_signals(sim_signals_t *out);

/* Host link. In capture mode sim_link_take() drains what the device sent
 * and sim_link_send() queues bytes for hal_link_read(). */
size_t   sim_link_take(uint8_t *buf, size_t max);
void     sim_link_send(const uint8_t *data, size_t len);
uint64_t sim_link_bytes_out(void);
void     sim_link_flush(void);             /* stdio mode: fflush stdout    */
bool     sim_stdin_closed(void);

/* Observability */
bool     sim_out_state(hal_out_t pin);
uint32_t sim_out_edges(hal_out_t pin);
float    sim_exc_voltage(void);
uint64_t sim_wdg_max_gap_ns(void);         /* since the first kick         */
uint32_t sim_wdg_kicks(void);
void     sim_wdg_reset_stats(void);         /* e.g. after app_init()        */
uint32_t sim_can_frames(void);
uint32_t sim_spi_errors(void);             /* bus contention, bad calls    */
int      sim_lcd_dump_ppm(const char *path);
uint16_t sim_lcd_pixel(unsigned x, unsigned y); /* as shown on the panel   */
uint64_t sim_lcd_bytes(void);
void     sim_flash_read(uint32_t addr, uint8_t *buf, size_t len);

/* Direct model access for driver tests. */
ads1220m_t  *sim_ads1220(void);
max31856m_t *sim_max31856(int idx);        /* 0 = TC1, 1 = TC2             */
ina226m_t   *sim_ina226(void);
w25qm_t     *sim_w25q(void);
st7789m_t   *sim_st7789(void);

#endif /* REMS_SIM_H */
