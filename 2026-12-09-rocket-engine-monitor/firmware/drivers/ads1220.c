/*
 * ads1220.c : TI ADS1220 driver (SPI1, mode 1, single shot, 1000 SPS).
 *
 * Verified: opcodes RESET 0x06, START/SYNC 0x08, RDATA 0x10, RREG 0x20,
 * WREG 0x40; MUX 1100 = (VREFPx - VREFNx)/4 and 1101 = (AVDD - AVSS)/4
 * monitors; 1000 SPS is the top normal mode rate; DOUT is high Z with CS
 * high so the bus can be shared with the two MAX31856.
 *
 * From datasheet memory, verify:
 *   RREG/WREG opcode = base | (first register << 2) | (count - 1).
 *   REG0 MUX[7:4] GAIN[3:1] PGA_BYPASS[0]; MUX 1000..1011 = AIN0..AIN3
 *        against AVSS.
 *   REG1 DR[7:5] MODE[4:3] CM[2] TS[1] BCS[0]; DR 110 = 1000 SPS.
 *   REG2 VREF[7:6] (01 = REFP0/REFN0) 50/60[5:4] PSW[3] IDAC[2:0].
 *   REG3 I1MUX[7:5] I2MUX[4:2] DRDYM[1], bit 0 reserved (write 0).
 *   Wait at least 50 us plus 32 clock periods after RESET.
 *   The monitors convert against the internal 2.048 V reference on their
 *   own; with VREF = 01 the reference monitor measures REFP0 - REFN0.
 */
#include "ads1220.h"
#include "hal.h"

#define CMD_RESET 0x06u
#define CMD_START 0x08u
#define CMD_RDATA 0x10u
#define CMD_RREG(first, n) ((uint8_t)(0x20u | ((first) << 2) | ((n) - 1u)))
#define CMD_WREG(first, n) ((uint8_t)(0x40u | ((first) << 2) | ((n) - 1u)))

/* gain 1, PGA bypassed */
#define REG0(mux) ((uint8_t)(((unsigned)(mux) << 4) | 0x01u))
#define REG1_VAL  0xC0u /* 1000 SPS, normal mode, single shot, TS off, BCS off */
#define REG2_VAL  0x40u /* external reference REFP0/REFN0, no 50/60 filter     */
#define REG3_VAL  0x00u /* IDACs off, DRDY on its own pin only                 */

#define RESET_WAIT_US 100u

static const uint8_t k_mux[6] = {
    0x8u, /* AIN0 to AVSS */
    0x9u, /* AIN1 to AVSS */
    0xAu, /* AIN2 to AVSS */
    0xBu, /* AIN3 to AVSS */
    0xDu, /* (AVDD - AVSS) / 4 */
    0xCu, /* (VREFPx - VREFNx) / 4 */
};

static uint8_t s_reg0;

static int xfer(const uint8_t *tx, uint8_t *rx, size_t n)
{
    if (hal_spi_begin(HAL_SPI_ADS1220) != 0) {
        return -1;
    }
    int r = hal_spi_xfer(HAL_SPI_ADS1220, tx, rx, n);
    hal_spi_end(HAL_SPI_ADS1220);
    return r == 0 ? 0 : -1;
}

int ads1220_init(void)
{
    const uint8_t reset = CMD_RESET;
    if (xfer(&reset, NULL, 1u) != 0) {
        return -1;
    }
    hal_delay_us(RESET_WAIT_US);

    const uint8_t wr[5] = {CMD_WREG(0u, 4u), REG0(k_mux[0]), REG1_VAL, REG2_VAL, REG3_VAL};
    if (xfer(wr, NULL, sizeof wr) != 0) {
        return -1;
    }
    uint8_t tx[5] = {CMD_RREG(0u, 4u), 0xFFu, 0xFFu, 0xFFu, 0xFFu};
    uint8_t rx[5] = {0};
    if (xfer(tx, rx, sizeof tx) != 0) {
        return -1;
    }
    for (unsigned i = 0; i < 4u; i++) {
        if (rx[1u + i] != wr[1u + i]) {
            return -2;
        }
    }
    s_reg0 = wr[1];
    return 0;
}

int ads1220_start(ads1220_input_t in)
{
    if ((unsigned)in > (unsigned)ADS1220_IN_REF_MON) {
        return -1;
    }
    uint8_t reg0 = REG0(k_mux[in]);
    uint8_t tx[3];
    size_t n = 0;
    if (reg0 != s_reg0) {
        tx[n++] = CMD_WREG(0u, 1u);
        tx[n++] = reg0;
    }
    tx[n++] = CMD_START;
    if (xfer(tx, NULL, n) != 0) {
        return -1;
    }
    s_reg0 = reg0;
    return 0;
}

bool ads1220_ready(void)
{
    return hal_in(HAL_IN_ADS_DRDY);
}

int ads1220_read(int32_t *code)
{
    const uint8_t tx[4] = {CMD_RDATA, 0xFFu, 0xFFu, 0xFFu};
    uint8_t rx[4] = {0};
    if (xfer(tx, rx, sizeof tx) != 0) {
        return -1;
    }
    uint32_t u = ((uint32_t)rx[1] << 16) | ((uint32_t)rx[2] << 8) | rx[3];
    /* sign extend 24 bit two's complement without relying on shifts of
     * negative values */
    *code = (int32_t)(u ^ 0x800000u) - 0x800000;
    return 0;
}

float ads1220_code_to_ratio(int32_t code)
{
    return (float)code * (1.0f / 8388608.0f);
}

float ads1220_code_to_monitor_v(int32_t code)
{
    return (float)code * (2.048f / 8388608.0f) * 4.0f;
}
