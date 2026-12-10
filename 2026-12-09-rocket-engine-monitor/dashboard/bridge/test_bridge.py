#!/usr/bin/env python3
"""Unit and integration tests for bridge.py (standard library unittest).

    python3 -m unittest discover -s dashboard/bridge -p 'test_*.py' -v

The framing helpers are cross checked against tools/icd_ref.py and the
golden vectors. Integration tests run the HTTP server on an ephemeral port
with a replay source, a fake SIL process (a test double that ACKs commands)
and a pseudo terminal standing in for the serial port.
"""
from __future__ import annotations

import base64
import http.client
import json
import os
import pathlib
import random
import stat
import struct
import sys
import tempfile
import textwrap
import threading
import time
import unittest

HERE = pathlib.Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(ROOT / "tools"))
import bridge  # noqa: E402
import icd_ref as ref  # noqa: E402

VECTORS = json.loads((ROOT / "docs" / "icd_vectors.json").read_text())["vectors"]
VEC = {v["name"]: v for v in VECTORS}


def ack_frame(seq, cmd, cmd_seq, t=0):
    return ref.frame(ref.MSG["ACK"], seq, t, ref.enc_ack(cmd, 0, cmd_seq))


class FramingHelpers(unittest.TestCase):
    def test_crc_check_value(self):
        self.assertEqual(bridge.crc16(b"123456789"), 0x29B1)
        for _ in range(50):
            d = os.urandom(random.randint(0, 300))
            self.assertEqual(bridge.crc16(d), ref.crc16(d))

    def test_cobs_decode_matches_reference(self):
        rnd = random.Random(5)
        for _ in range(500):
            d = bytes(rnd.choice([0, rnd.randint(1, 255)]) for _ in range(rnd.randint(0, 700)))
            self.assertEqual(bridge.cobs_decode(ref.cobs_encode(d)), d)
        with self.assertRaises(ValueError):
            bridge.cobs_decode(b"\x05\x01")

    def test_unframe_every_golden_vector(self):
        for v in VECTORS:
            wire = bytes.fromhex(v["wire_hex"])
            msg_id, seq, t_ms, payload = bridge.unframe(wire[:-1])
            self.assertEqual((msg_id, seq, t_ms, payload.hex()), (v["msg_id"], v["seq"], v["t_ms"], v["payload_hex"]))

    def test_splitter_chunks_and_garbage(self):
        frames = [bytes.fromhex(v["wire_hex"]) for v in VECTORS]
        stream = b"\x11\x22garbage\x00" + b"".join(frames)
        rnd = random.Random(1)
        for _ in range(20):
            sp = bridge.FrameSplitter()
            got = []
            i = 0
            while i < len(stream):
                n = rnd.randint(1, 50)
                got += sp.feed(stream[i:i + n])
                i += n
            self.assertEqual(len(got), len(frames) + 1)  # leading garbage is one bad frame
            self.assertRaises(ValueError, bridge.unframe, got[0])
            self.assertEqual(got[1:], [f[:-1] for f in frames])

    def test_splitter_overflow_and_resync(self):
        sp = bridge.FrameSplitter()
        good = bytes.fromhex(VEC["ack_ok"]["wire_hex"])
        out = sp.feed(b"\x55" * 2000 + b"\x00" + good)
        self.assertEqual(sp.overflows, 1)
        self.assertEqual(out, [good[:-1]])
        self.assertEqual(sp.feed(b"\x00\x00"), [])

    def test_frame_times_unwrap_and_garbage(self):
        data = (ack_frame(0, 0x80, 0, 10000) + ack_frame(1, 0x80, 0, 20000) + b"\x01\x02\x00"
                + ack_frame(2, 0x80, 0, 50) + b"\x07\x07")
        plan = bridge.frame_times(data)
        self.assertEqual([t for _, t in plan], [10000, 20000, 20000, 20010, 20010])
        self.assertEqual(plan[-1][0], len(data))

    def test_frame_times_u32_wrap_vector(self):
        w = bytes.fromhex(VEC["tlm_warning_tc2_open_nan"]["wire_hex"])  # t_ms 0xFFFFFFF0
        nxt = ack_frame(0, 0x80, 0, 5)
        plan = bridge.frame_times(w + nxt)
        self.assertEqual(plan[1][1] - plan[0][1], 10)

    def test_validate_host_commands(self):
        for name in ("cmd_set_mode_record", "cmd_log_erase", "cmd_set_limits_tc1"):
            body = bytes.fromhex(VEC[name]["wire_hex"])
            self.assertEqual(bridge.validate_host_commands(body), [(VEC[name]["msg_id"], VEC[name]["seq"])])
        both = bytes.fromhex(VEC["cmd_set_mode_record"]["wire_hex"] + VEC["cmd_log_erase"]["wire_hex"])
        self.assertEqual(len(bridge.validate_host_commands(both)), 2)
        bad = [
            b"",
            bytes.fromhex(VEC["cmd_log_erase"]["wire_hex"])[:-1],          # no delimiter
            bytes.fromhex(VEC["tlm_normal"]["wire_hex"]),                   # device message
            bytes.fromhex(VEC["ack_ok"]["wire_hex"]),                       # device message
            ref.frame(0x82, 1, 0, b"\x03\x00"),                             # SET_MODE too long
            ref.frame(0x99, 1, 0, b""),                                     # not an ICD command
            b"\x01\x02\x03\x00",                                            # garbage
        ]
        corrupted = bytearray(bytes.fromhex(VEC["cmd_set_limits_tc1"]["wire_hex"]))
        corrupted[5] ^= 0x01
        bad.append(bytes(corrupted))
        for b in bad:
            with self.assertRaises(ValueError, msg=b.hex()):
                bridge.validate_host_commands(b)

    def test_sse_event_format(self):
        self.assertEqual(bridge.sse_event("data", "QUJD"), b"event: data\ndata: QUJD\n\n")
        self.assertEqual(bridge.sse_event("status", "a\nb"), b"event: status\ndata: a\ndata: b\n\n")

    def test_recording_name(self):
        import datetime as dt
        t = dt.datetime(2026, 12, 9, 21, 35, 2, tzinfo=dt.timezone.utc)
        self.assertEqual(bridge.recording_name(t), "20261209T213502Z.rems")

    def test_recorder_and_hub(self):
        with tempfile.TemporaryDirectory() as d:
            rec = bridge.Recorder(pathlib.Path(d), "x.rems")
            hub = bridge.Hub(rec)
            q = hub.add_client()
            hub.publish(b"\x01\x02\x00")
            hub.publish(b"\x03\x00")
            rec.close()
            self.assertEqual((pathlib.Path(d) / "x.rems").read_bytes(), b"\x01\x02\x00\x03\x00")
            self.assertEqual(q.get_nowait(), ("data", b"\x01\x02\x00"))
            self.assertEqual(hub.rx_bytes, 5)

    def test_slow_client_is_dropped_not_blocking(self):
        hub = bridge.Hub(max_queue=3)
        q = hub.add_client()
        for _ in range(10):
            hub.publish(b"\x01\x00")
        self.assertEqual(hub.clients, [])
        self.assertGreaterEqual(q.qsize(), 1)


# ------------------------------------------------------------ integration
def sse_reader(port, stop_after_bytes=None, timeout=10.0, want=None):
    """Read SSE until enough data bytes or a predicate holds. Returns (data, statuses)."""
    conn = http.client.HTTPConnection("127.0.0.1", port, timeout=timeout)
    conn.request("GET", "/events")
    resp = conn.getresponse()
    assert resp.status == 200
    assert resp.getheader("Content-Type").startswith("text/event-stream")
    data = bytearray()
    statuses = []
    event = None
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        line = resp.fp.readline()
        if not line:
            break
        line = line.decode().rstrip("\n")
        if line.startswith("event: "):
            event = line[7:]
        elif line.startswith("data: "):
            if event == "data":
                data += base64.b64decode(line[6:])
            elif event == "status":
                statuses.append(json.loads(line[6:]))
        if stop_after_bytes is not None and len(data) >= stop_after_bytes:
            break
        if want and want(data, statuses):
            break
    conn.close()
    return bytes(data), statuses


class ServerHarness:
    def __init__(self, argv):
        self.args = bridge.parse_args(argv + ["--port", "0"])
        self.server, self.source, self.hub = bridge.build(self.args)
        self.port = self.server.server_address[1]
        if self.source.kind != "none":
            self.source.start(self.hub)
        self.t = threading.Thread(target=self.server.serve_forever, kwargs=dict(poll_interval=0.05), daemon=True)
        self.t.start()

    def request(self, method, path, body=None, headers=None):
        conn = http.client.HTTPConnection("127.0.0.1", self.port, timeout=5)
        conn.request(method, path, body=body, headers=headers or {})
        r = conn.getresponse()
        out = (r.status, r.read(), r.getheader("Content-Type"))
        conn.close()
        return out

    def close(self):
        self.server.stopping.set()
        self.source.stop()
        self.server.shutdown()
        self.server.server_close()
        if self.hub.recorder:
            self.hub.recorder.close()


class ReplayIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        frames = []
        for i in range(60):
            frames.append(ref.frame(ref.MSG["TLM"], i, 1000 + 10 * i,
                                    ref.enc_tlm(2, 0, 0, 0, 0x3FFF, 0, [float(i)] * 14)))
        self.capture = b"".join(frames)
        self.path = pathlib.Path(self.tmp.name) / "cap.rems"
        self.path.write_bytes(self.capture)
        self.h = ServerHarness(["--replay", str(self.path), "--speed", "4",
                                "--recordings", self.tmp.name])

    def tearDown(self):
        self.h.close()
        self.tmp.cleanup()

    def test_sse_relays_every_byte_paced(self):
        t0 = time.monotonic()
        data, statuses = sse_reader(self.h.port, stop_after_bytes=len(self.capture))
        dt = time.monotonic() - t0
        self.assertEqual(data, self.capture)
        self.assertTrue(statuses and statuses[0]["bridge"] == "rems-bridge")
        self.assertEqual(statuses[0]["source"]["kind"], "replay")
        # 590 ms of device time at 4x is about 0.15 s; it must not be instant dumping.
        self.assertGreater(dt, 0.08)
        self.assertIsNone(statuses[0]["recording"], "replay is not re-recorded by default")

    def test_status_static_and_read_only_commands(self):
        code, body, ctype = self.h.request("GET", "/status")
        self.assertEqual(code, 200)
        self.assertEqual(json.loads(body)["source"]["read_only"], True)
        code, body, ctype = self.h.request("GET", "/index.html")
        self.assertEqual(code, 200)
        self.assertIn(b"REMS", body)
        code, _, ctype = self.h.request("GET", "/js/icd.js")
        self.assertEqual((code, ctype), (200, "text/javascript"))
        cmd = bytes.fromhex(VEC["cmd_set_mode_record"]["wire_hex"])
        code, body, _ = self.h.request("POST", "/cmd", cmd, {"X-REMS-Client": "test"})
        self.assertEqual(code, 409)
        code, body, _ = self.h.request("POST", "/cmd", cmd)
        self.assertEqual(code, 403, "header required")
        code, body, _ = self.h.request("POST", "/cmd", bytes.fromhex(VEC["tlm_normal"]["wire_hex"]),
                                       {"X-REMS-Client": "test"})
        self.assertEqual(code, 400)
        code, _, _ = self.h.request("GET", "/status", headers={"Host": "evil.example:80"})
        self.assertEqual(code, 403, "DNS rebinding guard")
        code, _, _ = self.h.request("GET", "/../../docs/ICD.md")
        self.assertEqual(code, 404)


FAKE_SIL = textwrap.dedent(r'''
    #!PYTHON
    # Test double for rems_sil: streams TLM at 100 Hz and ACKs every command.
    import os, sys, select, struct, time
    sys.path.insert(0, TOOLS)
    import icd_ref as ref
    out = sys.stdout.buffer
    seq = 0
    def send(mid, t, p):
        global seq
        out.write(ref.frame(mid, seq, t, p)); out.flush(); seq += 1
    send(ref.MSG["INFO"], 0, ref.enc_info((1, 0, 0), 0xFF, 1, 1, (0x53494C00, 0, 0), "fake"))
    buf = b""
    t = 0
    fd = sys.stdin.buffer.fileno()
    while t < 20000:
        r, _, _ = select.select([fd], [], [], 0.01)
        if r:
            d = os.read(fd, 4096)
            if not d:
                break
            buf += d
            while b"\x00" in buf:
                f, buf = buf.split(b"\x00", 1)
                mid, s, _, _ = ref.unframe(f)
                send(ref.MSG["ACK"], t, ref.enc_ack(mid, 0, s))
        t += 10
        send(ref.MSG["TLM"], t, ref.enc_tlm(2, 0, 0, 0, 0x3FFF, 0, [1.0] * 14))
''')


class SilIntegration(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        p = pathlib.Path(self.tmp.name) / "fake_sil"
        src = FAKE_SIL.replace("#!PYTHON", "#!" + sys.executable).replace("TOOLS", repr(str(ROOT / "tools")))
        p.write_text(src.lstrip())
        p.chmod(p.stat().st_mode | stat.S_IXUSR)
        self.rec_dir = pathlib.Path(self.tmp.name) / "rec"
        self.h = ServerHarness(["--sil", str(p), "--recordings", str(self.rec_dir)])

    def tearDown(self):
        self.h.close()
        self.tmp.cleanup()

    def test_command_round_trip_and_recording(self):
        # The SIL is spawned with the documented arguments.
        self.assertEqual(self.h.source.argv[1:], ["--realtime", "--profile", "faults"])
        result = {}

        def want(data, statuses):
            for f in bridge.FrameSplitter().feed(data):
                try:
                    mid, _, _, p = bridge.unframe(f)
                except ValueError:
                    continue
                if mid == 0x7F:
                    result["ack"] = struct.unpack("<BBH", p)
                    return True
            return False

        reader = threading.Thread(target=lambda: result.update(sse=sse_reader(self.h.port, want=want)))
        reader.start()
        time.sleep(0.3)
        cmd = ref.frame(ref.MSG["CMD_PING"], 321, 0, b"")
        code, body, _ = self.h.request("POST", "/cmd", cmd, {"X-REMS-Client": "test"})
        self.assertEqual(code, 202, body)
        reader.join(10)
        self.assertEqual(result.get("ack"), (0x80, 0, 321))
        time.sleep(0.6)
        st = json.loads(self.h.request("GET", "/status")[1])
        self.assertEqual(st["source"]["kind"], "sil")
        self.assertTrue(st["recording"].endswith(".rems"))
        self.assertEqual(st["commands"], 1)
        rec = self.rec_dir / st["recording"]
        self.h.hub.recorder.f.flush()
        recorded = rec.read_bytes()
        self.assertGreater(len(recorded), 100)
        frames = bridge.FrameSplitter().feed(recorded)
        self.assertEqual(bridge.unframe(frames[0])[0], 0x01, "first recorded frame is INFO")


@unittest.skipUnless(hasattr(os, "openpty"), "needs a pseudo terminal")
class SerialIntegration(unittest.TestCase):
    def test_pty_as_serial_port(self):
        master, slave = os.openpty()
        name = os.ttyname(slave)
        hub = bridge.Hub()
        q = hub.add_client()
        src = bridge.SerialSource(name)
        src.start(hub)
        try:
            deadline = time.monotonic() + 3
            while src.fd is None and time.monotonic() < deadline:
                time.sleep(0.02)
            self.assertIsNotNone(src.fd, hub.status_msg)
            frame = bytes.fromhex(VEC["tlm_normal"]["wire_hex"])
            os.write(master, frame)
            got = b""
            while len(got) < len(frame) and time.monotonic() < deadline:
                try:
                    got += q.get(timeout=0.5)[1]
                except Exception:
                    pass
            self.assertEqual(got, frame, "raw mode: bytes pass unmodified, 0x00 included")
            cmd = bytes.fromhex(VEC["cmd_log_erase"]["wire_hex"])
            src.write(cmd)
            back = b""
            while len(back) < len(cmd) and time.monotonic() < deadline:
                back += os.read(master, 100)
            self.assertEqual(back, cmd)
        finally:
            src.stop()
            src.thread.join(2)
            os.close(master)
            os.close(slave)


if __name__ == "__main__":
    unittest.main()
