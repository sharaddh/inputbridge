"""Opt-in UI tests. Run on a disposable display with INPUTBRIDGE_TEST_DESKTOP=1."""
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch


@unittest.skipUnless(os.getenv("INPUTBRIDGE_TEST_DESKTOP") == "1" and sys.platform.startswith("linux"),
                     "Requires an isolated Linux display")
class TestDesktop(unittest.TestCase):
    def setUp(self):
        import tkinter as tk
        from inputbridge.app import InputBridgeApp
        self.tk = tk
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for name, result in (("inputbridge.config.config_path", Path(folder.name) / "config.json"),
                             ("inputbridge.session.config_path", Path(folder.name) / "config.json"),
                             ("inputbridge.session.local_addresses", ["127.0.0.1"])):
            mock = patch(name, return_value=result)
            mock.start()
            self.addCleanup(mock.stop)
        self.app = InputBridgeApp()
        self.root = self.app.root
        self.failures = []
        self.root.report_callback_exception = lambda kind, exc, trace: self.failures.append(exc)
        self.addCleanup(self.app._on_close)
        self.capture = self.app.controller.capture
        self.capture.start()
        self.root.update()
        self.root.focus_force()
        self.root.update()

    def tearDown(self):
        self.assertEqual(self.failures, [])

    def test_home_and_network_actions(self):
        self.app.server.port = 0
        self.app.session.start()
        self.app._refresh()
        self.root.update()
        self.assertTrue(self.app.home.code.winfo_ismapped())
        self.assertTrue(self.app.home.code.find_all())
        self.app._disconnect()
        self.root.update()
        self.assertFalse(self.app.home.code.winfo_ismapped())
        self.assertFalse(self.app.home.code.find_all())
        self.assertFalse(self.app.server.listening)

    def test_countdown_reuses_commands_and_stops_listening(self):
        self.app.server.port = 0
        self.app.session.start()
        self.app._refresh()
        button = self.app.home.secondary
        command = button.cget("command")
        for _ in range(10):
            self.app.server._expires -= 1
            self.app._refresh()
        self.assertEqual(button.cget("command"), command)
        button.invoke()
        self.assertFalse(self.app.server.listening)
        self.assertFalse(self.app.home.code.find_all())

    def test_settings_apply_real_bindings_profile_and_validation(self):
        self.app._open_settings("Appearance")
        view = self.app.settings
        view.vars["cursor_fill"].set("#2")
        self.assertTrue(view.validate())
        view.vars["cursor_fill"].set("#237DAB")
        view.vars["profile"].set("Navigation")
        self.assertEqual(view.collect()["default_mode"], "PHONE_MOUSE")
        view.vars["pointer_rate_hz"].set("60 Hz")
        self.assertEqual(view.collect()["profile"], "custom")
        view.vars["scroll_direction"].set("Reverse")
        view.vars["override_phone"].set(True)
        view.vars["toggle_shortcut_display"].set("f8+ctrl")
        view.vars["connection_timeout"].set("x")
        self.assertTrue(view.validate())
        view.vars["connection_timeout"].set(4.5)
        self.assertFalse(view.validate())
        view._save()
        self.assertEqual(self.app.controller._preferences["scrollDirection"], -1)
        self.assertEqual(self.app.controller.pointer_interval, 1 / 60)
        self.assertEqual(self.app.server.timeout, 4.5)
        self.assertTrue(self.capture._bindings[0].matches(119, frozenset(["Ctrl"])))

    def test_linux_focus_and_real_tk_keyboard_events(self):
        self.capture.set_routing(True, False, 4)
        self.capture.sync()
        self.root.update()
        window = self.capture.surface
        self.assertIsNotNone(window)
        window.focus_force()
        self.root.update()
        for key in ("<KeyPress-Control_L>", "<KeyPress-c>", "<KeyRelease-c>", "<KeyRelease-Control_L>"):
            window.event_generate(key)
        self.root.update()
        self.assertEqual(self.capture.capture_stats()["queue_depth"], 1)
        key = self.capture.events.next(0, threading.Event())
        self.assertEqual((key["vk"], key["ctrl"], key["routeId"]), (67, True, 4))
        # The control surface hasn't closed yet, but a key targeting the
        # local settings window must never reach the phone.
        from types import SimpleNamespace
        self.assertIsNone(self.capture._press(SimpleNamespace(widget=self.root)))
        self.assertEqual(self.capture.capture_stats()["queue_depth"], 0)
        self.root.focus_force()
        self.root.update()
        self.assertIsNone(self.capture.surface)
        self.assertEqual(self.capture.routing(), (False, False))

    def test_closing_surface_cancels_delayed_focus_check(self):
        self.capture.set_routing(True, False, 5)
        self.capture.sync()
        scheduled = self.capture._focus_check
        self.assertIsNotNone(scheduled)
        self.capture.set_routing(False, False)
        self.capture.sync()
        self.assertNotIn(scheduled, self.root.tk.call("after", "info"))
        self.capture._lost_focus(None)
        scheduled = self.capture._focus_check
        self.capture.stop()
        self.assertNotIn(scheduled, self.root.tk.call("after", "info"))

    def test_linux_auto_repeat_is_distinct_from_two_pastes(self):
        self.capture.set_routing(True, False, 5)
        self.capture.sync()
        self.root.update()
        window = self.capture.surface
        window.focus_force()
        self.root.update()
        for key, stamp in (("KeyPress-Control_L", 1), ("KeyPress-v", 2),
                           ("KeyRelease-v", 600), ("KeyPress-v", 600),
                           ("KeyRelease-v", 650), ("KeyPress-v", 750),
                           ("KeyRelease-v", 800), ("KeyRelease-Control_L", 810)):
            window.event_generate(f"<{key}>", time=stamp)
        self.root.update()
        self.assertEqual(self.capture.capture_stats()["queue_depth"], 3)
        events = [self.capture.events.next(0, threading.Event()) for _ in range(3)]
        self.assertEqual([event["repeat"] for event in events], [False, True, False])
        self.assertTrue(all(event["vk"] == 86 and event["ctrl"] for event in events))
        self.assertFalse(self.capture._mods())

    def test_switch_shortcut_preserves_letter_case_for_both_lock_states(self):
        from types import SimpleNamespace
        cap = self.capture
        cap.on_toggle = lambda: cap.set_routing(True, False, 5)
        for initial in (False, True):
            self.root.focus_force()
            self.root.update()
            self.root.event_generate("<KeyPress-Shift_L>")
            self.root.event_generate("<KeyPress-Caps_Lock>", state=1 | (2 if initial else 0))
            self.root.event_generate("<KeyRelease-Caps_Lock>")
            self.root.event_generate("<KeyRelease-Shift_L>")
            cap.sync()
            self.root.update()
            for char in ("a", "A"):
                event = SimpleNamespace(widget=cap.surface, char=char, keysym=char,
                                        keycode=38, state=0 if initial else 2, time=0)
                self.assertEqual(cap._press(event), "break")
                cap._release(event)
                self.assertGreater(cap.capture_stats()["queue_depth"], 0)
                self.assertEqual(cap.events.next(0, threading.Event())["char"], char.swapcase())
            cap.set_routing(False, False)
            cap.sync()
            self.assertIsNone(cap._caps_before_switch)

    def test_linux_mouse_edges_click_wheel_and_exit(self):
        from inputbridge.routing_state import RoutingMode
        self.app.controller.sm.set_mode(RoutingMode.PHONE_MOUSE)
        self.capture.set_routing(False, True, 2)
        self.capture.sync()
        self.root.update()
        window = self.capture.surface
        window.focus_force()
        self.root.update()
        canvas = window.winfo_children()[0]
        self.assertGreater(self.capture.capture_stats()["moves_captured"], 0)
        canvas.event_generate("<Motion>", x=10, y=10)
        for key in ("<ButtonPress-1>", "<ButtonRelease-1>", "<ButtonPress-4>"):
            canvas.event_generate(key, x=canvas.winfo_width() - 1, y=0)
        self.assertEqual(self.capture.capture_stats()["queue_depth"], 3)
        for action in ("down", "up", "wheel"):
            event = self.capture.events.next(0, threading.Event())
            self.assertEqual((event["action"], event["x"], event["y"]), (action, 1.0, 0.0))
        window.event_generate("<KeyPress-Caps_Lock>")
        self.capture.sync()
        self.root.update()
        self.assertIsNone(self.capture.surface)
        self.assertEqual(self.app.controller.sm.current, RoutingMode.LAPTOP)

    def test_status_log_is_bounded_and_can_be_disabled(self):
        from inputbridge.ui.diagnostics import MAX_LOG_LINES
        for i in range(MAX_LOG_LINES + 15):
            self.app._log(f"sample {i}")
        while self.app._drain():
            pass
        widget = self.app.diagnostics.log_text
        self.assertEqual(len(self.app.log_lines), MAX_LOG_LINES)
        self.assertEqual(len(widget.get("1.0", "end").strip().splitlines()), MAX_LOG_LINES)
        self.app._save_settings(dict(self.app.cfg, diagnostics_enabled=False))
        self.app._log("No log")
        self.app._drain()
        self.assertFalse(self.app.log_lines)
        self.assertFalse(widget.get("1.0", "end").strip())
