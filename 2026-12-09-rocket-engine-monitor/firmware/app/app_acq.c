/* app_acq.c : acquisition state machines (ICD section 7).
 *
 *  ADS1220   single shot round robin AIN0..3 at 1000 SPS, one conversion
 *            slot every 1250 us (800 slots/s, 200 Hz per input, so the
 *            IIR runs at a known fs). Once per second two slots go to the
 *            AVDD and REF monitors (BIT and health only). DRDY is polled
 *            every loop; no DRDY within 5 ms is a comm error.
 *            AIN chain: ratio = code / 2^23, range fault (ratio < 0.02 or
 *            > 0.98, 10 samples), median of 3, IIR fc 10 Hz.
 *  MAX31856  automatic conversion (about 10 Hz each); DRDY polled once per
 *            ms. No DRDY for 250 ms, then every 100 ms, is a comm error.
 *            SR.OPEN and the other SR bits feed the OPEN and RANGE faults.
 *  INA226    read every 10 ms (it converts every 8.8 ms: AVG 4, 1.1 ms).
 *  MCU ADC   every 100 ms, moving average of 4.
 *  A device whose COMM fault is set is re-initialised once per second.
 *
 * Every function returns quickly: at most one bus transaction per device
 * per call. */
#include <math.h>
#include <string.h>

#include "ads1220.h"
#include "app_int.h"
#include "hal.h"
#include "ina226.h"
#include "max31856.h"

#define G g_app

static float eng(uint8_t ch)
{
    const rems_chcfg_t *c = &G.cfg.ch[ch];
    return c->gain * G.raw[ch] + c->offset;
}

static void got(uint8_t ch, float raw)
{
    G.raw[ch] = raw;
    G.upd_ms[ch] = G.now_ms;
    G.have[ch] = true;
}

void acq_reset(void)
{
    uint32_t now = hal_millis();
    G.now_ms = now;
    for (unsigned ch = 0; ch < REMS_CH_COUNT; ch++) {
        G.have[ch] = false;
        G.upd_ms[ch] = now;
    }
    for (unsigned i = 0; i < 4u; i++) {
        med3_reset(&G.ain_med[i]);
        iir1_init(&G.ain_iir[i], APP_AIN_FC_HZ, APP_AIN_FS_HZ);
    }
    for (unsigned i = 0; i < ADC_AVG_COUNT; i++) {
        mavg_init(&G.adc_avg[i], APP_MAVG_N);
    }
    memset(&G.ads, 0, sizeof G.ads);
    G.ads.next_slot_us = hal_micros();
    G.ads.last_mon_ms = now - APP_ADS_MON_MS; /* monitors in the first second */
    G.ads.last_reinit_ms = now;
    for (unsigned i = 0; i < 2u; i++) {
        memset(&G.tc[i], 0, sizeof G.tc[i]);
        G.tc[i].last_ok_ms = now;
        G.tc[i].last_err_ms = now;
        G.tc[i].last_reinit_ms = now;
    }
    G.ina_next_ms = now;
    G.ina_last_reinit_ms = now;
    G.mcu_next_ms = now;
    G.ain_ready_ms = now + APP_AIN_SETTLE_MS;
    G.vexc_ready_ms = now + APP_VEXC_SETTLE_MS;
}

void acq_exc_changed(bool on)
{
    uint32_t now = G.now_ms;
    G.ain_ready_ms = now + APP_AIN_SETTLE_MS;
    G.vexc_ready_ms = now + APP_VEXC_SETTLE_MS;
    for (unsigned i = 0; i < 4u; i++) {
        med3_reset(&G.ain_med[i]);
        iir1_reset(&G.ain_iir[i]);
        G.have[REMS_CH_AIN1 + i] = false;
        G.upd_ms[REMS_CH_AIN1 + i] = G.ain_ready_ms;
        if (!on) {
            /* range cannot be judged without excitation */
            fault_force(&G.faults, (uint8_t)(REMS_F_AIN1_RANGE + i), false);
        }
    }
    mavg_reset(&G.adc_avg[ADC_AVG_VEXC]);
    G.have[REMS_CH_VEXC] = false;
    G.upd_ms[REMS_CH_VEXC] = G.vexc_ready_ms;
}

static bool ain_usable(void)
{
    return G.exc_on && (int32_t)(G.now_ms - G.ain_ready_ms) >= 0 &&
           !fault_active(&G.faults, REMS_F_EXC_OC);
}

bool acq_channel_expected(uint8_t ch)
{
    switch (ch) {
    case REMS_CH_AIN1:
    case REMS_CH_AIN2:
    case REMS_CH_AIN3:
    case REMS_CH_AIN4:
        return ain_usable();
    case REMS_CH_VEXC:
        return G.exc_on && (int32_t)(G.now_ms - G.vexc_ready_ms) >= 0;
    default:
        return ch < REMS_CH_COUNT;
    }
}

bool acq_channel_fault(uint8_t ch)
{
    uint32_t w = G.faults.word;
    switch (ch) {
    case REMS_CH_TC1:
        return (w & (FAULT_BIT(REMS_F_TC1_OPEN) | FAULT_BIT(REMS_F_TC1_RANGE) |
                     FAULT_BIT(REMS_F_TC1_COMM))) != 0u;
    case REMS_CH_TC2:
        return (w & (FAULT_BIT(REMS_F_TC2_OPEN) | FAULT_BIT(REMS_F_TC2_RANGE) |
                     FAULT_BIT(REMS_F_TC2_COMM))) != 0u;
    case REMS_CH_AIN1:
    case REMS_CH_AIN2:
    case REMS_CH_AIN3:
    case REMS_CH_AIN4: {
        uint8_t i = (uint8_t)(ch - REMS_CH_AIN1);
        return (w & (FAULT_BIT(REMS_F_AIN1_RANGE + i) | FAULT_BIT(REMS_F_ADS_COMM) |
                     FAULT_BIT(REMS_F_EXC_OC))) != 0u;
    }
    case REMS_CH_VBUS:
    case REMS_CH_IBUS:
    case REMS_CH_PBUS:
        return (w & FAULT_BIT(REMS_F_INA_COMM)) != 0u;
    case REMS_CH_CJ1:
        return (w & FAULT_BIT(REMS_F_TC1_COMM)) != 0u;
    case REMS_CH_CJ2:
        return (w & FAULT_BIT(REMS_F_TC2_COMM)) != 0u;
    default:
        return false;
    }
}

/* ---------------------------------------------------------- ADS1220 */
static void ads_comm(bool error)
{
    fault_update(&G.faults, REMS_F_ADS_COMM, error, G.now_ms);
}

static void ads_sample(uint8_t input, int32_t code)
{
    if (input <= (uint8_t)ADS1220_IN_AIN3) {
        if (!ain_usable()) {
            return;
        }
        uint8_t i = input;
        uint8_t ch = (uint8_t)(REMS_CH_AIN1 + i);
        float ratio = ads1220_code_to_ratio(code);
        fault_update(&G.faults, (uint8_t)(REMS_F_AIN1_RANGE + i),
                     ratio < APP_AIN_MIN || ratio > APP_AIN_MAX, G.now_ms);
        got(ch, iir1_push(&G.ain_iir[i], med3_push(&G.ain_med[i], ratio)));
        G.ads.n_ain++;
    } else if (input == (uint8_t)ADS1220_IN_AVDD_MON) {
        G.avdd_v = ads1220_code_to_monitor_v(code);
    } else {
        G.vref_v = ads1220_code_to_monitor_v(code);
    }
}

bool acq_step(void)
{
    if (!app_mode_streaming()) {
        return false;
    }
    bool worked = false;
    uint32_t now_us = G.now_us;
    if (G.ads.converting) {
        if (ads1220_ready()) {
            int32_t code = 0;
            if (ads1220_read(&code) == 0) {
                ads_comm(false);
                ads_sample(G.ads.input, code);
            } else {
                ads_comm(true);
            }
            G.ads.converting = false;
            worked = true;
        } else if ((uint32_t)(now_us - G.ads.t_start_us) > APP_ADS_TIMEOUT_US) {
            ads_comm(true); /* missing DRDY */
            G.ads.converting = false;
            worked = true;
        }
    }
    if (!G.ads.converting && (int32_t)(now_us - G.ads.next_slot_us) >= 0) {
        if (G.ads.mon_pending == 0u && (uint32_t)(G.now_ms - G.ads.last_mon_ms) >= APP_ADS_MON_MS) {
            G.ads.mon_pending = 2u;
            G.ads.last_mon_ms = G.now_ms;
        }
        uint8_t in;
        if (G.ads.mon_pending == 2u) {
            in = (uint8_t)ADS1220_IN_AVDD_MON;
            G.ads.mon_pending = 1u;
        } else if (G.ads.mon_pending == 1u) {
            in = (uint8_t)ADS1220_IN_REF_MON;
            G.ads.mon_pending = 0u;
        } else {
            in = G.ads.rr;
            G.ads.rr = (uint8_t)((G.ads.rr + 1u) % 4u);
        }
        if (fault_active(&G.faults, REMS_F_ADS_COMM) &&
            (uint32_t)(G.now_ms - G.ads.last_reinit_ms) >= APP_REINIT_MS) {
            G.ads.last_reinit_ms = G.now_ms;
            (void)ads1220_init();
        }
        if (ads1220_start((ads1220_input_t)in) != 0) {
            ads_comm(true);
        } else {
            G.ads.converting = true;
            G.ads.input = in;
            G.ads.t_start_us = now_us;
        }
        G.ads.next_slot_us += APP_ADS_SLOT_US;
        if ((int32_t)(now_us - G.ads.next_slot_us) > (int32_t)(4u * APP_ADS_SLOT_US)) {
            G.ads.next_slot_us = now_us + APP_ADS_SLOT_US; /* fell behind: resync */
        }
        worked = true;
    }
    return worked;
}

/* --------------------------------------------------------- MAX31856 */
static bool tc_poll(unsigned i)
{
    hal_spi_dev_t dev = (i == 0u) ? HAL_SPI_TC1 : HAL_SPI_TC2;
    uint8_t f_open = (i == 0u) ? REMS_F_TC1_OPEN : REMS_F_TC2_OPEN;
    uint8_t f_range = (i == 0u) ? REMS_F_TC1_RANGE : REMS_F_TC2_RANGE;
    uint8_t f_comm = (i == 0u) ? REMS_F_TC1_COMM : REMS_F_TC2_COMM;
    uint8_t ch_tc = (i == 0u) ? REMS_CH_TC1 : REMS_CH_TC2;
    uint8_t ch_cj = (i == 0u) ? REMS_CH_CJ1 : REMS_CH_CJ2;
    uint32_t now = G.now_ms;
    if (max31856_ready(dev)) {
        max31856_sample_t s;
        if (max31856_read(dev, &s) == 0) {
            fault_update(&G.faults, f_comm, false, now);
            fault_update(&G.faults, f_open, (s.fault & MAX31856_SR_OPEN) != 0u, now);
            fault_update(&G.faults, f_range, (s.fault & (uint8_t)~MAX31856_SR_OPEN) != 0u, now);
            got(ch_tc, s.tc_c);
            got(ch_cj, s.cj_c);
            if (G.tc[i].n == 0u) {
                G.tc[i].t_first = now;
            }
            G.tc[i].n++;
            G.tc[i].t_last = now;
            G.tc[i].last_ok_ms = now;
        } else {
            fault_update(&G.faults, f_comm, true, now);
            G.tc[i].last_err_ms = now;
        }
        return true;
    }
    if ((uint32_t)(now - G.tc[i].last_ok_ms) > APP_TC_TIMEOUT_MS &&
        (uint32_t)(now - G.tc[i].last_err_ms) >= APP_TC_RETRY_MS) {
        fault_update(&G.faults, f_comm, true, now); /* missing DRDY */
        G.tc[i].last_err_ms = now;
        return true;
    }
    if (fault_active(&G.faults, f_comm) &&
        (uint32_t)(now - G.tc[i].last_reinit_ms) >= APP_REINIT_MS) {
        G.tc[i].last_reinit_ms = now;
        (void)max31856_init(dev);
        return true;
    }
    return false;
}

/* ----------------------------------------------------------- INA226 */
static bool ina_poll(void)
{
    uint32_t now = G.now_ms;
    if ((int32_t)(now - G.ina_next_ms) < 0) {
        return false;
    }
    G.ina_next_ms += APP_INA_PERIOD_MS;
    if ((int32_t)(now - G.ina_next_ms) >= 0) {
        G.ina_next_ms = now + APP_INA_PERIOD_MS;
    }
    if (fault_active(&G.faults, REMS_F_INA_COMM) &&
        (uint32_t)(now - G.ina_last_reinit_ms) >= APP_REINIT_MS) {
        G.ina_last_reinit_ms = now;
        (void)ina226_init();
    }
    ina226_sample_t s;
    if (ina226_read(&s) != 0) {
        fault_update(&G.faults, REMS_F_INA_COMM, true, now);
        return true;
    }
    fault_update(&G.faults, REMS_F_INA_COMM, false, now);
    got(REMS_CH_VBUS, s.vbus_v);
    got(REMS_CH_IBUS, s.ibus_a);
    got(REMS_CH_PBUS, s.pbus_w);
    float vbus = eng(REMS_CH_VBUS);
    float ibus = eng(REMS_CH_IBUS);
    fault_update(&G.faults, REMS_F_VBUS_UV, vbus < APP_VBUS_UV_V, now);
    fault_update(&G.faults, REMS_F_VBUS_OV, vbus > APP_VBUS_OV_V, now);
    fault_update(&G.faults, REMS_F_IBUS_OC, ibus > APP_IBUS_OC_A, now);
    return true;
}

/* ---------------------------------------------------------- MCU ADC */
static bool mcu_adc_poll(void)
{
    uint32_t now = G.now_ms;
    if ((int32_t)(now - G.mcu_next_ms) < 0) {
        return false;
    }
    G.mcu_next_ms += APP_MCU_PERIOD_MS;
    if ((int32_t)(now - G.mcu_next_ms) >= 0) {
        G.mcu_next_ms = now + APP_MCU_PERIOD_MS;
    }
    float v = 0.0f;
    if (hal_adc_read(HAL_ADC_V5_SENSE, &v) == 0) {
        got(REMS_CH_V5, mavg_push(&G.adc_avg[ADC_AVG_V5], v));
        float v5 = eng(REMS_CH_V5);
        fault_update(&G.faults, REMS_F_V5_TOL, v5 < APP_V5_MIN_V || v5 > APP_V5_MAX_V, now);
    }
    if (hal_adc_read(HAL_ADC_VEXC_SENSE, &v) == 0) {
        if (!G.exc_on) {
            fault_update(&G.faults, REMS_F_VEXC_LOW, false, now);
        } else if ((int32_t)(now - G.vexc_ready_ms) >= 0) {
            got(REMS_CH_VEXC, mavg_push(&G.adc_avg[ADC_AVG_VEXC], v));
            fault_update(&G.faults, REMS_F_VEXC_LOW, eng(REMS_CH_VEXC) < APP_VEXC_LOW_V, now);
        }
    }
    if (hal_adc_read(HAL_ADC_VDDA, &v) == 0) {
        G.vdda_v = mavg_push(&G.adc_avg[ADC_AVG_VDDA], v);
        fault_update(&G.faults, REMS_F_VDDA_TOL,
                     G.vdda_v < APP_VDDA_MIN_V || G.vdda_v > APP_VDDA_MAX_V, now);
    }
    if (hal_adc_read(HAL_ADC_TEMP, &v) == 0) {
        got(REMS_CH_MCU, mavg_push(&G.adc_avg[ADC_AVG_TEMP], v));
        fault_update(&G.faults, REMS_F_MCU_OVERT, eng(REMS_CH_MCU) > APP_MCU_OVERT_C, now);
    }
    return true;
}

bool acq_ms_step(void)
{
    if (!app_mode_streaming()) {
        return false;
    }
    bool worked = tc_poll(0u);
    worked |= tc_poll(1u);
    worked |= ina_poll();
    worked |= mcu_adc_poll();
    return worked;
}
