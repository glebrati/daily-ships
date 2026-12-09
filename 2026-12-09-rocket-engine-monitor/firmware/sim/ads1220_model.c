/*
 * ads1220_model.c : register level model of the TI ADS1220 (host SIL only).
 *
 * Modelled
 *   Commands RESET 0x06, START/SYNC 0x08, POWERDOWN 0x02, RDATA 0x10,
 *   RREG 0x20 | rr << 2 | nn, WREG 0x40 | rr << 2 | nn (verified opcodes).
 *   The low bit of RESET, START and POWERDOWN is a don't care.
 *   Four configuration registers, single shot and continuous conversion,
 *   conversion delay in sim time, DRDY, all MUX settings including the
 *   (VREFPx - VREFNx)/4 (1100) and (AVDD - AVSS)/4 (1101) monitors (verified).
 *   The SPI command decoder restarts when CS goes high.
 *
 * Register bit fields (from datasheet memory, verify):
 *   REG0  MUX[7:4] GAIN[3:1] PGA_BYPASS[0]
 *   REG1  DR[7:5] MODE[4:3] CM[2] TS[1] BCS[0]
 *   REG2  VREF[7:6] 50/60[5:4] PSW[3] IDAC[2:0]
 *   REG3  I1MUX[7:5] I2MUX[4:2] DRDYM[1] reserved[0]
 *   MUX 0000..0111 differential pairs, 1000..1011 AINx to AVSS.
 *   VREF 00 internal 2.048 V, 01 REFP0/REFN0, 10 REFP1/REFN1 (AIN0/AIN3),
 *   11 AVDD/AVSS. Data rates in normal mode 20, 45, 90, 175, 330, 600,
 *   1000 SPS (verified range 20..1000), turbo doubles them, duty cycle
 *   divides by four.
 *   The monitors bypass the PGA and convert against the internal 2.048 V
 *   reference whatever VREF says; for the reference monitor the VREF field
 *   selects which external reference pair is measured.
 *
 * Model assumptions (not datasheet values)
 *   Single shot conversion time = 1/DR + 50 us. A host must wait 50 us
 *   after RESET before the next command. With an external reference below
 *   50 mV (excitation off) the model clamps the reference at 50 mV instead
 *   of producing undefined codes. Input referred noise 3 uV rms.
 *   Reading data without RDATA (DOUT shifting right after DRDY) is not
 *   modelled: the firmware always uses RDATA.
 */
#include <math.h>
#include "sim_models.h"

enum { ST_CMD = 0, ST_RREG, ST_WREG, ST_RDATA };

#define FS_POS   8388607
#define FS_NEG  (-8388608)
#define RESET_WAIT_NS 50000u

static const float k_dr_normal[8] = {20.0f, 45.0f, 90.0f, 175.0f, 330.0f, 600.0f, 1000.0f, 1000.0f};

void ads1220m_init(ads1220m_t *m, uint32_t seed, ads1220m_sample_fn fn, void *ctx)
{
    *m = (ads1220m_t){0};
    m->rng = seed ? seed : 1u;
    m->sample = fn;
    m->ctx = ctx;
    m->noise_v_rms = 3e-6f;
}

static float data_rate(const ads1220m_t *m)
{
    unsigned dr = (unsigned)(m->reg[1] >> 5) & 7u;
    unsigned mode = (unsigned)(m->reg[1] >> 3) & 3u;
    float r = k_dr_normal[dr];
    if (mode == 2u) {
        r *= 2.0f;          /* turbo */
    } else if (mode == 1u) {
        r *= 0.25f;         /* duty cycle */
    }
    return r;
}

uint64_t ads1220m_conv_time_ns(const ads1220m_t *m)
{
    return (uint64_t)(1e9f / data_rate(m)) + 50000u;
}

static int32_t clamp_code(float x)
{
    if (!(x == x)) {
        return 0;
    }
    if (x >= (float)FS_POS) {
        return FS_POS;
    }
    if (x <= (float)FS_NEG) {
        return FS_NEG;
    }
    return (int32_t)lrintf(x);
}

static int32_t convert(ads1220m_t *m, uint64_t t_ns)
{
    ads1220m_inputs_t in = {0};
    if (m->sample) {
        m->sample(m->ctx, t_ns, &in);
    }
    if (m->reg[1] & 0x02u) {
        /* Temperature sensor mode: 14 bit left justified, 0.03125 degC LSB
         * (from datasheet memory, verify). */
        int32_t t = (int32_t)lrintf(in.die_c / 0.03125f);
        return t * 1024;
    }
    unsigned mux = (unsigned)(m->reg[0] >> 4) & 0xFu;
    unsigned vref_sel = (unsigned)(m->reg[2] >> 6) & 3u;
    float gain = (float)(1u << ((m->reg[0] >> 1) & 7u));
    float vref;
    switch (vref_sel) {
    case 0: vref = 2.048f; break;
    case 1: vref = in.refp0_v - in.refn0_v; break;
    case 2: vref = in.ain_v[0] - in.ain_v[3]; break;
    default: vref = in.avdd_v; break;
    }
    static const int8_t pos[12] = {0, 0, 0, 1, 1, 2, 1, 3, 0, 1, 2, 3};
    static const int8_t neg[12] = {1, 2, 3, 2, 3, 3, 0, 2, -1, -1, -1, -1};
    float vin;
    if (mux < 12u) {
        vin = in.ain_v[pos[mux]] - (neg[mux] >= 0 ? in.ain_v[neg[mux]] : 0.0f);
    } else if (mux == 12u) {
        float ext = (vref_sel == 2u) ? (in.ain_v[0] - in.ain_v[3])
                  : (vref_sel == 3u) ? in.avdd_v
                  : (in.refp0_v - in.refn0_v);
        vin = ext / 4.0f;
        vref = 2.048f;
        gain = 1.0f;
    } else if (mux == 13u) {
        vin = in.avdd_v / 4.0f;
        vref = 2.048f;
        gain = 1.0f;
    } else {
        vin = 0.0f;  /* 1110 shorted to mid supply, 1111 reserved */
    }
    vin += m->noise_v_rms * simm_gauss(&m->rng);
    if (vref < 0.05f) {
        vref = 0.05f;
    }
    return clamp_code(vin * gain / vref * 8388608.0f);
}

static void update(ads1220m_t *m, uint64_t now_ns)
{
    if (!m->converting || now_ns < m->conv_done_ns) {
        return;
    }
    ads1220m_inputs_t probe = {0};
    if (m->sample) {
        m->sample(m->ctx, m->conv_done_ns, &probe);
    }
    if (probe.no_drdy) {
        /* Fault injection: the converter never finishes. */
        m->conv_done_ns = now_ns + m->period_ns;
        return;
    }
    if (m->continuous) {
        uint64_t k = (now_ns - m->conv_done_ns) / m->period_ns;
        uint64_t t = m->conv_done_ns + k * m->period_ns;
        if (m->drdy || k > 0u) {
            m->n_overwritten++;
        }
        m->result = convert(m, t);
        m->n_conversions++;
        m->drdy = true;
        m->conv_done_ns = t + m->period_ns;
    } else {
        if (m->drdy) {
            m->n_overwritten++;
        }
        m->result = convert(m, m->conv_done_ns);
        m->n_conversions++;
        m->drdy = true;
        m->converting = false;
    }
}

bool ads1220m_drdy(ads1220m_t *m, uint64_t now_ns)
{
    update(m, now_ns);
    return m->drdy;
}

void ads1220m_cs(ads1220m_t *m, bool selected, uint64_t now_ns)
{
    update(m, now_ns);
    m->selected = selected;
    m->state = ST_CMD;
}

static void do_reset(ads1220m_t *m, uint64_t now_ns)
{
    for (int i = 0; i < 4; i++) {
        m->reg[i] = 0;
    }
    m->converting = false;
    m->continuous = false;
    m->drdy = false;
    m->powered_down = false;
    m->reset_ns = now_ns;
}

static void decode(ads1220m_t *m, uint8_t b, uint64_t now_ns)
{
    if (b == 0x00u || b == 0xFFu) {
        return; /* idle clocking, treated as no operation */
    }
    if (m->reset_ns && now_ns - m->reset_ns < RESET_WAIT_NS) {
        m->n_timing_violations++;
    }
    if ((b & 0xFEu) == 0x06u) {
        do_reset(m, now_ns);
    } else if ((b & 0xFEu) == 0x08u) {
        m->powered_down = false;
        m->continuous = (m->reg[1] & 0x04u) != 0u;
        m->period_ns = (uint64_t)(1e9f / data_rate(m));
        m->conv_done_ns = now_ns + ads1220m_conv_time_ns(m);
        m->converting = true;
        m->drdy = false;
    } else if ((b & 0xFEu) == 0x02u) {
        m->powered_down = true;
        m->converting = false;
    } else if ((b & 0xF0u) == 0x10u) {
        uint32_t u = (uint32_t)m->result & 0xFFFFFFu;
        m->out[0] = (uint8_t)(u >> 16);
        m->out[1] = (uint8_t)(u >> 8);
        m->out[2] = (uint8_t)u;
        m->out_idx = 0;
        m->drdy = false;
        m->state = ST_RDATA;
    } else if ((b & 0xF0u) == 0x20u) {
        m->idx = (uint8_t)((b >> 2) & 3u);
        m->cnt = (uint8_t)((b & 3u) + 1u);
        m->state = ST_RREG;
    } else if ((b & 0xF0u) == 0x40u) {
        m->idx = (uint8_t)((b >> 2) & 3u);
        m->cnt = (uint8_t)((b & 3u) + 1u);
        m->state = ST_WREG;
    } else {
        m->n_bad_cmds++;
    }
}

uint8_t ads1220m_xfer(ads1220m_t *m, uint8_t mosi, uint64_t now_ns)
{
    update(m, now_ns);
    if (!m->selected) {
        return 0xFFu; /* DOUT is high impedance while CS is high */
    }
    uint8_t miso = 0xFFu;
    switch (m->state) {
    case ST_RDATA:
        miso = m->out[m->out_idx++];
        if (m->out_idx >= 3u) {
            m->state = ST_CMD;
        }
        break;
    case ST_RREG:
        miso = m->reg[m->idx & 3u];
        m->idx++;
        if (--m->cnt == 0u) {
            m->state = ST_CMD;
        }
        break;
    case ST_WREG:
        m->reg[m->idx & 3u] = (m->idx & 3u) == 3u ? (uint8_t)(mosi & 0xFEu) : mosi;
        m->idx++;
        if (--m->cnt == 0u) {
            m->state = ST_CMD;
        }
        break;
    default:
        decode(m, mosi, now_ns);
        break;
    }
    return miso;
}
