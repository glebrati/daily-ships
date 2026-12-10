/* max31856.h : Maxim/ADI MAX31856 thermocouple converter (SPI mode 1).
 * Configured: type K, automatic conversion, 50 Hz rejection, averaging 1,
 * open circuit detection enabled (OCFAULT = 01, Rs < 5 kOhm). */
#ifndef MAX31856_H
#define MAX31856_H
#include <stdbool.h>
#include <stdint.h>
#include "hal.h"

typedef struct {
    float   tc_c;        /* linearised hot junction, 0.0078125 degC LSB */
    float   cj_c;        /* cold junction, 0.015625 degC LSB            */
    uint8_t fault;       /* raw SR register (0x0F)                      */
} max31856_sample_t;

#define MAX31856_SR_OPEN 0x01u

/* dev is HAL_SPI_TC1 or HAL_SPI_TC2. Writes config, reads it back. */
int  max31856_init(hal_spi_dev_t dev);
/* True when that converter's DRDY pin is asserted. */
bool max31856_ready(hal_spi_dev_t dev);
/* Burst read CJTH..SR and decode. */
int  max31856_read(hal_spi_dev_t dev, max31856_sample_t *out);
#endif
