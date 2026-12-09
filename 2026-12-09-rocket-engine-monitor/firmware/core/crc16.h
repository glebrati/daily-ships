/* crc16.h : CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF, no reflection,
 * xorout 0x0000). Used by the link framing (ICD section 2), the log record
 * (bytes 0..29) and the stored configuration blob.
 * Check value: crc16_ccitt("123456789", 9) == 0x29B1. */
#ifndef REMS_CRC16_H
#define REMS_CRC16_H
#include <stddef.h>
#include <stdint.h>

#define CRC16_CCITT_INIT 0xFFFFu

/* Continue a running CRC over len more bytes. */
uint16_t crc16_ccitt_update(uint16_t crc, const uint8_t *data, size_t len);

/* One shot CRC of a buffer. */
uint16_t crc16_ccitt(const uint8_t *data, size_t len);

#endif
