/*
 * rems_icd.h : Interface Control Document, machine readable part.
 *
 * Authoritative for: message ids, payload byte layouts, channel indices,
 * fault bits, event codes, modes, log record layout and CAN frames.
 * Human readable companion: docs/ICD.md. Reference encoder: tools/icd_ref.py.
 * Golden vectors: docs/icd_vectors.json.
 *
 * Rules
 *  1. All multi byte fields are little endian.
 *  2. Floats are IEEE 754 binary32.
 *  3. Serialisers MUST write bytes explicitly (put_u16le, put_f32le, ...).
 *     Never memcpy a C struct onto the wire: padding and alignment differ
 *     between the host and the Cortex M4.
 *  4. Any change here bumps REMS_ICD_VERSION and docs/ICD.md together.
 */
#ifndef REMS_ICD_H
#define REMS_ICD_H

#include <stdint.h>

#define REMS_ICD_VERSION 1u

/* ---------------------------------------------------------------- framing
 * packet  = header(8) + payload(n) + crc16(2)
 * header  = msg_id u8 | flags u8 (0) | seq u16 | t_ms u32
 * crc16   = CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF, no reflection,
 *           xorout 0x0000) over header+payload, appended little endian.
 *           Check value: crc16("123456789") == 0x29B1.
 * wire    = COBS(packet) followed by one 0x00 delimiter.
 * seq     = one counter per direction, incremented for every packet sent.
 * t_ms    = sender time in ms since its boot (host may send 0).
 */
#define REMS_HDR_LEN        8u
#define REMS_CRC_LEN        2u
#define REMS_MAX_PAYLOAD    256u
#define REMS_MAX_PACKET     (REMS_HDR_LEN + REMS_MAX_PAYLOAD + REMS_CRC_LEN)
/* COBS worst case: n + ceil(n/254) + 1 delimiter */
#define REMS_MAX_WIRE       (REMS_MAX_PACKET + (REMS_MAX_PACKET / 254u) + 2u)

/* ------------------------------------------------------ message ids
 * Device to host: 0x01..0x3F. Host to device: 0x80..0x9F. 0x7F = ACK. */
enum rems_msg_id {
    REMS_MSG_INFO      = 0x01, /* on boot and on CMD_GET_INFO              */
    REMS_MSG_TLM       = 0x10, /* 100 Hz telemetry                          */
    REMS_MSG_HEALTH    = 0x11, /* 1 Hz health                               */
    REMS_MSG_EVENT     = 0x12, /* asynchronous event                        */
    REMS_MSG_CONFIG    = 0x20, /* one per channel, on CMD_GET_CONFIG        */
    REMS_MSG_LOG_DATA  = 0x30, /* log dump chunk                            */
    REMS_MSG_ACK       = 0x7F, /* response to every host command            */

    REMS_CMD_PING       = 0x80, /* no payload                               */
    REMS_CMD_GET_INFO   = 0x81, /* no payload                               */
    REMS_CMD_SET_MODE   = 0x82, /* u8 mode (MONITOR, RECORD, CAL only)      */
    REMS_CMD_ACK_ALARMS = 0x83, /* no payload: acknowledge latched warnings */
    REMS_CMD_SET_LIMITS = 0x84, /* u8 ch, f32 cl, f32 chh, f32 wl, f32 wh   */
    REMS_CMD_SET_CAL    = 0x85, /* u8 ch, f32 gain, f32 offset (CAL mode)   */
    REMS_CMD_GET_CONFIG = 0x86, /* no payload                               */
    REMS_CMD_LOG_DUMP   = 0x87, /* u32 first_index, u32 count               */
    REMS_CMD_LOG_ERASE  = 0x88, /* u32 magic == REMS_ERASE_MAGIC            */
    REMS_CMD_EXC_ENABLE = 0x89, /* u8 0/1 sensor excitation                 */
    REMS_CMD_RUN_BIT    = 0x8A, /* no payload                               */
    REMS_CMD_SAVE_CONFIG= 0x8B, /* no payload: persist limits and cal       */
};
#define REMS_ERASE_MAGIC 0x45524153u /* "ERAS" as u32 LE: 53 41 52 45 */

/* ACK payload: u8 cmd_id | u8 status | u16 cmd_seq (seq of the command) */
enum rems_ack_status {
    REMS_ACK_OK        = 0,
    REMS_ACK_BAD_LEN   = 1,
    REMS_ACK_BAD_ARG   = 2,
    REMS_ACK_BAD_STATE = 3,
    REMS_ACK_BUSY      = 4,
    REMS_ACK_UNKNOWN   = 5,
};
/* Frames with bad COBS, a bad CRC or fewer than 8 bytes (no full header) are
 * dropped silently and counted in HEALTH.rx_errors. They are never ACKed.
 * An intact command (CRC good) is always ACKed exactly once: wrong payload
 * length -> REMS_ACK_BAD_LEN, unknown cmd_id -> REMS_ACK_UNKNOWN (not counted
 * in rx_errors). Lead decision 2026-12-09, docs/ICD.md section 2. */

/* ------------------------------------------------------------- modes */
enum rems_mode {
    REMS_MODE_BOOT    = 0,
    REMS_MODE_BIT     = 1, /* built in test running                       */
    REMS_MODE_MONITOR = 2, /* acquire, alarm, stream                      */
    REMS_MODE_RECORD  = 3, /* MONITOR + log to NOR flash                  */
    REMS_MODE_CAL     = 4, /* MONITOR + SET_CAL accepted, alarms inhibited */
    REMS_MODE_SAFE    = 5, /* critical BIT failure: excitation off,
                              streaming continues, only BIT/GET cmds work */
};

/* Master annunciator (worst active condition). WARNING latches until
 * CMD_ACK_ALARMS or the ACK button, and only clears if the cause is gone.
 * CAUTION does not latch. */
enum rems_master { REMS_MASTER_NORMAL = 0, REMS_MASTER_CAUTION = 1, REMS_MASTER_WARNING = 2 };

/* ---------------------------------------------------------- channels */
enum rems_ch {
    REMS_CH_TC1   = 0,  /* degC  MAX31856 #1, type K                     */
    REMS_CH_TC2   = 1,  /* degC  MAX31856 #2, type K                     */
    REMS_CH_AIN1  = 2,  /* eng   ADS1220 AIN0, ratiometric (default kPa) */
    REMS_CH_AIN2  = 3,  /* eng   ADS1220 AIN1, ratiometric (default kPa) */
    REMS_CH_AIN3  = 4,  /* eng   ADS1220 AIN2, ratiometric (default %)   */
    REMS_CH_AIN4  = 5,  /* eng   ADS1220 AIN3, ratiometric (default %)   */
    REMS_CH_VBUS  = 6,  /* V     INA226 bus voltage                      */
    REMS_CH_IBUS  = 7,  /* A     INA226 current, 50 mOhm shunt           */
    REMS_CH_PBUS  = 8,  /* W     VBUS * IBUS                             */
    REMS_CH_V5    = 9,  /* V     MCU ADC PC0, divider 10k/10k            */
    REMS_CH_VEXC  = 10, /* V     MCU ADC PC1, divider 10k/10k            */
    REMS_CH_CJ1   = 11, /* degC  MAX31856 #1 cold junction               */
    REMS_CH_CJ2   = 12, /* degC  MAX31856 #2 cold junction               */
    REMS_CH_MCU   = 13, /* degC  STM32 internal sensor                   */
    REMS_CH_COUNT = 14
};

/* -------------------------------------------------- fault bits (u32)
 * A fault bit is SET after its debounce and CLEARED when the condition is
 * gone for the same debounce (see docs/ICD.md section 6). */
enum rems_fault_bit {
    REMS_F_TC1_OPEN    = 0,  /* MAX31856 OPEN fault                        */
    REMS_F_TC1_RANGE   = 1,  /* any other MAX31856 fault bit               */
    REMS_F_TC2_OPEN    = 2,
    REMS_F_TC2_RANGE   = 3,
    REMS_F_AIN1_RANGE  = 4,  /* ratio < 0.02 or > 0.98 (open or short)     */
    REMS_F_AIN2_RANGE  = 5,
    REMS_F_AIN3_RANGE  = 6,
    REMS_F_AIN4_RANGE  = 7,
    REMS_F_EXC_OC      = 8,  /* TPS2051 FLT asserted: excitation shut off  */
    REMS_F_VEXC_LOW    = 9,  /* VEXC < 4.5 V while excitation enabled      */
    REMS_F_V5_TOL      = 10, /* V5 outside 4.5 .. 5.5 V                    */
    REMS_F_VBUS_UV     = 11, /* VBUS < 8.0 V                               */
    REMS_F_VBUS_OV     = 12, /* VBUS > 26.0 V (below TVS breakdown, F-03) */
    REMS_F_IBUS_OC     = 13, /* IBUS > 0.60 A                              */
    REMS_F_ADS_COMM    = 14, /* ADS1220 readback mismatch or no DRDY       */
    REMS_F_TC1_COMM    = 15,
    REMS_F_TC2_COMM    = 16,
    REMS_F_INA_COMM    = 17, /* I2C NACK or bad ID                         */
    REMS_F_FLASH_COMM  = 18, /* JEDEC id != EF 40 18 or program verify err */
    REMS_F_LOG_FULL    = 19,
    REMS_F_CAN_BUSOFF  = 20,
    REMS_F_MCU_OVERT   = 21, /* MCU die > 100 degC                         */
    REMS_F_STALE       = 22, /* any enabled channel older than its limit   */
    REMS_F_CFG_DEFAULT = 23, /* stored config CRC bad, defaults in use     */
    REMS_F_WDG_RESET   = 24, /* last reset was the watchdog (sticky)       */
    REMS_F_VDDA_TOL    = 25, /* VDDA from VREFINT outside 3.20 .. 3.40 V   */
};

/* ------------------------------------------------------- event codes
 * EVENT payload: u16 code | u8 severity (0 info, 1 caution, 2 warning)
 *              | u8 channel (0xFF none) | f32 value                     */
enum rems_event {
    REMS_EV_BOOT          = 0x0001, /* value = reset cause bitmask       */
    REMS_EV_MODE          = 0x0002, /* value = new mode                  */
    REMS_EV_BIT_PASS      = 0x0003, /* value = 0                         */
    REMS_EV_BIT_FAIL      = 0x0004, /* value = failed BIT bitmask        */
    REMS_EV_ALARM_ACK     = 0x0005,
    REMS_EV_LOG_START     = 0x0006, /* value = first record index        */
    REMS_EV_LOG_STOP      = 0x0007, /* value = records written           */
    REMS_EV_LOG_ERASED    = 0x0008,
    REMS_EV_CFG_SAVED     = 0x0009,
    REMS_EV_FAULT_SET     = 0x0100, /* + fault bit, value = 0            */
    REMS_EV_FAULT_CLR     = 0x0200, /* + fault bit                       */
    REMS_EV_CAUTION_SET   = 0x0300, /* + channel, value = channel value  */
    REMS_EV_CAUTION_CLR   = 0x0400, /* + channel                         */
    REMS_EV_WARNING_SET   = 0x0500, /* + channel                         */
    REMS_EV_WARNING_CLR   = 0x0600, /* + channel                         */
};

/* Reset cause bitmask (INFO, HEALTH, EV_BOOT) */
#define REMS_RST_POR   0x01u
#define REMS_RST_PIN   0x02u
#define REMS_RST_SW    0x04u
#define REMS_RST_IWDG  0x08u
#define REMS_RST_WWDG  0x10u
#define REMS_RST_BOR   0x20u

/* BIT result bitmask: bit set = item FAILED */
#define REMS_BIT_ADS_REG   0x01u /* ADS1220 config write/readback          */
#define REMS_BIT_ADS_AVDD  0x02u /* ADS1220 (AVDD-AVSS)/4 monitor 4.6..5.4V */
#define REMS_BIT_TC1       0x04u /* MAX31856 #1 register readback          */
#define REMS_BIT_TC2       0x08u
#define REMS_BIT_INA       0x10u /* INA226 MFG 0x5449 and DIE 0x2260       */
#define REMS_BIT_FLASH     0x20u /* W25Q JEDEC EF 40 18                    */
#define REMS_BIT_CFG       0x40u /* stored config CRC                      */
#define REMS_BIT_RAILS     0x80u /* V5, VDDA within tolerance              */
/* Critical (enter SAFE): ADS_REG or ADS_AVDD or RAILS. Others degrade. */
#define REMS_BIT_CRITICAL  (REMS_BIT_ADS_REG | REMS_BIT_ADS_AVDD | REMS_BIT_RAILS)

/* ----------------------------------------------------- payload sizes */
#define REMS_TLM_PAYLOAD_LEN     68u  /* see layout below                 */
#define REMS_HEALTH_PAYLOAD_LEN  40u
#define REMS_EVENT_PAYLOAD_LEN    8u
#define REMS_INFO_PAYLOAD_LEN    36u
#define REMS_CONFIG_PAYLOAD_LEN  50u
#define REMS_ACK_PAYLOAD_LEN      4u
#define REMS_LOG_REC_LEN         32u
#define REMS_LOG_MAX_PER_MSG      7u  /* LOG_DATA: u32 first, u8 n, n*32  */

/*
 * TLM payload (68 bytes)
 *   0  u8  mode
 *   1  u8  master
 *   2  u16 caution_mask   bit n = channel n in caution
 *   4  u16 warning_mask   bit n = channel n in warning (latched view)
 *   6  u16 valid_mask     bit n = channel n fresh and valid
 *   8  u32 fault_mask     rems_fault_bit
 *  12  f32 value[14]      engineering units, NaN if never valid
 *
 * HEALTH payload (40 bytes)
 *   0  u32 uptime_s
 *   4  u16 cpu_load_permille   busy time / wall time over last second
 *   6  u16 loop_overruns       100 Hz deadline misses since boot
 *   8  u32 tx_dropped          packets not sent (link full)
 *  12  u32 rx_errors           bad CRC or COBS frames
 *  16  u32 log_records         records in flash
 *  20  u16 log_fill_permille
 *  22  u8  reset_cause         REMS_RST_*
 *  23  u8  bit_result          REMS_BIT_* failed items
 *  24  u32 fault_sticky        OR of every fault since boot
 *  28  f32 vdda_v
 *  32  u16 ads_rate_hz         measured per channel AIN update rate
 *  34  u16 tc_rate_hz_x10      measured TC update rate * 10
 *  36  u16 boot_count
 *  38  u16 reserved (0)
 *
 * INFO payload (36 bytes)
 *   0  u8  icd_version (REMS_ICD_VERSION)
 *   1  u8  fw_major   2 u8 fw_minor   3 u8 fw_patch
 *   4  u8  hw_rev     (0 = rev A, from HW_REV divider; 0xFF = SIL)
 *   5  u8  reset_cause
 *   6  u16 boot_count
 *   8  u32 uid[3]     MCU unique id (SIL: 0x53494C00, 0, 0)
 *  20  char build[16] NUL padded ASCII (date or git hash)
 *
 * CONFIG payload (50 bytes), one message per channel
 *   0  u8  ch
 *   1  u8  flags      bit0 enabled, bit1 alarms enabled
 *   2  char name[8]   NUL padded ("TC1", "P1", ...)
 *  10  char unit[6]   NUL padded ("degC", "kPa", "%", "V", "A", "W")
 *  16  f32 gain       eng = gain * raw + offset (raw defined per channel)
 *  20  f32 offset
 *  24  f32 caution_lo 28 f32 caution_hi   32 f32 warning_lo  36 f32 warning_hi
 *                     (NaN = limit disabled)
 *  40  f32 hysteresis (eng units)
 *  44  u16 persist    consecutive 100 Hz evaluations before set/clear
 *  46  u16 stale_ms   max age before the valid bit drops
 *  48  u16 reserved
 *
 * LOG record (32 bytes) in NOR flash, also carried by LOG_DATA
 *   0  u32 t_ms
 *   4  u16 session    boot_count at recording time
 *   6  u8  mode       7 u8 master
 *   8  u32 fault_mask
 *  12  i16 tc1   0.1 degC/LSB      14 i16 tc2
 *  16  i16 ain1  0.1 eng/LSB       18 i16 ain2   20 i16 ain3   22 i16 ain4
 *  24  u16 vbus  1 mV/LSB          26 i16 ibus   1 mA/LSB
 *  28  i16 cj1   0.1 degC/LSB
 *  30  u16 crc16 over bytes 0..29
 *  Saturate on overflow. Invalid value -> INT16_MIN (0x8000) / 0xFFFF.
 *  Erased record: all 0xFF.
 *
 * NOR map (W25Q128JV, 16 MiB)
 *  0x000000 .. 0x000FFF  config slot A (4 KiB sector)
 *  0x001000 .. 0x001FFF  config slot B
 *  0x002000 .. 0x00FFFF  reserved
 *  0x010000 .. 0xFFFFFF  log, linear fill, no wrap: 522240 records,
 *                        87.0 min at 100 Hz. Full -> REMS_F_LOG_FULL.
 *
 * CAN (classic CAN 2.0B frames, 11 bit ids, 500 kbit/s, 10 Hz each)
 *  0x101 TEMPS : i16 tc1, i16 tc2, i16 cj1 (0.1 degC), u8 mode, u8 master
 *  0x102 PRESS : i16 ain1, ain2, ain3, ain4 (0.1 eng)
 *  0x103 POWER : u16 vbus mV, i16 ibus mA, u16 v5 mV, u16 vexc mV
 *  0x104 STATUS: u32 fault_mask, u16 caution_mask, u16 warning_mask
 */

#endif /* REMS_ICD_H */
