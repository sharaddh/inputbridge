"""Pairing, network selection and explicit input routing."""
from __future__ import annotations

import math
import sys
import tkinter as tk
from tkinter import ttk

from inputbridge.qrcode import make_matrix
from inputbridge.routing_state import RoutingMode as Mode
from inputbridge.ui.widgets import Card, ScrolledFrame, wrap_on_resize

MODE_NAMES = {
    Mode.LAPTOP: "Input on this computer",
    Mode.PHONE_BOTH: "Keyboard and mouse on phone",
    Mode.PHONE_KEYBOARD: "Typing on phone",
    Mode.PHONE_MOUSE: "Mouse on phone",
    Mode.PAUSED: "Phone control paused",
    Mode.CONNECTING: "Waiting for phone confirmation…",
    Mode.ERROR_SAFE: "Local input restored",
}
ROUTES = {
    Mode.PHONE_BOTH: "Keyboard + mouse",
    Mode.PHONE_KEYBOARD: "Keyboard only",
    Mode.PHONE_MOUSE: "Mouse only",
}


class HomeView(ttk.Frame):
    def __init__(self, master, theme, actions):
        super().__init__(master)
        self.actions = actions
        self.theme = theme
        self._mode = Mode.LAPTOP
        self._pair_actions = {}
        self._last_qr = None
        self._last_state = None
        page = ScrolledFrame(self, theme)
        page.pack(fill=tk.BOTH, expand=True)
        host = page.inner
        host.configure(padding=(12, 14))
        host.columnconfigure(0, weight=1)
        self.pair = Card(host, theme, padding=(20, 18))
        self.pair.grid(row=0, column=0, sticky="ew")
        self._build_pair(self.pair.body)
        self.routes = Card(host, theme, padding=(20, 18))
        self.routes.grid(row=0, column=0, sticky="ew")
        self._build_routes(self.routes.body)
        self.network = Card(host, theme)
        self.network.grid(row=1, column=0, sticky="ew", pady=(12, 0))
        self._build_network(self.network.body)
        self.warning = ttk.Label(host, style="Warning.TLabel", justify=tk.LEFT)
        self.warning.grid(row=2, column=0, sticky="ew", pady=(8, 0))
        wrap_on_resize(self.warning, host, inset=30)

        keys = Card(host, theme)
        keys.grid(row=3, column=0, sticky="ew", pady=(12, 0))
        bar = ttk.Frame(keys.body, style="Card.TFrame")
        bar.pack(fill=tk.X)
        ttk.Label(bar, text="Shortcuts", style="CardTitle.TLabel").pack(side=tk.LEFT)
        ttk.Button(bar, text="Edit shortcuts", style="Secondary.TButton",
                   command=actions["shortcuts"]).pack(side=tk.RIGHT)
        self.keys = ttk.Label(keys.body, style="Card.TLabel", justify=tk.LEFT)
        self.keys.pack(anchor=tk.W, pady=(6, 0))
        wrap_on_resize(self.keys, keys.body)
        info = "Caps Lock also brings control back while the phone is active."
        if sys.platform.startswith("linux"):
            info = "Keep InputBridge focused on Linux. Caps Lock or leaving the control window returns input."
        self._hint(keys.body, info)
        self.routes.grid_remove()
        self.warning.grid_remove()

    @staticmethod
    def _hint(parent, text=""):
        label = ttk.Label(parent, text=text, style="CardMuted.TLabel", justify=tk.LEFT)
        label.pack(anchor=tk.W, pady=(5, 0))
        wrap_on_resize(label, parent)
        return label

    def _build_pair(self, parent):
        self.code = tk.Canvas(parent, bd=0, highlightthickness=0, bg="white")
        self.copy = ttk.Frame(parent, style="Card.TFrame")
        self.copy.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.pair_title = ttk.Label(self.copy, style="Hero.TLabel", justify=tk.LEFT)
        self.pair_title.pack(anchor=tk.W)
        wrap_on_resize(self.pair_title, self.copy)
        self.instructions = ttk.Label(self.copy, style="Card.TLabel", justify=tk.LEFT)
        self.instructions.pack(anchor=tk.W, pady=(12, 4))
        wrap_on_resize(self.instructions, self.copy)
        self.expiry = self._hint(self.copy)
        row = ttk.Frame(self.copy, style="Card.TFrame")
        row.pack(fill=tk.X, pady=(14, 0))
        self.pair_button = ttk.Button(row, style="Primary.TButton")
        self.pair_button.pack(side=tk.LEFT, padx=(0, 8))
        self.secondary = ttk.Button(row, style="Secondary.TButton")
        self.secondary.pack(side=tk.LEFT)
        for button in (self.pair_button, self.secondary):
            button.configure(command=lambda b=button: self.actions[self._pair_actions[b]]())

    def _build_routes(self, parent):
        top = ttk.Frame(parent, style="Card.TFrame")
        top.pack(fill=tk.X)
        self.phone_label = ttk.Label(top, style="CardTitle.TLabel", width=1)
        self.phone_label.pack(side=tk.LEFT, expand=True, fill=tk.X)
        ttk.Button(top, text="Disconnect", style="Danger.TButton",
                   command=self.actions["disconnect"]).pack(side=tk.RIGHT)
        self.pause = ttk.Button(top, text="Pause", style="Secondary.TButton",
                                command=lambda: self.actions["toggle"]() if self._mode == Mode.PAUSED
                                else self.actions["set_mode"](Mode.PAUSED))
        self.pause.pack(side=tk.RIGHT, padx=(0, 8))
        self.route_title = ttk.Label(parent, style="Hero.TLabel", justify=tk.LEFT)
        self.route_title.pack(anchor=tk.W, pady=(14, 4))
        wrap_on_resize(self.route_title, parent)
        self.readiness = ttk.Label(parent, style="Card.TLabel")
        self.readiness.pack(anchor=tk.W)
        self.help = self._hint(parent)
        row = ttk.Frame(parent, style="Card.TFrame")
        row.pack(fill=tk.X, pady=(16, 6))
        self.buttons = {}
        for i, (mode, name) in enumerate(ROUTES.items()):
            row.columnconfigure(i, weight=1, uniform="routes")
            button = ttk.Button(row, text=name, command=lambda m=mode:
                                self.actions["set_mode"](Mode.LAPTOP if self._mode == m else m))
            button.grid(row=0, column=i, sticky="nsew", padx=(0 if i == 0 else 6, 0))
            self.buttons[mode] = button
        self._hint(parent, "Ctrl+C / Ctrl+V use the phone clipboard. Super opens Home. Alt+Tab opens recent apps.")

    def _build_network(self, parent):
        self.address = tk.StringVar()
        self.host = ttk.Combobox(parent, textvariable=self.address, width=16, state="readonly")
        self.host.bind("<<ComboboxSelected>>", lambda _: self.actions["network"](self.address.get()))
        ttk.Label(parent, text="Local address", style="CardTitle.TLabel").pack(side=tk.LEFT, padx=(0, 12))
        self.host.pack(side=tk.LEFT)
        self.port = ttk.Label(parent, style="CardMuted.TLabel")
        self.port.pack(side=tk.LEFT, padx=(10, 0))
        ttk.Button(parent, text="Refresh", style="Secondary.TButton",
                   command=self.actions["refresh"]).pack(side=tk.RIGHT)
        ttk.Button(parent, text="Devices", style="Secondary.TButton",
                   command=self.actions["devices"]).pack(side=tk.RIGHT, padx=(0, 6))

    def _draw_qr(self, payload):
        if payload == self._last_qr:
            return
        self.code.delete("all")
        self.code.pack_forget()
        self._last_qr = payload
        if not payload:
            return
        matrix = make_matrix(payload)
        # Use integer pixels, a four-module quiet zone and no Canvas outlines.
        unit = max(5, round(self.winfo_fpixels("1i") / 19))
        size = unit * (len(matrix) + 8)
        self.code.configure(width=size, height=size)
        for y, row in enumerate(matrix, 4):
            for x, bit in enumerate(row, 4):
                if bit:
                    self.code.create_rectangle(x * unit, y * unit, (x + 1) * unit, (y + 1) * unit,
                                               fill="black", outline="")
        self.code.pack(side=tk.RIGHT, before=self.copy, padx=(16, 0))

    def render(self, session, mode, cfg, caps, reasons):
        server = session.server
        payload = server.qr_payload()
        seconds = math.ceil(server.qr_remaining)
        state = (server.connected, server.listening, server.enrolled, server.host, server.port, payload,
                 seconds, tuple(session.addresses), session.busy, session.unreadable, session.warning,
                 mode, dict(cfg), dict(caps), reasons, self.theme.palette)
        if state == self._last_state:
            return
        self._last_state = state
        self._mode = mode
        self._draw_qr(payload)
        self.keys.configure(text=f"Switch   {cfg['toggle_shortcut_display']}        Emergency return   "
                                 f"{cfg['emergency_shortcut_display']}")
        if session.warning:
            self.warning.configure(text=session.warning)
            self.warning.grid()
        else:
            self.warning.grid_remove()
        if server.connected:
            self.pair.grid_remove()
            self.network.grid_remove()
            self.routes.grid()
            self._connected(mode, cfg, caps, reasons)
            return

        self.routes.grid_remove()
        self.pair.grid()
        self.network.grid()
        self.host.configure(values=session.addresses,
                            state="readonly" if len(session.addresses) > 1 and not session.busy else "disabled")
        self.address.set(server.host or "Unavailable")
        self.port.configure(text=f"Port {server.port}")
        if session.busy:
            self._pairing("Removing pairing…", "Input is on this computer.", "", None)
        elif session.unreadable:
            self._pairing("Pairing unavailable", "Unlock the desktop keyring, or remove the old pairing.",
                          "", ("Replace pairing", "new_qr"), ("Forget phone", "revoke"))
        elif not server.host:
            self._pairing("Connect to a network", "Join the same Wi-Fi network as your phone, or connect to its hotspot.",
                          "InputBridge needs a local IPv4 address.", ("Refresh networks", "refresh"))
        elif server.enrolled:
            self._pairing("Reconnect your phone" if server.listening else "Listening stopped",
                          "Open InputBridge on Android and tap Reconnect. Keep both devices on the same network."
                          if server.listening else "Start listening to let your paired phone reconnect.",
                          "If the computer address changed, you can replace the pairing.",
                          ("Stop listening", "disconnect") if server.listening else ("Start listening", "listen"),
                          ("Pair again", "new_qr"))
        elif payload:
            self._pairing("Pair your phone",
                          "1.  Join the same Wi-Fi or hotspot.\n\n"
                          "2.  Open InputBridge on Android.\n\n"
                          "3.  Tap Scan laptop QR and point the camera at this code.",
                          f"Private, single-use code  ·  {seconds // 60}:{seconds % 60:02d} left",
                          ("New code", "new_qr"), ("Stop listening", "disconnect"))
        else:
            self._pairing("Ready when you are", "Create a new QR code to connect an Android phone.",
                          "Only share the code with a phone you trust.", ("Create QR code", "new_qr"))

    def _pairing(self, title, instructions, expiry, primary, secondary=None):
        self.pair_title.configure(text=title)
        self.instructions.configure(text=instructions)
        self.expiry.configure(text=expiry)
        for button, spec in ((self.pair_button, primary), (self.secondary, secondary)):
            if spec:
                self._pair_actions[button] = spec[1]
                button.configure(text=spec[0])
                if not button.winfo_manager():
                    button.pack(side=tk.LEFT, padx=(0, 8))
            else:
                button.pack_forget()

    def _connected(self, mode, cfg, caps, reasons):
        name = cfg["phone_name"]
        if name == "Android phone" and isinstance(caps.get("deviceName"), str):
            name = " ".join(caps["deviceName"].split())[:48] or name
        self.phone_label.configure(text=name)
        self.route_title.configure(text=MODE_NAMES[mode])
        paused = mode == Mode.PAUSED
        self.pause.configure(text="Resume" if paused else "Pause",
                             state="normal" if paused or mode in ROUTES else "disabled")
        keyboard = "ready" if not reasons[Mode.PHONE_KEYBOARD] else "unavailable"
        mouse = "ready" if not reasons[Mode.PHONE_MOUSE] else "unavailable"
        self.readiness.configure(text=f"Keyboard   {keyboard}       Mouse   {mouse}")
        hint = reasons[Mode.PHONE_BOTH]
        if caps and not caps.get("locked") and not caps.get("ime") and not caps.get("pointerMove"):
            hint = "On Android, select the InputBridge keyboard for typing and enable accessibility for the mouse."
        elif not hint:
            hint = "Choose what to send. Press Caps Lock to return."
        self.help.configure(text=hint)
        for route, button in self.buttons.items():
            active = route == mode
            primary = active or (mode not in ROUTES and route.value == cfg["default_mode"])
            button.configure(style="Primary.TButton" if primary else "Secondary.TButton",
                             state="disabled" if reasons[route] or mode == Mode.CONNECTING else "normal",
                             text="Return here" if active else ROUTES[route])
