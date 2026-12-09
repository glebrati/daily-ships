/*
 * usb_descriptors.c : USB descriptors for the REMS-DAQ-01 CDC ACM link.
 *
 * VID/PID: 0xCAFE / 0x4010 is a TEST ONLY placeholder in the style used by
 * the TinyUSB examples. It is not an assigned identifier and must not be
 * used on a distributed product. Replace it with an allocated VID/PID
 * (own vendor id, or a pid.codes style open source allocation) before any
 * release.
 */
#include <stddef.h>
#include <stdint.h>
#include "tusb.h"
#include "hal.h"
#include "app.h"

#define USB_VID_TEST_ONLY  0xCAFEu
#define USB_PID_TEST_ONLY  0x4010u
#define USB_BCD            0x0200u

static const tusb_desc_device_t s_desc_device = {
    .bLength            = sizeof(tusb_desc_device_t),
    .bDescriptorType    = TUSB_DESC_DEVICE,
    .bcdUSB             = USB_BCD,
    /* IAD class triple, required for a composite CDC function */
    .bDeviceClass       = TUSB_CLASS_MISC,
    .bDeviceSubClass    = MISC_SUBCLASS_COMMON,
    .bDeviceProtocol    = MISC_PROTOCOL_IAD,
    .bMaxPacketSize0    = CFG_TUD_ENDPOINT0_SIZE,
    .idVendor           = USB_VID_TEST_ONLY,
    .idProduct          = USB_PID_TEST_ONLY,
    .bcdDevice          = (uint16_t)((REMS_FW_MAJOR << 8) | (REMS_FW_MINOR << 4) | REMS_FW_PATCH),
    .iManufacturer      = 0x01,
    .iProduct           = 0x02,
    .iSerialNumber      = 0x03,
    .bNumConfigurations = 0x01,
};

const uint8_t *tud_descriptor_device_cb(void)
{
    return (const uint8_t *)&s_desc_device;
}

enum { ITF_NUM_CDC = 0, ITF_NUM_CDC_DATA, ITF_NUM_TOTAL };

#define EPNUM_CDC_NOTIF   0x81
#define EPNUM_CDC_OUT     0x02
#define EPNUM_CDC_IN      0x82
#define CONFIG_TOTAL_LEN  (TUD_CONFIG_DESC_LEN + TUD_CDC_DESC_LEN)

static const uint8_t s_desc_config[] = {
    /* config number, interface count, string index, total length,
     * attributes (the macro sets the reserved bit 7), max power in mA */
    TUD_CONFIG_DESCRIPTOR(1, ITF_NUM_TOTAL, 0, CONFIG_TOTAL_LEN, 0x00, 100),
    /* interface, string index, notif EP and size, data OUT/IN EPs, size */
    TUD_CDC_DESCRIPTOR(ITF_NUM_CDC, 4, EPNUM_CDC_NOTIF, 8, EPNUM_CDC_OUT, EPNUM_CDC_IN, 64),
};

const uint8_t *tud_descriptor_configuration_cb(uint8_t index)
{
    (void)index;
    return s_desc_config;
}

enum { STRID_LANGID = 0, STRID_MANUFACTURER, STRID_PRODUCT, STRID_SERIAL, STRID_CDC, STRID_COUNT };

static const char *const s_strings[STRID_COUNT] = {
    NULL,                         /* language id, handled below         */
    "REMS project (test VID)",    /* manufacturer                       */
    "REMS-DAQ-01 monitor",        /* product                            */
    NULL,                         /* serial: MCU unique id, hex         */
    "REMS link",                  /* CDC interface                      */
};

static uint16_t s_desc_str[32 + 1];

static size_t serial_from_uid(uint16_t *dst, size_t max_chars)
{
    static const char hex[] = "0123456789ABCDEF";
    uint32_t uid[3];
    size_t n = 0;
    hal_uid(uid);
    for (size_t w = 0; w < 3u; w++) {
        for (int shift = 28; shift >= 0 && n < max_chars; shift -= 4) {
            dst[n++] = (uint16_t)hex[(uid[w] >> (unsigned)shift) & 0xFu];
        }
    }
    return n;
}

const uint16_t *tud_descriptor_string_cb(uint8_t index, uint16_t langid)
{
    (void)langid;
    size_t count;
    const size_t max_chars = (sizeof(s_desc_str) / sizeof(s_desc_str[0])) - 1u;

    if (index == STRID_LANGID) {
        s_desc_str[1] = 0x0409u; /* English (United States) */
        count = 1u;
    } else if (index == STRID_SERIAL) {
        count = serial_from_uid(&s_desc_str[1], max_chars);
    } else if (index < STRID_COUNT && s_strings[index] != NULL) {
        const char *s = s_strings[index];
        for (count = 0; count < max_chars && s[count] != '\0'; count++) {
            s_desc_str[1u + count] = (uint8_t)s[count];
        }
    } else {
        return NULL;
    }
    s_desc_str[0] = (uint16_t)((TUSB_DESC_STRING << 8) | (2u * count + 2u));
    return s_desc_str;
}
