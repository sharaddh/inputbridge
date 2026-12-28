"""Desktop registrations for a live, unlocked phone. Never edit a user's config."""
from __future__ import annotations

import os
import secrets
import subprocess
import sys
import threading
from dataclasses import dataclass

from inputbridge.hotkey import DEFAULTS, normalize, parse

# Both XKB and Hyprland use these mask values.
_MODS = {"Shift": 1, "Ctrl": 4, "Alt": 8, "Win": 64}
_XKB = {"CapsLock": "Caps_Lock", "Esc": "Escape", "Space": "space", "Enter": "Return",
        "PageUp": "Prior", "PageDown": "Next", "ScrollLock": "Scroll_Lock"}


@dataclass(frozen=True)
class Shortcut:
    action: str
    key: str
    mods: frozenset[str]

    @property
    def x11(self) -> str:
        return f"{sum(_MODS[m] for m in self.mods)}:{self.key}"

    @property
    def hyprland(self) -> str:
        mods = [m.upper() for m in _MODS if m in self.mods]
        # Hyprland 0.57 includes a modifier trigger itself in the mask.
        # Caps is depressed for the third key, regardless of the LED state.
        if self.key == "Caps_Lock" or self.action == "keyboard":
            mods.append("CAPS")
        key = {"Caps_Lock": "code:66", "grave": "code:49"}.get(self.key, self.key)
        return " + ".join([*mods, key])


def bindings(toggle: str, emergency: str, wayland: bool) -> tuple[Shortcut, ...]:
    shift = frozenset({"Shift"})
    out = [Shortcut("caps", "Caps_Lock", shift), Shortcut("grave", "grave", shift)]
    out.append(Shortcut("keyboard", "grave", shift))
    # parse() is an allowlist. Never interpolate a free-form setting into Lua.
    for action, text in (("toggle", toggle), ("emergency", emergency)):
        if action == "toggle" and normalize(text) == DEFAULTS["toggle"]:
            continue
        parsed = parse(text)
        if parsed is None:
            raise ValueError("Invalid shortcut")
        mods, key = parsed
        out.append(Shortcut(action, _XKB.get(key, key), mods))
    return tuple(out)


def system_environment() -> dict[str, str]:
    # A portable executable must not impose its bundled libraries on the
    # compositor client, or on the separately linked capture helpers.
    env = os.environ.copy()
    if getattr(sys, "frozen", False):
        original = env.pop("LD_LIBRARY_PATH_ORIG", "")
        if original:
            env["LD_LIBRARY_PATH"] = original
        else:
            env.pop("LD_LIBRARY_PATH", None)
    return env


class HyprlandShortcuts:
    """Temporary Lua keybind handles dispatch only registered Wayland actions.

    A compositor timer unbinds them on parent crash. The renewal also
    re-registers them when the user reloads their Hyprland configuration.
    """

    def __init__(self, keys: tuple[Shortcut, ...]) -> None:
        self.app_id = "inputbridge_" + secrets.token_hex(10)
        self.keys = keys
        self._var = "_ib_" + self.app_id
        self._env = system_environment()
        self._stop = threading.Event()
        self._worker: threading.Thread | None = None
        self.failed = False

    def _eval(self, code: str) -> None:
        result = subprocess.run(
            ["hyprctl", "eval", code], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, timeout=0.65, env=self._env, check=False,
        )
        if result.returncode or result.stdout.strip() != b"ok":
            raise OSError("Hyprland could not register InputBridge shortcuts.")

    def start(self) -> None:
        self._renew()
        # Starting a compositor client can cost a display frame. Keep the
        # periodic renewal entirely off the pointer/keyboard event thread.
        self._worker = threading.Thread(target=self._keep_alive, name="shortcut-lease", daemon=True)
        self._worker.start()

    def _keep_alive(self) -> None:
        while not self._stop.wait(1.3):
            try:
                self._renew()
            except (OSError, subprocess.TimeoutExpired):
                self.failed = True
                return

    def _renew(self) -> None:
        slot = self._var
        register = " ".join(
            f'add("{key.hyprland}", "{self.app_id}:key{index}")'
            for index, key in enumerate(self.keys)
        )
        # Only the handles we created are ever removed. No generic hl.unbind.
        self._eval(
            f"if {slot} then {slot}.ticks=3 else "
            f"local t={{ticks=3, keys={{}}}} {slot}=t "
            f"function t.clear() t.timer:set_enabled(false) "
            f"for _,b in ipairs(t.keys) do b:unbind() end {slot}=nil end "
            "t.timer=hl.timer(function() t.ticks=t.ticks-1 "
            "if t.ticks<=0 then t.clear() end end,{type='repeat',timeout=1500}) "
            "local function add(k,id) table.insert(t.keys,hl.bind(k,hl.dsp.global(id),"
            "{description='InputBridge',dont_inhibit=true,submap_universal=true})) end "
            f"{register} end"
        )

    def close(self) -> None:
        self._stop.set()
        if self._worker:
            self._worker.join(timeout=0.8)
        try:
            self._eval(f"if {self._var} then {self._var}.clear() end")
        except (OSError, subprocess.TimeoutExpired):
            pass  # The compositor timer owns final cleanup if IPC is gone.
