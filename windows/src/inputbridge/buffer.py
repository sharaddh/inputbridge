"""A bounded event FIFO and one latest position, using the same wake-up signal."""
from __future__ import annotations

import threading
import time
from collections import deque

MAX_EVENTS = 128


class InputBuffer:
    def __init__(self) -> None:
        self._ready = threading.Condition()
        self._events: deque[dict] = deque()
        self._move: dict | None = None
        self._captured = self._coalesced = self._max_depth = self._dropped = 0

    def put(self, payload: dict) -> bool:
        with self._ready:
            if payload["action"] == "move":
                self._captured += 1
                if self._move is not None:
                    self._coalesced += 1
                    self._move = payload
                    return True
                self._move = payload
            elif len(self._events) >= MAX_EVENTS:
                self._dropped += 1
                return False
            else:
                if payload["kind"] == "pointer" and self._move is not None:
                    # Button and wheel messages carry the exact point at capture.
                    # Never emit an older point after the click.
                    self._move = None
                    self._coalesced += 1
                self._events.append(payload)
                self._max_depth = max(self._max_depth, len(self._events))
            self._ready.notify()
            return True

    def next(self, move_due: float, stop: threading.Event) -> dict | None:
        with self._ready:
            while not stop.is_set():
                if self._events:
                    return self._events.popleft()
                if self._move is None:
                    self._ready.wait()
                    continue
                delay = move_due - time.monotonic()
                if delay <= 0:
                    move, self._move = self._move, None
                    return move
                self._ready.wait(delay)
        return None

    def clear(self) -> None:
        with self._ready:
            self._events.clear()
            self._move = None
            self._ready.notify_all()

    def stats(self) -> dict:
        with self._ready:
            return {
                "moves_captured": self._captured,
                "moves_coalesced": self._coalesced,
                "queue_depth": len(self._events),
                "max_queue_depth": self._max_depth,
                "dropped": self._dropped,
            }
