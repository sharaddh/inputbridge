"""Pairing, network selection and explicit input routing."""
from __future__ import annotations

import math
import tkinter as tk
from tkinter import ttk

from inputbridge.qrcode import SIZE, make_matrix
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
        self._qr_layout = None
        self._layout = None
        self._instructions = self._brief = ""
        self._last_state = None
        page = self.page = ScrolledFrame(self, theme)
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
        shortcuts = ttk.Frame(keys.body, style="Card.TFrame")
        shortcuts.pack(fill=tk.X, pady=(8, 4))
        self.keys, self.key_names = [], []
        for label in ("Keyboard + mouse", "Keyboard only", "Mouse only", "Emergency return"):
            self.key_names.append(ttk.Label(shortcuts, text=label, style="CardMuted.TLabel"))
            self.keys.append(ttk.Label(shortcuts, style="Card.TLabel"))
        shortcuts.columnconfigure(1, weight=1)
        shortcuts.columnconfigure(3, weight=1)
        info = ("Switch from any window while connected. Repeat the shortcut to return. "
                "Backtick (`) is usually below Esc. Caps Lock changes letter case.")
        if actions.get("focused_capture"):
            info = "This desktop requires the InputBridge window to stay focused. Leaving it restores local control."
        self._hint(keys.body, info)
        self.routes.grid_remove()
        self.warning.grid_remove()
        self.bind("<Configure>", self._resize)

    def _resize(self, event):
        # The viewport, unlike the contents, stays the same size when the
        # controls wrap. Switching rows here cannot trigger a resize loop.
        short = event.height < 305
        narrow = event.width < 630
        stacked = event.width < 535
        layout = (short, narrow, stacked)
        if layout != self._layout:
            self._layout = layout
            self.page.inner.configure(padding=(6, 5) if short else (12, 14))
            for card in (self.pair, self.routes):
                card.body.configure(padding=(12, 8) if short or stacked else (20, 18))
            for label in (self.pair_title, self.route_title):
                label.configure(style="CardTitle.TLabel" if short else "Hero.TLabel")
            self.instructions.configure(text=self._brief if short else self._instructions)
            self.instructions.pack_configure(pady=(4, 0) if short else (12, 4))
            self.pair_button.master.pack_configure(pady=(6, 0) if short else (14, 0))
            self.route_title.pack_configure(pady=(4, 0) if short else (14, 4))
            self.route_actions.pack_configure(after=self.readiness if short else self.help,
                                              pady=(5, 0) if short else (16, 6))
            self.network_label.configure(text="Address" if narrow else "Local address")
            self.network_actions.grid_configure(row=int(stacked), column=0 if stacked else 1,
                                                sticky="w" if stacked else "e", pady=(6 if stacked else 0, 0))
            columns = 1 if narrow else 2
            for i, pair in enumerate(zip(self.key_names, self.keys)):
                for j, label in enumerate(pair):
                    label.grid(row=i // columns, column=i % columns * 2 + j, sticky=tk.W,
                               padx=(0, 12), pady=3)
            for i, button in enumerate(self.buttons.values()):
                button.grid_configure(row=i if stacked else 0, column=0 if stacked else i,
                                      columnspan=3 if stacked else 1, padx=(0 if stacked or not i else 6, 0),
                                      pady=(4 if stacked and i else 0, 0))
        self._draw_qr(self._last_qr)

    @staticmethod
    def _hint(parent, text=""):
        label = ttk.Label(parent, text=text, style="CardMuted.TLabel", justify=tk.LEFT, anchor=tk.W)
        label.pack(fill=tk.X, pady=(5, 0))
        wrap_on_resize(label, label)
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
        row = self.route_actions = ttk.Frame(parent, style="Card.TFrame")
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
        parent.columnconfigure(0, weight=1)
        options = ttk.Frame(parent, style="Card.TFrame")
        options.grid(row=2, column=0, columnspan=2, sticky="ew", pady=(10, 0))
        self.hotspot_button = ttk.Button(options, text="Phone hotspot", style="Secondary.TButton",
                                         command=self.actions["hotspot"])
        self.hotspot_button.pack(side=tk.RIGHT, padx=(12, 0))
        self.hotspot_hint = ttk.Label(options, style="CardMuted.TLabel", justify=tk.LEFT)
        self.hotspot_hint.pack(side=tk.LEFT, fill=tk.X, expand=True)
        wrap_on_resize(self.hotspot_hint, options, inset=190)
        address = ttk.Frame(parent, style="Card.TFrame")
        address.grid(row=0, column=0, sticky="ew")
        self.address = tk.StringVar()
        self.host = ttk.Combobox(address, textvariable=self.address, width=16, state="readonly")
        self.host.bind("<<ComboboxSelected>>", lambda _: self.actions["network"](self.address.get()))
        self.network_label = ttk.Label(address, text="Local address", style="CardTitle.TLabel")
        self.network_label.pack(side=tk.LEFT, padx=(0, 12))
        self.host.pack(side=tk.LEFT)
        self.port = ttk.Label(address, style="CardMuted.TLabel")
        self.port.pack(side=tk.LEFT, padx=(10, 0))
        self.network_actions = ttk.Frame(parent, style="Card.TFrame")
        ttk.Button(self.network_actions, text="Refresh", width=0, style="Secondary.TButton",
                   command=self.actions["refresh"]).pack(side=tk.RIGHT)
        ttk.Button(self.network_actions, text="Devices", width=0, style="Secondary.TButton",
                   command=self.actions["devices"]).pack(side=tk.RIGHT, padx=(0, 6))

    def _draw_qr(self, payload):
        unit = max(5, round(self.winfo_fpixels("1i") / 19))
        if self._layout:
            unit = max(3, min(unit, (self.winfo_height() - 40) // (SIZE + 8)))
        short = self._layout and self._layout[0]
        stacked = self._layout and self.winfo_width() < 330 + unit * (SIZE + 8)
        if payload == self._last_qr and self._qr_layout == (unit, stacked, short):
            return
        self._qr_layout = unit, stacked, short
        self.code.delete("all")
        self.code.pack_forget()
        self._last_qr = payload
        if not payload:
            return
        matrix = make_matrix(payload)
        # Use integer pixels, a four-module quiet zone and no Canvas outlines.
        size = unit * (len(matrix) + 8)
        self.code.configure(width=size, height=size)
        for y, row in enumerate(matrix, 4):
            for x, bit in enumerate(row, 4):
                if bit:
                    self.code.create_rectangle(x * unit, y * unit, (x + 1) * unit, (y + 1) * unit,
                                               fill="black", outline="")
        if stacked:
            self.code.pack(side=tk.TOP, before=self.copy, pady=(0, 8))
        else:
            self.code.pack(side=tk.RIGHT, before=self.copy, padx=(16, 0), anchor=tk.N if short else tk.CENTER)

    def render(self, session, mode, cfg, caps, reasons):
        server = session.server
        payload = server.qr_payload()
        seconds = math.ceil(server.qr_remaining)
        state = (server.connected, server.listening, server.enrolled, server.host, server.port, server.hotspot, payload,
                 seconds, tuple(session.addresses), session.busy, session.unreadable, session.warning,
                 mode, dict(cfg), dict(caps), reasons, self.theme.palette)
        if state == self._last_state:
            return
        # Reveal a replacement code after choosing Phone hotspot farther
        # down the page. Counting down the same code must preserve scrolling.
        if payload != self._last_qr or server.connected != bool(self.routes.grid_info()):
            self.page.canvas.yview_moveto(0)
        self._last_state = state
        self._mode = mode
        self._draw_qr(payload)
        for label, text in zip(self.keys, (cfg["toggle_shortcut_display"], "Shift+CapsLock+Backtick",
                                           "Shift+Backtick", cfg["emergency_shortcut_display"])):
            label.configure(text=text.replace("CapsLock", "Caps Lock").replace("+", " + "))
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
        self.hotspot_button.configure(text="Use regular Wi-Fi" if server.hotspot else "Phone hotspot",
                                      state="disabled" if session.busy or session.unreadable or not server.host else "normal")
        self.hotspot_hint.configure(
            text=f"This computer connects to your phone at {server.hotspot}:{server.port}."
            if server.hotspot else "Sharing Wi-Fi from your Android phone? Choose Phone hotspot before scanning.")
        if session.busy:
            self._pairing("Removing pairing…", "Input is on this computer.", "", None)
        elif session.unreadable:
            self._pairing("Pairing unavailable", "Unlock the desktop keyring, or remove the old pairing.",
                          "", ("Replace pairing", "new_qr"), ("Forget phone", "revoke"))
        elif not server.host:
            self._pairing("Connect to a network", "Join the same Wi-Fi network as your phone, or connect to its hotspot.",
                          "InputBridge needs a local IPv4 address.", ("Refresh networks", "refresh"))
        elif server.hotspot and server.enrolled:
            self._pairing("Reconnect by hotspot",
                          "Tap Reconnect to laptop on the phone. If you paired over regular Wi-Fi or the addresses changed, choose Pair again.",
                          "Keep your phone’s hotspot on.", ("Disconnect", "disconnect"), ("Pair again", "new_qr"))
        elif server.hotspot and payload:
            self._pairing("Pair by hotspot",
                          "1.  Keep the phone’s hotspot on.\n\n"
                          "2.  Scan this QR in InputBridge 0.4.1 or later on Android.\n\n"
                          "3.  Confirm the addresses and tap Connect.",
                          f"Private, single-use code  ·  {seconds // 60}:{seconds % 60:02d} left",
                          ("New code", "new_qr"), ("Cancel", "disconnect"),
                          brief="Scan the code on Android, confirm the addresses and tap Connect.")
        elif server.enrolled:
            self._pairing("Reconnect your phone" if server.listening else "Listening stopped",
                          "Open InputBridge on Android and tap Reconnect. Keep both devices on the same network."
                          if server.listening else "Start listening to let your paired phone reconnect.",
                          "If the computer address changed, you can replace the pairing.",
                          ("Stop listening", "disconnect") if server.listening else ("Start listening", "listen"),
                          ("Pair again", "new_qr"))
        elif payload:
            self._pairing("Pair your phone",
                          "1.  Join the same Wi-Fi. If the phone shares its hotspot, choose Phone hotspot below.\n\n"
                          "2.  Open InputBridge on Android.\n\n"
                          "3.  Tap Scan laptop QR and point the camera at this code.",
                          f"Private, single-use code  ·  {seconds // 60}:{seconds % 60:02d} left",
                          ("New code", "new_qr"), ("Stop listening", "disconnect"),
                          brief="In InputBridge on Android, tap Scan laptop QR. For a phone hotspot, see below.")
        else:
            self._pairing("Ready when you are", "Create a new QR code to connect an Android phone.",
                          "Only share the code with a phone you trust.", ("Create QR code", "new_qr"))

    def _pairing(self, title, instructions, expiry, primary, secondary=None, brief=None):
        self.pair_title.configure(text=title)
        self._instructions, self._brief = instructions, brief or instructions
        self.instructions.configure(text=self._brief if self._layout and self._layout[0] else self._instructions)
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
            hint = ("Repeat the shortcut to return. The mouse wheel scrolls on Android."
                    if mode in ROUTES else "Choose a mode or use its shortcut below.")
        self.help.configure(text=hint)
        for route, button in self.buttons.items():
            active = route == mode
            primary = active or (mode not in ROUTES and route.value == cfg["default_mode"])
            button.configure(style="Primary.TButton" if primary else "Secondary.TButton",
                             state="disabled" if reasons[route] or mode == Mode.CONNECTING else "normal",
                             text="Return here" if active else ROUTES[route])
