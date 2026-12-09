/* app.h : application entry points, identical on target and in SIL. */
#ifndef REMS_APP_H
#define REMS_APP_H
#include <stdint.h>
#include "rems_icd.h"

#define REMS_FW_MAJOR 1
#define REMS_FW_MINOR 0
#define REMS_FW_PATCH 0

/* Snapshot of the processed state, the content of one TLM packet.
 * ui.c (display) and the SIL read it; nothing else writes it. */
typedef struct {
    uint32_t t_ms;
    uint8_t  mode;
    uint8_t  master;
    uint16_t caution_mask;
    uint16_t warning_mask;
    uint16_t valid_mask;
    uint32_t fault_mask;
    float    value[REMS_CH_COUNT];
} rems_snapshot_t;

void app_init(void);   /* after BSP init: BIT, config load, first INFO   */
void app_step(void);   /* call continuously from the super loop          */
const rems_snapshot_t *app_snapshot(void);

/* Display page, implemented in app/ui.c, called by app at 5 Hz. */
void ui_init(void);
void ui_render(const rems_snapshot_t *s);
#endif
