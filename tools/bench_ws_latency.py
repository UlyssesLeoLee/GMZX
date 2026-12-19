#!/usr/bin/env python3
"""WBS-06: authoritative WebSocket gateway latency/capacity benchmark.

Connects to an already running echo-front-server; it never starts a server.
Pure Python standard library only.  The measured command is an authoritative
``scan`` with a monotonically increasing ``seq``; the server acknowledges it
with an ``echoes`` frame carrying the same ``seq``.  RTT is measured from the
last byte sent to the receipt of that acknowledgement.

See docs/latency_benchmark.md for scope and limitations.  A localhost result is
NOT evidence of public/WAN compliance, and the sample size is limited.
"""
from __future__ import annotations

import argparse
import base64
import hashlib
import json
import math
import os
import socket
import struct
import sys
import threading
import time
import urllib.request
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Sequence, Tuple

DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 34011
DEFAULT_CLIENTS = 6
DEFAULT_REQUESTS = 20
DEFAULT_TIMEOUT = 5.0
P95_LIMIT_MS = 180.0
TEAM_SIZE = 6
WS_GUID = "258EAFA5-E914-47DA-95CA-C5AB0DC85B11"
CAVEAT = (
    "localhost loopback benchmark only: not proof of public-network/WAN "
    "compliance; sample size is limited"
)


def percentile(values: Sequence[float], q: float) -> float:
    """Nearest-rank percentile: rank = max(1, ceil(q * N)) on sorted values."""
    ordered = sorted(float(value) for value in values)
    if not ordered:
        raise ValueError("percentile() requires at least one sample")
    if not math.isfinite(q) or not 0.0 < q <= 1.0:
        raise ValueError("quantile must be in (0, 1]")
    rank = max(1, math.ceil(q * len(ordered)))
    return ordered[rank - 1]


def validate_bench_params(
    host: Any,
    port: Any,
    clients: Any,
    requests: Any,
    timeout: Any,
) -> Dict[str, Any]:
    """Pure validation shared by the CLI and unit tests."""
    if not isinstance(host, str) or not host.strip():
        raise ValueError("--host 必须是非空字符串")
    if isinstance(port, bool) or not isinstance(port, int) or not 1 <= port <= 65535:
        raise ValueError("--port 必须是 1..65535 的整数")
    if isinstance(clients, bool) or not isinstance(clients, int) or not 1 <= clients <= 512:
        raise ValueError("--clients 必须是 1..512 的整数")
    # A full-team quick room needs six human seats; one client uses a practice
    # room with five server-controlled AI seats.  Other sizes cannot start.
    if clients != 1 and clients % TEAM_SIZE != 0:
        raise ValueError("--clients 必须是 1 或 6 的倍数（快速房间为 3v3）")
    if isinstance(requests, bool) or not isinstance(requests, int) or not 1 <= requests <= 10000:
        raise ValueError("--requests 必须是 1..10000 的整数")
    if (
        isinstance(timeout, bool)
        or not isinstance(timeout, (int, float))
        or not math.isfinite(float(timeout))
        or float(timeout) <= 0
    ):
        raise ValueError("--timeout 必须是正数（秒）")
    return {
        "host": host.strip(),
        "port": port,
        "clients": clients,
        "requests": requests,
        "timeout": float(timeout),
    }


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--port", type=int, default=DEFAULT_PORT, help="已运行服务的端口")
    parser.add_argument("--clients", type=int, default=DEFAULT_CLIENTS, help="并发权威客户端数（默认 6）")
    parser.add_argument("--requests", type=int, default=DEFAULT_REQUESTS, help="每客户端 scan 请求数")
    parser.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="单次等待/握手超时（秒）")
    parser.add_argument("--host", default=DEFAULT_HOST, help="服务主机（默认 127.0.0.1）")
    return parser


def parse_args(argv: Optional[Sequence[str]] = None) -> Dict[str, Any]:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return validate_bench_params(args.host, args.port, args.clients, args.requests, args.timeout)
    except ValueError as exc:
        parser.error(str(exc))
    raise AssertionError("unreachable")


def build_client_text_frame(payload: bytes, mask: bytes) -> bytes:
    """Build a masked WebSocket text frame (server must receive masked frames)."""
    if len(mask) != 4:
        raise ValueError("mask must be exactly 4 bytes")
    header = bytearray([0x81])
    length = len(payload)
    if length < 126:
        header.append(0x80 | length)
    elif length <= 0xFFFF:
        header.append(0x80 | 126)
        header.extend(struct.pack("!H", length))
    else:
        header.append(0x80 | 127)
        header.extend(struct.pack("!Q", length))
    header.extend(mask)
    return bytes(header) + bytes(byte ^ mask[i % 4] for i, byte in enumerate(payload))


class WebSocketClient:
    """Minimal RFC 6455 client: handshake, masked text send, text message recv."""

    def __init__(self, host: str, port: int, timeout: float) -> None:
        self.host = host
        self.port = port
        self.timeout = timeout
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        self.buffer = bytearray()
        self.fragments: List[bytes] = []
        self._handshake()

    def _read_exact(self, size: int, deadline: float) -> bytes:
        while len(self.buffer) < size:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError("WebSocket read timed out")
            self.sock.settimeout(remaining)
            try:
                chunk = self.sock.recv(65536)
            except socket.timeout as exc:
                raise TimeoutError("WebSocket read timed out") from exc
            if not chunk:
                raise ConnectionError("server closed the socket")
            self.buffer.extend(chunk)
        data = bytes(self.buffer[:size])
        del self.buffer[:size]
        return data

    def _handshake(self) -> None:
        key = base64.b64encode(os.urandom(16)).decode("ascii")
        authority = self.host if ":" not in self.host else "[%s]" % self.host
        request = (
            "GET /ws HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\n"
            "Connection: Upgrade\r\nSec-WebSocket-Version: 13\r\n"
            "Sec-WebSocket-Key: %s\r\n\r\n" % (authority, self.port, key)
        )
        self.sock.sendall(request.encode("ascii"))
        deadline = time.monotonic() + self.timeout
        raw = bytearray()
        while b"\r\n\r\n" not in raw:
            raw.extend(self._read_exact(1, deadline))
        head, _, tail = bytes(raw).partition(b"\r\n\r\n")
        self.buffer.extend(tail)
        lines = head.decode("latin-1").split("\r\n")
        if not lines or " 101 " not in lines[0]:
            raise ConnectionError("WebSocket handshake failed: " + (lines[0] if lines else "empty"))
        headers: Dict[str, str] = {}
        for line in lines[1:]:
            name, sep, value = line.partition(":")
            if sep:
                headers[name.strip().lower()] = value.strip()
        expected = base64.b64encode(
            hashlib.sha1((key + WS_GUID).encode("ascii")).digest()
        ).decode("ascii")
        if headers.get("sec-websocket-accept") != expected:
            raise ConnectionError("WebSocket accept header mismatch")

    def _send_control(self, opcode: int, payload: bytes) -> None:
        if len(payload) >= 126:
            return
        mask = os.urandom(4)
        frame = bytes([0x80 | opcode, 0x80 | len(payload)]) + mask
        frame += bytes(byte ^ mask[i % 4] for i, byte in enumerate(payload))
        self.sock.sendall(frame)

    def send_json(self, payload: Dict[str, Any]) -> float:
        data = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        self.sock.sendall(build_client_text_frame(data, os.urandom(4)))
        return time.monotonic()

    def _recv_frame(self, deadline: float) -> Tuple[bool, int, bytes]:
        first, second = self._read_exact(2, deadline)
        fin = bool(first & 0x80)
        opcode = first & 0x0F
        masked = bool(second & 0x80)
        length = second & 0x7F
        if length == 126:
            length = struct.unpack("!H", self._read_exact(2, deadline))[0]
        elif length == 127:
            length = struct.unpack("!Q", self._read_exact(8, deadline))[0]
        mask = self._read_exact(4, deadline) if masked else None
        body = self._read_exact(length, deadline)
        if mask is not None:
            body = bytes(byte ^ mask[i % 4] for i, byte in enumerate(body))
        return fin, opcode, body

    def recv_json(self, deadline: float) -> Dict[str, Any]:
        """Read one JSON text message, skipping pings, pongs and binary frames."""
        while True:
            fin, opcode, body = self._recv_frame(deadline)
            if opcode == 8:
                raise ConnectionError("server sent WebSocket close frame")
            if opcode == 9:
                self._send_control(10, body)
                continue
            if opcode == 10:
                continue
            if opcode == 1:
                if not fin:
                    self.fragments = [body]
                    continue
                text = body.decode("utf-8", "replace")
            elif opcode == 0 and self.fragments:
                self.fragments.append(body)
                if not fin:
                    continue
                text = b"".join(self.fragments).decode("utf-8", "replace")
                self.fragments = []
            else:
                continue
            try:
                packet = json.loads(text)
            except ValueError:
                continue
            if isinstance(packet, dict):
                return packet

    def until(
        self,
        packet_type: str,
        condition: Optional[Callable[[Dict[str, Any]], bool]] = None,
        deadline: Optional[float] = None,
    ) -> Dict[str, Any]:
        end = time.monotonic() + self.timeout if deadline is None else deadline
        while True:
            packet = self.recv_json(end)
            if packet.get("type") == "error":
                raise RuntimeError(str(packet.get("message", "server error")))
            if packet.get("type") == packet_type and (condition is None or condition(packet)):
                return packet

    def close(self) -> None:
        try:
            self.sock.sendall(bytes([0x88, 0x80, 0, 0, 0, 0]))
        except OSError:
            pass
        try:
            self.sock.close()
        except OSError:
            pass


def check_health(params: Dict[str, Any]) -> None:
    authority = params["host"] if ":" not in params["host"] else "[%s]" % params["host"]
    url = "http://%s:%d/health" % (authority, params["port"])
    with urllib.request.urlopen(url, timeout=min(params["timeout"], 5.0)) as response:
        body = json.load(response)
    if body.get("status") != "ok":
        raise RuntimeError("unexpected /health response: %r" % body)


def setup_clients(params: Dict[str, Any]) -> List[WebSocketClient]:
    """Join one quick room per six clients (or one practice room for one client)."""
    clients: List[WebSocketClient] = []
    try:
        for _ in range(params["clients"]):
            clients.append(WebSocketClient(params["host"], params["port"], params["timeout"]))
        heroes = ("lyra", "guardian", "harmonia")
        rooms: List[str] = []
        room = "practice" if params["clients"] == 1 else "quick"
        for index, client in enumerate(clients):
            client.send_json({
                "type": "join",
                "name": "基准%d" % (index + 1),
                "room": room,
                "hero": heroes[index % len(heroes)],
                "resume_token": None,
            })
            welcome = client.until("welcome")
            rooms.append(str(welcome.get("room", "")))
        expected_prefix = "practice-" if room == "practice" else "quick-"
        if any(not name.startswith(expected_prefix) for name in rooms):
            raise RuntimeError("clients did not enter the expected fast room: %r" % rooms)
        for index, client in enumerate(clients):
            client.send_json({"type": "ready", "seq": 1})
        for client in clients:
            client.until("frame", lambda p: (p.get("data") or {}).get("phase") == "fighting")
        return clients
    except Exception:
        for client in clients:
            client.close()
        raise


def wait_scan_ready(client: WebSocketClient, deadline: float) -> None:
    """Use authoritative frame cooldown/HP state; no guessed server timing."""
    while True:
        packet = client.recv_json(deadline)
        if packet.get("type") != "frame":
            continue
        data = packet.get("data") or {}
        phase = data.get("phase")
        if phase == "finished":
            raise RuntimeError("match finished before benchmark completed")
        me = data.get("me") or {}
        if phase != "fighting" or float(me.get("hp", 0)) <= 0:
            continue
        if float(data.get("scan_cooldown", 0)) <= 0:
            return


def measure_client(
    client: WebSocketClient,
    index: int,
    params: Dict[str, Any],
) -> Tuple[List[float], int, List[str]]:
    samples: List[float] = []
    timeouts = 0
    errors: List[str] = []
    for offset in range(params["requests"]):
        seq = offset + 2  # seq 1 was consumed by `ready`
        try:
            wait_scan_ready(client, time.monotonic() + params["timeout"])
            sent_at = client.send_json({"type": "scan", "seq": seq})
            ack = client.until(
                "echoes",
                lambda packet: packet.get("seq") == seq,
                deadline=sent_at + params["timeout"],
            )
            if "returns" not in ack:
                raise RuntimeError("echoes frame missing returns")
            samples.append((time.monotonic() - sent_at) * 1000.0)
        except TimeoutError:
            timeouts += 1
        except Exception as exc:  # server rejection, socket failure, etc.
            errors.append("client %d seq %d: %s" % (index + 1, seq, exc))
    return samples, timeouts, errors


def make_summary(params: Dict[str, Any], elapsed_s: float) -> Dict[str, Any]:
    return {
        "benchmark": "WBS-06 authoritative WebSocket latency",
        "host": params["host"],
        "port": params["port"],
        "clients": params["clients"],
        "requests_per_client": params["requests"],
        "timeout_s": params["timeout"],
        "elapsed_s": round(elapsed_s, 3),
        "expected_samples": params["clients"] * params["requests"],
        "samples": 0,
        "successes": 0,
        "timeouts": 0,
        "errors": 0,
        "error_details": [],
        "p50_ms": None,
        "p95_ms": None,
        "min_ms": None,
        "max_ms": None,
        "p95_limit_ms": P95_LIMIT_MS,
        "nfr07": "FAIL",
        "pass": False,
        "caveat": CAVEAT,
        "measured_at": datetime.now(timezone.utc).isoformat(),
    }


def run_benchmark(params: Dict[str, Any]) -> Dict[str, Any]:
    started = time.monotonic()
    summary = make_summary(params, 0.0)
    clients = setup_clients(params)
    outcomes: List[Optional[Tuple[List[float], int, List[str]]]] = [None] * len(clients)
    workers: List[threading.Thread] = []

    def work(index: int) -> None:
        outcomes[index] = measure_client(clients[index], index, params)

    try:
        for index in range(len(clients)):
            worker = threading.Thread(target=work, args=(index,), name="bench-client-%d" % (index + 1))
            workers.append(worker)
            worker.start()
        join_limit = started + params["timeout"] * params["requests"] + 30.0
        for worker in workers:
            worker.join(max(0.0, join_limit - time.monotonic()))
    finally:
        for client in clients:
            client.close()

    samples: List[float] = []
    details: List[str] = []
    for outcome in outcomes:
        if outcome is None:
            details.append("worker did not finish")
            continue
        client_samples, client_timeouts, client_errors = outcome
        samples.extend(client_samples)
        summary["timeouts"] += client_timeouts
        details.extend(client_errors)
    summary["samples"] = len(samples)
    summary["successes"] = len(samples)
    summary["errors"] = len(details)
    summary["error_details"] = details[:20]
    if samples:
        summary["p50_ms"] = round(percentile(samples, 0.50), 3)
        summary["p95_ms"] = round(percentile(samples, 0.95), 3)
        summary["min_ms"] = round(min(samples), 3)
        summary["max_ms"] = round(max(samples), 3)
    # NFR-07 is defined for six concurrent authoritative clients.  A partial
    # run, any timeout, any error, or P95 >= 180 ms must never be reported PASS.
    passed = (
        params["clients"] == TEAM_SIZE
        and summary["samples"] == summary["expected_samples"]
        and summary["timeouts"] == 0
        and summary["errors"] == 0
        and summary["p95_ms"] is not None
        and summary["p95_ms"] < P95_LIMIT_MS
    )
    summary["pass"] = passed
    summary["nfr07"] = "PASS" if passed else "FAIL"
    summary["elapsed_s"] = round(time.monotonic() - started, 3)
    return summary


def emit_summary(summary: Dict[str, Any]) -> None:
    if summary["pass"]:
        print("PASS: NFR-07 达标：P50=%s ms，P95=%s ms < %s ms，超时=%d，样本=%d/%d"
              % (summary["p50_ms"], summary["p95_ms"], P95_LIMIT_MS,
                 summary["timeouts"], summary["samples"], summary["expected_samples"]))
    else:
        reasons = []
        if summary["clients"] != TEAM_SIZE:
            reasons.append("NFR-07 要求 6 客户端")
        if summary["samples"] != summary["expected_samples"]:
            reasons.append("样本不完整")
        if summary["timeouts"]:
            reasons.append("超时 %d" % summary["timeouts"])
        if summary["errors"]:
            reasons.append("错误 %d" % summary["errors"])
        if summary["p95_ms"] is None or summary["p95_ms"] >= P95_LIMIT_MS:
            reasons.append("P95=%s ms（要求 < %s ms）" % (summary["p95_ms"], P95_LIMIT_MS))
        print("FAIL: NFR-07 未达标：%s；P50=%s ms，P95=%s ms，样本=%d/%d"
              % ("，".join(reasons) or "未满足条件", summary["p50_ms"], summary["p95_ms"],
                 summary["samples"], summary["expected_samples"]))
    print("说明：" + CAVEAT + "；样本量有限，不替代真实网络/生产环境验收。")
    print("SUMMARY_JSON: " + json.dumps(summary, ensure_ascii=False, sort_keys=True))


def main(argv: Optional[Sequence[str]] = None) -> int:
    params = parse_args(argv)
    started = time.monotonic()
    try:
        check_health(params)
        summary = run_benchmark(params)
    except Exception as exc:
        summary = make_summary(params, time.monotonic() - started)
        summary["setup_error"] = "%s: %s" % (type(exc).__name__, exc)
        summary["error_details"] = [summary["setup_error"]]
        summary["errors"] = 1
    emit_summary(summary)
    return 0 if summary["pass"] else 1


if __name__ == "__main__":
    sys.exit(main())
