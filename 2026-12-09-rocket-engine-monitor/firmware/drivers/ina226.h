/* ina226.h : TI INA226 bus voltage / current monitor on I2C2 at 0x40.
 * Shunt R2 = 50 mOhm. Current LSB = 50 uA, CAL = 0.00512/(50e-6*0.05) = 2048.
 * Config: AVG 4, VBUSCT 1.1 ms, VSHCT 1.1 ms, continuous shunt and bus. */
#ifndef INA226_H
#define INA226_H
#include <stdint.h>

#define INA226_ADDR 0x40u

typedef struct {
    float vbus_v;   /* 1.25 mV LSB */
    float ibus_a;   /* 50 uA LSB, from the current register */
    float pbus_w;   /* 25 * current LSB = 1.25 mW LSB */
} ina226_sample_t;

/* Checks MFG id 0x5449 and DIE id 0x2260, writes CAL and CONFIG. */
int ina226_init(void);
int ina226_read(ina226_sample_t *out);
#endif
