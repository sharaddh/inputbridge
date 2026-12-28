"""Platform-independent shortcut, key ownership and input buffering logic."""
from __future__ import annotations

import time
from typing import Callable

from inputbridge.buffer import InputBuffer
from inputbridge.hotkey import Binding, DEFAULTS, MODIFIER_KEYS, validate
from inputbridge.routing_state import RoutingMode

VK_CAPITAL = 0x14
VK_GRAVE = 0xC0
VK_F12 = 0x7B
SUPER = (0x5B, 0x5C)


class Capture:
    def __init__(self, on_toggle: Callable[[], None], on_emergency: Callable[[], None],
                 on_error: Callable[[str], None] | None = None) -> None:
        self.on_toggle = on_toggle
        self.on_mode_toggle: Callable[[RoutingMode], None] | None = None
        self.on_emergency = on_emergency
        self.on_error = on_error
        self.events = InputBuffer()
        self._route = (False, False, 0)
        self._modifiers: set[int] = set()
        self._shortcuts_down: set[int] = set()
        self._switch_keys: set[int] = set()
        self._available = True
        self._phone_caps = False
        # A press belongs to the local desktop (None) or to one specific phone
        # route. A switch must never swallow a locally pressed Shift's release.
        self._owners: dict[int, int | None] = {}
        self._super: int | None = None
        self._forwarded_buttons: dict[str, int] = {}
        self.configure_shortcuts(DEFAULTS["toggle"], DEFAULTS["emergency"])

    def set_available(self, available: bool) -> None:
        """Reserve mode shortcuts only while the connected phone can take input."""
        self._available = available
        if not available:
            self._switch_keys.clear()
            self._phone_caps = False

    def configure_shortcuts(self, toggle: str, emergency: str) -> None:
        if validate(toggle, emergency):
            raise ValueError("Invalid shortcut configuration")
        self._bindings = Binding.from_text(toggle), Binding.from_text(emergency)

    def set_routing(self, keyboard: bool, mouse: bool, route_id: int = 0) -> None:
        self._route = (keyboard, mouse, route_id)

    def routing(self) -> tuple[bool, bool]:
        return self._route[:2]

    def _invoke(self, callback: Callable[[], None]) -> None:
        callback()

    def capture_stats(self) -> dict:
        return self.events.stats()

    def clear_pending_input(self) -> None:
        self.events.clear()

    def _fail_safe(self, message: str) -> None:
        self.set_routing(False, False)
        self.clear_pending_input()
        self._invoke(self.on_emergency)
        if self.on_error:
            self.on_error(message)

    def _enqueue(self, route_id: int, payload: dict) -> None:
        payload["routeId"] = route_id
        payload["tCaptureMonoNs"] = time.monotonic_ns()
        if not self.events.put(payload):
            self._fail_safe("Input queue full. Local input restored.")

    def _mods(self) -> frozenset[str]:
        return frozenset(MODIFIER_KEYS[key] for key in self._modifiers)

    def _to_unicode(self, vk: int, scan: int, mods: frozenset[str]) -> str:
        return ""

    def _switch_key(self, vk: int, down: bool) -> None:
        # Either key can be pressed first. Resolve on the first release so
        # Shift+Caps+grave cannot briefly switch both devices or type '~'.
        if down:
            self._switch_keys.add(vk)
            return
        if vk not in self._switch_keys:
            return
        held, self._switch_keys = self._switch_keys, set()
        if not self._available:
            return
        if len(held) == 2:
            mode = RoutingMode.PHONE_KEYBOARD
        elif VK_GRAVE in held:
            mode = RoutingMode.PHONE_MOUSE
        elif self._bindings[0].matches(VK_CAPITAL, frozenset({"Shift"})):
            mode = RoutingMode.PHONE_BOTH
        else:
            return
        callback = self.on_mode_toggle
        self._invoke((lambda: callback(mode)) if callback else self.on_toggle)

    def _process_key(self, vk: int, down: bool, scan: int = 0, text: str | None = None) -> bool:
        if down and self._super != vk:
            self._super = None
        if vk in MODIFIER_KEYS:
            if down:
                self._modifiers.add(vk)
            else:
                self._modifiers.discard(vk)
        if vk in self._shortcuts_down:
            if not down:
                self._shortcuts_down.discard(vk)
                self._switch_key(vk, False)
            return True

        keyboard, mouse, route_id = self._route
        mods = self._mods()
        repeat = vk in self._owners
        if down and not repeat:
            toggle, emergency = self._bindings
            if (self._available or keyboard or mouse) and (
                    (vk == VK_F12 and {"Ctrl", "Alt"} <= mods) or emergency.matches(vk, mods)):
                self._shortcuts_down.add(vk)
                self._switch_keys.clear()
                self.set_routing(False, False)
                self.clear_pending_input()
                self._invoke(self.on_emergency)
                return True
            if self._available and mods == {"Shift"} and vk in (VK_CAPITAL, VK_GRAVE):
                self._shortcuts_down.add(vk)
                self._switch_key(vk, True)
                return True
            if self._available and toggle.matches(vk, mods):
                self._shortcuts_down.add(vk)
                self._invoke(self.on_toggle)
                return True
            if vk == VK_CAPITAL and keyboard:
                self._shortcuts_down.add(vk)
                self._phone_caps = not self._phone_caps
                return True
            if vk in SUPER and keyboard and not self._owners:
                self._super = vk
            self._owners[vk] = route_id if keyboard else None

        owner = self._owners.get(vk) if down else self._owners.pop(vk, None)
        if owner is None:
            return False
        if not keyboard or owner != route_id:
            return True

        # Android applies modifiers with each key. A solo Super only becomes
        # Home on release, once we know it wasn't part of a chord.
        if vk in MODIFIER_KEYS:
            if not down and vk == self._super:
                self._super = None
                self._enqueue(route_id, {"kind": "key", "action": "down", "vk": vk, "char": ""})
            return True
        if down:
            char = self._to_unicode(vk, scan, mods) if text is None else text
            if self._phone_caps and len(char) == 1 and char.isalpha() and not ({"Alt", "Ctrl"} & mods):
                char = char.swapcase()
            self._enqueue(route_id, {
                "kind": "key", "action": "down", "vk": vk, "char": char,
                "repeat": repeat, "shift": "Shift" in mods, "ctrl": "Ctrl" in mods,
                "alt": "Alt" in mods, "win": "Win" in mods,
            })
        return True

    def _button(self, button: str, down: bool, point: dict) -> bool:
        _, mouse, route_id = self._route
        self._super = None
        if down:
            if not mouse:
                return False
            self._forwarded_buttons[button] = route_id
        else:
            previous = self._forwarded_buttons.pop(button, None)
            if previous is None:
                return False
            if not mouse or previous != route_id:
                return True
        self._enqueue(route_id, {"kind": "pointer", "action": "down" if down else "up",
                                 "button": button, **point})
        return True

    def _wheel(self, delta: int, horizontal: bool, point: dict) -> bool:
        _, mouse, route_id = self._route
        self._super = None
        if not mouse:
            return False
        mods = self._mods()
        self._enqueue(route_id, {
            "kind": "pointer", "action": "wheel", "delta": delta, "horizontal": horizontal,
            "shift": "Shift" in mods, "ctrl": "Ctrl" in mods, "alt": "Alt" in mods, **point,
        })
        return True
