"""Window-independent keyboard and pointer routes on Hyprland and native X11."""
from __future__ import annotations

import contextlib
import math
import os
import select
import shutil
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from inputbridge.capture import Capture, VK_CAPITAL, VK_GRAVE
from inputbridge.linux_keys import virtual_key
from inputbridge.linux_shortcuts import HyprlandShortcuts, bindings, system_environment

_ERRORS = {
    "conflict": "Another app already uses an InputBridge shortcut.",
    "focus": "The desktop did not grant input control.",
    "keyboard-focus": "The desktop took back the keyboard.",
    "pointer-focus": "The desktop took back the mouse.",
    "keyboard-grab": "Another app is using the keyboard exclusively.",
    "pointer-grab": "Another app is using the mouse exclusively.",
    "protocols": "This compositor does not support exclusive phone control.",
    "inhibit": "The desktop reserved its keyboard shortcuts.",
    "display-change": "The display configuration changed.",
}


def native_path(name: str) -> Path:
    if getattr(sys, "frozen", False):
        base = Path(sys._MEIPASS)
    else:
        base = Path(__file__).resolve().parents[3] / "linux" / "build"
    return base / "native" / ("inputbridge-" + name)


def backend() -> str | None:
    if os.getenv("WAYLAND_DISPLAY") or os.getenv("XDG_SESSION_TYPE") == "wayland":
        if (os.getenv("WAYLAND_DISPLAY") and os.getenv("HYPRLAND_INSTANCE_SIGNATURE")
                and shutil.which("hyprctl")):
            return "wayland"
        return None  # An XWayland grab cannot control native Wayland apps.
    return "x11" if os.getenv("DISPLAY") else None


def linux_factory(root, on_toggle, on_emergency, on_error=None):
    name = backend()
    if name and os.access(native_path(name), os.X_OK):
        # Check host display libraries before enabling the global UI. Some
        # older hosts can launch the Tk app but not the native helper.
        probes = [[str(native_path(name)), "--check"]]
        if name == "wayland":
            probes.append(["hyprctl", "eval", 'assert(type(hl.bind)=="function" and '
                           'type(hl.timer)=="function" and type(hl.dsp.global)=="function")'])
        try:
            for args in probes:
                subprocess.run(args, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=1, check=True, env=system_environment())
        except (OSError, subprocess.SubprocessError):
            pass
        else:
            return NativeCapture(name, on_toggle, on_emergency, on_error)
    from inputbridge.linux_capture import LinuxCapture
    return LinuxCapture(root, on_toggle, on_emergency, on_error)


class _Helper:
    """A pipe per route keeps a previous session's events out of the next one."""

    def __init__(self, path: Path, args: list[str]) -> None:
        self.proc = subprocess.Popen(
            [str(path), *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, bufsize=0, env=system_environment(),
        )
        self.partial = b""
        self.ready = False
        self.started = time.monotonic()

    def fileno(self) -> int:
        return self.proc.stdout.fileno()

    def read(self) -> list[bytes]:
        data = os.read(self.fileno(), 16384)
        if not data:
            raise OSError("Input helper closed")
        *lines, self.partial = (self.partial + data).split(b"\n")
        return lines

    def pulse(self) -> None:
        if not self.ready and time.monotonic() - self.started > 1.8:
            raise OSError("Input helper did not start")
        self.proc.stdin.write(b".")

    def close(self) -> None:
        self.proc.stdin.close()
        self.proc.stdout.close()
        try:
            self.proc.wait(timeout=0.2)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()


class NativeCapture(Capture):
    def __init__(self, name: str, on_toggle, on_emergency, on_error=None) -> None:
        self.wayland = name == "wayland"
        self.path = native_path(name)
        self._thread = None
        self._read = self._write = None
        super().__init__(on_toggle, on_emergency, on_error)
        self._available = False
        self._stop = threading.Event()
        self._global: _Helper | None = None
        self._registration: HyprlandShortcuts | None = None
        self._active: _Helper | None = None
        self._shown = (False, False, 0)
        self._physical: dict[int, int] = {}
        self._keys = ()
        self._point = {"x": 0.5, "y": 0.5}
        self._altgr = False
        self.problem = ""

    @property
    def running(self) -> bool:
        return bool(self._thread and self._thread.is_alive() and not self._stop.is_set())

    def start(self) -> None:
        if self.running:
            return
        self._stop.clear()
        self._read, self._write = socket.socketpair()
        self._write.setblocking(False)
        self._thread = threading.Thread(target=self._run, name="linux-input", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        self.set_routing(False, False)
        self._wake()
        if self._thread and self._thread is not threading.current_thread():
            self._thread.join(timeout=2)
        self.clear_pending_input()

    def sync(self) -> None:
        # There is no Tk control window. The input thread wakes on real events.
        pass

    def _wake(self) -> None:
        if self._write:
            with contextlib.suppress(OSError):
                self._write.send(b".")

    def set_routing(self, keyboard: bool, mouse: bool, route_id: int = 0) -> None:
        super().set_routing(keyboard, mouse, route_id)
        self._wake()

    def configure_shortcuts(self, toggle: str, emergency: str) -> None:
        super().configure_shortcuts(toggle, emergency)
        self._wanted = bindings(toggle, emergency, self.wayland)
        self._wake()

    def set_available(self, available: bool) -> None:
        super().set_available(available)
        self._wake()

    def _close_route(self) -> None:
        if self._active:
            self._active.close()
            self._active = None
        self._shown = (False, False, 0)
        self._physical.clear()
        self._owners.clear()
        self._modifiers.clear()
        self._shortcuts_down.clear()
        self._forwarded_buttons.clear()
        self._super = None
        self._altgr = False

    def _unbind(self) -> None:
        self._close_route()
        if self._global:
            self._global.close()
            self._global = None
        if self._registration:
            self._registration.close()
            self._registration = None
        self._keys = ()
        self._switch_keys.clear()

    def _reconcile(self) -> None:
        if not self._available or self._wanted != self._keys:
            if self._global:
                self._unbind()
            if not self._available:
                self.problem = ""
                return
            self._keys = self._wanted
            if self.wayland:
                self._registration = HyprlandShortcuts(self._keys)
                args = [self._registration.app_id, *(k.hyprland for k in self._keys)]
            else:
                args = [k.x11 for k in self._keys]
            self._global = _Helper(self.path, ["shortcuts", *args])
        if not self._global.ready:
            return
        if self._registration and self._registration.failed:
            raise OSError("Shortcut registration lost")
        route = self._route
        if route != self._shown:
            self._close_route()
            keyboard, mouse, _ = route
            if keyboard or mouse:
                mode = "both" if keyboard and mouse else "mouse" if mouse else "keyboard"
                self._shown = route
                self._active = _Helper(self.path, ["route", mode])
        self.problem = ""

    def _shortcut(self, index: int, down: bool) -> None:
        if not self._available:
            return
        action = self._keys[index].action
        if action == "caps":
            self._switch_key(VK_CAPITAL, down)
        elif action in ("grave", "keyboard"):
            if action == "keyboard" and down:
                self._switch_key(VK_CAPITAL, True)
            self._switch_key(VK_GRAVE, down)
        elif down:
            self._switch_keys.clear()
            self._invoke(self.on_emergency if action == "emergency" else self.on_toggle)

    def _key(self, code: int, down: bool, name: str, unicode_value: int) -> None:
        if down:
            vk = self._physical.setdefault(code, virtual_key(name))
        else:
            vk = self._physical.pop(code, None)
        if vk is None:
            return
        if name == "ISO_Level3_Shift":
            self._altgr = down
        text = chr(unicode_value) if unicode_value >= 32 else ""
        # AltGr may be a separate ISO_Level3_Shift on Linux. Android expects
        # Ctrl+Alt for its printable combination, as on Windows.
        altgr = self._altgr and bool(text) and 0xA2 not in self._modifiers
        if altgr:
            self._modifiers.add(0xA2)
        try:
            self._process_key(vk, down, text=text)
        finally:
            if altgr:
                self._modifiers.discard(0xA2)

    def _event(self, line: bytes) -> None:
        kind, *args = line.decode("ascii").split()
        keyboard, mouse, route = self._shown
        if kind == "key" and keyboard:
            self._key(int(args[0]), args[1] == "1", args[2], int(args[3]))
        elif kind == "point" and mouse:
            x, y = map(float, args)
            if math.isfinite(x) and math.isfinite(y):
                self._point = {"x": min(1.0, max(0.0, x)), "y": min(1.0, max(0.0, y))}
                self._enqueue(route, {"kind": "pointer", "action": "move", **self._point})
        elif kind == "button" and mouse:
            self._button(args[0], args[1] == "1", self._point)
        elif kind == "wheel" and mouse:
            self._wheel(int(args[1]), args[0] == "1", self._point)

    def _read_events(self, source: _Helper) -> None:
        for line in source.read():
            if line == b"ready":
                if source is self._global and self._registration:
                    self._registration.start()
                source.ready = True
            elif line.startswith(b"error "):
                message = _ERRORS.get(line[6:].decode("ascii"), "Input control unavailable.")
                if source is self._active:
                    self._fail_safe(message + " Local input restored.")
                    return
                self.problem = message
                raise OSError(message)
            elif source is self._global and self._keys == self._wanted:
                kind, index, down = line.split()
                if kind == b"shortcut":
                    self._shortcut(int(index), down == b"1")
            elif source is self._active and self._shown == self._route and self._available:
                self._event(line)

    def _run(self) -> None:
        try:
            pulse_at = 0.0
            while not self._stop.is_set():
                try:
                    self._reconcile()
                    helpers = [h for h in (self._global, self._active) if h]
                    now = time.monotonic()
                    if now >= pulse_at:
                        for helper in helpers:
                            helper.pulse()
                        pulse_at = now + 0.4
                    readable, _, _ = select.select([self._read, *helpers], [], [], max(0, pulse_at - now))
                    for source in readable:
                        if source is self._read:
                            source.recv(4096)
                        else:
                            self._read_events(source)
                except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
                    self._unbind()
                    if self._stop.is_set():
                        break
                    self.problem = self.problem or "Global shortcuts unavailable. Check desktop support and bindings."
                    if any(self.routing()):
                        self._fail_safe(self.problem + " Local input restored.")
                    elif self.on_error:
                        self.on_error(self.problem)
                    self._stop.wait(1.5)
        finally:
            self._unbind()
            self._read.close()
            self._write.close()
            if not self._stop.is_set():
                self._fail_safe("Input control stopped. Local input restored.")
