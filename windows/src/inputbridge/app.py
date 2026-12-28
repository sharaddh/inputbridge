"""InputBridge desktop control panel for Windows and Linux."""
from __future__ import annotations

import ctypes
import queue
import sys
import time
import tkinter as tk
from collections import deque
from concurrent.futures import Future, ThreadPoolExecutor
from functools import partial
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

if __name__ == "__main__" and __package__ is None:
    sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from inputbridge.config import load_config, normalize_config, save_config
from inputbridge.controller import BridgeController, PHONE_MODES
from inputbridge.net_server import hotspot_gateway, is_lan_address, local_addresses
from inputbridge.routing_state import RoutingMode
from inputbridge.session import DesktopSession
from inputbridge.ui.diagnostics import DiagnosticsView, MAX_LOG_LINES
from inputbridge.ui.home import HomeView, MODE_NAMES
from inputbridge.ui.settings import SettingsView
from inputbridge.ui.theme import ThemeManager


class InputBridgeApp:
    def __init__(self) -> None:
        self.cfg = load_config()
        self.root = tk.Tk()
        self.root.title("InputBridge")
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        scale = max(1, self.root.winfo_fpixels("1i") / 100)
        width = min(round(830 * scale), self.root.winfo_screenwidth() - 20)
        height = min(round(700 * scale), self.root.winfo_screenheight() - 80)
        self.root.geometry(f"{width}x{height}")
        self.root.minsize(min(width, round(720 * scale)), min(height, 490))
        self.theme = ThemeManager(self.root, self.cfg)

        self.log_lines: deque[str] = deque(maxlen=MAX_LOG_LINES)
        self._updates: queue.SimpleQueue = queue.SimpleQueue()
        self._closed = False
        self._next_refresh = 0.0
        self._next_scan = time.monotonic() + 4
        self._scan: Future | None = None
        self._network = ThreadPoolExecutor(max_workers=1, thread_name_prefix="network-check")
        self.session = DesktopSession(self.cfg, self._log)
        self.server = self.session.server
        self.tray = None
        capture_factory = None
        if sys.platform == "win32":
            from inputbridge.tray import TrayIcon
            self.tray = TrayIcon(lambda cmd: self._updates.put(("tray", cmd)), self._log)
        else:
            from inputbridge.linux_native import linux_factory
            capture_factory = partial(linux_factory, self.root)
        self.controller = BridgeController(
            self.server, capture_factory=capture_factory, on_status=self._log,
            on_mode=lambda mode: self._updates.put(("mode", mode)),
            on_capabilities=lambda caps: self._updates.put(("capabilities", caps)),
        )
        self.controller.configure(self.cfg)
        self._build_ui()
        self.root.bind("<Configure>", self._resized, add="+")
        self._resize_timer = None

    def _build_ui(self) -> None:
        self._short_window = False
        body = self.body = ttk.Frame(self.root, padding=(18, 14, 18, 10))
        body.pack(fill=tk.BOTH, expand=True)
        header = self.header = ttk.Frame(body)
        header.pack(fill=tk.X)
        self.mark = tk.Canvas(header, width=36, height=36, bd=0, highlightthickness=0)
        self.mark.pack(side=tk.LEFT, padx=(0, 10))
        self.theme.subscribe(self._draw_mark)
        ttk.Label(header, text="InputBridge", style="Title.TLabel").pack(side=tk.LEFT)
        self.connection_label = ttk.Label(header, style="Status.TLabel")
        self.connection_label.pack(side=tk.RIGHT)
        self.notebook = ttk.Notebook(body)
        self.notebook.pack(fill=tk.BOTH, expand=True, pady=(6, 0))
        actions = {
            "focused_capture": bool(getattr(self.controller.capture, "focused_only", False)),
            "set_mode": self.controller.set_mode,
            "toggle": self.controller.toggle,
            "emergency": self.controller.emergency,
            "new_qr": lambda: self._forget(True),
            "listen": self.session.listen,
            "refresh": self._check_network,
            "hotspot": self._choose_hotspot,
            "network": lambda addr: self.session.networks(self.session.addresses, addr),
            "disconnect": self._disconnect,
            "shortcuts": lambda: self._open_settings("Shortcuts"),
            "devices": lambda: self._open_settings("Devices"),
            "save": self._save_settings,
            "revoke": lambda: self._forget(False),
            "export_log": self._export_log,
            "clear_log": self._clear_log,
        }
        self.home = HomeView(self.notebook, self.theme, actions)
        self.settings = SettingsView(self.notebook, self.theme, self.cfg, actions)
        self.diagnostics = DiagnosticsView(self.notebook, self.theme, actions)
        for page, name in ((self.home, "Home"), (self.settings, "Settings"), (self.diagnostics, "Diagnostics")):
            self.notebook.add(page, text=name)
        self.diagnostics.set_enabled(self.cfg["diagnostics_enabled"])
        footer = ttk.Frame(body)
        # A tiling compositor can give Tk less than its requested minimum.
        # Reserve space for recovery before giving the notebook its share.
        footer.pack(side=tk.BOTTOM, before=self.notebook, fill=tk.X, pady=(9, 0))
        self.feedback = ttk.Label(footer, style="Muted.TLabel", anchor=tk.W, width=1)
        self.feedback.pack(side=tk.LEFT, expand=True, fill=tk.X)
        self.return_button = ttk.Button(footer, text="Return input here", style="Danger.TButton",
                                        command=self.controller.emergency)
        self.return_button.pack(side=tk.RIGHT, padx=(10, 0))
        footer.bind("<Configure>", lambda event: self.feedback.configure(wraplength=max(160, event.width - 200)))

    def _draw_mark(self, palette) -> None:
        self.mark.configure(bg=palette.bg)
        self.mark.delete("all")
        self.mark.create_oval(0, 0, 36, 36, fill=palette.accent, outline="")
        self.mark.create_polygon(10, 8, 28, 18, 20, 20, 16, 28, fill=palette.accent_on)

    def _resized(self, event) -> None:
        if event.widget is not self.root:
            return
        short = event.height < 420
        if short != self._short_window:
            self._short_window = short
            if short:
                self.header.pack_forget()
                self.body.configure(padding=(10, 0, 10, 6))
            else:
                self.header.pack(fill=tk.X, before=self.notebook)
                self.body.configure(padding=(18, 14, 18, 10))
        if self.tray:
            if self._resize_timer is not None:
                self.root.after_cancel(self._resize_timer)
            self._resize_timer = self.root.after(100, self.controller.capture.refresh_screen)

    def _log(self, message: str) -> None:
        # The main thread alone calls Tk. In particular, do not invoke Tk.after
        # while holding a network or controller lock.
        self._updates.put(("status", message))

    def _drain(self) -> bool:
        dirty = False
        for _ in range(100):
            try:
                event, value = self._updates.get_nowait()
            except queue.Empty:
                break
            dirty = True
            if event == "tray":
                self._tray_command(value)
                if self._closed:
                    break
            elif event == "status":
                line = str(value).strip()
                self.feedback.configure(text=line)
                if self.cfg["diagnostics_enabled"]:
                    self.log_lines.append(line)
                    self.diagnostics.append(line)
            elif event == "capabilities":
                self.diagnostics.set_capabilities(value)
            elif event == "mode":
                self.feedback.configure(text=MODE_NAMES[value])
                if self.tray and self.tray.running:
                    self.tray.set_tip(f"InputBridge · {MODE_NAMES[value]}")
                    if value != RoutingMode.CONNECTING and self.cfg["notifications"]:
                        self.tray.notify(MODE_NAMES[value])
        return dirty

    def _refresh(self) -> None:
        server, ctrl = self.server, self.controller
        if server.connected:
            text, color = "Connected", self.theme.palette.success
        elif server.hotspot:
            text, color = "Phone hotspot", self.theme.palette.accent
        elif server.listening:
            text, color = ("Waiting for phone" if server.enrolled else "Ready to pair"), self.theme.palette.accent
        else:
            text, color = "Offline", self.theme.palette.muted
        self.connection_label.configure(text=text, foreground=color)
        self.home.render(self.session, ctrl.sm.current, self.cfg, ctrl.capabilities,
                         {mode: ctrl.unavailable_reason(mode) for mode in PHONE_MODES})
        self.diagnostics.set_status(server.connected, server.enrolled, server.port, self.cfg["device_name"],
                                    server.listening, server.host, server.hotspot)
        self.diagnostics.set_metrics(ctrl.metrics())
        if self.tray and not self.tray.running and self.root.state() == "withdrawn":
            self.root.deiconify()

    def _check_network(self) -> None:
        if self._scan is None and not self.server.connected:
            self._scan = self._network.submit(local_addresses)
        self._next_scan = time.monotonic() + 4

    def _poll(self) -> None:
        dirty = self._drain()
        if self._closed:
            return
        if not self.tray:
            self.controller.capture.sync()
        dirty |= self.session.poll()
        now = time.monotonic()
        if self._scan is not None and self._scan.done():
            addresses = self._scan.result()
            self._scan = None
            self.session.networks(addresses)
            dirty = True
        if now >= self._next_scan:
            self._check_network()
        if dirty or now >= self._next_refresh:
            self._refresh()
            self._next_refresh = now + 0.35
        self.root.after(25, self._poll)

    def _disconnect(self) -> None:
        self.controller.emergency()
        self.session.disconnect()
        self._refresh()

    def _choose_hotspot(self) -> None:
        server = self.server
        if self.session.busy or server.connected or self.session.unreadable or not server.host:
            return
        if server.hotspot:
            self.session.listen()
            self._refresh()
            return
        host = server.host
        phone = simpledialog.askstring(
            "Phone hotspot",
            "Use this only when your Android phone provides the Wi-Fi.\n"
            f"This computer ({host}) will connect to the phone on TCP {server.port}.\n\n"
            "Confirm the hotspot address (your Wi-Fi gateway).",
            initialvalue=hotspot_gateway(host), parent=self.root,
        )
        if phone is None:
            return
        phone = phone.strip()
        if host != server.host or server.connected:
            self._log("The connection changed. Check the new address and try again.")
            return
        if not is_lan_address(phone) or phone == host or server.port < 1024:
            messagebox.showerror("Check hotspot details",
                "Use the phone’s private IPv4 address and an InputBridge port above 1023.", parent=self.root)
            return
        self.session.listen(phone)
        self._refresh()

    def _forget(self, renew: bool) -> None:
        if self.session.busy:
            return
        if self.server.enrolled or self.session.unreadable:
            prompt = "This will disconnect the phone and remove its saved access."
            if renew:
                prompt += " You will need to scan a new code."
            if not messagebox.askokcancel("Replace pairing" if renew else "Forget phone", prompt, parent=self.root):
                return
        self.controller.emergency()
        self.session.forget(renew)
        self.notebook.select(self.home)
        self._refresh()

    def _save_settings(self, settings: dict) -> bool:
        new_cfg = normalize_config(settings)
        if self.server.host:
            new_cfg["host"] = self.server.host
        try:
            save_config(new_cfg)
        except OSError:
            messagebox.showerror("InputBridge", "Could not save settings. Check your home directory permissions.")
            return False
        self.cfg.update(new_cfg)
        self.theme.clear_preview()
        self.server.device_name = self.cfg["device_name"]
        self.controller.configure(self.cfg)
        self.diagnostics.set_enabled(self.cfg["diagnostics_enabled"])
        if not self.cfg["diagnostics_enabled"]:
            self._clear_log()
        self._log("Settings saved.")
        self._refresh()
        return True

    def _export_log(self) -> None:
        if not self.log_lines:
            self._log("No status entries to export.")
            return
        path = filedialog.asksaveasfilename(title="Export InputBridge log", defaultextension=".txt",
                                            initialfile="inputbridge-diagnostics.txt",
                                            filetypes=(("Text files", "*.txt"), ("All files", "*.*")))
        if path:
            try:
                Path(path).write_text("\n".join(self.log_lines), encoding="utf-8")
                self._log("Status log exported.")
            except OSError as exc:
                messagebox.showerror("InputBridge", f"Could not export the log. {exc}")

    def _clear_log(self) -> None:
        self.log_lines.clear()
        self.diagnostics.clear()

    def _open_settings(self, section: str | None = None) -> None:
        self.root.deiconify()
        self.root.lift()
        self.notebook.select(self.settings)
        if section:
            self.settings.select_tab(section)

    def _tray_command(self, command: str) -> None:
        if command == "open":
            self.root.deiconify()
            self.root.lift()
        elif command == "phone":
            self.controller.set_mode(self.controller.desired_phone_mode)
        elif command == "laptop":
            self.controller.set_mode(RoutingMode.LAPTOP)
        elif command == "pause":
            self.controller.set_mode(RoutingMode.PAUSED)
        elif command == "settings":
            self._open_settings()
        elif command == "exit":
            self._on_close()

    def run(self) -> None:
        try:
            if self.tray:
                self.tray.start()
            self.controller.start()
            self.session.start()
            if (self.cfg["start_minimized"] and self.tray and self.tray.running
                    and self.server.enrolled and self.server.listening):
                self.root.withdraw()
            self._poll()
            self.root.mainloop()
        finally:
            self._on_close()

    def _on_close(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            self.controller.stop()
            self.session.close()
            self._network.shutdown(wait=False, cancel_futures=True)
            if self.tray:
                self.tray.stop()
            if self.server.host and self.cfg["host"] != self.server.host:
                self.cfg["host"] = self.server.host
                save_config(self.cfg)
        finally:
            self.root.destroy()


def main() -> int:
    if sys.platform == "win32":
        # Obtain physical virtual-desktop coordinates even on mixed-DPI monitors.
        try:
            ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except AttributeError:
            ctypes.windll.user32.SetProcessDPIAware()
    elif not sys.platform.startswith("linux"):
        print("InputBridge supports Windows and Linux desktops.", file=sys.stderr)
        return 2
    try:
        InputBridgeApp().run()
    except (OSError, RuntimeError, tk.TclError) as exc:
        print(f"InputBridge could not start. {exc}", file=sys.stderr)
        if sys.platform == "win32":
            ctypes.windll.user32.MessageBoxW(None, str(exc), "InputBridge", 0x10)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
