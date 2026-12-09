/*
 * tusb_config.h : TinyUSB configuration for REMS-DAQ-01 (one CDC ACM port).
 * Device only, full speed, no RTOS. Port driver: stm32_fsdev (USB FS
 * device block of the STM32G474, 1 KiB packet memory).
 */
#ifndef TUSB_CONFIG_H_
#define TUSB_CONFIG_H_

#ifndef CFG_TUSB_MCU
#define CFG_TUSB_MCU            OPT_MCU_STM32G4
#endif
#define CFG_TUSB_OS             OPT_OS_NONE
#define CFG_TUSB_DEBUG          0

#define CFG_TUD_ENABLED         1
#define CFG_TUD_MAX_SPEED       OPT_MODE_FULL_SPEED
#define CFG_TUD_ENDPOINT0_SIZE  64

/* Packet memory is not DMA accessible SRAM, no special section needed. */
#define CFG_TUSB_MEM_SECTION
#define CFG_TUSB_MEM_ALIGN      __attribute__((aligned(4)))

/* Classes */
#define CFG_TUD_CDC             1
#define CFG_TUD_MSC             0
#define CFG_TUD_HID             0
#define CFG_TUD_MIDI            0
#define CFG_TUD_VENDOR          0
#define CFG_TUD_CDC_NOTIFY      0  /* no serial state notifications sent */

/* FIFO sizes. TX holds about 25 TLM frames (80 B each on the wire), RX
 * holds several host commands. Endpoint size is the FS bulk maximum. */
#define CFG_TUD_CDC_RX_BUFSIZE  512
#define CFG_TUD_CDC_TX_BUFSIZE  2048
#define CFG_TUD_CDC_RX_EPSIZE   64
#define CFG_TUD_CDC_TX_EPSIZE   64

/* Without DTR from the host the TX FIFO overwrites old data instead of
 * filling up (TinyUSB default, stated here so the behaviour is explicit). */
#define CFG_TUD_CDC_TX_OVERWRITABLE_IF_NOT_CONNECTED 1

#endif /* TUSB_CONFIG_H_ */
