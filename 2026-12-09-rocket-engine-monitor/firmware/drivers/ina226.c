/*
 * ina226.c : TI INA226 bus monitor driver (I2C2, 0x40, 50 mOhm shunt).
 *
 * Verified: MFG id 0x5449, DIE id 0x2260, bus LSB 1.25 mV, shunt LSB
 * 2.5 uV, CAL = 0.00512 / (Current_LSB * Rshunt) = 2048 for 50 uA and
 * 50 mOhm.
 *
 * From datasheet memory, verify:
 *   Register pointers 00 CONFIG, 02 BUS, 03 POWER, 04 CURRENT, 05 CAL,
 *   FE MFG, FF DIE; 16 bit values MSB first.
 *   CONFIG = 0x4327: bit 14 reads as 1, AVG[11:9] = 001 (4 samples),
 *   VBUSCT[8:6] = 100 (1.1 ms), VSHCT[5:3] = 100 (1.1 ms), MODE = 111
 *   (shunt and bus, continuous). Conversion period 4 x 2.2 ms = 8.8 ms.
 *   Power LSB = 25 x Current LSB = 1.25 mW.
 */
#include <stddef.h>
#include "ina226.h"
#include "hal.h"

#define REG_CONFIG  0x00u
#define REG_BUS     0x02u
#define REG_POWER   0x03u
#define REG_CURRENT 0x04u
#define REG_CAL     0x05u
#define REG_MFG     0xFEu
#define REG_DIE     0xFFu

#define CFG_VAL     0x4327u
#define CAL_VAL     2048u
#define CUR_LSB_A   50e-6f
#define BUS_LSB_V   1.25e-3f
#define PWR_LSB_W   (25.0f * CUR_LSB_A)

static int rd16(uint8_t reg, uint16_t *v)
{
    uint8_t b[2] = {0};
    if (hal_i2c_write_read(INA226_ADDR, &reg, 1u, b, 2u) != 0) {
        return -1;
    }
    *v = (uint16_t)(((unsigned)b[0] << 8) | b[1]);
    return 0;
}

static int wr16(uint8_t reg, uint16_t v)
{
    const uint8_t b[3] = {reg, (uint8_t)(v >> 8), (uint8_t)v};
    return hal_i2c_write(INA226_ADDR, b, sizeof b) == 0 ? 0 : -1;
}

int ina226_init(void)
{
    uint16_t mfg = 0, die = 0;
    if (rd16(REG_MFG, &mfg) != 0 || rd16(REG_DIE, &die) != 0) {
        return -1;
    }
    if (mfg != 0x5449u || die != 0x2260u) {
        return -2;
    }
    if (wr16(REG_CAL, CAL_VAL) != 0 || wr16(REG_CONFIG, CFG_VAL) != 0) {
        return -1;
    }
    uint16_t cal = 0, cfg = 0;
    if (rd16(REG_CAL, &cal) != 0 || rd16(REG_CONFIG, &cfg) != 0) {
        return -1;
    }
    if (cal != CAL_VAL || cfg != CFG_VAL) {
        return -3;
    }
    return 0;
}

int ina226_read(ina226_sample_t *out)
{
    uint16_t bus = 0, cur = 0, pwr = 0;
    if (!out || rd16(REG_BUS, &bus) != 0 || rd16(REG_CURRENT, &cur) != 0 ||
        rd16(REG_POWER, &pwr) != 0) {
        return -1;
    }
    int32_t cs = (int32_t)(cur ^ 0x8000u) - 0x8000; /* signed 16 bit */
    out->vbus_v = (float)bus * BUS_LSB_V;
    out->ibus_a = (float)cs * CUR_LSB_A;
    out->pbus_w = (float)pwr * PWR_LSB_W;
    return 0;
}
