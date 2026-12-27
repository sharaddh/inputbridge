"""One I/O owner per TLS connection. Producers never block on network I/O."""
from __future__ import annotations

import select
import socket
import ssl
import threading
import time
from collections import deque
from typing import Callable

from inputbridge.protocol import (
    CAPABILITIES_REFRESH_INTERVAL,
    HEARTBEAT_INTERVAL,
    MAX_MESSAGE_BYTES,
    PROTOCOL_VERSION,
    ProtocolError,
    SequenceTracker,
    decode_line,
    encode_line,
    make_message,
    new_session_id,
    verify,
)

MAX_OUTBOUND = 128
MAX_INPUT_AGE_NS = 250_000_000
PHONE_MESSAGES = {"ack", "heartbeat", "capabilities", "disconnect"}


class FrameBuffer:
    """Retain partial lines across reads, including socket timeouts."""

    def __init__(self) -> None:
        self.pending = bytearray()

    def feed(self, data: bytes) -> list[bytes]:
        self.pending.extend(data)
        lines = []
        while (end := self.pending.find(b"\n")) >= 0:
            if end == 0 or end >= MAX_MESSAGE_BYTES:
                raise ProtocolError("invalid frame size")
            lines.append(bytes(self.pending[:end]))
            del self.pending[:end + 1]
        if len(self.pending) >= MAX_MESSAGE_BYTES:
            raise ProtocolError("unterminated frame")
        return lines


def _movement(item: tuple[str, dict]) -> bool:
    return item[0] == "input" and item[1].get("action") == "move"


class Link:
    def __init__(self, sock: ssl.SSLSocket) -> None:
        self.sock = sock
        self.session = new_session_id()
        self.frames = FrameBuffer()
        self.seq = 0
        self.tracker = SequenceTracker()
        self.tracker.reset(self.session)
        self.closed = threading.Event()
        self._lock = threading.Lock()
        self._outgoing: deque[tuple[str, dict]] = deque()
        self._reader, self._signal = socket.socketpair()
        self._reader.setblocking(False)
        self._signal.setblocking(False)
        self.last_rx = time.monotonic()

    def interrupt(self) -> None:
        self.closed.set()
        try:
            self.sock.shutdown(socket.SHUT_RDWR)
        except OSError:
            pass

    def close(self) -> None:
        self.closed.set()
        self.sock.close()
        self._reader.close()
        self._signal.close()

    def enqueue(self, msg_type: str, payload: dict) -> bool:
        item = (msg_type, payload)
        with self._lock:
            if self.closed.is_set():
                return False
            if msg_type in ("mode", "release_all", "disconnect"):
                # A transition invalidates all outstanding input, even when a
                # pending activation has not yet been acknowledged.
                self._outgoing.clear()
            if self._outgoing and _movement(item) and _movement(self._outgoing[-1]):
                self._outgoing[-1] = item
                return True
            if len(self._outgoing) >= MAX_OUTBOUND:
                self.interrupt()
                return False
            self._outgoing.append(item)
            if len(self._outgoing) == 1:
                try:
                    self._signal.send(b"\0")
                except BlockingIOError:
                    pass  # Already readable.
                except OSError:
                    return False
            return True

    def write(self, msg_type: str, payload: dict, key: bytes | None) -> None:
        self.seq += 1
        message = make_message(msg_type, payload, self.session, self.seq, key)
        self.sock.sendall(encode_line(message))

    def read_request(self, deadline: float) -> dict:
        while not self.closed.is_set():
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            self.sock.settimeout(remaining)
            data = self.sock.recv(8192)
            if not data:
                raise EOFError
            lines = self.frames.feed(data)
            if lines:
                if len(lines) != 1 or self.frames.pending:
                    raise ProtocolError("unexpected data before approval")
                return decode_line(lines[0])
        raise EOFError

    def _flush(self, key: bytes) -> None:
        # Yield to the receive path between batches so heartbeats cannot starve.
        for _ in range(16):
            with self._lock:
                if not self._outgoing or self.closed.is_set():
                    return
                msg_type, payload = self._outgoing.popleft()
            if msg_type == "input":
                now = time.monotonic_ns()
                if now - payload.get("tCaptureMonoNs", now) > MAX_INPUT_AGE_NS:
                    if _movement((msg_type, payload)):
                        continue
                    raise TimeoutError("stale discrete input")
                payload = {**payload, "tSendMonoNs": now}
            elif msg_type == "mode":
                payload = {**payload, "tSendMonoNs": time.monotonic_ns()}
            self.write(msg_type, payload, key)
            if msg_type == "disconnect":
                self.closed.set()
                return

    def serve(
        self,
        key: bytes,
        on_message: Callable[[dict], None],
        timeout: Callable[[], float],
        device_name: Callable[[], str],
    ) -> None:
        self.sock.settimeout(0.5)
        heartbeat = self.last_rx = time.monotonic()
        capabilities = 0.0
        while not self.closed.is_set():
            now = time.monotonic()
            if now - self.last_rx > timeout():
                raise TimeoutError("heartbeat expired")
            if now - heartbeat >= HEARTBEAT_INTERVAL:
                self.write("heartbeat", {"echoMonoNs": time.monotonic_ns()}, key)
                heartbeat = now
            if now - capabilities >= CAPABILITIES_REFRESH_INTERVAL:
                self.write("capabilities_request", {"deviceName": device_name()}, key)
                capabilities = now

            with self._lock:
                pending = bool(self._outgoing)
            wait = 0 if pending or self.sock.pending() else min(0.5, max(0, heartbeat + HEARTBEAT_INTERVAL - now))
            ready, _, _ = select.select([self.sock, self._reader], [], [], wait)
            if self._reader in ready:
                self._reader.recv(4096)
            if self.sock in ready or self.sock.pending():
                data = self.sock.recv(8192)
                if not data:
                    return
                for line in self.frames.feed(data):
                    obj = decode_line(line, key)
                    if (obj["v"] != PROTOCOL_VERSION or obj["type"] not in PHONE_MESSAGES
                            or not verify(obj, key, self.session).ok or not self.tracker.check(obj).ok):
                        raise ProtocolError("unexpected message")
                    self.last_rx = time.monotonic()
                    if obj["type"] == "disconnect":
                        return
                    on_message(obj)
            self._flush(key)
