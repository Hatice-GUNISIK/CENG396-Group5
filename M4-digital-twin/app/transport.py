"""Transports for live producers.

Only newline-delimited UTF-8 JSON over TCP is implemented, because that is the
one transport a producer has proposed (Module 3). It is a starting point, not a
group decision: anything else (serial for Module 1, a file tail, UDP) plugs in
behind the same small interface - `lines()` yields `(receipt_ms, text)` and the
connection state is readable at any time.

The client is defensive by design. A producer can disconnect, send half a line,
send a line that is far too long, or go silent; none of that may block or crash
the dashboard. It reconnects with backoff and reports what happened.
"""

from __future__ import annotations

import socket
import threading
import time
from dataclasses import dataclass, field
from typing import Iterator, Optional, Tuple

MAX_LINE_BYTES = 1 << 20

DISCONNECTED = "disconnected"
CONNECTING = "connecting"
CONNECTED = "connected"


@dataclass
class TransportState:
    endpoint: str
    state: str = DISCONNECTED
    connects: int = 0
    lines: int = 0
    oversized: int = 0
    last_error: Optional[str] = None
    last_receipt_ms: Optional[float] = None

    def snapshot(self) -> dict:
        return {
            "endpoint": self.endpoint, "state": self.state, "connects": self.connects,
            "lines": self.lines, "oversized": self.oversized,
            "last_error": self.last_error, "last_receipt_ms": self.last_receipt_ms,
        }


class NdjsonTcpClient:
    """Connects to a producer and yields one decoded line at a time."""

    def __init__(self, host: str, port: int, connect_timeout_s: float = 2.0,
                 read_timeout_s: float = 0.5, backoff_s: Tuple[float, float] = (0.5, 5.0)):
        self.host = host
        self.port = int(port)
        self.connect_timeout_s = connect_timeout_s
        self.read_timeout_s = read_timeout_s
        self.backoff_min, self.backoff_max = backoff_s
        self.state = TransportState(endpoint=f"tcp://{host}:{self.port}")
        self._stop = threading.Event()
        self._sock: Optional[socket.socket] = None

    def stop(self) -> None:
        self._stop.set()
        sock, self._sock = self._sock, None
        if sock is not None:
            try:
                sock.close()
            except OSError:
                pass

    def _connect(self) -> Optional[socket.socket]:
        self.state.state = CONNECTING
        try:
            sock = socket.create_connection((self.host, self.port), timeout=self.connect_timeout_s)
        except OSError as exc:
            self.state.state = DISCONNECTED
            self.state.last_error = f"connect failed: {exc}"
            return None
        sock.settimeout(self.read_timeout_s)
        self.state.state = CONNECTED
        self.state.connects += 1
        self.state.last_error = None
        return sock

    def lines(self) -> Iterator[Tuple[float, Optional[str]]]:
        """Yield (receipt_ms, line). Yields (now, None) about every read timeout
        while connected but silent, and while reconnecting, so the caller can
        notice a quiet producer and can be stopped promptly."""
        backoff = self.backoff_min
        while not self._stop.is_set():
            sock = self._connect()
            if sock is None:
                yield time.monotonic() * 1000.0, None
                self._stop.wait(backoff)
                backoff = min(self.backoff_max, backoff * 2)
                continue
            backoff = self.backoff_min
            self._sock = sock
            buffer = b""
            discarding = False
            try:
                while not self._stop.is_set():
                    try:
                        chunk = sock.recv(65536)
                    except socket.timeout:
                        yield time.monotonic() * 1000.0, None
                        continue
                    if not chunk:
                        self.state.last_error = "producer closed the connection"
                        break
                    buffer += chunk
                    while b"\n" in buffer:
                        raw, buffer = buffer.split(b"\n", 1)
                        if discarding:            # tail of an oversized line
                            discarding = False
                            continue
                        receipt = time.monotonic() * 1000.0
                        self.state.lines += 1
                        self.state.last_receipt_ms = receipt
                        yield receipt, raw.decode("utf-8", errors="replace")
                    if len(buffer) > MAX_LINE_BYTES:
                        # Never let one runaway line exhaust memory.
                        self.state.oversized += 1
                        buffer = b""
                        discarding = True
            except OSError as exc:
                self.state.last_error = f"connection lost: {exc}"
            finally:
                try:
                    sock.close()
                except OSError:
                    pass
                self._sock = None
                self.state.state = DISCONNECTED
