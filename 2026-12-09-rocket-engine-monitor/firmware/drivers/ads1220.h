/* ads1220.h : TI ADS1220 24 bit delta sigma ADC driver (SPI mode 1).
 * Wiring rev A: REFP0 = VREF_EXC (5V_EXC through 100 R / 1 uF),
 * REFN0 = GND, AIN0..3 = sensor inputs 1..4, CLK tied to GND (internal osc).
 * Measurements are ratiometric: ratio = code / 2^23 with REF = REFP0/REFN0,
 * PGA bypassed, gain 1, single shot, normal mode. */
#ifndef ADS1220_H
#define ADS1220_H
#include <stdbool.h>
#include <stdint.h>

typedef enum {
    ADS1220_IN_AIN0 = 0, ADS1220_IN_AIN1, ADS1220_IN_AIN2, ADS1220_IN_AIN3,
    ADS1220_IN_AVDD_MON,  /* (AVDD-AVSS)/4, internal 2.048 V reference   */
    ADS1220_IN_REF_MON,   /* (VREFPx-VREFNx)/4, internal 2.048 V ref     */
} ads1220_input_t;

/* Reset, write config, read back. 0 = ok, negative = readback mismatch. */
int  ads1220_init(void);
/* Select input and start one single shot conversion (DR = 1000 SPS). */
int  ads1220_start(ads1220_input_t in);
/* True when DRDY is asserted (conversion ready). */
bool ads1220_ready(void);
/* Read the 24 bit two's complement result, sign extended. */
int  ads1220_read(int32_t *code);
/* Helpers: ratio for AIN inputs, volts for the two monitor inputs. */
float ads1220_code_to_ratio(int32_t code);
float ads1220_code_to_monitor_v(int32_t code); /* includes the x4 factor */
#endif
