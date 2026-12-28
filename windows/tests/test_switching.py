"""Regression tests for global mode switches. These do not install OS hooks."""
from __future__ import annotations

import sys
import threading
import unittest
from unittest.mock import Mock, patch

from inputbridge.capture import Capture, VK_CAPITAL, VK_GRAVE
from inputbridge.config import normalize_config
from inputbridge.controller import BridgeController
from inputbridge.input_capture import InputCapture, KBDLLHOOKSTRUCT
from inputbridge.routing_state import RoutingMode as Mode

SHIFT_L, SHIFT_R, CTRL, ALT = 0xA0, 0xA1, 0xA2, 0xA4


class SwitchTests(unittest.TestCase):
    def setUp(self):
        self.modes = []
        self.emergency = Mock()
        self.source = Capture(Mock(), self.emergency)
        self.source.on_mode_toggle = self.modes.append

    def key(self, vk, down=True, text=""):
        return self.source._process_key(vk, down, text=text)

    def test_both_shift_keys_chord_order_and_auto_repeat(self):
        for shift in (SHIFT_L, SHIFT_R):
            for keys, expected in (
                ((VK_CAPITAL,), Mode.PHONE_BOTH),
                ((VK_GRAVE,), Mode.PHONE_MOUSE),
                ((VK_CAPITAL, VK_GRAVE), Mode.PHONE_KEYBOARD),
                ((VK_GRAVE, VK_CAPITAL), Mode.PHONE_KEYBOARD),
            ):
                for releases in (keys, tuple(reversed(keys))):
                    with self.subTest(keys=keys, releases=releases):
                        self.modes.clear()
                        self.key(shift)
                        for key in keys:
                            self.assertTrue(self.key(key))
                            self.assertTrue(self.key(key))  # OS key repeat
                        self.assertEqual(self.modes, [])
                        self.key(shift, False)
                        for key in releases:
                            self.assertTrue(self.key(key, False))
                        self.assertEqual(self.modes, [expected])
                        self.assertFalse(self.source._phone_caps)
                        self.assertFalse(self.source._mods())
                        self.assertFalse(self.source._shortcuts_down)
                        self.assertEqual(self.source.capture_stats()["queue_depth"], 0)

    def test_disconnected_shortcuts_leave_typing_local(self):
        self.source.set_available(False)
        for key in (SHIFT_L, VK_GRAVE, VK_CAPITAL):
            self.assertFalse(self.key(key))
        for key in (VK_CAPITAL, VK_GRAVE, SHIFT_L):
            self.assertFalse(self.key(key, False))
        self.assertFalse(self.modes)
        self.assertFalse(self.source._phone_caps)

    def test_disconnect_or_panic_cancels_a_partially_held_switch(self):
        self.key(SHIFT_L)
        self.key(VK_CAPITAL)
        self.source.set_available(False)
        self.source.set_available(True)
        self.key(VK_CAPITAL, False)
        self.key(VK_GRAVE)
        self.key(CTRL)
        self.key(ALT)
        self.key(0x7B)
        self.key(VK_GRAVE, False)
        self.assertEqual(self.modes, [])
        self.emergency.assert_called_once()

    def test_caps_is_case_only_and_shift_inverts_it(self):
        self.source.set_routing(True, True, 23)
        def press(vk, text=""):
            self.assertTrue(self.key(vk, text=text))
            self.assertTrue(self.key(vk, False))
        press(65, "a")
        self.key(VK_CAPITAL)
        self.key(VK_CAPITAL)
        self.key(VK_CAPITAL, False)
        press(65, "a")
        self.key(SHIFT_R)
        press(65, "A")
        press(49, "!")
        self.key(SHIFT_R, False)
        press(VK_CAPITAL)
        press(65, "a")
        press(VK_GRAVE, "`")
        self.assertEqual(self.modes, [])
        self.assertEqual(self.source.routing(), (True, True))
        self.assertEqual(self.source.capture_stats()["queue_depth"], 6)
        keys = [self.source.events.next(0, threading.Event()) for _ in range(6)]
        self.assertEqual([item["char"] for item in keys], ["a", "A", "a", "!", "a", "`"])
        self.assertTrue(keys[2]["shift"])

    @patch("inputbridge.input_capture.IS_WINE", True)
    def test_wine_lock_resync_pairs_do_not_split_a_chord(self):
        cap = InputCapture(Mock(), Mock())
        cap.on_mode_toggle = self.modes.append
        for vk, down, timestamp in (
            (SHIFT_L, 1, 1), (VK_CAPITAL, 1, 2), (VK_CAPITAL, 1, 3), (VK_CAPITAL, 0, 3),
            (VK_GRAVE, 1, 3), (VK_GRAVE, 0, 4), (VK_CAPITAL, 0, 5),
            (VK_CAPITAL, 1, 6), (VK_CAPITAL, 0, 6), (SHIFT_L, 0, 6),
        ):
            cap._key(KBDLLHOOKSTRUCT(vk, 0, 0, timestamp, 0), bool(down))
        self.assertEqual(self.modes, [Mode.PHONE_KEYBOARD])
        self.assertFalse(cap._mods())
        self.assertFalse(cap._switch_keys)


class SwitchControllerTests(unittest.TestCase):
    def test_dedicated_switches_override_profile_and_ignore_late_ack(self):
        server = Mock(paired=True)
        server.send.return_value = True
        controller = BridgeController(server, capture_factory=Capture)
        controller.capture.running = True
        controller.configure(normalize_config({"default_mode": "PHONE_MOUSE"}))
        server.on_message({"type": "capabilities", "payload": {
            "capabilities": {"ime": True, "pointerMove": True},
        }})
        controller.toggle_mode(Mode.PHONE_BOTH)
        controller.toggle_mode(Mode.PHONE_KEYBOARD)
        def ack(route):
            server.on_message({"type": "ack", "payload": {
                "echoType": "mode", "routeId": route, "accepted": True,
            }})
        ack(1)
        self.assertEqual(controller.capture.routing(), (False, False))
        ack(2)
        self.assertEqual(controller.capture.routing(), (True, False))
        controller.toggle_mode(Mode.PHONE_KEYBOARD)
        self.assertEqual(controller.sm.current, Mode.LAPTOP)
        controller.toggle_mode(Mode.PHONE_MOUSE)
        ack(4)
        self.assertEqual(controller.capture.routing(), (False, True))
        server.on_state("disconnected")
        self.assertFalse(controller.capture._available)
        self.assertEqual(controller.capture.routing(), (False, False))

    def test_unavailable_device_cannot_start_or_displace_valid_route(self):
        server = Mock(paired=True)
        controller = BridgeController(server, capture_factory=Capture)
        controller.capture.running = True
        server.on_message({"type": "capabilities", "payload": {"capabilities": {"ime": True}}})
        controller.toggle_mode(Mode.PHONE_BOTH)
        server.send.assert_not_called()
        controller.toggle_mode(Mode.PHONE_KEYBOARD)
        server.on_message({"type": "ack", "payload": {
            "echoType": "mode", "routeId": 1, "accepted": True,
        }})
        controller.toggle_mode(Mode.PHONE_MOUSE)
        self.assertEqual(controller.capture.routing(), (True, False))
        server.on_message({"type": "capabilities", "payload": {"capabilities": {"locked": True}}})
        self.assertEqual(controller.capture.routing(), (False, False))
        self.assertFalse(controller.capture._available)


@unittest.skipUnless(sys.platform.startswith("linux"), "Linux backend")
class NativeLinuxTests(unittest.TestCase):
    def setUp(self):
        from inputbridge.linux_native import NativeCapture
        self.source = NativeCapture("wayland", Mock(), Mock())
        self.source.set_available(True)
        self.source._keys = self.source._wanted
        self.modes = []
        self.source.on_mode_toggle = self.modes.append

    def test_hyprland_caps_modifier_and_keyboard_chord(self):
        keys = self.source._keys
        self.assertEqual([key.hyprland for key in keys[:3]],
                         ["SHIFT + CAPS + code:66", "SHIFT + code:49", "SHIFT + CAPS + code:49"])
        for key in (0, 2):
            self.source._shortcut(key, True)
        for key in (2, 0):
            self.source._shortcut(key, False)
        self.assertEqual(self.modes, [Mode.PHONE_KEYBOARD])

    def test_invalid_shortcut_text_never_reaches_compositor(self):
        from inputbridge.linux_shortcuts import bindings
        with self.assertRaises(ValueError):
            bindings('Ctrl+F8") end', "Ctrl+Alt+Esc", True)
        self.assertNotIn("Caps_Lock", bindings("Ctrl+F8", "Alt+F9", False)[-1].x11)

    def test_x11_registers_keyboard_only_chord(self):
        from inputbridge.linux_shortcuts import bindings
        keys = bindings("Ctrl+F8", "Alt+F9", False)
        self.assertEqual((keys[2].action, keys[2].x11), ("keyboard", "1:grave"))

    def test_handled_device_only_and_edge_click_order(self):
        source = self.source
        source.set_routing(False, True, 9)
        source._shown = source._route
        for event in (b"key 38 1 a 97", b"point -0.2 1.1", b"button left 1", b"button left 0",
                      b"wheel 0 -120", b"wheel 1 60"):
            source._event(event)
        self.assertEqual(source.capture_stats()["queue_depth"], 4)
        actions = [source.events.next(0, threading.Event()) for _ in range(4)]
        self.assertEqual([p["action"] for p in actions], ["down", "up", "wheel", "wheel"])
        self.assertTrue(all((p["routeId"], p["x"], p["y"]) == (9, 0, 1) for p in actions))
        self.assertEqual([p["delta"] for p in actions[-2:]], [-120, 60])
        self.assertTrue(actions[-1]["horizontal"])

    def test_queued_events_from_previous_helper_are_discarded(self):
        source = self.source
        old = Mock()
        old.read.return_value = [b"key 38 1 a 97", b"button left 1", b"point 0 0"]
        source._active = old
        source._shown = True, True, 1
        source.set_routing(True, True, 2)
        source._read_events(old)
        self.assertFalse(source._physical)
        self.assertEqual(source.capture_stats()["moves_captured"], 0)
        self.assertEqual(source.capture_stats()["queue_depth"], 0)

    def test_right_alt_and_altgr_are_distinct(self):
        source = self.source
        source.set_routing(True, False, 7)
        source._shown = source._route
        for symbol in ("Alt_R", "ISO_Level3_Shift"):
            for raw in (f"key 108 1 {symbol} 0", "key 26 1 e 8364", "key 26 0 e 0", f"key 108 0 {symbol} 0"):
                source._event(raw.encode())
        self.assertEqual(source.capture_stats()["queue_depth"], 2)
        keys = [source.events.next(0, threading.Event()) for _ in range(2)]
        self.assertTrue(all(k["alt"] for k in keys))
        self.assertFalse(keys[0]["ctrl"])
        self.assertTrue(keys[1]["ctrl"])
        self.assertEqual(keys[1]["char"], "€")
