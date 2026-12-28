"""Coordinate local capture, phone readiness and acknowledged route changes."""
from __future__ import annotations

import statistics
import threading
import time
from collections import deque
from typing import Callable

from inputbridge.capture import Capture
from inputbridge.net_server import BridgeServer
from inputbridge.routing_state import RoutingMode, RoutingStateMachine
from inputbridge.transport import MAX_INPUT_AGE_NS

PHONE_MODES = {
    RoutingMode.PHONE_BOTH: (True, True),
    RoutingMode.PHONE_KEYBOARD: (True, False),
    RoutingMode.PHONE_MOUSE: (False, True),
}
DEFAULT_POINTER_INTERVAL = 1 / 120
MODE_TIMEOUT = 1.5
INPUT_CONFIRM_TIMEOUT_NS = 1_500_000_000


class BridgeController:
    def __init__(
        self,
        client: BridgeServer,
        on_mode: Callable[[RoutingMode], None] | None = None,
        on_status: Callable[[str], None] | None = None,
        on_capabilities: Callable[[dict], None] | None = None,
        pointer_interval: float = DEFAULT_POINTER_INTERVAL,
        capture_factory: Callable[..., Capture] | None = None,
    ) -> None:
        self.client = client
        self._configured_rate = round(1 / pointer_interval) if pointer_interval > 0 else 60
        self.pointer_interval = 1 / max(1, min(120, self._configured_rate))
        self.sm = RoutingStateMachine()
        self.on_mode = on_mode
        self.on_status = on_status
        self.on_capabilities = on_capabilities
        self.desired_phone_mode = RoutingMode.PHONE_BOTH
        self._paused_mode: RoutingMode | None = None
        self.capabilities: dict = {}
        self._preferences: dict | None = None
        self._lock = threading.RLock()
        self._stop = threading.Event()
        self._worker: threading.Thread | None = None
        self._watchdog: threading.Thread | None = None
        self._pending_mode: RoutingMode | None = None
        self._mode_deadline = 0.0
        self._route_id = 0
        self._last_point: tuple[float, float] | None = None
        self._unconfirmed_since: int | None = None
        self._ack_samples: deque[float] = deque(maxlen=64)
        self._move_times: deque[float] = deque(maxlen=240)
        self._stats = {"moves_sent": 0, "moves_stale": 0, "moves_unchanged": 0,
                       "events_sent": 0, "capture_to_send_ms": None}
        if capture_factory is None:
            from inputbridge.input_capture import InputCapture
            capture_factory = InputCapture
        self.capture = capture_factory(lambda: self.toggle_mode(RoutingMode.PHONE_BOTH),
                                       self.emergency, self._status)
        self.capture.on_mode_toggle = self.toggle_mode
        self.capture.set_available(False)
        self.sm.add_listener(self._emit_mode)
        client.on_state = self._on_connection_state
        client.on_message = self._on_message

    def configure(self, cfg: dict) -> None:
        with self._lock:
            self.capture.configure_shortcuts(cfg["toggle_shortcut_display"], cfg["emergency_shortcut_display"])
            self.desired_phone_mode = RoutingMode(cfg["default_mode"])
            self.client.timeout = cfg["connection_timeout"]
            self._configured_rate = cfg["pointer_rate_hz"]
            self._update_rate()
            self._preferences = None
            if cfg["override_phone"]:
                self._preferences = {
                    "scrollDirection": cfg["scroll_direction"], "scrollSensitivity": cfg["scroll_sensitivity"],
                    "rightButtonAction": cfg["right_button_action"], "middleButtonAction": cfg["middle_button_action"],
                    "cursorShape": cfg["cursor_shape"], "cursorSize": cfg["cursor_size"],
                    "cursorFill": cfg["cursor_fill"], "cursorOutline": cfg["cursor_outline"],
                    "cursorTrail": cfg["cursor_trail"], "clickRipple": cfg["click_ripple"],
                }
            if self.sm.current in PHONE_MODES:
                self._request(self.sm.current)

    def _update_rate(self) -> None:
        limit = self.capabilities.get("pointerRateHz", 120)
        if limit not in (30, 60, 120):
            limit = 120
        self.pointer_interval = 1 / max(1, min(self._configured_rate, limit))

    def _status(self, text: str) -> None:
        if self.on_status:
            self.on_status(text)

    def metrics(self) -> dict:
        with self._lock:
            now = time.monotonic()
            return {
                **self._stats, **self.capture.capture_stats(),
                "pointer_interval_ms": round(self.pointer_interval * 1000, 2),
                "moves_per_second": sum(t >= now - 1 for t in self._move_times),
                "ack_rtt_ms": round(statistics.median(self._ack_samples), 2) if self._ack_samples else None,
            }

    def _emit_mode(self, mode: RoutingMode) -> None:
        if self.on_mode:
            self.on_mode(mode)

    def start(self) -> None:
        if self._worker and self._worker.is_alive():
            return
        self._stop.clear()
        self.capture.start()
        self._worker = threading.Thread(target=self._run, name="input-forward", daemon=True)
        self._worker.start()
        self._watchdog = threading.Thread(target=self._watch, name="safety-watchdog", daemon=True)
        self._watchdog.start()

    def stop(self) -> None:
        self._stop.set()
        self.capture.set_available(False)
        self.emergency()
        self.capture.stop()
        for thread in (self._worker, self._watchdog):
            if thread:
                thread.join(timeout=2)

    def unavailable_reason(self, mode: RoutingMode) -> str:
        if not self.client.paired:
            return "Connect the phone before switching."
        if (not self.capture.running or self._stop.is_set()
                or (self._worker is not None and not self._worker.is_alive())):
            return "Input capture is unavailable. Restart InputBridge."
        problem = getattr(self.capture, "problem", "")
        if isinstance(problem, str) and problem:
            return problem
        if not self.capabilities:
            return "Checking phone setup…"
        if self.capabilities.get("locked") is True:
            return "Unlock the phone to switch input."
        kb, mouse = PHONE_MODES[mode]
        if mouse and self.capabilities.get("pointerMove") is not True:
            return "Enable InputBridge accessibility on the phone to use the mouse."
        if kb and self.capabilities.get("ime") is not True:
            return "Select the InputBridge keyboard on the phone to enable typing."
        return ""

    def _reset_capture(self) -> None:
        self.capture.set_routing(False, False)
        self._pending_mode = None
        self._route_id += 1
        self._last_point = None
        self._unconfirmed_since = None
        self.capture.clear_pending_input()

    def _local(self, mode: RoutingMode, notify: bool = True) -> None:
        if mode == RoutingMode.PAUSED:
            if self.sm.current in PHONE_MODES:
                self._paused_mode = self.sm.current
        else:
            self._paused_mode = None
        self._reset_capture()
        self.sm.set_mode(mode)
        if notify and self.client.paired:
            if not self.client.send("mode", {
                "mode": mode.value, "keyboard": False, "mouse": False, "routeId": self._route_id,
            }):
                self.client.abort()

    def _request(self, mode: RoutingMode) -> None:
        reason = self.unavailable_reason(mode)
        if reason:
            self._status(reason)
            return
        # Suppression starts only after the phone has applied this exact route.
        self._reset_capture()
        kb, mouse = PHONE_MODES[mode]
        self._pending_mode = mode
        self._mode_deadline = time.monotonic() + MODE_TIMEOUT
        self.sm.set_mode(RoutingMode.CONNECTING)
        request = {"mode": mode.value, "keyboard": kb, "mouse": mouse, "routeId": self._route_id}
        if mouse:
            request["pointerRateHz"] = self._configured_rate
            if self._preferences:
                request["preferences"] = self._preferences
        if not self.client.send("mode", request):
            self._local(RoutingMode.LAPTOP)
            self._status("Switch failed. Local input restored.")

    def set_mode(self, mode: RoutingMode) -> None:
        with self._lock:
            if mode in PHONE_MODES:
                if mode != self.sm.current:
                    self._request(mode)
            elif mode in (RoutingMode.LAPTOP, RoutingMode.PAUSED):
                self._local(mode)

    def toggle(self) -> None:
        with self._lock:
            if self.sm.current in PHONE_MODES or self._pending_mode:
                self._local(RoutingMode.LAPTOP)
            elif self.sm.current == RoutingMode.PAUSED:
                self._request(self._paused_mode or self.desired_phone_mode)
            else:
                self._request(self.desired_phone_mode)

    def toggle_mode(self, mode: RoutingMode) -> None:
        """Repeat a shortcut to return, or choose another device combination."""
        with self._lock:
            if (self._pending_mode or self.sm.current) == mode:
                self._local(RoutingMode.LAPTOP)
            else:
                self._request(mode)

    def emergency(self) -> None:
        with self._lock:
            active = self.sm.current != RoutingMode.LAPTOP
            self._local(RoutingMode.LAPTOP, notify=active)
            if active:
                self._status("Emergency return. Local input restored.")

    def _on_connection_state(self, state: str) -> None:
        with self._lock:
            if state in ("disconnected", "connected"):
                self._local(RoutingMode.LAPTOP, notify=False)
                self.capture.set_available(False)
                self._ack_samples.clear()
                self._move_times.clear()
                self._stats["capture_to_send_ms"] = None
                self.capabilities = {}
                self._update_rate()
                if self.on_capabilities:
                    self.on_capabilities({})

    def _on_message(self, obj: dict) -> None:
        with self._lock:
            payload = obj["payload"]
            if obj["type"] == "capabilities":
                caps = payload.get("capabilities")
                if not isinstance(caps, dict):
                    raise ValueError("Invalid capabilities")
                if caps != self.capabilities:
                    self.capabilities = caps
                    self.capture.set_available(
                        self.client.paired and not self._stop.is_set() and caps.get("locked") is not True
                        and (caps.get("ime") is True or caps.get("pointerMove") is True)
                    )
                    self._update_rate()
                    mode = self._pending_mode or self.sm.current
                    if mode in PHONE_MODES and self.unavailable_reason(mode):
                        self._local(RoutingMode.LAPTOP)
                        self._status("Phone input service unavailable. Local input restored.")
                    if self.on_capabilities:
                        self.on_capabilities(caps)
            elif obj["type"] == "ack" and payload.get("echoType") == "mode":
                mode = self._pending_mode
                if (mode is None or type(payload.get("routeId")) is not int
                        or payload["routeId"] != self._route_id):
                    return
                if (payload.get("accepted") is not True or self.unavailable_reason(mode)
                        or time.monotonic() > self._mode_deadline):
                    self._local(RoutingMode.LAPTOP)
                    self._status("Phone could not activate input. Check keyboard and accessibility settings.")
                    return
                self._pending_mode = None
                self.capture.set_routing(*PHONE_MODES[mode], self._route_id)
                self.sm.set_mode(mode)
            elif obj["type"] in ("ack", "heartbeat"):
                stamp = payload.get("echoMonoNs") if obj["type"] == "heartbeat" else payload.get("tInputMonoNs")
                if type(stamp) is int:
                    elapsed_ms = (time.monotonic_ns() - stamp) / 1e6
                    if 0 <= elapsed_ms < 30000:
                        self._ack_samples.append(elapsed_ms)
                        # An echoed heartbeat also confirms that the phone read
                        # earlier input. Motion ACKs are deliberately sampled.
                        if self._unconfirmed_since is not None and stamp >= self._unconfirmed_since:
                            self._unconfirmed_since = None

    def _forward(self, payload: dict) -> bool:
        with self._lock:
            keyboard, mouse = PHONE_MODES.get(self.sm.current, (False, False))
            pointer = payload["kind"] == "pointer"
            if (payload["routeId"] != self._route_id or not (mouse if pointer else keyboard)
                    or not self.client.paired):
                return False
            now_ns = time.monotonic_ns()
            age_ns = now_ns - payload["tCaptureMonoNs"]
            moving = payload["action"] == "move"
            if age_ns > MAX_INPUT_AGE_NS:
                if moving:
                    self._stats["moves_stale"] += 1
                else:
                    self._local(RoutingMode.LAPTOP)
                    self._status("Input delayed. Local input restored.")
                return False
            if pointer:
                point = payload["x"], payload["y"]
                if moving and point == self._last_point:
                    self._stats["moves_unchanged"] += 1
                    return False
                self._last_point = point
            if not self.client.send("input", payload):
                self._local(RoutingMode.LAPTOP)
                self._status("Phone link interrupted. Local input restored.")
                return False
            if self._unconfirmed_since is None:
                self._unconfirmed_since = now_ns
            self._stats["events_sent"] += 1
            self._stats["capture_to_send_ms"] = round(age_ns / 1e6, 2)
            if moving:
                self._stats["moves_sent"] += 1
                self._move_times.append(time.monotonic())
            return moving

    def _run(self) -> None:
        due = 0.0
        try:
            while not self._stop.is_set():
                event = self.capture.events.next(due, self._stop)
                if event is not None and self._forward(event):
                    now = time.monotonic()
                    interval = self.pointer_interval
                    # Keep the pacing phase under ordinary scheduling jitter.
                    due = due + interval if 0 <= now - due < interval / 2 else now + interval
        finally:
            self.emergency()

    def _watch(self) -> None:
        while not self._stop.wait(0.1):
            self._check_health()

    def _check_health(self) -> None:
        with self._lock:
            active = self.sm.current in PHONE_MODES
            if self._pending_mode and time.monotonic() >= self._mode_deadline:
                self._local(RoutingMode.LAPTOP)
                self._status("Switch timed out. Local input restored.")
            elif (active and self._unconfirmed_since is not None
                  and time.monotonic_ns() - self._unconfirmed_since >= INPUT_CONFIRM_TIMEOUT_NS):
                self._local(RoutingMode.LAPTOP, notify=False)
                self.client.abort()
                self._status("Phone stopped confirming input. Local input restored.")
            elif active and not (self.capture.running and self._worker
                                 and self._worker.is_alive() and self.client.paired):
                self._local(RoutingMode.LAPTOP)
                self._status("Input pipeline stopped. Local input restored.")
