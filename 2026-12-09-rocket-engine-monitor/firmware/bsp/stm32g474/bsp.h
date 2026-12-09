/*
 * bsp.h : internal interface of the STM32G474 board support package.
 * Only main.c and the BSP files include this; portable code uses hal.h.
 */
#ifndef REMS_BSP_H
#define REMS_BSP_H

#include <stdbool.h>
#include <stdint.h>

/* Interrupt priorities (4 bits on the G4, 0 = most urgent). Every bit is a
 * preemption bit (PRIGROUP left at its reset value 0).                    */
#define BSP_IRQ_PRIO_USART2   2u  /* 921600 baud, 8 byte RX FIFO          */
#define BSP_IRQ_PRIO_SYSTICK  3u  /* 1 kHz time base                      */
#define BSP_IRQ_PRIO_USB      5u  /* TinyUSB dcd_int_handler              */

/* Clock tree (bsp_clock.c). Returns true when running from the HSE
 * crystal, false when it fell back to HSI16 (same PLL factors). */
bool bsp_clock_init(void);
bool bsp_clock_hse_ok(void);

/* Time base (bsp_clock.c): SysTick 1 kHz and DWT cycle counter. */
void bsp_time_init(void);

/* Peripheral bring up (hal_stm32.c). Call once, after bsp_clock_init(). */
void bsp_init(void);

/* Housekeeping from the super loop: USB VBUS connect/disconnect, link
 * selection, CAN bus off recovery. Non blocking. */
void bsp_service(void);

/* Interrupt handlers defined by the BSP (weak defaults in the startup). */
void SysTick_Handler(void);
void USART2_IRQHandler(void);
void USB_HP_IRQHandler(void);
void USB_LP_IRQHandler(void);

/* Diagnostics readable with a debugger. */
extern volatile uint16_t bsp_flash_kib;      /* factory flash size word  */
extern volatile uint32_t bsp_uart_rx_dropped; /* RX ring overflow bytes  */
extern volatile uint32_t bsp_uart_rx_errors;  /* ORE/FE/NE/PE events     */

/* Fault record kept in .noinit across the reset that follows a fault. */
typedef struct {
    uint32_t magic;   /* BSP_FAULT_MAGIC when valid */
    uint32_t ipsr;    /* exception number          */
    uint32_t pc;      /* stacked PC                */
    uint32_t lr;      /* stacked LR                */
    uint32_t cfsr;
    uint32_t hfsr;
    uint32_t mmfar;
    uint32_t bfar;
} bsp_fault_record_t;
#define BSP_FAULT_MAGIC 0x46415554u /* "FAUT" */
extern volatile bsp_fault_record_t bsp_fault_record;

#endif /* REMS_BSP_H */
