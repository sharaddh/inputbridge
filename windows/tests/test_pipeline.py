import ctypes
import json
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

from inputbridge import input_capture as hooks
from inputbridge.buffer import InputBuffer, MAX_EVENTS
from inputbridge.config import load_config, normalize_config, save_config
from inputbridge.controller import BridgeController
from inputbridge.hotkey import normalize, validate
from inputbridge.routing_state import RoutingMode as Mode


def movement(x, route_id=1, **kwargs):
    return dict(kind="pointer", action="move", x=x, y=0.5, routeId=route_id,
                tCaptureMonoNs=time.monotonic_ns(), **kwargs)


class TestInput(unittest.TestCase):
    def setUp(self):
        self.toggle = Mock()
        self.panic = Mock()
        self.capture = hooks.InputCapture(self.toggle, self.panic)

    def key(self, vk, down=True):
        return self.capture._key(hooks.KBDLLHOOKSTRUCT(vk, 0, 0, 0, 0), down)

    def next(self):
        self.assertGreater(self.capture.capture_stats()["queue_depth"], 0)
        return self.capture.events.next(0, threading.Event())

    def test_super_home_only_on_solo_release(self):
        self.capture.set_routing(True, True, 1)
        for vk in (0x5B, 0x5C):
            self.assertTrue(self.key(vk))
            self.assertEqual(self.capture.capture_stats()["queue_depth"], 0)
            self.assertTrue(self.key(vk, False))
            self.assertEqual(self.next()["vk"], vk)
            self.key(vk)
            self.key(9)
            self.key(9, False)
            self.key(vk, False)
            tab = self.next()
            self.assertTrue(tab["win"])
            self.assertEqual(tab["vk"], 9)
            self.assertEqual(self.capture.capture_stats()["queue_depth"], 0)
        self.key(0x5B)
        self.capture.set_routing(True, False, 2)
        self.assertTrue(self.key(0x5B, False))
        self.assertEqual(self.capture.capture_stats()["queue_depth"], 0)

    def test_editor_and_app_switch_chords_carry_modifiers_once(self):
        self.capture.set_routing(True, False, 7)
        for mod, name, key in ((0xA2, "ctrl", 67), (0xA3, "ctrl", 86),
                               (0xA4, "alt", 9), (0xA1, "shift", 65)):
            self.assertTrue(self.key(mod))
            self.assertTrue(self.key(key))
            self.assertTrue(self.key(key))
            self.assertTrue(self.key(key, False))
            self.assertTrue(self.key(mod, False))
            event = self.next()
            self.assertEqual((event["vk"], event[name], event["repeat"]), (key, True, False))
            self.assertTrue(self.next()["repeat"])
            self.assertFalse(self.capture._mods())
            self.assertEqual(self.capture.capture_stats()["queue_depth"], 0)

    def test_held_local_key_never_repeats_into_phone(self):
        self.assertFalse(self.key(65))
        self.capture.set_routing(True, True, 1)
        self.assertFalse(self.key(65))
        self.assertFalse(self.key(65, False))
        self.assertTrue(self.key(0xA3))
        self.capture.set_routing(False, False)
        self.assertTrue(self.key(0xA3, False))
        self.assertFalse(self.capture._mods())
        self.assertEqual(self.capture.capture_stats()["queue_depth"], 0)

    def test_modifier_sides_repeat_and_release_ownership(self):
        self.assertFalse(self.key(0xA0))
        self.assertFalse(self.key(0xA1))
        self.assertFalse(self.key(0xA0, False))
        self.assertTrue(self.key(hooks.VK_CAPITAL))
        self.assertTrue(self.key(hooks.VK_CAPITAL))
        self.toggle.assert_not_called()
        self.assertTrue(self.key(hooks.VK_CAPITAL, False))
        self.toggle.assert_called_once()
        self.capture.set_routing(True, True)
        self.assertFalse(self.key(0xA1, False))
        self.assertFalse(self.capture._mods())

    def test_rebinding_preserves_emergency_and_local_caps_in_mouse_only(self):
        self.capture.configure_shortcuts("ctrl+F8", "Alt+F9")
        self.key(0xA3)
        self.key(0x77)
        self.toggle.assert_called_once()
        self.capture.set_routing(False, True)
        self.assertFalse(self.key(hooks.VK_CAPITAL))
        self.assertFalse(self.key(hooks.VK_CAPITAL, False))
        self.toggle.assert_called_once()
        self.key(0xA4)
        self.key(hooks.VK_F12)
        self.key(hooks.VK_F12)
        self.panic.assert_called_once()
        self.assertEqual(self.capture.routing(), (False, False))

    def test_negative_virtual_desktop_coordinates_and_shift_wheel(self):
        self.capture.set_routing(True, True, 2)
        self.capture._screen = (-1920, -100, 3839, 1079)
        self.key(0xA1)
        info = hooks.MSLLHOOKSTRUCT(ctypes.wintypes.POINT(1919, -100), 120 << 16, 0, 0, 0)
        self.assertFalse(self.capture._mouse(info, hooks.WM_MOUSEMOVE))
        self.assertTrue(self.capture._mouse(info, hooks.WM_MOUSEWHEEL))
        wheel = self.capture.events.next(0, threading.Event())
        self.assertEqual((wheel["x"], wheel["y"], wheel["routeId"]), (1, 0, 2))
        self.assertTrue(wheel["shift"])
        self.assertEqual(self.capture.events.stats()["moves_coalesced"], 1)
        self.assertFalse(self.capture._mouse(info, 0x1234))

    def test_no_orphan_button_after_route_switch(self):
        info = hooks.MSLLHOOKSTRUCT()
        self.capture.set_routing(False, True, 1)
        self.assertTrue(self.capture._mouse(info, hooks.WM_LBUTTONDOWN))
        self.capture.clear_pending_input()
        self.capture.set_routing(False, True, 2)
        self.assertTrue(self.capture._mouse(info, hooks.WM_LBUTTONUP))
        self.assertEqual(self.capture.capture_stats()["queue_depth"], 0)

    def test_queue_overflow_restores_input_immediately(self):
        self.capture.set_routing(True, False, 1)
        for _ in range(MAX_EVENTS + 1):
            self.capture._enqueue(1, {"kind": "key", "action": "down"})
        self.assertEqual(self.capture.capture_stats()["dropped"], 1)
        self.assertEqual(self.capture.routing(), (False, False))
        self.panic.assert_called_once()

    def test_buffer_coalesces_bursts_without_discarding_button_order(self):
        events = InputBuffer()
        stop = threading.Event()
        for i in range(5000):
            events.put(movement(i / 5000))
        self.assertEqual(events.next(0, stop)["x"], 4999 / 5000)
        self.assertEqual(events.stats()["moves_coalesced"], 4999)
        for action in ("down", "up"):
            events.put({**movement(0.5), "action": action, "button": "left"})
        events.put(movement(0.7))
        self.assertEqual(events.next(time.monotonic() + 1, stop)["action"], "down")
        self.assertEqual(events.next(time.monotonic() + 1, stop)["action"], "up")
        self.assertEqual(events.next(0, stop)["x"], 0.7)


class TestController(unittest.TestCase):
    def setUp(self):
        self.server = Mock(paired=True)
        self.server.send.return_value = True
        self.status = []
        self.ctrl = BridgeController(self.server, on_status=self.status.append)
        self.capture = Mock(running=True)
        self.capture.capture_stats.return_value = {}
        self.ctrl.capture = self.capture
        self.ctrl.configure(normalize_config({"pointer_rate_hz": 120}))
        self.caps()

    def caps(self, mouse=True, keyboard=True):
        self.server.on_message({"type": "capabilities", "payload": {"capabilities": {
            "pointerMove": mouse, "ime": keyboard, "pointerRateHz": 60,
        }}})

    def ack(self, accepted=True, route=1):
        self.server.on_message({"type": "ack", "payload": {
            "echoType": "mode", "accepted": accepted, "routeId": route,
        }})

    def test_no_suppression_before_matching_ack(self):
        self.ctrl.toggle()
        self.assertEqual(self.ctrl.sm.current, Mode.CONNECTING)
        self.capture.set_routing.assert_called_with(False, False)
        self.ack(route=7)
        self.ack(route=True)
        self.ack(route=1.0)
        self.capture.set_routing.assert_called_with(False, False)
        self.ack()
        self.capture.set_routing.assert_called_with(True, True, 1)
        self.assertEqual(self.ctrl.sm.current, Mode.PHONE_BOTH)
        self.assertAlmostEqual(self.ctrl.pointer_interval, 1 / 60)

    def test_no_auto_activation_and_no_late_ack(self):
        self.server.paired = False
        self.ctrl.toggle()
        self.assertEqual(self.ctrl.sm.current, Mode.LAPTOP)
        self.server.paired = True
        self.server.on_state("connected")
        self.caps()
        self.assertEqual(self.ctrl.sm.current, Mode.LAPTOP)
        self.ctrl.toggle()
        self.ctrl.emergency()
        self.ack(route=2)
        self.assertEqual(self.ctrl.sm.current, Mode.LAPTOP)
        self.capture.set_routing.assert_called_with(False, False)

    def test_rejection_or_permission_loss_is_safe(self):
        self.caps(mouse=False)
        self.ctrl.toggle()
        self.assertFalse(self.server.send.called)
        self.ctrl.set_mode(Mode.PHONE_KEYBOARD)
        self.ack(False)
        self.assertEqual(self.ctrl.sm.current, Mode.LAPTOP)
        self.caps()
        self.ctrl.toggle()
        self.ack(route=3)
        self.assertEqual(self.ctrl.sm.current, Mode.PHONE_BOTH)
        self.caps(keyboard=False)
        self.assertEqual(self.ctrl.sm.current, Mode.LAPTOP)
        self.capture.set_routing.assert_called_with(False, False)

    def test_failure_to_send_and_stale_input_are_safe(self):
        self.ctrl.toggle()
        self.ack()
        self.assertFalse(self.ctrl._forward({**movement(0.2), "tCaptureMonoNs": 1}))
        self.assertFalse(self.ctrl._forward(movement(0.2, route_id=99)))
        self.assertTrue(self.ctrl._forward(movement(0.2)))
        self.assertFalse(self.ctrl._forward(movement(0.2)))
        self.assertEqual(self.ctrl.metrics()["moves_sent"], 1)
        self.server.send.return_value = False
        self.ctrl._forward(movement(0.3))
        self.assertEqual(self.ctrl.sm.current, Mode.LAPTOP)

    def test_pause_and_disconnect_clear_all_input_and_capabilities(self):
        self.ctrl.toggle()
        self.ack()
        self.ctrl.set_mode(Mode.PAUSED)
        self.capture.set_routing.assert_called_with(False, False)
        self.assertFalse(self.ctrl._forward(movement(0.3)))
        self.assertEqual(self.ctrl.sm.current, Mode.PAUSED)
        self.server.on_state("disconnected")
        self.assertEqual(self.ctrl.capabilities, {})
        self.assertEqual(self.ctrl.sm.current, Mode.LAPTOP)

    def test_resume_only_reactivates_the_mode_that_was_paused(self):
        self.ctrl.set_mode(Mode.PHONE_MOUSE)
        self.ack()
        self.ctrl.set_mode(Mode.PAUSED)
        self.ctrl.toggle()
        self.assertEqual(self.ctrl.sm.current, Mode.CONNECTING)
        self.ack(route=3)
        self.assertEqual(self.ctrl.sm.current, Mode.PHONE_MOUSE)
        self.capture.set_routing.assert_called_with(False, True, 3)

    def test_latency_is_measured_from_an_echo_not_the_last_event(self):
        self.server.on_message({"type": "ack", "payload": {"echoType": "mode"}})
        self.assertIsNone(self.ctrl.metrics()["ack_rtt_ms"])
        with patch("inputbridge.controller.time.monotonic_ns", return_value=20_000_000):
            self.server.on_message({"type": "heartbeat", "payload": {"echoMonoNs": 5_000_000}})
        self.assertEqual(self.ctrl.metrics()["ack_rtt_ms"], 15)

    def test_one_way_link_failure_releases_input_before_idle_timeout(self):
        self.ctrl.toggle()
        self.ack()
        self.ctrl._worker = Mock()
        self.assertTrue(self.ctrl._forward(movement(0.5)))
        sent = self.ctrl._unconfirmed_since
        self.server.on_message({"type": "heartbeat", "payload": {"echoMonoNs": sent - 1}})
        self.server.on_message({"type": "heartbeat", "payload": {}})
        self.assertTrue(self.ctrl._forward(movement(0.8)))
        self.assertEqual(self.ctrl._unconfirmed_since, sent)
        with patch("inputbridge.controller.time.monotonic_ns", return_value=sent + 1_600_000_000):
            self.ctrl._check_health()
        self.server.abort.assert_called_once()
        self.assertEqual(self.ctrl.sm.current, Mode.LAPTOP)
        self.capture.set_routing.assert_called_with(False, False)

    def test_echo_after_unsampled_motion_keeps_route_alive(self):
        self.ctrl.toggle()
        self.ack()
        self.ctrl._worker = Mock()
        self.assertTrue(self.ctrl._forward(movement(0.4)))
        sent = self.ctrl._unconfirmed_since
        self.server.on_message({"type": "heartbeat", "payload": {"echoMonoNs": sent}})
        with patch("inputbridge.controller.time.monotonic_ns", return_value=sent + 1_600_000_000):
            self.ctrl._check_health()
        self.assertEqual(self.ctrl.sm.current, Mode.PHONE_BOTH)
        self.server.abort.assert_not_called()


class TestSettings(unittest.TestCase):
    def test_conflicting_shortcuts_and_invalid_colors(self):
        self.assertEqual(normalize("f4+shift+Ctrl"), "Ctrl+Shift+F4")
        self.assertEqual(normalize("Super+F9"), "Win+F9")
        for toggle in ("alt+CTRL+delete", "shift+unknown", "A", "Ctrl+Alt+F12", "Ctrl++A",
                       "Ctrl+Alt+Shift+F12", "Super+Tab"):
            self.assertTrue(validate(toggle, "Ctrl+F4"))
        self.assertEqual(normalize_config({"cursor_fill": "#zzzzzz"})["cursor_fill"], "#FFFFFF")

    def test_no_legacy_credential_in_settings(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "cfg.json"
            with patch("inputbridge.config.config_path", return_value=path):
                path.write_text(json.dumps({"paired_token": "stale", "default_mode": "PHONE_MOUSE"}))
                cfg = load_config()
                self.assertNotIn("paired_token", cfg)
                self.assertNotIn("stale", path.read_text())
                save_config(dict(cfg, paired_token="expired"))
                self.assertNotIn("paired_token", path.read_text())
                self.assertEqual(load_config()["default_mode"], "PHONE_MOUSE")
