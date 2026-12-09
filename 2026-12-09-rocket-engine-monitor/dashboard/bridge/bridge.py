#!/usr/bin/env python3
"""REMS local bridge: serves the dashboard and relays the device byte stream.

Python 3 standard library only. Binds to 127.0.0.1 by default.

Sources (choose one, or none to only serve the dashboard files):
  --sil PATH      spawn "PATH --realtime --profile faults" and relay its
                  stdout; host commands go to its stdin
  --serial DEV    serial port, termios raw 8N1 at 921600 baud (USB CDC or
                  the USART2 fallback); reconnects if the device goes away
  --replay FILE   replay a .rems capture, paced by the packet t_ms;
                  read only (commands are refused)

HTTP endpoints:
  GET  /          the dashboard (static files of the dashboard folder)
  GET  /status    JSON status of the bridge and its source
  GET  /events    Server Sent Events: "status" (JSON) and "data" (base64
                  chunk of raw device bytes, unmodified)
  POST /cmd       body: one or more framed host commands (COBS + 0x00).
                  Each frame is checked (COBS, CRC, ICD host command id,
                  payload length) before it is written to the source.
                  The request must carry the header "X-REMS-Client", which
                  a cross site page cannot send without a CORS preflight.

Every byte received from a live source is appended to
recordings/<UTC timestamp>.rems (the same raw format the replay reads).

Examples:
  python3 dashboard/bridge/bridge.py --sil firmware/build/rems_sil
  python3 dashboard/bridge/bridge.py --serial /dev/ttyACM0
  python3 dashboard/bridge/bridge.py --replay dashboard/recordings/demo_faults.rems --loop
then open http://127.0.0.1:8765/
"""
from __future__ import annotations

import argparse
import base64
import datetime as _dt
import json
import os
import pathlib
import queue
import select
import struct
import subprocess
import sys
import threading
import time
import urllib.parse
from http import HTTPStatus
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

VERSION = 1
DASHBOARD_DIR = pathlib.Path(__file__).resolve().parents[1]
HDR_LEN, CRC_LEN, MAX_PAYLOAD = 8, 2, 256
MAX_PACKET = HDR_LEN + MAX_PAYLOAD + CRC_LEN
MAX_COBS = MAX_PACKET + (MAX_PACKET + 253) // 254 + 1
# Host to device commands of rems_icd.h and their payload lengths.
HOST_CMD_LEN = {0x80: 0, 0x81: 0, 0x82: 1, 0x83: 0, 0x84: 17, 0x85: 9, 0x86: 0, 0x87: 8,
                0x88: 4, 0x89: 1, 0x8A: 0, 0x8B: 0}
DEFAULT_BAUD = 921600


# --------------------------------------------------------------- framing
def crc16(data: bytes) -> int:
    """CRC-16/CCITT-FALSE (poly 0x1021, init 0xFFFF)."""
    crc = 0xFFFF
    for b in data:
        crc ^= b << 8
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1021) & 0xFFFF if crc & 0x8000 else (crc << 1) & 0xFFFF
    return crc


def cobs_decode(data: bytes) -> bytes:
    out = bytearray()
    i = 0
    n = len(data)
    while i < n:
        code = data[i]
        if code == 0:
            raise ValueError("zero byte inside COBS frame")
        i += 1
        end = i + code - 1
        if end > n:
            raise ValueError("COBS overrun")
        out += data[i:end]
        i = end
        if code < 0xFF and i < n:
            out.append(0)
    return bytes(out)


def unframe(frame: bytes) -> tuple[int, int, int, bytes]:
    """One frame without its 0x00. Returns (msg_id, seq, t_ms, payload)."""
    pkt = cobs_decode(frame)
    if len(pkt) < HDR_LEN + CRC_LEN or len(pkt) > MAX_PACKET:
        raise ValueError("bad packet length")
    if crc16(pkt[:-2]) != struct.unpack("<H", pkt[-2:])[0]:
        raise ValueError("bad CRC")
    msg_id, _flags, seq, t_ms = struct.unpack("<BBHI", pkt[:HDR_LEN])
    return msg_id, seq, t_ms, pkt[HDR_LEN:-CRC_LEN]


class FrameSplitter:
    """Incremental 0x00 splitter. feed() returns complete frames (without the
    delimiter, never empty). Runs longer than MAX_COBS are dropped and
    counted; the splitter resynchronises on the next 0x00."""

    def __init__(self, max_len: int = MAX_COBS):
        self.max_len = max_len
        self.buf = bytearray()
        self.dropping = False
        self.overflows = 0

    def feed(self, data: bytes) -> list[bytes]:
        out = []
        start = 0
        while True:
            z = data.find(b"\x00", start)
            part = data[start:] if z < 0 else data[start:z]
            if not self.dropping:
                self.buf += part
                if len(self.buf) > self.max_len:
                    self.buf.clear()
                    self.dropping = True
                    self.overflows += 1
            if z < 0:
                break
            if not self.dropping and self.buf:
                out.append(bytes(self.buf))
            self.buf.clear()
            self.dropping = False
            start = z + 1
        return out


def frame_times(data: bytes) -> list[tuple[int, int]]:
    """Split a capture into (end_offset, t_ms_unwrapped) per frame, end_offset
    exclusive and including the delimiter. Undecodable frames keep the time of
    the previous frame so they are still replayed in order. A step back of
    more than 5 s (reboot or u32 wrap) is unwrapped so time never decreases."""
    out = []
    last_raw = None
    offset = 0
    last_t = 0
    start = 0
    n = len(data)
    while start < n:
        z = data.find(b"\x00", start)
        end = n if z < 0 else z + 1
        body = data[start:end - 1] if z >= 0 else data[start:end]
        t = last_t
        if body and z >= 0:
            try:
                _, _, t_ms, _ = unframe(body)
                if last_raw is not None and t_ms + 5000 < last_raw:
                    offset += last_raw - t_ms + 10
                last_raw = t_ms
                t = max(last_t, t_ms + offset)
            except ValueError:
                pass
        out.append((end, t))
        last_t = t
        start = end
    return out


def validate_host_commands(body: bytes) -> list[tuple[int, int]]:
    """Accept only well formed ICD host commands. Returns [(cmd_id, seq)].
    Raises ValueError with a reason otherwise."""
    if not body:
        raise ValueError("empty body")
    if body[-1] != 0:
        raise ValueError("body must end with the 0x00 delimiter")
    if len(body) > 16 * (MAX_COBS + 1):
        raise ValueError("too many bytes")
    cmds = []
    for frame in body[:-1].split(b"\x00"):
        if not frame:
            continue
        msg_id, seq, _t, payload = unframe(frame)
        if msg_id not in HOST_CMD_LEN:
            raise ValueError(f"0x{msg_id:02X} is not an ICD host command")
        if len(payload) != HOST_CMD_LEN[msg_id]:
            raise ValueError(f"bad payload length {len(payload)} for 0x{msg_id:02X}")
        cmds.append((msg_id, seq))
    if not cmds:
        raise ValueError("no frame in body")
    return cmds


def sse_event(event: str, data: str) -> bytes:
    lines = "".join(f"data: {ln}\n" for ln in data.split("\n"))
    return f"event: {event}\n{lines}\n".encode("utf-8")


def recording_name(now: _dt.datetime | None = None) -> str:
    now = now or _dt.datetime.now(_dt.timezone.utc)
    return now.strftime("%Y%m%dT%H%M%SZ") + ".rems"


# ------------------------------------------------------------ fan out hub
class Hub:
    """Distributes device bytes to every SSE client and to the recorder."""

    def __init__(self, recorder: "Recorder | None" = None, max_queue: int = 4000):
        self.lock = threading.Lock()
        self.clients: list[queue.Queue] = []
        self.recorder = recorder
        self.max_queue = max_queue
        self.rx_bytes = 0
        self.tx_bytes = 0
        self.commands = 0
        self.client_seen = threading.Event()
        self.status_msg = "idle"
        self.running = False

    def add_client(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(self.max_queue)
        with self.lock:
            self.clients.append(q)
        self.client_seen.set()
        return q

    def remove_client(self, q: queue.Queue) -> None:
        with self.lock:
            if q in self.clients:
                self.clients.remove(q)

    def publish(self, data: bytes) -> None:
        if not data:
            return
        self.rx_bytes += len(data)
        if self.recorder:
            self.recorder.write(data)
        with self.lock:
            clients = list(self.clients)
        for q in clients:
            try:
                q.put_nowait(("data", data))
            except queue.Full:  # slow client: drop it rather than stall the link
                self.remove_client(q)
                try:
                    q.put_nowait(("close", b""))
                except queue.Full:
                    pass

    def notify(self, message: str, running: bool | None = None) -> None:
        self.status_msg = message
        if running is not None:
            self.running = running
        with self.lock:
            clients = list(self.clients)
        for q in clients:
            try:
                q.put_nowait(("status", b""))
            except queue.Full:
                pass


class Recorder:
    """Appends raw received bytes to recordings/<timestamp>.rems."""

    def __init__(self, directory: pathlib.Path, name: str | None = None):
        directory.mkdir(parents=True, exist_ok=True)
        self.path = directory / (name or recording_name())
        self.f = open(self.path, "ab")
        self.lock = threading.Lock()
        self.bytes = 0
        self._last_flush = time.monotonic()

    def write(self, data: bytes) -> None:
        with self.lock:
            self.f.write(data)
            self.bytes += len(data)
            now = time.monotonic()
            if now - self._last_flush > 0.5:
                self.f.flush()
                self._last_flush = now

    def close(self) -> None:
        with self.lock:
            self.f.close()


# ---------------------------------------------------------------- sources
class Source:
    kind = "none"
    read_only = True

    def __init__(self):
        self.hub: Hub | None = None
        self.stop_evt = threading.Event()
        self.thread: threading.Thread | None = None
        self.detail = ""

    def start(self, hub: Hub) -> None:
        self.hub = hub
        self.thread = threading.Thread(target=self._run, name=f"src-{self.kind}", daemon=True)
        self.thread.start()

    def _run(self) -> None:  # pragma: no cover - overridden
        pass

    def write(self, data: bytes) -> None:
        raise PermissionError(f"{self.kind} source is read only")

    def stop(self) -> None:
        self.stop_evt.set()

    def info(self) -> dict:
        return dict(kind=self.kind, detail=self.detail, read_only=self.read_only)


class SilSource(Source):
    kind = "sil"
    read_only = False

    def __init__(self, path: str, args: list[str]):
        super().__init__()
        self.argv = [path] + args
        self.detail = " ".join(self.argv)
        self.proc: subprocess.Popen | None = None
        self.wlock = threading.Lock()

    def _run(self) -> None:
        try:
            self.proc = subprocess.Popen(self.argv, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                         bufsize=0)
        except OSError as e:
            self.hub.notify(f"cannot start SIL: {e}", running=False)
            return
        self.hub.notify("SIL running", running=True)
        fd = self.proc.stdout.fileno()
        while not self.stop_evt.is_set():
            try:
                data = os.read(fd, 65536)
            except OSError:
                break
            if not data:
                break
            self.hub.publish(data)
        code = self.proc.poll()
        self.hub.notify(f"SIL stopped (exit {code})", running=False)

    def write(self, data: bytes) -> None:
        if not self.proc or self.proc.poll() is not None:
            raise ConnectionError("SIL is not running")
        with self.wlock:
            self.proc.stdin.write(data)
            self.proc.stdin.flush()
        self.hub.tx_bytes += len(data)

    def stop(self) -> None:
        super().stop()
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(2)
            except subprocess.TimeoutExpired:
                self.proc.kill()
                self.proc.wait(2)
        if self.thread and self.thread is not threading.current_thread():
            self.thread.join(2)
        if self.proc:
            for f in (self.proc.stdin, self.proc.stdout):
                try:
                    f.close()
                except OSError:
                    pass


def configure_serial(fd: int, baud: int = DEFAULT_BAUD) -> None:
    """termios raw mode, 8N1, no flow control, VMIN 0 VTIME 0."""
    import termios
    iflag, oflag, cflag, lflag, _isp, _osp, cc = termios.tcgetattr(fd)
    iflag &= ~(termios.IGNBRK | termios.BRKINT | termios.PARMRK | termios.ISTRIP | termios.INLCR
               | termios.IGNCR | termios.ICRNL | termios.IXON | termios.IXOFF | termios.IXANY)
    oflag &= ~termios.OPOST
    lflag &= ~(termios.ECHO | termios.ECHONL | termios.ICANON | termios.ISIG | termios.IEXTEN)
    cflag &= ~(termios.CSIZE | termios.PARENB | termios.CSTOPB | getattr(termios, "CRTSCTS", 0))
    cflag |= termios.CS8 | termios.CREAD | termios.CLOCAL
    speed = getattr(termios, f"B{baud}", None)
    if speed is None:
        raise ValueError(f"baud rate {baud} not supported by termios here")
    cc = list(cc)
    cc[termios.VMIN] = 0
    cc[termios.VTIME] = 0
    termios.tcsetattr(fd, termios.TCSANOW, [iflag, oflag, cflag, lflag, speed, speed, cc])
    termios.tcflush(fd, termios.TCIOFLUSH)


class SerialSource(Source):
    kind = "serial"
    read_only = False

    def __init__(self, device: str, baud: int = DEFAULT_BAUD):
        super().__init__()
        self.device = device
        self.baud = baud
        self.detail = f"{device} {baud} 8N1"
        self.fd: int | None = None
        self.wlock = threading.Lock()

    def _open(self) -> None:
        fd = os.open(self.device, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
        try:
            configure_serial(fd, self.baud)
        except Exception:
            os.close(fd)
            raise
        self.fd = fd

    def _close(self) -> None:
        if self.fd is not None:
            try:
                os.close(self.fd)
            except OSError:
                pass
            self.fd = None

    def _run(self) -> None:
        while not self.stop_evt.is_set():
            if self.fd is None:
                try:
                    self._open()
                    self.hub.notify(f"serial open {self.detail}", running=True)
                except (OSError, ValueError) as e:
                    self.hub.notify(f"serial unavailable: {e}", running=False)
                    self.stop_evt.wait(1.0)
                    continue
            try:
                r, _, _ = select.select([self.fd], [], [], 0.2)
                if not r:
                    continue
                data = os.read(self.fd, 65536)
                if not data:  # hang up
                    raise OSError("device closed")
                self.hub.publish(data)
            except OSError as e:
                self._close()
                self.hub.notify(f"serial lost: {e}", running=False)
                self.stop_evt.wait(1.0)
        self._close()

    def write(self, data: bytes) -> None:
        if self.fd is None:
            raise ConnectionError("serial port not open")
        with self.wlock:
            view = memoryview(data)
            deadline = time.monotonic() + 1.0
            while view:
                try:
                    n = os.write(self.fd, view)
                    view = view[n:]
                except BlockingIOError:
                    if time.monotonic() > deadline:
                        raise ConnectionError("serial write timeout")
                    select.select([], [self.fd], [], 0.05)
        self.hub.tx_bytes += len(data)


class ReplaySource(Source):
    kind = "replay"
    read_only = True

    def __init__(self, path: str, speed: float = 1.0, loop: bool = False, wait_for_client: bool = True):
        super().__init__()
        self.path = pathlib.Path(path)
        self.data = self.path.read_bytes()
        self.speed = max(0.01, float(speed))
        self.loop = loop
        self.wait_for_client = wait_for_client
        self.detail = f"{self.path.name} at {self.speed:g}x" + (" loop" if loop else "")
        self.position = 0

    def _run(self) -> None:
        plan = frame_times(self.data)
        if self.wait_for_client:
            self.hub.notify("replay waiting for a client", running=False)
            while not self.hub.client_seen.wait(0.2):
                if self.stop_evt.is_set():
                    return
        while not self.stop_evt.is_set():
            self.hub.notify(f"replaying {self.path.name}", running=True)
            self._play(plan)
            if not self.loop:
                break
        self.hub.notify("replay finished", running=False)

    def _play(self, plan: list[tuple[int, int]]) -> None:
        if not plan:
            return
        t0_dev = plan[0][1]
        t0 = time.monotonic()
        start = 0
        i = 0
        n = len(plan)
        while i < n and not self.stop_evt.is_set():
            now = time.monotonic()
            due_dev = t0_dev + (now - t0) * 1000.0 * self.speed
            j = i
            while j < n and plan[j][1] <= due_dev:
                j += 1
            if j > i:
                end = plan[j - 1][0]
                self.hub.publish(self.data[start:end])
                start = end
                self.position = end
                i = j
                continue
            wait = (plan[i][1] - due_dev) / 1000.0 / self.speed
            self.stop_evt.wait(min(max(wait, 0.001), 0.05))


# ------------------------------------------------------------------- HTTP
class BridgeServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = True

    def __init__(self, addr, source: Source, hub: Hub, root: pathlib.Path, verbose: bool = False):
        self.source = source
        self.hub = hub
        self.root = root
        self.verbose = verbose
        self.started = time.time()
        self.stopping = threading.Event()
        super().__init__(addr, Handler)

    def status(self) -> dict:
        rec = self.hub.recorder
        return dict(bridge="rems-bridge", version=VERSION, source=self.source.info(),
                    running=self.hub.running, message=self.hub.status_msg,
                    rx_bytes=self.hub.rx_bytes, tx_bytes=self.hub.tx_bytes,
                    commands=self.hub.commands, clients=len(self.hub.clients),
                    recording=(rec.path.name if rec else None),
                    uptime_s=round(time.time() - self.started, 1))


class Handler(SimpleHTTPRequestHandler):
    server: BridgeServer
    extensions_map = {**SimpleHTTPRequestHandler.extensions_map, ".js": "text/javascript",
                      ".mjs": "text/javascript", ".rems": "application/octet-stream",
                      ".css": "text/css", ".json": "application/json"}

    def __init__(self, *a, **k):
        super().__init__(*a, directory=str(a[2].root), **k)

    def log_message(self, fmt, *args):  # quiet unless verbose
        if self.server.verbose:
            sys.stderr.write("[bridge] " + (fmt % args) + "\n")

    def _host_ok(self) -> bool:
        # DNS rebinding guard: only answer requests addressed to a local name.
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]").lower()
        return host in ("127.0.0.1", "localhost", "::1", "") or host == self.server.server_address[0]

    def _json(self, code: int, obj: dict) -> None:
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def end_headers(self):
        self.send_header("X-Content-Type-Options", "nosniff")
        super().end_headers()

    def do_GET(self):
        if not self._host_ok():
            return self._json(HTTPStatus.FORBIDDEN, dict(ok=False, error="bad Host header"))
        path = urllib.parse.urlsplit(self.path).path
        if path == "/status":
            return self._json(200, self.server.status())
        if path == "/events":
            return self._sse()
        return super().do_GET()

    def do_POST(self):
        path = urllib.parse.urlsplit(self.path).path
        if path != "/cmd":
            return self._json(HTTPStatus.NOT_FOUND, dict(ok=False, error="not found"))
        if not self._host_ok() or not self.headers.get("X-REMS-Client"):
            return self._json(HTTPStatus.FORBIDDEN, dict(ok=False, error="missing X-REMS-Client header"))
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > 16 * (MAX_COBS + 1):
            return self._json(HTTPStatus.BAD_REQUEST, dict(ok=False, error="bad length"))
        body = self.rfile.read(n)
        try:
            cmds = validate_host_commands(body)
        except ValueError as e:
            return self._json(HTTPStatus.BAD_REQUEST, dict(ok=False, error=str(e)))
        src = self.server.source
        if src.read_only:
            return self._json(HTTPStatus.CONFLICT, dict(ok=False, error=f"{src.kind} source is read only"))
        try:
            src.write(body)
        except (ConnectionError, OSError) as e:
            return self._json(HTTPStatus.SERVICE_UNAVAILABLE, dict(ok=False, error=str(e)))
        self.server.hub.commands += len(cmds)
        return self._json(HTTPStatus.ACCEPTED, dict(ok=True, frames=len(cmds), bytes=len(body)))

    def _sse(self):
        hub = self.server.hub
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Connection", "close")
        self.end_headers()
        q = hub.add_client()
        try:
            self.wfile.write(b"retry: 2000\n\n")
            self.wfile.write(sse_event("status", json.dumps(self.server.status())))
            self.wfile.flush()
            last_status = time.monotonic()
            while not self.server.stopping.is_set():
                try:
                    kind, data = q.get(timeout=1.0)
                except queue.Empty:
                    kind, data = "idle", b""
                if kind == "close":
                    break
                chunks = []
                status = kind == "status"
                if kind == "data":
                    chunks.append(data)
                    size = len(data)
                    while size < 65536:  # coalesce what is already queued
                        try:
                            k2, d2 = q.get_nowait()
                        except queue.Empty:
                            break
                        if k2 == "data":
                            chunks.append(d2)
                            size += len(d2)
                        elif k2 == "status":
                            status = True
                        else:
                            break
                out = b""
                if chunks:
                    out += sse_event("data", base64.b64encode(b"".join(chunks)).decode("ascii"))
                now = time.monotonic()
                if status or now - last_status > 2.0:
                    out += sse_event("status", json.dumps(self.server.status()))
                    last_status = now
                if out:
                    self.wfile.write(out)
                    self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, TimeoutError, OSError):
            pass
        finally:
            hub.remove_client(q)


def build(args: argparse.Namespace) -> tuple[BridgeServer, Source, Hub]:
    if args.sil:
        source: Source = SilSource(args.sil, ["--realtime", "--profile", args.profile] + (args.sil_arg or []))
    elif args.serial:
        source = SerialSource(args.serial, args.baud)
    elif args.replay:
        source = ReplaySource(args.replay, args.speed, args.loop)
    else:
        source = Source()
        source.detail = "no source, files only"
    record = args.record if args.record is not None else source.kind in ("sil", "serial")
    recorder = Recorder(pathlib.Path(args.recordings)) if record and source.kind != "none" else None
    hub = Hub(recorder)
    server = BridgeServer((args.host, args.port), source, hub, pathlib.Path(args.root), args.verbose)
    return server, source, hub


def parse_args(argv=None) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description="REMS local bridge (monitoring only)")
    g = ap.add_mutually_exclusive_group()
    g.add_argument("--sil", metavar="PATH", help="path to the rems_sil executable")
    g.add_argument("--serial", metavar="DEV", help="serial device, e.g. /dev/ttyACM0")
    g.add_argument("--replay", metavar="FILE", help=".rems capture to replay")
    ap.add_argument("--profile", default="faults", help="SIL profile (default: faults)")
    ap.add_argument("--sil-arg", action="append", help="extra argument for the SIL (repeatable)")
    ap.add_argument("--baud", type=int, default=DEFAULT_BAUD)
    ap.add_argument("--speed", type=float, default=1.0, help="replay speed factor")
    ap.add_argument("--loop", action="store_true", help="loop the replay")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=8765)
    ap.add_argument("--root", default=str(DASHBOARD_DIR), help="folder served over HTTP")
    ap.add_argument("--recordings", default=str(DASHBOARD_DIR / "recordings"))
    rec = ap.add_mutually_exclusive_group()
    rec.add_argument("--record", dest="record", action="store_true", default=None,
                     help="record received bytes (default for --sil and --serial)")
    rec.add_argument("--no-record", dest="record", action="store_false")
    ap.add_argument("--verbose", action="store_true")
    return ap.parse_args(argv)


def main(argv=None) -> int:
    args = parse_args(argv)
    server, source, hub = build(args)
    source.start(hub) if source.kind != "none" else None
    host, port = server.server_address[:2]
    print(f"REMS bridge on http://{host}:{port}/  source: {source.kind} {source.detail}", flush=True)
    if hub.recorder:
        print(f"recording to {hub.recorder.path}", flush=True)
    try:
        server.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        pass
    finally:
        server.stopping.set()
        source.stop()
        server.server_close()
        if hub.recorder:
            hub.recorder.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
