"""Observable input destination. The controller serializes transitions."""
from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum
from typing import Callable, List


class RoutingMode(Enum):
    LAPTOP = "LAPTOP"
    PHONE_BOTH = "PHONE_BOTH"
    PHONE_KEYBOARD = "PHONE_KEYBOARD"
    PHONE_MOUSE = "PHONE_MOUSE"
    PAUSED = "PAUSED"
    CONNECTING = "CONNECTING"
    ERROR_SAFE = "ERROR_SAFE"


@dataclass
class RoutingStateMachine:
    current: RoutingMode = RoutingMode.LAPTOP
    _listeners: List[Callable[[RoutingMode], None]] = field(default_factory=list, repr=False)

    def add_listener(self, fn: Callable[[RoutingMode], None]) -> None:
        self._listeners.append(fn)

    def _emit(self) -> None:
        for fn in self._listeners.copy():
            fn(self.current)

    def set_mode(self, mode: RoutingMode) -> None:
        if self.current == mode:
            return
        self.current = mode
        self._emit()

    def emergency_return_to_laptop(self) -> None:
        """Always safe local return."""
        self.set_mode(RoutingMode.LAPTOP)
