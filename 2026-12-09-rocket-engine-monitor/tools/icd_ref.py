#!/usr/bin/env python3
"""Reference implementation of the REMS ICD (framing + every payload).

Independent of the C firmware and of the JavaScript dashboard on purpose:
both are tested against the golden vectors this script writes, so a shared
misunderstanding of the ICD cannot hide in a single code base.

    python3 tools/icd_ref.py --write docs/icd_vectors.json
    python3 tools/icd_ref.py --decode < capture.bin

Standard library only.
"""
from __future__ import annotations

import argparse
import json
import math
import struct
import sys

# ------------------------------------------------------------------ ids
MSG = dict(INFO=0x01, TLM=0x10, HEALTH=0x11, EVENT=0x12, CONFIG=0x20,
           LOG_DATA=0x30, ACK=0x7F,
           CMD_PING=0x80, CMD_GET_INFO=0x81, CMD_SET_MODE=0x82,
           CMD_ACK_ALARMS=0x83, CMD_SET_LIMITS=0x84, CMD_SET_CAL=0x85,
           CMD_GET_CONFIG=0x86, CMD_LOG_DUMP=0x87, CMD_LOG_ERASE=0x88,
           CMD_EXC_ENABLE=0x89, CMD_RUN_BIT=0x8A, CMD_SAVE_CONFIG=0x8B)
MSG_NAME = {v: k for k, v in MSG.items()}
CHANNELS = ["TC1", "TC2", "AIN1", "AIN2", "AIN3", "AIN4", "VBUS", "IBUS",
            "PBUS", "V5", "VEXC", "CJ1", "CJ2", "MCU"]
ERASE_MAGIC = 0x45524153


# ------------------------------------------------------------- framing
def crc16(data: bytes) -> int:
    """CRC-16/CCITT-FALSE."""
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def cobs_encode(data: bytes) -> bytes:
    out = bytearray([0])
    code_idx, code = 0, 1
    for b in data:
        if b == 0:
            out[code_idx] = code
            code_idx, code = len(out), 1
            out.append(0)
        else:
            out.append(b)
            code += 1
            if code == 0xFF:
                out[code_idx] = code
                code_idx, code = len(out), 1
                out.append(0)
    out[code_idx] = code
    return bytes(out)


def cobs_decode(data: bytes) -> bytes:
    out = bytearray()
    i = 0
    while i < len(data):
        code = data[i]
        if code == 0:
            raise ValueError("zero byte inside COBS frame")
        i += 1
        end = i + code - 1
        if end > len(data):
            raise ValueError("COBS overrun")
        out += data[i:end]
        i = end
        if code < 0xFF and i < len(data):
            out.append(0)
    return bytes(out)


def frame(msg_id: int, seq: int, t_ms: int, payload: bytes) -> bytes:
    pkt = struct.pack("<BBHI", msg_id, 0, seq & 0xFFFF, t_ms & 0xFFFFFFFF) + payload
    pkt += struct.pack("<H", crc16(pkt))
    return cobs_encode(pkt) + b"\x00"


def unframe(wire: bytes) -> tuple[int, int, int, bytes]:
    """wire without the trailing 0x00. Returns (msg_id, seq, t_ms, payload)."""
    pkt = cobs_decode(wire)
    if len(pkt) < 10:
        raise ValueError("short packet")
    if crc16(pkt[:-2]) != struct.unpack("<H", pkt[-2:])[0]:
        raise ValueError("bad CRC")
    msg_id, flags, seq, t_ms = struct.unpack("<BBHI", pkt[:8])
    return msg_id, seq, t_ms, pkt[8:-2]


# ------------------------------------------------------------ payloads
def _pad(s: str, n: int) -> bytes:
    b = s.encode("ascii")[:n]
    return b + b"\x00" * (n - len(b))


def _unpad(b: bytes) -> str:
    return b.split(b"\x00", 1)[0].decode("ascii")


def enc_tlm(mode, master, caution, warning, valid, fault, values) -> bytes:
    assert len(values) == 14
    return struct.pack("<BBHHHI14f", mode, master, caution, warning, valid, fault, *values)


def dec_tlm(p: bytes) -> dict:
    v = struct.unpack("<BBHHHI14f", p)
    return dict(mode=v[0], master=v[1], caution_mask=v[2], warning_mask=v[3],
                valid_mask=v[4], fault_mask=v[5], values=list(v[6:]))


HEALTH_FMT = "<IHHIIIHBBIfHHHH"


def enc_health(**k) -> bytes:
    return struct.pack(HEALTH_FMT, k["uptime_s"], k["cpu_load_permille"], k["loop_overruns"],
                       k["tx_dropped"], k["rx_errors"], k["log_records"], k["log_fill_permille"],
                       k["reset_cause"], k["bit_result"], k["fault_sticky"], k["vdda_v"],
                       k["ads_rate_hz"], k["tc_rate_hz_x10"], k["boot_count"], 0)


def dec_health(p: bytes) -> dict:
    keys = ["uptime_s", "cpu_load_permille", "loop_overruns", "tx_dropped", "rx_errors",
            "log_records", "log_fill_permille", "reset_cause", "bit_result", "fault_sticky",
            "vdda_v", "ads_rate_hz", "tc_rate_hz_x10", "boot_count", "reserved"]
    return dict(zip(keys, struct.unpack(HEALTH_FMT, p)))


def enc_event(code, severity, channel, value) -> bytes:
    return struct.pack("<HBBf", code, severity, channel, value)


def dec_event(p: bytes) -> dict:
    c, s, ch, v = struct.unpack("<HBBf", p)
    return dict(code=c, severity=s, channel=ch, value=v)


def enc_info(fw, hw_rev, reset_cause, boot_count, uid, build) -> bytes:
    return struct.pack("<BBBBBBH3I", 1, fw[0], fw[1], fw[2], hw_rev, reset_cause,
                       boot_count, *uid) + _pad(build, 16)


def dec_info(p: bytes) -> dict:
    v = struct.unpack("<BBBBBBH3I", p[:20])
    return dict(icd_version=v[0], fw=list(v[1:4]), hw_rev=v[4], reset_cause=v[5],
                boot_count=v[6], uid=list(v[7:10]), build=_unpad(p[20:36]))


CONFIG_FMT = "<B B 8s 6s 7f H H H"


def enc_config(ch, flags, name, unit, gain, offset, cl, chh, wl, wh, hyst, persist, stale_ms) -> bytes:
    return struct.pack(CONFIG_FMT, ch, flags, _pad(name, 8), _pad(unit, 6), gain, offset,
                       cl, chh, wl, wh, hyst, persist, stale_ms, 0)


def dec_config(p: bytes) -> dict:
    v = struct.unpack(CONFIG_FMT, p)
    return dict(ch=v[0], flags=v[1], name=_unpad(v[2]), unit=_unpad(v[3]), gain=v[4],
                offset=v[5], caution_lo=v[6], caution_hi=v[7], warning_lo=v[8],
                warning_hi=v[9], hysteresis=v[10], persist=v[11], stale_ms=v[12])


def enc_ack(cmd_id, status, cmd_seq) -> bytes:
    return struct.pack("<BBH", cmd_id, status, cmd_seq)


def dec_ack(p: bytes) -> dict:
    c, s, q = struct.unpack("<BBH", p)
    return dict(cmd_id=c, status=s, cmd_seq=q)


LOG_FMT = "<IHBBIhhhhhhHhh"


def _round_away(v: float) -> int:
    """Round half away from zero, as the firmware does (C lroundf), not Python's half to even."""
    return int(math.floor(abs(v) + 0.5)) * (1 if v >= 0 else -1)


def enc_log_record(t_ms, session, mode, master, fault, tc1, tc2, ain, vbus, ibus, cj1) -> bytes:
    def s16(x, scale):
        if x is None or (isinstance(x, float) and math.isnan(x)):
            return -32768
        return max(-32767, min(32767, _round_away(x * scale)))

    def u16(x, scale):
        if x is None or (isinstance(x, float) and math.isnan(x)):
            return 0xFFFF
        return max(0, min(0xFFFE, _round_away(x * scale)))

    body = struct.pack("<IHBBIhhhhhhHhh", t_ms, session, mode, master, fault,
                       s16(tc1, 10), s16(tc2, 10), *(s16(a, 10) for a in ain),
                       u16(vbus, 1000), s16(ibus, 1000), s16(cj1, 10))
    return body + struct.pack("<H", crc16(body))


def dec_log_record(r: bytes) -> dict:
    if r == b"\xFF" * 32:
        return dict(erased=True)
    v = struct.unpack(LOG_FMT, r[:30])
    ok = crc16(r[:30]) == struct.unpack("<H", r[30:32])[0]

    def s(x, k):
        return None if x == -32768 else x / k

    return dict(t_ms=v[0], session=v[1], mode=v[2], master=v[3], fault_mask=v[4],
                tc1=s(v[5], 10), tc2=s(v[6], 10), ain=[s(x, 10) for x in v[7:11]],
                vbus=None if v[11] == 0xFFFF else v[11] / 1000, ibus=s(v[12], 1000),
                cj1=s(v[13], 10), crc_ok=ok)


def enc_log_data(first_index, records: list[bytes]) -> bytes:
    assert len(records) <= 7
    return struct.pack("<IB", first_index, len(records)) + b"".join(records)


DECODERS = {MSG["TLM"]: dec_tlm, MSG["HEALTH"]: dec_health, MSG["EVENT"]: dec_event,
            MSG["INFO"]: dec_info, MSG["CONFIG"]: dec_config, MSG["ACK"]: dec_ack}


def decode_packet(wire: bytes) -> dict:
    msg_id, seq, t_ms, payload = unframe(wire)
    out = dict(msg=MSG_NAME.get(msg_id, hex(msg_id)), msg_id=msg_id, seq=seq, t_ms=t_ms)
    if msg_id in DECODERS:
        out["fields"] = DECODERS[msg_id](payload)
    elif msg_id == MSG["LOG_DATA"]:
        first, n = struct.unpack("<IB", payload[:5])
        out["fields"] = dict(first_index=first,
                             records=[dec_log_record(payload[5 + 32 * i: 37 + 32 * i]) for i in range(n)])
    else:
        out["payload_hex"] = payload.hex()
    return out


# --------------------------------------------------------- golden vectors
def _f32(x: float) -> float:
    """Round trip through binary32 so JSON holds the exact on-wire value."""
    return struct.unpack("<f", struct.pack("<f", x))[0]


def golden() -> list[dict]:
    nan = float("nan")
    vec = []

    def add(name, msg_id, seq, t_ms, payload, fields):
        w = frame(msg_id, seq, t_ms, payload)
        vec.append(dict(name=name, msg_id=msg_id, seq=seq, t_ms=t_ms,
                        payload_hex=payload.hex(), wire_hex=w.hex(), fields=fields))

    values = [_f32(x) for x in [23.5, 412.25, 45.0, 0.0, 50.0, 99.9, 12.03, 0.215, 2.586,
                                5.01, 4.98, 24.1, 24.3, 38.0]]
    add("tlm_normal", MSG["TLM"], 1, 1000, enc_tlm(2, 0, 0, 0, 0x3FFF, 0, values),
        dec_tlm(enc_tlm(2, 0, 0, 0, 0x3FFF, 0, values)))
    v2 = list(values)
    v2[1] = nan
    p = enc_tlm(3, 2, 0x0004, 0x0001, 0x3FFD, (1 << 2) | (1 << 22), v2)
    f = dec_tlm(p)
    f["values"] = [None if math.isnan(x) else x for x in f["values"]]
    add("tlm_warning_tc2_open_nan", MSG["TLM"], 65535, 0xFFFFFFF0, p, f)
    hp = dict(uptime_s=3600, cpu_load_permille=231, loop_overruns=0, tx_dropped=2,
              rx_errors=1, log_records=360000, log_fill_permille=689, reset_cause=0x01,
              bit_result=0, fault_sticky=0x00400000, vdda_v=_f32(3.301), ads_rate_hz=200,
              tc_rate_hz_x10=100, boot_count=17)
    add("health", MSG["HEALTH"], 7, 3600000, enc_health(**hp), dec_health(enc_health(**hp)))
    add("event_warning_set_tc1", MSG["EVENT"], 8, 5000, enc_event(0x0500, 2, 0, _f32(201.5)),
        dec_event(enc_event(0x0500, 2, 0, _f32(201.5))))
    ip = enc_info((1, 0, 0), 0, 0x02, 17, (0x12345678, 0x9ABCDEF0, 0x0BADF00D), "2026-12-09")
    add("info", MSG["INFO"], 0, 0, ip, dec_info(ip))
    cp = enc_config(2, 3, "P1", "kPa", _f32(1 / 0.009), _f32(-0.04 / 0.009), nan, _f32(80.0),
                    nan, _f32(95.0), _f32(1.0), 5, 50)
    cf = dec_config(cp)
    for k in ("caution_lo", "warning_lo"):
        cf[k] = None
    add("config_p1", MSG["CONFIG"], 9, 100, cp, cf)
    add("ack_ok", MSG["ACK"], 10, 200, enc_ack(0x82, 0, 41), dec_ack(enc_ack(0x82, 0, 41)))
    rec = enc_log_record(1000, 17, 3, 0, 0, 23.5, None, [45.0, 0.0, 50.0, 99.9], 12.03, 0.215, 24.1)
    lp = enc_log_data(0, [rec, b"\xFF" * 32])
    add("log_data_two", MSG["LOG_DATA"], 11, 300, lp,
        dict(first_index=0, records=[dec_log_record(rec), dec_log_record(b"\xFF" * 32)]))
    add("cmd_set_mode_record", MSG["CMD_SET_MODE"], 41, 0, bytes([3]), dict(mode=3))
    add("cmd_log_erase", MSG["CMD_LOG_ERASE"], 42, 0, struct.pack("<I", ERASE_MAGIC),
        dict(magic=ERASE_MAGIC))
    lim = struct.pack("<B4f", 0, nan, 150.0, nan, 200.0)
    add("cmd_set_limits_tc1", MSG["CMD_SET_LIMITS"], 43, 0, lim,
        dict(ch=0, caution_lo=None, caution_hi=150.0, warning_lo=None, warning_hi=200.0))
    # COBS edge case: payload with zeros and a run longer than 254 bytes
    long_payload = bytes(range(1, 256)) + b"\x00" + bytes([0x11] * 254)
    add("cobs_long_run", 0x3F, 12, 400, long_payload[:256], dict(note="framing only"))
    return vec


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", help="write golden vectors JSON to this path")
    ap.add_argument("--decode", action="store_true", help="decode a 0x00 delimited stream on stdin")
    a = ap.parse_args()
    assert crc16(b"123456789") == 0x29B1, "CRC check value"
    for v in golden():  # self check: every vector round trips
        mid, seq, t, pl = unframe(bytes.fromhex(v["wire_hex"])[:-1])
        assert (mid, seq, t, pl.hex()) == (v["msg_id"], v["seq"], v["t_ms"], v["payload_hex"])
    if a.write:
        with open(a.write, "w") as f:
            json.dump(dict(icd_version=1, crc_check={"input": "123456789", "crc16": 0x29B1},
                           vectors=golden()), f, indent=1, allow_nan=False)
        print(f"wrote {len(golden())} vectors to {a.write}")
    if a.decode:
        buf = sys.stdin.buffer.read()
        for chunk in buf.split(b"\x00"):
            if chunk:
                try:
                    print(json.dumps(decode_packet(chunk)))
                except ValueError as e:
                    print(json.dumps(dict(error=str(e))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
