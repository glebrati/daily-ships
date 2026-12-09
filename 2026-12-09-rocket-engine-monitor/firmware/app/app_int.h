/* app_int.h : state and internal interfaces shared by the app sources
 * (not part of the public app.h contract).
 *
 *   app.c       init, super loop scheduler, mode machine, BIT, 100 Hz
 *               processing chain (eng units, valid/stale, alarms, master,
 *               TLM, log records, CAN and display rates)
 *   app_acq.c   acquisition state machines (ADS1220 round robin with
 *               monitor slots, MAX31856 DRDY polling, INA226, MCU ADC)
 *   app_link.c  host link: TX framing, ACK/event queues, deferred INFO,
 *               CONFIG and LOG_DATA, HEALTH, command handling
 *   app_io.c    flash ops binding, excitation control, annunciators, ACK
 *               button, CAN frames
 *
 * Everything runs from app_step() in one thread; no interrupts touch this
 * state. */
#ifndef REMS_APP_INT_H
#define REMS_APP_INT_H
#include <stdbool.h>
#include <stdint.h>

#include "alarm.h"
#include "app.h"
#include "config.h"
#include "fault.h"
#include "filter.h"
#include "hal.h"
#include "flash_ops.h"
#include "logger.h"
#include "proto.h"

/* ------------------------------------------------------------ timing */
#define APP_TICK_MS          10u    /* alarms, TLM, log: 100 Hz          */
#define APP_CAN_TICKS        10u    /* 10 Hz                             */
#define APP_UI_TICKS         20u    /* 5 Hz                              */
#define APP_HEALTH_TICKS     100u   /* 1 Hz                              */
#define APP_ADS_SLOT_US      1250u  /* 800 conversions/s, 200 Hz per AIN */
#define APP_ADS_TIMEOUT_US   5000u  /* no DRDY: comm error               */
#define APP_ADS_MON_MS       1000u  /* AVDD and REF monitor slots        */
#define APP_TC_TIMEOUT_MS    250u   /* no DRDY for this long: comm error */
#define APP_TC_RETRY_MS      100u
#define APP_INA_PERIOD_MS    10u
#define APP_MCU_PERIOD_MS    100u
#define APP_REINIT_MS        1000u  /* device re-init while COMM is set  */
#define APP_AIN_FS_HZ        200.0f
#define APP_AIN_FC_HZ        10.0f
#define APP_MAVG_N           4u
#define APP_AIN_SETTLE_MS    20u    /* after EXC_EN on                   */
#define APP_VEXC_SETTLE_MS   50u
#define APP_EXC_RETRY_MS     1000u  /* EXC_OC: one retry after 1 s       */
#define APP_EXC_CLEAR_MS     100u   /* EXC_OC clears after 100 ms ok     */
#define APP_EXC_STABLE_MS    10000u /* retry budget restored             */
#define APP_BTN_DEBOUNCE_MS  30u
#define APP_CHIRP_MS         100u
#define APP_DUMP_PER_TICK    4u
#define APP_EVQ_LEN          32u
#define APP_ACKQ_LEN         8u

/* Fault thresholds, ICD section 6 */
#define APP_VEXC_LOW_V   4.5f
#define APP_V5_MIN_V     4.5f
#define APP_V5_MAX_V     5.5f
#define APP_VBUS_UV_V    8.0f
#define APP_VBUS_OV_V    26.0f
#define APP_IBUS_OC_A    0.60f
#define APP_MCU_OVERT_C  100.0f
#define APP_VDDA_MIN_V   3.20f
#define APP_VDDA_MAX_V   3.40f
#define APP_AIN_MIN      0.02f
#define APP_AIN_MAX      0.98f
#define APP_AVDD_MIN_V   4.6f
#define APP_AVDD_MAX_V   5.4f

enum { ADC_AVG_V5 = 0, ADC_AVG_VEXC, ADC_AVG_VDDA, ADC_AVG_TEMP, ADC_AVG_COUNT };

typedef struct {
    /* scheduler */
    uint32_t now_ms;
    uint32_t now_us;
    uint32_t last_ms_task;
    uint32_t health_t0_ms;
    uint32_t next_tick_ms;
    uint32_t tick;
    uint16_t loop_overruns;
    bool     worked;           /* this step did real work (cpu load)   */
    uint32_t busy_us;          /* busy time in the current window      */
    uint32_t win_t0_us;
    uint16_t cpu_load_permille;
    uint32_t max_step_us;

    /* mode, identity */
    uint8_t  mode;
    uint8_t  reset_cause;
    uint8_t  bit_result;
    uint8_t  master;

    /* configuration */
    cfg_t       cfg;
    uint8_t     cfg_slot;
    bool        cfg_loaded;    /* a stored config was valid at boot    */
    bool        flash_ok;      /* JEDEC id good                        */
    cfg_saver_t saver;

    /* core objects */
    fault_mgr_t faults;
    alarm_t     alarms;
    logger_t    log;
    bool        log_ok;
    proto_rx_t  rx;

    /* channels */
    float    raw[REMS_CH_COUNT];     /* latest raw value (AIN: filtered)  */
    uint32_t upd_ms[REMS_CH_COUNT];
    bool     have[REMS_CH_COUNT];    /* a sample since acquisition start  */
    /* upd_ms is the time of the last sample, or, while have is false, the
     * time from which a sample is expected (stale grace after a restart) */
    float    vdda_v, avdd_v, vref_v;

    /* filters */
    med3_t ain_med[4];
    iir1_t ain_iir[4];
    mavg_t adc_avg[ADC_AVG_COUNT];

    /* ADS1220 round robin */
    struct {
        bool     converting;
        uint8_t  input;            /* ads1220_input_t                 */
        uint8_t  rr;               /* next AIN index                  */
        uint8_t  mon_pending;      /* monitor slots left this second  */
        uint32_t t_start_us;
        uint32_t next_slot_us;
        uint32_t last_mon_ms;
        uint32_t last_reinit_ms;
        uint32_t n_ain;            /* AIN samples in the HEALTH window */
    } ads;
    struct {
        uint32_t last_ok_ms, last_err_ms, last_reinit_ms;
        uint32_t n, t_first, t_last;
    } tc[2];
    uint32_t ina_next_ms, ina_last_reinit_ms;
    uint32_t mcu_next_ms;

    /* excitation */
    bool     exc_user;          /* requested by the host / default on  */
    bool     exc_on;            /* EXC_EN output                       */
    bool     exc_retry_used;
    bool     exc_retry_pending;
    uint32_t exc_retry_at_ms;
    uint32_t exc_on_since_ms;
    uint32_t ain_ready_ms;      /* AIN samples usable from here        */
    uint32_t vexc_ready_ms;

    /* annunciators */
    uint32_t fault_warn_unacked;
    uint32_t chirp_until_ms;
    deb_t    ack_btn;
    bool     ack_btn_state;
    uint16_t out_cache;         /* last value written per hal_out_t    */
    uint16_t out_known;

    /* link */
    uint16_t      tx_seq;
    uint32_t      tx_dropped;
    proto_ack_t   ackq[APP_ACKQ_LEN];
    uint8_t       ackq_head, ackq_count;
    proto_event_t evq[APP_EVQ_LEN];
    uint8_t       evq_head, evq_count;
    bool          info_pending;
    uint16_t      config_pending;   /* channel bitmask                 */
    struct {
        bool     active;
        uint32_t next, end;
        uint8_t  budget;
    } dump;
    uint32_t can_errors;

    /* BIT */
    struct {
        uint8_t  step;
        uint8_t  result;
        bool     boot;
        uint32_t t0_ms;
        uint32_t polls;
    } bit;

    /* recording */
    uint32_t rec_count;

    rems_snapshot_t snap;
} app_t;

extern app_t g_app;
extern const flash_ops_t g_flash_ops;

/* app.c */
void app_set_mode(uint8_t mode);
void app_bit_begin(bool boot);
void app_ack_alarms(void);
bool app_mode_streaming(void);   /* MONITOR, RECORD, CAL or SAFE       */

/* app_acq.c */
void acq_reset(void);
bool acq_step(void);             /* every loop: ADS round robin        */
bool acq_ms_step(void);          /* once per ms: TC, INA, MCU ADC      */
void acq_exc_changed(bool on);
bool acq_channel_expected(uint8_t ch);
bool acq_channel_fault(uint8_t ch);

/* app_link.c */
void link_event(uint16_t code, uint8_t severity, uint8_t channel, float value);
bool link_rx_step(void);
bool link_tx_step(void);
void link_send_tlm(void);
void link_send_health(void);
void link_new_tick(void);

/* app_io.c */
void io_init_outputs(void);
void io_out(hal_out_t pin, bool on);
void exc_apply(bool on);
void exc_request(bool on);
bool exc_ms_step(void);
void annun_ms_step(void);
bool button_ms_step(void);
void can_send_frames(void);

#endif
