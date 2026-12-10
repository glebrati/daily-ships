/*
 * main.c : REMS-DAQ-01 target entry point.
 *
 * Super loop, no RTOS. USB events are queued by the USB interrupt and
 * handled in tud_task(); app_step() owns all scheduling (100 Hz frame,
 * acquisition state machines) and must never block.
 */
#include "tusb.h"
#include "app.h"
#include "bsp.h"

int main(void)
{
    (void)bsp_clock_init(); /* HSE 16 MHz -> PLL 160 MHz, HSI48 + CRS */
    bsp_init();             /* time base, GPIO, buses, ADC, links, CAN */
    app_init();             /* BIT, config load, first INFO */

    for (;;) {
        tud_task();
        bsp_service();
        app_step();
    }
}
