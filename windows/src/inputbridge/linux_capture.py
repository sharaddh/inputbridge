"""Focused, unprivileged input surface for Linux desktops running Tk on X11/XWayland."""
from __future__ import annotations

import tkinter as tk
from tkinter import ttk

from inputbridge.capture import Capture, VK_CAPITAL


_KEYSYM = {
    "Shift_L": 0xA0, "Shift_R": 0xA1, "Control_L": 0xA2, "Control_R": 0xA3,
    "Alt_L": 0xA4, "Alt_R": 0xA5, "Meta_L": 0x5B, "Meta_R": 0x5C,
    "Super_L": 0x5B, "Super_R": 0x5C, "ISO_Level3_Shift": 0xA5,
    "BackSpace": 8, "Tab": 9, "ISO_Left_Tab": 9, "Return": 13, "KP_Enter": 13,
    "Pause": 19, "Caps_Lock": 20, "Escape": 27, "space": 32,
    "Prior": 33, "Next": 34, "End": 35, "Home": 36, "Left": 37,
    "Up": 38, "Right": 39, "Down": 40, "Insert": 45, "Delete": 46,
    "Scroll_Lock": 145, "XF86Back": 166, "XF86HomePage": 172,
    **{f"F{i}": 0x6F + i for i in range(1, 25)},
    **{f"KP_{i}": 0x60 + i for i in range(10)},
}
_BUTTONS = {1: "left", 2: "middle", 3: "right", 8: "back", 9: "forward"}


def virtual_key(keysym: str) -> int:
    if len(keysym) == 1 and keysym.isascii() and keysym.isalnum():
        return ord(keysym.upper())
    # Printable punctuation and non-Latin characters carry their actual text.
    return _KEYSYM.get(keysym, 0xE7)


class LinuxCapture(Capture):
    def __init__(self, root: tk.Tk, on_toggle, on_emergency, on_error=None) -> None:
        super().__init__(on_toggle, on_emergency, on_error)
        self.root = root
        self.running = False
        self.surface: tk.Toplevel | None = None
        self._shown = (False, False, 0)
        self._physical: dict[int, int] = {}
        self._bindings_ui: list[tuple[str, str]] = []
        self._focus_check: str | None = None
        self._pending_release: tuple[int, int, str] | None = None
        self._caps_before_switch: bool | None = None
        self._altgr = False

    def set_routing(self, keyboard: bool, mouse: bool, route_id: int = 0) -> None:
        if not keyboard and not mouse:
            self._caps_before_switch = None
        super().set_routing(keyboard, mouse, route_id)

    def start(self) -> None:
        if self.running:
            return
        self.running = True
        for sequence, callback in (("<KeyPress>", self._press), ("<KeyRelease>", self._release),
                                   ("<FocusOut>", self._lost_focus)):
            self._bindings_ui.append((sequence, self.root.bind(sequence, callback, add="+")))

    def stop(self) -> None:
        self.running = False
        self._cancel_focus_check()
        self.set_routing(False, False)
        self.sync()
        for sequence, binding in self._bindings_ui:
            self.root.unbind(sequence, binding)
        self._bindings_ui.clear()
        self.clear_pending_input()
        self._reset_keys()

    def _reset_keys(self) -> None:
        self._finish_release(cancel=True)
        self._physical.clear()
        self._owners.clear()
        self._modifiers.clear()
        self._shortcuts_down.clear()
        self._forwarded_buttons.clear()
        self._super = None
        self._altgr = False

    def _lost_focus(self, event: tk.Event) -> None:
        if self.running:
            self._cancel_focus_check()
            self._focus_check = self.root.after_idle(self._check_focus)

    def _cancel_focus_check(self) -> None:
        if self._focus_check is not None:
            self.root.after_cancel(self._focus_check)
            self._focus_check = None

    def _check_focus(self) -> None:
        self._focus_check = None
        if not self.running:
            return
        focused = self.root.focus_displayof()
        if self.surface is not None:
            if focused is None or focused.winfo_toplevel() is not self.surface:
                self._fail_safe("Input window lost focus. Local input restored.")
                self.sync()
        elif focused is None:
            self._reset_keys()

    def _press(self, event: tk.Event) -> str | None:
        # FocusOut is checked after idle so transitions between child widgets
        # are harmless. Ignore a local event even if it arrives in that gap.
        if self._route != self._shown or event.widget.winfo_toplevel() is not (self.surface or self.root):
            return None
        # X11 can auto-repeat as a release and press with identical keycode
        # and timestamp. Preserve the original owner and mark the new press
        # as repeat, so holding Ctrl+V won't repeatedly paste on Android.
        pending = self._pending_release
        if pending:
            self._finish_release(cancel=pending[:2] == (event.keycode, event.time))
        if event.keysym == "ISO_Level3_Shift":
            self._altgr = True
        vk = self._physical.setdefault(event.keycode, virtual_key(event.keysym))
        text = event.char or ""
        local_caps = vk == VK_CAPITAL and not any(self.routing()) and vk not in self._shortcuts_down
        locked = bool(event.state & 0x02)
        # Tk consumes the shortcut but X11 still toggles the local lock bit.
        # Retain the case the user had before the switch, including Shift.
        if (self._route[0] and self._caps_before_switch is not None and locked != self._caps_before_switch
                and not self._altgr and len(text) == 1 and text.isalpha()):
            swapped = text.swapcase()
            if len(swapped) == 1:
                text = swapped
        if self._altgr and text:
            self._modifiers.add(0xA2)
            try:
                handled = self._process_key(vk, True, text=text)
            finally:
                if 0xA2 not in self._physical.values():
                    self._modifiers.discard(0xA2)
        else:
            handled = self._process_key(vk, True, text=text)
        if local_caps and handled:
            self._caps_before_switch = locked
        return "break" if handled else None

    def _release(self, event: tk.Event) -> str | None:
        if self.surface is not None and event.widget.winfo_toplevel() is not self.surface:
            return None
        self._finish_release()
        vk = self._physical.get(event.keycode)
        if event.time and vk is not None and (vk in self._shortcuts_down or self._owners.get(vk) is not None):
            timer = self.root.after_idle(self._finish_release)
            self._pending_release = event.keycode, event.time, timer
            return "break"
        return self._release_key(event.keycode)

    def _finish_release(self, cancel: bool = False) -> None:
        if self._pending_release:
            code, _, timer = self._pending_release
            self._pending_release = None
            self.root.after_cancel(timer)
            if not cancel:
                self._release_key(code)

    def _release_key(self, code: int) -> str | None:
        vk = self._physical.pop(code, None)
        if vk is None:
            return None
        if vk == 0xA5:
            self._altgr = False
        return "break" if self._process_key(vk, False) else None

    def _point(self, event: tk.Event) -> dict:
        return self._normalize(event.widget, event.x, event.y)

    @staticmethod
    def _normalize(widget: tk.Widget, x: int, y: int) -> dict:
        return {"x": min(1.0, max(0.0, x / max(1, widget.winfo_width() - 1))),
                "y": min(1.0, max(0.0, y / max(1, widget.winfo_height() - 1)))}

    def _pointer(self, event: tk.Event) -> str:
        self._finish_release()
        _, mouse, route_id = self._route
        if not mouse or self._route != self._shown or event.widget.winfo_toplevel() is not self.surface:
            return "break"
        point = self._point(event)
        if event.type == tk.EventType.Motion:
            self._enqueue(route_id, {"kind": "pointer", "action": "move", **point})
        else:
            down = event.type == tk.EventType.ButtonPress
            if event.num in _BUTTONS:
                self._button(_BUTTONS[event.num], down, point)
            elif down and event.num in (4, 5, 6, 7):
                self._wheel(120 if event.num in (4, 7) else -120, event.num in (6, 7), point)
        return "break"

    def sync(self) -> None:
        """Called by Tk only. Network callbacks change the route tuple, never Tk."""
        route = self._route
        if route == self._shown:
            return
        self._cancel_focus_check()
        self._shown = route
        if self.surface is not None:
            surface, self.surface = self.surface, None
            surface.destroy()
            self._reset_keys()
        keyboard, mouse, _ = route
        if not (keyboard or mouse):
            return
        window = self.surface = tk.Toplevel(self.root)
        window.title("InputBridge · Phone control")
        window.protocol("WM_DELETE_WINDOW", self.on_emergency)
        window.bind("<KeyPress>", self._press)
        window.bind("<KeyRelease>", self._release)
        window.bind("<FocusOut>", self._lost_focus)
        if mouse:
            window.attributes("-fullscreen", True)
            canvas = tk.Canvas(window, bd=0, highlightthickness=0, bg="#101a2a", cursor="crosshair")
            canvas.pack(fill=tk.BOTH, expand=True)
            title = "Keyboard and mouse" if keyboard else "Mouse"
            label = canvas.create_text(0, 0, text=f"{title} on Android", fill="#EFF6FF",
                                       font=("Sans", 20, "bold"))
            hint = canvas.create_text(0, 0, text="Press Caps Lock to return to this computer",
                                      fill="#B1BCCF", font=("Sans", 12))
            def resize(event):
                canvas.coords(label, event.width / 2, event.height / 2 - 18)
                canvas.coords(hint, event.width / 2, event.height / 2 + 22)
                if self._route == route:
                    x, y = canvas.winfo_pointerxy()
                    point = self._normalize(canvas, x - canvas.winfo_rootx(), y - canvas.winfo_rooty())
                    self._enqueue(route[2], {"kind": "pointer", "action": "move", **point})
            canvas.bind("<Configure>", resize)
            for sequence in ("<Motion>", "<ButtonPress>", "<ButtonRelease>"):
                canvas.bind(sequence, self._pointer)
        else:
            info = ttk.Frame(window, padding=28)
            info.pack(expand=True, fill=tk.BOTH)
            ttk.Label(info, text="Typing on Android", style="Title.TLabel").pack()
            ttk.Label(info, text="Keep this window focused. Press Caps Lock to return.",
                      style="Muted.TLabel").pack(pady=12)
            ttk.Button(info, text="Return to computer", command=self.on_emergency,
                       style="Primary.TButton").pack()
        window.lift()
        window.focus_set()
        # The window manager can deny focus. Never keep a hidden route active.
        self._focus_check = self.root.after(700, self._check_focus)
