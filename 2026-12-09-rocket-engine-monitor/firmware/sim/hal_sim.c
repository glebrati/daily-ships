/*
 * hal_sim.c : host implementation of hal.h for the SIL.
 *
 * Routes every bus access to a register level model (sim/xxx_model.c) on a
 * simulated clock; see sim.h for the time model. Board behaviour that is
 * not a chip of its own lives here:
 *
 *   Excitation  5V_EXC = V5 - 5 mV when EXC_EN is on, 0 V when off. During
 *               an injected overcurrent the output collapses to 0.35 V and
 *               the TPS2051 FLT pin asserts after an 8 ms deglitch (the ICD
 *               gives 6 to 12 ms). FLT releases as soon as EXC_EN is off or
 *               the overcurrent is gone. EXC_EN changes nothing else.
 *   Sensors     ratiometric: AINx = ratio * 5V_EXC, REFP0 = 5V_EXC (the
 *               100 ohm / 1 uF filter is not modelled), REFN0 = GND, AVDD =
 *               V5. An open input reads 0 V (1M pulldown at the connector).
 *   INA226      shunt voltage = IBUS * 50 mOhm, bus voltage = VBUS.
 *   MCU ADC     V5_SENSE = V5 / 2, VEXC_SENSE = 5V_EXC / 2 (10k/10k), each
 *               with 0.8 mV rms noise; HW_REV pin 3.30 V; VDDA and die
 *               temperature from the profile.
 *   Link        an emulated USB CDC IN FIFO of SIM_LINK_FIFO bytes draining
 *               at SIM_LINK_RATE, so hal_link_tx_free() behaves like a real
 *               buffer. Stdio mode writes to stdout immediately and polls
 *               stdin (never blocks) at most once per simulated ms.
 *   Identity    reset cause POR, uid 0x53494C00 0 0, hw rev 0xFF.
 */
#define _POSIX_C_SOURCE 200809L
#include <errno.h>
#include <poll.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <unistd.h>

#include "hal.h"
#include "rems_icd.h"
#include "sim.h"

#define EXC_DEGLITCH_NS 8000000u
#define I2C_BIT_NS      2500u
#define RXQ_SIZE        8192u

static const uint32_t k_spi_byte_ns[HAL_SPI_DEV_COUNT] = {2000u, 2000u, 2000u, 400u, 400u};
static const int k_spi_bus[HAL_SPI_DEV_COUNT] = {1, 1, 1, 3, 2};

static struct {
    bool            inited;
    uint64_t        now_ns;
    sim_cfg_t       cfg;
    profile_t       prof;
    sim_signals_t   sig;
    uint64_t        sig_ms;
    bool            sig_valid;
    bool            override_on;
    sim_signals_t   ovr;
    uint32_t        rng;

    ads1220m_t      ads;
    max31856m_t     tc[2];
    int             tc_idx[2];
    ina226m_t       ina;
    w25qm_t         flash;
    st7789m_t       lcd;

    bool            out[HAL_OUT_COUNT];
    uint32_t        out_edges[HAL_OUT_COUNT];
    bool            spi_sel[HAL_SPI_DEV_COUNT];
    uint32_t        spi_errors;
    uint64_t        exc_en_on_ns;

    /* link */
    double          link_level;
    uint64_t        link_t_ns;
    uint8_t        *cap;
    size_t          cap_len, cap_size;
    uint64_t        bytes_out;
    uint8_t         rxq[RXQ_SIZE];
    size_t          rx_head, rx_len;
    uint64_t        last_poll_ns;
    bool            stdin_eof;
    bool            stdout_broken;

    FILE           *can_fp;
    uint32_t        can_frames;

    bool            kicked;
    uint64_t        last_kick_ns;
    uint64_t        max_kick_gap_ns;
    uint32_t        kicks;
} S;

/* ------------------------------------------------------------- clock */
uint64_t sim_now_ns(void) { return S.now_ns; }
double   sim_now_s(void) { return (double)S.now_ns * 1e-9; }
void     sim_advance_ns(uint64_t ns) { S.now_ns += ns; }
void     sim_step_done(void) { S.now_ns += SIM_STEP_COST_NS; }

/* ----------------------------------------------------------- signals */
static const sim_signals_t *sig_at(uint64_t t_ns)
{
    if (S.override_on) {
        return &S.ovr;
    }
    uint64_t ms = t_ns / 1000000u;
    if (!S.sig_valid || ms != S.sig_ms) {
        profile_eval(&S.prof, (double)ms * 1e-3, &S.sig);
        S.sig_ms = ms;
        S.sig_valid = true;
    }
    return &S.sig;
}

void sim_override(const sim_signals_t *s)
{
    if (s) {
        S.ovr = *s;
        S.override_on = true;
    } else {
        S.override_on = false;
    }
    S.sig_valid = false;
}

void sim_current_signals(sim_signals_t *out) { *out = *sig_at(S.now_ns); }

static float exc_v(const sim_signals_t *s)
{
    if (!S.out[HAL_OUT_EXC_EN]) {
        return 0.0f;
    }
    if (s->exc_oc) {
        return 0.35f;
    }
    return s->v5_v - 0.005f;
}

float sim_exc_voltage(void) { return exc_v(sig_at(S.now_ns)); }

static bool exc_flt(void)
{
    const sim_signals_t *s = sig_at(S.now_ns);
    if (!S.out[HAL_OUT_EXC_EN] || !s->exc_oc) {
        return false;
    }
    uint64_t oc_ns = (uint64_t)((double)s->exc_oc_since_s * 1e9);
    uint64_t start = oc_ns > S.exc_en_on_ns ? oc_ns : S.exc_en_on_ns;
    return S.now_ns >= start + EXC_DEGLITCH_NS;
}

/* --------------------------------------------------- model callbacks */
static void ads_sample(void *ctx, uint64_t t_ns, ads1220m_inputs_t *in)
{
    (void)ctx;
    const sim_signals_t *s = sig_at(t_ns);
    float vexc = exc_v(s);
    for (int i = 0; i < 4; i++) {
        in->ain_v[i] = s->ain_open[i] ? 0.0f : s->ain_ratio[i] * vexc;
    }
    in->refp0_v = vexc;
    in->refn0_v = 0.0f;
    in->avdd_v = s->v5_v;
    in->die_c = s->cj_c[0];
    in->no_drdy = s->ads_no_drdy;
}

static void tc_sample(void *ctx, uint64_t t_ns, max31856m_inputs_t *in)
{
    int i = *(const int *)ctx;
    const sim_signals_t *s = sig_at(t_ns);
    in->tc_c = s->tc_c[i];
    in->cj_c = s->cj_c[i];
    in->open = s->tc_open[i];
    in->ovuv = false;
    in->stuck = s->tc_stuck[i];
}

static void ina_sample(void *ctx, uint64_t t_ns, ina226m_inputs_t *in)
{
    (void)ctx;
    const sim_signals_t *s = sig_at(t_ns);
    in->vbus_v = s->vbus_v;
    in->vshunt_v = s->ibus_a * 0.05f;
    in->nack = s->ina_nack;
}

/* -------------------------------------------------------------- init */
int sim_init(const sim_cfg_t *cfg)
{
    if (S.inited) {
        sim_shutdown();
    }
    memset(&S, 0, sizeof S);
    S.cfg = *cfg;
    uint32_t seed = cfg->seed ? cfg->seed : 1u;
    S.rng = seed * 2654435761u + 1u;
    if (profile_init(&S.prof, cfg->profile, seed) != 0) {
        return -1;
    }
    S.tc_idx[0] = 0;
    S.tc_idx[1] = 1;
    ads1220m_init(&S.ads, seed ^ 0xA5A5u, ads_sample, NULL);
    max31856m_init(&S.tc[0], seed ^ 0x1111u, tc_sample, &S.tc_idx[0]);
    max31856m_init(&S.tc[1], seed ^ 0x2222u, tc_sample, &S.tc_idx[1]);
    ina226m_init(&S.ina, seed ^ 0x3333u, ina_sample, NULL);
    st7789m_init(&S.lcd);
    if (w25qm_init(&S.flash, cfg->flash_file) != 0) {
        return -2;
    }
    if (cfg->can_log) {
        S.can_fp = fopen(cfg->can_log, "w");
        if (!S.can_fp) {
            return -3;
        }
        fprintf(S.can_fp, "# t_s id len data (REMS SIL CAN log)\n");
    }
    S.inited = true;
    return 0;
}

void sim_shutdown(void)
{
    if (!S.inited) {
        return;
    }
    sim_link_flush();
    if (S.can_fp) {
        fclose(S.can_fp);
        S.can_fp = NULL;
    }
    w25qm_free(&S.flash);
    free(S.cap);
    S.cap = NULL;
    S.inited = false;
}

int sim_inject(const char *spec) { return profile_add_inject(&S.prof, spec); }

/* --------------------------------------------------------------- time */
uint32_t hal_millis(void)
{
    S.now_ns += 100u;
    return (uint32_t)(S.now_ns / 1000000u);
}

uint32_t hal_micros(void)
{
    S.now_ns += 100u;
    return (uint32_t)(S.now_ns / 1000u);
}

void hal_delay_us(uint32_t us) { S.now_ns += (uint64_t)us * 1000u; }

/* ---------------------------------------------------------------- SPI */
static void spi_cs(hal_spi_dev_t dev, bool sel)
{
    switch (dev) {
    case HAL_SPI_ADS1220: ads1220m_cs(&S.ads, sel, S.now_ns); break;
    case HAL_SPI_TC1: max31856m_cs(&S.tc[0], sel, S.now_ns); break;
    case HAL_SPI_TC2: max31856m_cs(&S.tc[1], sel, S.now_ns); break;
    case HAL_SPI_FLASH:
        S.flash.dead = sig_at(S.now_ns)->flash_dead;
        w25qm_cs(&S.flash, sel, S.now_ns);
        break;
    case HAL_SPI_LCD: st7789m_cs(&S.lcd, sel); break;
    default: break;
    }
}

int hal_spi_begin(hal_spi_dev_t dev)
{
    if ((unsigned)dev >= HAL_SPI_DEV_COUNT || S.spi_sel[dev]) {
        S.spi_errors++;
        return -1;
    }
    for (int d = 0; d < HAL_SPI_DEV_COUNT; d++) {
        if (S.spi_sel[d] && k_spi_bus[d] == k_spi_bus[dev]) {
            S.spi_errors++;
            return -2; /* another device on the same bus is selected */
        }
    }
    S.spi_sel[dev] = true;
    S.now_ns += 200u;
    spi_cs(dev, true);
    return 0;
}

int hal_spi_xfer(hal_spi_dev_t dev, const uint8_t *tx, uint8_t *rx, size_t len)
{
    if ((unsigned)dev >= HAL_SPI_DEV_COUNT || !S.spi_sel[dev]) {
        S.spi_errors++;
        return -1;
    }
    const sim_signals_t *s = sig_at(S.now_ns);
    for (size_t i = 0; i < len; i++) {
        uint8_t b = tx ? tx[i] : 0xFFu;
        uint8_t r = 0xFFu;
        switch (dev) {
        case HAL_SPI_ADS1220: r = ads1220m_xfer(&S.ads, b, S.now_ns); break;
        case HAL_SPI_TC1:
        case HAL_SPI_TC2: {
            int k = dev == HAL_SPI_TC1 ? 0 : 1;
            r = max31856m_xfer(&S.tc[k], b, S.now_ns);
            if (s->tc_dead[k]) {
                r = 0xFFu;
            }
            break;
        }
        case HAL_SPI_FLASH: r = w25qm_xfer(&S.flash, b, S.now_ns); break;
        case HAL_SPI_LCD:
            st7789m_byte(&S.lcd, b, S.out[HAL_OUT_LCD_DC], S.now_ns);
            r = 0xFFu; /* no MISO on SPI2 */
            break;
        default: break;
        }
        if (rx) {
            rx[i] = r;
        }
        S.now_ns += k_spi_byte_ns[dev];
    }
    return 0;
}

void hal_spi_end(hal_spi_dev_t dev)
{
    if ((unsigned)dev >= HAL_SPI_DEV_COUNT || !S.spi_sel[dev]) {
        S.spi_errors++;
        return;
    }
    S.now_ns += 200u;
    spi_cs(dev, false);
    S.spi_sel[dev] = false;
}

/* ---------------------------------------------------------------- I2C */
int hal_i2c_write(uint8_t addr7, const uint8_t *data, size_t len)
{
    S.now_ns += (uint64_t)(len + 1u) * 9u * I2C_BIT_NS + 2000u;
    if (addr7 != 0x40u) {
        return -1;
    }
    return ina226m_write(&S.ina, data, len, S.now_ns) == 0 ? 0 : -1;
}

int hal_i2c_write_read(uint8_t addr7, const uint8_t *w, size_t wlen, uint8_t *r, size_t rlen)
{
    S.now_ns += (uint64_t)(wlen + rlen + 2u) * 9u * I2C_BIT_NS + 4000u;
    if (addr7 != 0x40u) {
        return -1;
    }
    if (ina226m_write(&S.ina, w, wlen, S.now_ns) != 0) {
        return -1;
    }
    return ina226m_read(&S.ina, r, rlen, S.now_ns) == 0 ? 0 : -1;
}

/* --------------------------------------------------------------- GPIO */
void hal_out(hal_out_t pin, bool on)
{
    if ((unsigned)pin >= HAL_OUT_COUNT) {
        return;
    }
    S.now_ns += 50u;
    if (S.out[pin] != on) {
        S.out_edges[pin]++;
        if (pin == HAL_OUT_EXC_EN && on) {
            S.exc_en_on_ns = S.now_ns;
        }
        if (pin == HAL_OUT_LCD_RST) {
            st7789m_reset_pin(&S.lcd, on, S.now_ns);
        }
    }
    S.out[pin] = on;
}

bool hal_in(hal_in_t pin)
{
    S.now_ns += 100u;
    switch (pin) {
    case HAL_IN_ADS_DRDY: return ads1220m_drdy(&S.ads, S.now_ns);
    case HAL_IN_TC1_DRDY: return max31856m_drdy(&S.tc[0], S.now_ns);
    case HAL_IN_TC2_DRDY: return max31856m_drdy(&S.tc[1], S.now_ns);
    case HAL_IN_TC1_FAULT: return max31856m_fault(&S.tc[0], S.now_ns);
    case HAL_IN_TC2_FAULT: return max31856m_fault(&S.tc[1], S.now_ns);
    case HAL_IN_EXC_FAULT: return exc_flt();
    case HAL_IN_INA_ALERT: return false;
    case HAL_IN_ACK_BTN: return sig_at(S.now_ns)->ack_btn;
    case HAL_IN_VBUS_PRESENT: return true;
    default: return false;
    }
}

bool     sim_out_state(hal_out_t pin) { return (unsigned)pin < HAL_OUT_COUNT && S.out[pin]; }
uint32_t sim_out_edges(hal_out_t pin) { return (unsigned)pin < HAL_OUT_COUNT ? S.out_edges[pin] : 0u; }

/* ------------------------------------------------------------ MCU ADC */
int hal_adc_read(hal_adc_t ch, float *out)
{
    S.now_ns += 2000u;
    const sim_signals_t *s = sig_at(S.now_ns);
    float n = 0.0008f * simm_gauss(&S.rng);
    switch (ch) {
    case HAL_ADC_V5_SENSE: *out = s->v5_v * 0.5f + n; return 0;
    case HAL_ADC_VEXC_SENSE: *out = exc_v(s) * 0.5f + n; return 0;
    case HAL_ADC_HW_REV: *out = 3.30f; return 0;
    case HAL_ADC_VDDA: *out = s->vdda_v; return 0;
    case HAL_ADC_TEMP: *out = s->mcu_c; return 0;
    default: return -1;
    }
}

/* --------------------------------------------------------------- link */
static void link_drain(void)
{
    uint64_t dt = S.now_ns - S.link_t_ns;
    S.link_t_ns = S.now_ns;
    S.link_level -= (double)dt * (double)SIM_LINK_RATE * 1e-9;
    if (S.link_level < 0.0) {
        S.link_level = 0.0;
    }
}

size_t hal_link_tx_free(void)
{
    link_drain();
    size_t used = (size_t)(S.link_level + 0.999);
    return used >= SIM_LINK_FIFO ? 0u : SIM_LINK_FIFO - used;
}

static void emit(const uint8_t *d, size_t n)
{
    S.bytes_out += n;
    if (S.cfg.link == SIM_LINK_STDIO) {
        if (!S.stdout_broken && fwrite(d, 1, n, stdout) != n) {
            S.stdout_broken = true;
        }
        return;
    }
    if (S.cap_len + n > S.cap_size) {
        size_t sz = S.cap_size ? S.cap_size : 65536u;
        while (sz < S.cap_len + n) {
            sz *= 2u;
        }
        uint8_t *p = realloc(S.cap, sz);
        if (!p) {
            return;
        }
        S.cap = p;
        S.cap_size = sz;
    }
    memcpy(S.cap + S.cap_len, d, n);
    S.cap_len += n;
}

size_t hal_link_write(const uint8_t *data, size_t len)
{
    size_t room = hal_link_tx_free();
    size_t n = len < room ? len : room;
    if (n) {
        emit(data, n);
        S.link_level += (double)n;
    }
    return n;
}

static void rxq_push(const uint8_t *d, size_t n)
{
    for (size_t i = 0; i < n && S.rx_len < RXQ_SIZE; i++) {
        S.rxq[(S.rx_head + S.rx_len) % RXQ_SIZE] = d[i];
        S.rx_len++;
    }
}

static void poll_stdin(void)
{
    if (S.stdin_eof || S.rx_len > 0u || S.now_ns - S.last_poll_ns < 1000000u) {
        return;
    }
    S.last_poll_ns = S.now_ns;
    struct pollfd p = {.fd = 0, .events = POLLIN};
    if (poll(&p, 1, 0) <= 0) {
        return;
    }
    if (p.revents & (POLLIN | POLLHUP)) {
        uint8_t buf[1024];
        ssize_t r = read(0, buf, sizeof buf);
        if (r > 0) {
            rxq_push(buf, (size_t)r);
        } else if (r == 0 || (errno != EAGAIN && errno != EINTR)) {
            S.stdin_eof = true;
        }
    }
}

size_t hal_link_read(uint8_t *buf, size_t max)
{
    if (S.cfg.link == SIM_LINK_STDIO) {
        poll_stdin();
    }
    size_t n = 0;
    while (n < max && S.rx_len > 0u) {
        buf[n++] = S.rxq[S.rx_head];
        S.rx_head = (S.rx_head + 1u) % RXQ_SIZE;
        S.rx_len--;
    }
    return n;
}

size_t sim_link_take(uint8_t *buf, size_t max)
{
    size_t n = S.cap_len < max ? S.cap_len : max;
    memcpy(buf, S.cap, n);
    memmove(S.cap, S.cap + n, S.cap_len - n);
    S.cap_len -= n;
    return n;
}

void     sim_link_send(const uint8_t *data, size_t len) { rxq_push(data, len); }
uint64_t sim_link_bytes_out(void) { return S.bytes_out; }
bool     sim_stdin_closed(void) { return S.stdin_eof; }

void sim_link_flush(void)
{
    if (S.cfg.link == SIM_LINK_STDIO && !S.stdout_broken) {
        fflush(stdout);
    }
}

/* ---------------------------------------------------------------- CAN */
int hal_can_send(uint16_t id11, const uint8_t *data, uint8_t len)
{
    S.now_ns += 1000u;
    if (len > 8u || id11 > 0x7FFu) {
        return -1;
    }
    S.can_frames++;
    if (S.can_fp) {
        fprintf(S.can_fp, "%.3f %03X %u", sim_now_s(), (unsigned)id11, (unsigned)len);
        for (unsigned i = 0; i < len; i++) {
            fprintf(S.can_fp, " %02X", (unsigned)data[i]);
        }
        fputc('\n', S.can_fp);
    }
    return 0;
}

bool     hal_can_bus_off(void) { return false; }
uint32_t sim_can_frames(void) { return S.can_frames; }

/* ------------------------------------------------------------- system */
void hal_wdg_kick(void)
{
    if (S.kicked) {
        uint64_t gap = S.now_ns - S.last_kick_ns;
        if (gap > S.max_kick_gap_ns) {
            S.max_kick_gap_ns = gap;
        }
    }
    S.kicked = true;
    S.last_kick_ns = S.now_ns;
    S.kicks++;
}

uint64_t sim_wdg_max_gap_ns(void)
{
    uint64_t g = S.max_kick_gap_ns;
    if (S.kicked && S.now_ns - S.last_kick_ns > g) {
        g = S.now_ns - S.last_kick_ns;
    }
    return g;
}

uint32_t sim_wdg_kicks(void) { return S.kicks; }

void sim_wdg_reset_stats(void)
{
    S.max_kick_gap_ns = 0;
    S.kicks = 0;
    S.last_kick_ns = S.now_ns;
    S.kicked = true;
}
uint8_t  hal_reset_cause(void) { return REMS_RST_POR; }

void hal_uid(uint32_t uid[3])
{
    uid[0] = 0x53494C00u;
    uid[1] = 0u;
    uid[2] = 0u;
}

uint8_t hal_hw_rev(void) { return 0xFFu; }

/* ------------------------------------------------------ observability */
uint32_t sim_spi_errors(void) { return S.spi_errors; }
int      sim_lcd_dump_ppm(const char *path) { return st7789m_dump_ppm(&S.lcd, path, S.out[HAL_OUT_LCD_BL]); }
uint16_t sim_lcd_pixel(unsigned x, unsigned y) { return st7789m_visible(&S.lcd, x, y, S.out[HAL_OUT_LCD_BL]); }
uint64_t sim_lcd_bytes(void) { return S.lcd.bytes; }

void sim_flash_read(uint32_t addr, uint8_t *buf, size_t len)
{
    for (size_t i = 0; i < len; i++) {
        buf[i] = S.flash.mem ? S.flash.mem[(addr + i) & (W25QM_SIZE - 1u)] : 0xFFu;
    }
}

ads1220m_t  *sim_ads1220(void) { return &S.ads; }
max31856m_t *sim_max31856(int idx) { return &S.tc[idx ? 1 : 0]; }
ina226m_t   *sim_ina226(void) { return &S.ina; }
w25qm_t     *sim_w25q(void) { return &S.flash; }
st7789m_t   *sim_st7789(void) { return &S.lcd; }
