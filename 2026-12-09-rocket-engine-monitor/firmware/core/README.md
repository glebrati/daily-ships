# REMS firmware core

Portable C11 modules with no HAL or driver dependency. They build unchanged for the
STM32G474 (Cortex-M4F, single precision FPU) and for the host, where `test/test_core_*.c`
runs them under AddressSanitizer and UBSan. Floats are `float` only (`-Wdouble-promotion`
is an error). The application layer (`app/`) wires these modules to the drivers.

No physical board exists. Everything below was checked on the host (unit tests and the
SIL simulator), not on hardware.

## Module map

| File | Role | ICD |
|---|---|---|
| `crc16.c/.h` | CRC-16/CCITT-FALSE, nibble table (32 bytes of table, check value 0x29B1) | 2 |
| `cobs.c/.h` | COBS encoder, block decoder and a streaming decoder that resynchronises on 0x00 | 2 |
| `proto.c/.h` | little endian put/get helpers, packet and frame builder, byte stream receiver, encoders and decoders for every payload and command | 2, 3 |
| `filter.c/.h` | median of 3, first order IIR (coefficient from fc and fs), moving average | 7 |
| `config.c/.h` | channel table defaults, A/B slot storage with sequence number and CRC, non blocking save state machine | 5, 8 |
| `fault.c/.h` | 26 fault bits, count and time debouncers, severity classes, sticky word, edge callback for EVENTs | 6 |
| `alarm.c/.h` | caution and warning limits per channel: persistence, hysteresis, warning latch, acknowledge, master annunciator | 5, 4 |
| `logger.c/.h` | 32 byte log records, page assembly, sector pre erase, write pointer recovery, erase all, dump reader | 8 |
| `flash_ops.h` | the NOR interface the storage modules are given (read, program start, erase start, busy) | 8 |

## Design decisions

### Why COBS and CRC-16

COBS removes every 0x00 from the packet, so 0x00 can mark the end of a frame. A receiver
that joins mid stream, or loses bytes, is back in sync at the next 0x00 and loses at most
the frame in progress. The overhead is bounded: one byte per 254 plus the delimiter, so a
TLM packet grows from 78 to 80 bytes. Byte stuffing schemes such as SLIP can double a
packet in the worst case; length prefixed framing needs a timeout to recover from a
corrupt length byte.

COBS only finds frame boundaries; it does not detect corruption. The CRC-16/CCITT-FALSE
over header and payload does: it detects every burst error up to 16 bits and every error
with an odd number of flipped bits (analysis, from the polynomial, which has the factor
x + 1). For frames of at most 266 bytes that is ample, and the 16 entry nibble table keeps
the code small. A command that
arrives intact (COBS and CRC good) is always answered once: `ACK BAD_LEN` for a payload
length that does not match its id, `ACK UNKNOWN` for an unknown id. Only transport errors
are dropped and counted in `HEALTH.rx_errors`.

Serialisers write every field byte by byte (`rems_put_*`), never by copying a C struct, so
padding and alignment cannot differ between the host and the Cortex-M4. All 12 golden
vectors in `docs/icd_vectors.json` are re-encoded byte for byte by `test_core_proto`.

### Why non blocking flash

A W25Q128JV page program takes up to 3 ms and a 4 KiB sector erase up to 400 ms
(datasheet maximum values). The application runs one 100 Hz
loop, and the watchdog times out at 250 ms. A blocking erase would freeze acquisition, TLM
and the annunciators for up to 40 ticks and could reset the board.

So every flash user is a state machine that starts at most one operation per call and
returns while the chip is busy. The logger and the config saver share the chip under one
rule: start an operation only when `busy()` is false, and finish your own pending
operation (verify, advance) before starting another. Records go to a RAM ring (128
records, 1.28 s at 100 Hz) and are programmed a full page (8 records) at a time. The next
sector is erased when the current one is half full, so a record never waits for the
erase of its own sector. The W25Q driver has no erase suspend, so records arriving during
a pre erase wait in RAM; `test_core_storage` checks on a fake flash with the datasheet
maximum timing that the ring never holds more than 50 records and that no record ever
waits for the erase of its own sector (tested here).

At boot the write pointer is found by binary search for the first erased record (about 20
reads). If power was lost in the middle of a page or an erase, the records in that sector
beyond the pointer that are not fully erased are zeroed (voided) so they can never be
mistaken for data, and the sector remainder is treated as not erased.

### Alarm semantics

Each enabled channel has four optional limits (NaN disables a limit): caution low and high,
warning low and high.

* A level becomes active after `persist` consecutive 100 Hz evaluations beyond a limit
  (`v > hi` or `v < lo`). It clears after `persist` consecutive evaluations inside the
  limits by at least the hysteresis (at or below `hi` minus `hyst`, at or above `lo` plus
  `hyst`).
* A channel that is not valid (stale, faulted, NaN) clears its conditions at once: a
  missing value never raises or holds an alarm. The device faults report that case.
* A caution does not latch. A warning latches: the warning bit stays set until the host
  sends `ACK_ALARMS` or the operator presses the ACK button, and is cleared by the
  acknowledge only if its condition is gone. A latched warning hides the caution of the
  same channel, so each channel reports its worst level.
* Warning class faults (ICD section 6) count as unacknowledged warnings too, so a short
  overcurrent still leaves the master at WARNING until it is acknowledged.
* The master annunciator is the worst of: channel warnings, warning class faults, channel
  cautions, caution class faults.
* CAL mode inhibits channel alarm evaluation (conditions cleared, latched warnings kept
  until acknowledged); faults stay active.

Every set and clear of a fault or alarm level produces one EVENT.
