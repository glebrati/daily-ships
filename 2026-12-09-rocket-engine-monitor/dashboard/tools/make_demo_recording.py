#!/usr/bin/env python3
"""Synthesise a 90 s REMS device stream (.rems) for offline replay.

SYNTHETIC DATA. No hardware exists yet and this is not a SIL capture: it is a
scripted scenario so the dashboard can be demonstrated and screenshotted
offline. When firmware/build/rems_sil exists, prefer a real capture:

    firmware/build/rems_sil --duration 90 --profile faults > dashboard/recordings/sil_faults_demo.rems

Every byte on the wire is produced by tools/icd_ref.py (the ICD reference
implementation), so the file exercises the same framing the firmware uses.
A .rems file is the raw device to host byte stream: COBS frames, each ended
by 0x00, exactly as received from USB CDC or the SIL stdout.

Scenario (device time, seconds)
   0.0  boot: INFO, EV_BOOT (power on), BIT, BIT_PASS, MONITOR
   1.0  host GET_CONFIG: ACK and 14 CONFIG messages
   3.0  host SET_MODE RECORD: ACK, EV_MODE, EV_LOG_START
  10.0  test run starts: P1, P2 ramp up, TC1, TC2 heat up
  15.0  AIN3 potentiometer moved from 35 % to 60 %
  22    TC1 caution (above 150 degC)
  24    P2 caution (above 80 kPa) for about 4 s
  33.3  one frame corrupted on the link (shows host side error counting)
  36    TC1 warning (above 200 degC), latched
  37    TC2 caution
  42.0  run ends, cool down; TC1 warning condition gone at about 43 s
  50.0  host ACK_ALARMS: latched TC1 warning released, master NORMAL
  52.0  TC2 thermocouple open (fault TC2_OPEN, channel invalid)
  58.0  excitation overcurrent (EXC_OC): excitation off, VEXC_LOW,
        AIN1..AIN4 range faults, P1 P2 AIN3 AIN4 invalid, VEXC channel
        warning (latched); the automatic retry at 59 s fails
  64.0  host EXC_ENABLE 1: excitation back, faults clear
  66.0  TC2 reconnected
  68.0  host ACK_ALARMS: VEXC warning latch released
  74    VBUS sags to 9.6 V for 6 s (VBUS caution)
  86.0  host SET_MODE MONITOR: EV_MODE, EV_LOG_STOP
  90.0  end

Alarm evaluation follows docs/ICD.md section 5 (persist 5 evaluations,
hysteresis, warning latch, master rule).

    python3 dashboard/tools/make_demo_recording.py [-o FILE] [--seconds 90]
"""
from __future__ import annotations

import argparse
import math
import pathlib
import random
import struct
import sys

ROOT = pathlib.Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import icd_ref as ref  # noqa: E402

NAN = float("nan")
CH_NAME = ["TC1", "TC2", "P1", "P2", "AIN3", "AIN4", "VBUS", "IBUS", "PBUS", "V5", "VEXC", "CJ1", "CJ2", "MCU"]
CH_UNIT = ["degC", "degC", "kPa", "kPa", "%", "%", "V", "A", "W", "V", "V", "degC", "degC", "degC"]
P_GAIN = 1 / 0.009
P_OFF = -0.04 / 0.009
#        gain    offset  c_lo  c_hi  w_lo  w_hi  hyst  stale
LIMITS = [
    (1, 0, NAN, 150, NAN, 200, 2.0, 300), (1, 0, NAN, 150, NAN, 200, 2.0, 300),
    (P_GAIN, P_OFF, NAN, 80, NAN, 95, 1.0, 50), (P_GAIN, P_OFF, NAN, 80, NAN, 95, 1.0, 50),
    (100, 0, NAN, 80, NAN, 95, 1.0, 50), (100, 0, NAN, 80, NAN, 95, 1.0, 50),
    (1, 0, 10.0, 25.0, 9.0, 26.5, 0.2, 100), (1, 0, NAN, 0.40, NAN, 0.45, 0.01, 100),
    (1, 0, NAN, 5.0, NAN, 6.0, 0.1, 100), (2, 0, 4.75, 5.25, 4.60, 5.40, 0.03, 200),
    (2, 0, 4.75, 5.25, 4.60, 5.40, 0.03, 200), (1, 0, 0, 50, -10, 60, 1.0, 300),
    (1, 0, 0, 50, -10, 60, 1.0, 300), (1, 0, NAN, 85, NAN, 100, 2.0, 500),
]
PERSIST = 5
WARNING_FAULTS = {8, 10, 12, 13, 14, 15, 16, 17, 21, 25}  # docs/ICD.md section 6
EV = dict(BOOT=0x0001, MODE=0x0002, BIT_PASS=0x0003, ALARM_ACK=0x0005, LOG_START=0x0006,
          LOG_STOP=0x0007, FAULT_SET=0x0100, FAULT_CLR=0x0200, CAUTION_SET=0x0300,
          CAUTION_CLR=0x0400, WARNING_SET=0x0500, WARNING_CLR=0x0600)
MODE_BIT, MODE_MONITOR, MODE_RECORD = 1, 2, 3
LOG_CAPACITY = 522240
BOOT_COUNT = 17
LOG_BASE = 120000  # records already in flash from earlier sessions


def f32(x: float) -> float:
    return struct.unpack("<f", struct.pack("<f", x))[0]


def quant(x: float, lsb: float) -> float:
    return round(x / lsb) * lsb


def first_order(t: float, t0: float, start: float, final: float, tau: float) -> float:
    if t <= t0:
        return start
    return final + (start - final) * math.exp(-(t - t0) / tau)


class Channel:
    """Alarm state of one channel (docs/ICD.md section 5)."""

    def __init__(self, ch: int):
        self.ch = ch
        _, _, self.cl, self.chh, self.wl, self.wh, self.hyst, _ = LIMITS[ch]
        self.caution = False
        self.warn_cond = False
        self.warn_latched = False
        self.n_c = 0
        self.n_w = 0

    @staticmethod
    def _beyond(v, lo, hi):
        return (not math.isnan(hi) and v > hi) or (not math.isnan(lo) and v < lo)

    @staticmethod
    def _inside(v, lo, hi, h):
        return (math.isnan(hi) or v < hi - h) and (math.isnan(lo) or v > lo + h)

    def step(self, v: float, valid: bool, events: list):
        if not valid:
            self.n_c = self.n_w = 0
            if self.caution:
                self.caution = False
                events.append((EV["CAUTION_CLR"] + self.ch, 0, self.ch, v))
            self.warn_cond = False
            return
        # warning
        if not self.warn_cond:
            self.n_w = self.n_w + 1 if self._beyond(v, self.wl, self.wh) else 0
            if self.n_w >= PERSIST:
                self.warn_cond, self.n_w = True, 0
                if not self.warn_latched:
                    self.warn_latched = True
                    events.append((EV["WARNING_SET"] + self.ch, 2, self.ch, v))
        else:
            self.n_w = self.n_w + 1 if self._inside(v, self.wl, self.wh, self.hyst) else 0
            if self.n_w >= PERSIST:
                self.warn_cond, self.n_w = False, 0
        # caution (not latched)
        if not self.caution:
            self.n_c = self.n_c + 1 if self._beyond(v, self.cl, self.chh) else 0
            if self.n_c >= PERSIST:
                self.caution, self.n_c = True, 0
                events.append((EV["CAUTION_SET"] + self.ch, 1, self.ch, v))
        else:
            self.n_c = self.n_c + 1 if self._inside(v, self.cl, self.chh, self.hyst) else 0
            if self.n_c >= PERSIST:
                self.caution, self.n_c = False, 0
                events.append((EV["CAUTION_CLR"] + self.ch, 0, self.ch, v))

    def ack(self, v: float, events: list):
        if self.warn_latched and not self.warn_cond:
            self.warn_latched = False
            events.append((EV["WARNING_CLR"] + self.ch, 0, self.ch, v))


class Scenario:
    def __init__(self, seconds: float, seed: int):
        self.seconds = seconds
        self.rnd = random.Random(seed)
        self.out = bytearray()
        self.seq = 0
        self.mode = MODE_BIT
        self.channels = [Channel(i) for i in range(14)]
        self.faults = 0
        self.sticky = 0
        self.values = [NAN] * 14
        self.valid = 0
        self.held = {}
        self.log_records = LOG_BASE
        self.log_first = None
        self.exc_on = True
        self.corrupt_at = 33330
        self.stats = dict(TLM=0, HEALTH=0, EVENT=0, INFO=0, CONFIG=0, ACK=0, corrupted=0)

    # ---------------------------------------------------------- output
    def send(self, msg_id: int, t_ms: int, payload: bytes, kind: str):
        wire = ref.frame(msg_id, self.seq, t_ms, payload)
        if kind == "TLM" and self.corrupt_at is not None and t_ms >= self.corrupt_at:
            # Flip one bit in the middle of the frame, as line noise would.
            # The receiver must drop it (CRC or COBS) and count it.
            w = bytearray(wire)
            w[len(w) // 2] ^= 0x08 if w[len(w) // 2] == 0x04 else 0x04
            wire = bytes(w)
            self.corrupt_at = None
            self.stats["corrupted"] += 1
        self.out += wire
        self.seq = (self.seq + 1) & 0xFFFF
        self.stats[kind] += 1

    def event(self, t_ms, code, sev, ch=0xFF, value=0.0):
        self.send(ref.MSG["EVENT"], t_ms, ref.enc_event(code, sev, ch, f32(value)), "EVENT")

    def ack(self, t_ms, cmd, cmd_seq, status=0):
        self.send(ref.MSG["ACK"], t_ms, ref.enc_ack(cmd, status, cmd_seq), "ACK")

    def set_fault(self, t_ms, bit, on):
        mask = 1 << bit
        if on and not self.faults & mask:
            self.faults |= mask
            self.sticky |= mask
            self.event(t_ms, EV["FAULT_SET"] + bit, 2 if bit in WARNING_FAULTS else 1)
        elif not on and self.faults & mask:
            self.faults &= ~mask
            self.event(t_ms, EV["FAULT_CLR"] + bit, 0)

    def set_mode(self, t_ms, mode):
        if mode == self.mode:
            return
        old = self.mode
        self.mode = mode
        self.event(t_ms, EV["MODE"], 0, 0xFF, mode)
        if mode == MODE_RECORD:
            self.log_first = self.log_records
            self.event(t_ms, EV["LOG_START"], 0, 0xFF, self.log_records)
        elif old == MODE_RECORD:
            self.event(t_ms, EV["LOG_STOP"], 0, 0xFF, self.log_records - (self.log_first or 0))

    # --------------------------------------------------------- physics
    def physics(self, t: float):
        r = self.rnd
        run = 10.0 <= t < 42.0
        # thermocouples: heat during the run, cool after it (10 Hz updates)
        if t < 42.0:
            tc1 = first_order(t, 10.0, 22.0, 222.0, 12.0)
            tc2 = first_order(t, 10.0, 22.4, 172.0, 14.0)
        else:
            tc1 = first_order(t, 42.0, first_order(42.0, 10.0, 22.0, 222.0, 12.0), 25.0, 15.0)
            tc2 = first_order(t, 42.0, first_order(42.0, 10.0, 22.4, 172.0, 14.0), 25.5, 18.0)
        # pressures: ratiometric bench sensors
        ramp_up = min(1.0, max(0.0, (t - 10.0) / 2.0))
        ramp_dn = min(1.0, max(0.0, (t - 42.0) / 1.5))
        level = ramp_up * (1.0 - ramp_dn)
        osc = 1.2 * math.sin(2 * math.pi * 1.7 * t) if run else 0.0
        p1 = 61.0 * level + osc
        bump = 16.0 * math.exp(-((t - 26.0) / 1.6) ** 2)
        p2 = (68.0 + bump) * level + 0.8 * osc
        ain3 = 35.0 if t < 15.0 else 35.0 + 25.0 * min(1.0, (t - 15.0) / 0.8)
        ain4 = 52.0 + 1.5 * math.sin(2 * math.pi * t / 40.0)
        # power
        ibus = 0.212 + (0.018 if self.exc_on else -0.020) + r.gauss(0, 0.0012)
        sag = 0.0
        if 74.0 <= t < 80.0:
            sag = 2.45 * min(1.0, (t - 74.0) / 0.6) * min(1.0, (80.0 - t) / 0.6)
        vbus = 12.04 - sag - 0.35 * ibus + r.gauss(0, 0.004)
        v5 = 5.012 + r.gauss(0, 0.002)
        vexc = (4.982 + r.gauss(0, 0.002)) if self.exc_on else max(0.0, 0.02 + r.gauss(0, 0.004))
        cj1 = 24.1 + 1.6 * min(1.0, max(0.0, (t - 10.0) / 60.0))
        cj2 = 24.3 + 1.4 * min(1.0, max(0.0, (t - 10.0) / 60.0))
        mcu = 38.0 + 3.0 * (1.0 - math.exp(-t / 30.0))

        tc_noise = lambda: r.gauss(0, 0.12)  # noqa: E731
        vals = [
            quant(tc1 + tc_noise(), 1 / 128), quant(tc2 + tc_noise(), 1 / 128),
            p1 + r.gauss(0, 0.15), p2 + r.gauss(0, 0.15), ain3 + r.gauss(0, 0.05), ain4 + r.gauss(0, 0.05),
            quant(vbus, 0.00125), ibus, 0.0, v5, vexc, quant(cj1 + r.gauss(0, 0.03), 1 / 64),
            quant(cj2 + r.gauss(0, 0.03), 1 / 64), mcu + r.gauss(0, 0.1),
        ]
        vals[8] = vals[6] * vals[7]
        if not self.exc_on:
            # no excitation: ratio near zero, so eng = offset
            vals[2], vals[3] = P_OFF + r.gauss(0, 0.05), P_OFF + r.gauss(0, 0.05)
            vals[4], vals[5] = 0.1 + r.gauss(0, 0.02), 0.1 + r.gauss(0, 0.02)
        return vals

    # ------------------------------------------------------------ run
    def run(self) -> bytes:
        info = ref.enc_info((1, 0, 0), 0xFF, 0x01, BOOT_COUNT, (0x53494C00, 0, 0), "synthetic demo")
        self.send(ref.MSG["INFO"], 0, info, "INFO")
        self.event(0, EV["BOOT"], 0, 0xFF, 0x01)
        self.event(0, EV["MODE"], 0, 0xFF, MODE_BIT)
        config_queue = []
        n_ticks = int(self.seconds * 100)
        for k in range(1, n_ticks + 1):
            t_ms = k * 10
            t = t_ms / 1000.0
            ev = []
            # ------------------------------------------------ scripted host actions
            if t_ms == 300:
                self.event(t_ms, EV["BIT_PASS"], 0, 0xFF, 0.0)
                self.set_mode(t_ms, MODE_MONITOR)
            if t_ms == 1000:  # GET_CONFIG, cmd_seq 0
                self.ack(t_ms, ref.MSG["CMD_GET_CONFIG"], 0)
                config_queue = list(range(14))
            if t_ms == 3000:  # SET_MODE RECORD, cmd_seq 1
                self.ack(t_ms, ref.MSG["CMD_SET_MODE"], 1)
                self.set_mode(t_ms, MODE_RECORD)
            if t_ms == 50000:  # ACK_ALARMS, cmd_seq 2
                self.ack(t_ms, ref.MSG["CMD_ACK_ALARMS"], 2)
                self.event(t_ms, EV["ALARM_ACK"], 0)
                for c in self.channels:
                    c.ack(self.values[c.ch], ev)
            if t_ms == 64000:  # EXC_ENABLE 1, cmd_seq 3
                self.ack(t_ms, ref.MSG["CMD_EXC_ENABLE"], 3)
                self.exc_on = True
            if t_ms == 68000:  # ACK_ALARMS, cmd_seq 4: releases the VEXC warning latch
                self.ack(t_ms, ref.MSG["CMD_ACK_ALARMS"], 4)
                self.event(t_ms, EV["ALARM_ACK"], 0)
                for c in self.channels:
                    c.ack(self.values[c.ch], ev)
            if t_ms == 86000:  # SET_MODE MONITOR, cmd_seq 5
                self.ack(t_ms, ref.MSG["CMD_SET_MODE"], 5)
                self.set_mode(t_ms, MODE_MONITOR)
            for _ in range(4):  # CONFIG paced 4 per tick
                if config_queue:
                    ch = config_queue.pop(0)
                    g, o, cl, chh, wl, wh, hy, st = LIMITS[ch]
                    p = ref.enc_config(ch, 3, CH_NAME[ch], CH_UNIT[ch], f32(g), f32(o), cl, chh, wl, wh,
                                       hy, PERSIST, st)
                    self.send(ref.MSG["CONFIG"], t_ms, p, "CONFIG")
            # ------------------------------------------------ faults
            if t_ms == 58000:
                self.exc_on = False
                self.set_fault(t_ms, 8, True)  # EXC_OC
            if t_ms == 58050:
                for b in (4, 5, 6, 7):
                    self.set_fault(t_ms, b, True)  # AINn_RANGE after 10 samples
            if t_ms == 58100:
                self.set_fault(t_ms, 9, True)  # VEXC_LOW after 100 ms
            if t_ms == 64000:
                self.set_fault(t_ms, 8, False)
            if t_ms == 64050:
                for b in (4, 5, 6, 7):
                    self.set_fault(t_ms, b, False)
            if t_ms == 64100:
                self.set_fault(t_ms, 9, False)
            if t_ms == 52000:
                self.set_fault(t_ms, 2, True)  # TC2_OPEN
            if t_ms == 66000:
                self.set_fault(t_ms, 2, False)
            # ------------------------------------------------ acquisition
            vals = self.physics(t)
            # converters update at their own rates: TC and MCU ADC at 10 Hz
            for ch in (0, 1, 11, 12, 9, 10, 13):
                if k % 10 != 0 and ch in self.held:
                    vals[ch] = self.held[ch]
                else:
                    self.held[ch] = vals[ch]
            valid = 0x3FFF
            if self.faults & (1 << 2):
                valid &= ~(1 << 1)
                vals[1] = self.values[1]  # TC2 holds its last good value
            for b, ch in ((4, 2), (5, 3), (6, 4), (7, 5)):
                if self.faults & (1 << b):
                    valid &= ~(1 << ch)
            if self.mode == MODE_BIT:
                valid = 0
                vals = [NAN] * 14 if k < 10 else vals
            self.values = [f32(v) for v in vals]
            self.valid = valid
            # ------------------------------------------------ alarms
            if self.mode >= MODE_MONITOR:
                for c in self.channels:
                    c.step(self.values[c.ch], bool(valid & (1 << c.ch)), ev)
            caution = warning = 0
            for c in self.channels:
                if c.warn_latched:
                    warning |= 1 << c.ch
                elif c.caution:
                    caution |= 1 << c.ch
            fault_w = any(self.faults & (1 << b) for b in WARNING_FAULTS)
            fault_c = self.faults & ~sum(1 << b for b in WARNING_FAULTS)
            master = 2 if (warning or fault_w) else 1 if (caution or fault_c) else 0
            if self.mode == MODE_RECORD:
                self.log_records += 1
            self.send(ref.MSG["TLM"], t_ms, ref.enc_tlm(self.mode, master, caution, warning, valid,
                                                        self.faults, self.values), "TLM")
            for code, sev, ch, v in ev:
                self.event(t_ms, code, sev, ch, v)
            # ------------------------------------------------ health
            if t_ms % 1000 == 0:
                hp = dict(uptime_s=t_ms // 1000, cpu_load_permille=int(228 + self.rnd.random() * 12),
                          loop_overruns=0, tx_dropped=0, rx_errors=0, log_records=self.log_records,
                          log_fill_permille=self.log_records * 1000 // LOG_CAPACITY, reset_cause=0x01,
                          bit_result=0, fault_sticky=self.sticky,
                          vdda_v=f32(3.301 + self.rnd.gauss(0, 0.0008)), ads_rate_hz=200,
                          tc_rate_hz_x10=100, boot_count=BOOT_COUNT)
                self.send(ref.MSG["HEALTH"], t_ms, ref.enc_health(**hp), "HEALTH")
        return bytes(self.out)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("-o", "--output", default=str(ROOT / "dashboard" / "recordings" / "demo_faults.rems"))
    ap.add_argument("--seconds", type=float, default=90.0)
    ap.add_argument("--seed", type=int, default=20261209)
    a = ap.parse_args()
    sc = Scenario(a.seconds, a.seed)
    data = sc.run()
    pathlib.Path(a.output).write_bytes(data)
    s = sc.stats
    print(f"wrote {len(data)} bytes to {a.output}: " + ", ".join(f"{k} {v}" for k, v in s.items()))
    return 0


if __name__ == "__main__":
    sys.exit(main())
