#!/usr/bin/env python3
"""Convert the ICD golden vectors (docs/icd_vectors.json) into a C header.

    python3 test/gen_vectors.py ../docs/icd_vectors.json build/icd_vectors.h

The header is self contained (its own icdv_* types, no dependency on the
firmware API), so the tests compare two independent things: the bytes and
fields written by tools/icd_ref.py, and what core/proto.c makes of them.

For every vector it emits the payload bytes, the wire bytes (COBS frame with
its trailing 0x00) and, for message ids it knows, a typed struct with the
decoded fields. JSON null (NaN in the ICD) becomes NAN. Float fields are
written with 9 significant digits and an f suffix, which reproduces the
binary32 value exactly. Unknown message ids get kind ICDV_RAW (framing only).

Standard library only.
"""
from __future__ import annotations

import json
import math
import re
import struct
import sys

KIND = {
    0x10: "TLM", 0x11: "HEALTH", 0x12: "EVENT", 0x01: "INFO", 0x20: "CONFIG",
    0x7F: "ACK", 0x30: "LOG_DATA",
    0x82: "CMD_SET_MODE", 0x84: "CMD_SET_LIMITS", 0x85: "CMD_SET_CAL",
    0x87: "CMD_LOG_DUMP", 0x88: "CMD_LOG_ERASE", 0x89: "CMD_EXC_ENABLE",
}

TYPES = r"""
typedef enum {
    ICDV_RAW = 0, ICDV_TLM, ICDV_HEALTH, ICDV_EVENT, ICDV_INFO, ICDV_CONFIG,
    ICDV_ACK, ICDV_LOG_DATA, ICDV_CMD_SET_MODE, ICDV_CMD_SET_LIMITS,
    ICDV_CMD_SET_CAL, ICDV_CMD_LOG_DUMP, ICDV_CMD_LOG_ERASE, ICDV_CMD_EXC_ENABLE
} icdv_kind_t;

typedef struct {
    uint8_t mode, master;
    uint16_t caution_mask, warning_mask, valid_mask;
    uint32_t fault_mask;
    float values[14];
} icdv_tlm_t;

typedef struct {
    uint32_t uptime_s;
    uint16_t cpu_load_permille, loop_overruns;
    uint32_t tx_dropped, rx_errors, log_records;
    uint16_t log_fill_permille;
    uint8_t reset_cause, bit_result;
    uint32_t fault_sticky;
    float vdda_v;
    uint16_t ads_rate_hz, tc_rate_hz_x10, boot_count, reserved;
} icdv_health_t;

typedef struct { uint16_t code; uint8_t severity, channel; float value; } icdv_event_t;

typedef struct {
    uint8_t icd_version;
    uint8_t fw[3];
    uint8_t hw_rev, reset_cause;
    uint16_t boot_count;
    uint32_t uid[3];
    const char *build;
} icdv_info_t;

typedef struct {
    uint8_t ch, flags;
    const char *name, *unit;
    float gain, offset, caution_lo, caution_hi, warning_lo, warning_hi, hysteresis;
    uint16_t persist, stale_ms;
} icdv_config_t;

typedef struct { uint8_t cmd_id, status; uint16_t cmd_seq; } icdv_ack_t;

typedef struct {
    bool erased;
    uint32_t t_ms;
    uint16_t session;
    uint8_t mode, master;
    uint32_t fault_mask;
    float tc1, tc2, ain[4], vbus, ibus, cj1;
    bool crc_ok;
} icdv_logrec_t;

typedef struct { uint32_t first_index; uint8_t n; icdv_logrec_t rec[7]; } icdv_log_data_t;
typedef struct { uint8_t mode; } icdv_cmd_set_mode_t;
typedef struct { uint8_t ch; float caution_lo, caution_hi, warning_lo, warning_hi; } icdv_cmd_set_limits_t;
typedef struct { uint8_t ch; float gain, offset; } icdv_cmd_set_cal_t;
typedef struct { uint32_t first_index, count; } icdv_cmd_log_dump_t;
typedef struct { uint32_t magic; } icdv_cmd_log_erase_t;
typedef struct { uint8_t enable; } icdv_cmd_exc_enable_t;

typedef struct {
    const char *name;
    uint8_t msg_id;
    uint16_t seq;
    uint32_t t_ms;
    const uint8_t *payload;
    uint16_t payload_len;
    const uint8_t *wire;
    uint16_t wire_len;
    icdv_kind_t kind;
    const void *fields;
} icdv_t;
"""


def f32(x) -> str:
    """C float literal that reproduces the binary32 value exactly."""
    if x is None:
        return "NAN"
    v = struct.unpack("<f", struct.pack("<f", float(x)))[0]
    if math.isnan(v):
        return "NAN"
    if math.isinf(v):
        return "INFINITY" if v > 0 else "-INFINITY"
    s = "%.9g" % v
    if not any(c in s for c in ".en"):
        s += ".0"
    return s + "f"


def u(x) -> str:
    return "%uu" % int(x)


def cstr(s: str) -> str:
    return json.dumps(s)  # ASCII only in the ICD, JSON escaping is valid C


def b(x) -> str:
    return "true" if x else "false"


def need(fields: dict, key: str, vname: str):
    if key not in fields:
        sys.exit(f"gen_vectors: vector {vname}: missing field '{key}'")
    return fields[key]


def logrec(r: dict, vname: str) -> str:
    if r.get("erased"):
        return "{ .erased = true }"
    g = lambda k: need(r, k, vname)  # noqa: E731
    ain = ", ".join(f32(a) for a in g("ain"))
    return ("{ .erased = false, .t_ms = %s, .session = %s, .mode = %s, .master = %s, "
            ".fault_mask = %s, .tc1 = %s, .tc2 = %s, .ain = { %s }, .vbus = %s, "
            ".ibus = %s, .cj1 = %s, .crc_ok = %s }"
            % (u(g("t_ms")), u(g("session")), u(g("mode")), u(g("master")),
               u(g("fault_mask")), f32(g("tc1")), f32(g("tc2")), ain, f32(g("vbus")),
               f32(g("ibus")), f32(g("cj1")), b(g("crc_ok"))))


def fields_init(kind: str, f: dict, vname: str) -> tuple[str, str]:
    """Returns (C type, initialiser) for the decoded fields."""
    g = lambda k: need(f, k, vname)  # noqa: E731
    if kind == "TLM":
        vals = ", ".join(f32(x) for x in g("values"))
        return "icdv_tlm_t", ("{ %s, %s, %s, %s, %s, %s, { %s } }" % (
            u(g("mode")), u(g("master")), u(g("caution_mask")), u(g("warning_mask")),
            u(g("valid_mask")), u(g("fault_mask")), vals))
    if kind == "HEALTH":
        keys_u = ["uptime_s", "cpu_load_permille", "loop_overruns", "tx_dropped", "rx_errors",
                  "log_records", "log_fill_permille", "reset_cause", "bit_result", "fault_sticky"]
        parts = [u(g(k)) for k in keys_u] + [f32(g("vdda_v"))]
        parts += [u(g(k)) for k in ("ads_rate_hz", "tc_rate_hz_x10", "boot_count")]
        parts.append(u(f.get("reserved", 0)))
        return "icdv_health_t", "{ " + ", ".join(parts) + " }"
    if kind == "EVENT":
        return "icdv_event_t", "{ %s, %s, %s, %s }" % (
            u(g("code")), u(g("severity")), u(g("channel")), f32(g("value")))
    if kind == "INFO":
        fw = ", ".join(u(x) for x in g("fw"))
        uid = ", ".join(u(x) for x in g("uid"))
        return "icdv_info_t", "{ %s, { %s }, %s, %s, %s, { %s }, %s }" % (
            u(g("icd_version")), fw, u(g("hw_rev")), u(g("reset_cause")), u(g("boot_count")),
            uid, cstr(g("build")))
    if kind == "CONFIG":
        fl = ["gain", "offset", "caution_lo", "caution_hi", "warning_lo", "warning_hi", "hysteresis"]
        return "icdv_config_t", "{ %s, %s, %s, %s, %s, %s, %s }" % (
            u(g("ch")), u(g("flags")), cstr(g("name")), cstr(g("unit")),
            ", ".join(f32(g(k)) for k in fl), u(g("persist")), u(g("stale_ms")))
    if kind == "ACK":
        return "icdv_ack_t", "{ %s, %s, %s }" % (u(g("cmd_id")), u(g("status")), u(g("cmd_seq")))
    if kind == "LOG_DATA":
        recs = g("records")
        if len(recs) > 7:
            sys.exit(f"gen_vectors: vector {vname}: more than 7 records")
        body = ", ".join(logrec(r, vname) for r in recs) or "{ .erased = false }"
        return "icdv_log_data_t", "{ %s, %s, { %s } }" % (u(g("first_index")), u(len(recs)), body)
    if kind == "CMD_SET_MODE":
        return "icdv_cmd_set_mode_t", "{ %s }" % u(g("mode"))
    if kind == "CMD_SET_LIMITS":
        return "icdv_cmd_set_limits_t", "{ %s, %s, %s, %s, %s }" % (
            u(g("ch")), f32(g("caution_lo")), f32(g("caution_hi")), f32(g("warning_lo")),
            f32(g("warning_hi")))
    if kind == "CMD_SET_CAL":
        return "icdv_cmd_set_cal_t", "{ %s, %s, %s }" % (u(g("ch")), f32(g("gain")), f32(g("offset")))
    if kind == "CMD_LOG_DUMP":
        return "icdv_cmd_log_dump_t", "{ %s, %s }" % (u(g("first_index")), u(g("count")))
    if kind == "CMD_LOG_ERASE":
        return "icdv_cmd_log_erase_t", "{ %s }" % u(g("magic"))
    if kind == "CMD_EXC_ENABLE":
        key = "enable" if "enable" in f else "on"
        return "icdv_cmd_exc_enable_t", "{ %s }" % u(g(key))
    raise AssertionError(kind)


def byte_array(name: str, data: bytes) -> str:
    if not data:
        return "static const uint8_t %s[1] = { 0 };\n" % name
    lines = []
    for i in range(0, len(data), 16):
        lines.append("    " + ", ".join("0x%02x" % x for x in data[i:i + 16]) + ",")
    return "static const uint8_t %s[%d] = {\n%s\n};\n" % (name, len(data), "\n".join(lines))


def ident(name: str) -> str:
    s = re.sub(r"[^A-Za-z0-9_]", "_", name)
    return s if not s[0].isdigit() else "_" + s


def main() -> int:
    if len(sys.argv) != 3:
        sys.exit("usage: gen_vectors.py <icd_vectors.json> <out.h>")
    with open(sys.argv[1]) as fh:
        doc = json.load(fh)
    out = ["/* Generated by test/gen_vectors.py from docs/icd_vectors.json. Do not edit. */",
           "#ifndef ICD_VECTORS_H", "#define ICD_VECTORS_H",
           "#include <math.h>", "#include <stdbool.h>", "#include <stddef.h>",
           "#include <stdint.h>", TYPES]
    crc = doc.get("crc_check", {})
    out.append("#define ICDV_ICD_VERSION %su" % int(doc.get("icd_version", 0)))
    out.append("static const char icdv_crc_input[] = %s;" % cstr(crc.get("input", "123456789")))
    out.append("#define ICDV_CRC_CHECK 0x%04Xu\n" % int(crc.get("crc16", 0x29B1)))
    table = []
    seen = set()
    for v in doc["vectors"]:
        vid = ident(v["name"])
        if vid in seen:
            sys.exit(f"gen_vectors: duplicate vector name {v['name']}")
        seen.add(vid)
        payload = bytes.fromhex(v["payload_hex"])
        wire = bytes.fromhex(v["wire_hex"])
        out.append(byte_array("icdv_p_" + vid, payload))
        out.append(byte_array("icdv_w_" + vid, wire))
        kind = KIND.get(int(v["msg_id"]))
        fptr = "NULL"
        kname = "ICDV_RAW"
        if kind is not None:
            ctype, init = fields_init(kind, v.get("fields", {}), v["name"])
            out.append("static const %s icdv_f_%s = %s;\n" % (ctype, vid, init))
            fptr = "&icdv_f_" + vid
            kname = "ICDV_" + kind
        table.append("    { %s, 0x%02xu, %s, %s, icdv_p_%s, %du, icdv_w_%s, %du, %s, %s },"
                     % (cstr(v["name"]), int(v["msg_id"]), u(v["seq"]), u(v["t_ms"]), vid,
                        len(payload), vid, len(wire), kname, fptr))
    out.append("static const icdv_t icdv_all[] = {\n" + "\n".join(table) + "\n};")
    out.append("#define ICDV_COUNT %du\n" % len(table))
    out.append("#endif")
    with open(sys.argv[2], "w") as fh:
        fh.write("\n".join(out) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
