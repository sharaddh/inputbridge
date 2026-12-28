"""Windows low-level input capture with routing-aware suppression.

Hook callbacks stay short: they classify an event, optionally push a small
serialisable record onto a bounded queue, and return immediately. Network
work happens on a separate worker thread in controller.py.

Limitations: low-level hooks do not cover secure desktop/UAC and can be
removed by Windows. A watchdog in controller.py fails safe to Laptop mode.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import queue
import sys
import threading
from typing import Callable, Optional

from inputbridge.capture import Capture, VK_CAPITAL, VK_F12
from inputbridge.hotkey import MODIFIER_KEYS

if not hasattr(wt, "WNDCLASSW"):
    class WNDCLASSW(ctypes.Structure):
        _fields_ = [
            ("style", wt.UINT),
            ("lpfnWndProc", ctypes.c_void_p),
            ("cbClsExtra", ctypes.c_int),
            ("cbWndExtra", ctypes.c_int),
            ("hInstance", wt.HINSTANCE),
            ("hIcon", wt.HANDLE),
            ("hCursor", wt.HANDLE),
            ("hbrBackground", wt.HANDLE),
            ("lpszMenuName", wt.LPCWSTR),
            ("lpszClassName", wt.LPCWSTR),
        ]
else:
    WNDCLASSW = wt.WNDCLASSW

IS_WINDOWS = sys.platform == "win32"
IS_WINE = IS_WINDOWS and hasattr(ctypes.windll.ntdll, "wine_get_version")
user32 = kernel32 = winmm = None

WH_KEYBOARD_LL = 13
WH_MOUSE_LL = 14
WM_KEYDOWN = 0x0100
WM_KEYUP = 0x0101
WM_SYSKEYDOWN = 0x0104
WM_SYSKEYUP = 0x0105
WM_MOUSEMOVE = 0x0200
WM_LBUTTONDOWN = 0x0201
WM_LBUTTONUP = 0x0202
WM_RBUTTONDOWN = 0x0204
WM_RBUTTONUP = 0x0205
WM_MBUTTONDOWN = 0x0207
WM_MBUTTONUP = 0x0208
WM_MOUSEWHEEL = 0x020A
WM_MOUSEHWHEEL = 0x020E
WM_CURSOR = 0x8002
WM_METRICS = 0x8003
WM_XBUTTONDOWN = 0x020B
WM_XBUTTONUP = 0x020C
WM_QUIT = 0x0012

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12

SM_XVIRTUALSCREEN = 76
SM_YVIRTUALSCREEN = 77
SM_CXVIRTUALSCREEN = 78
SM_CYVIRTUALSCREEN = 79
LLKHF_UP = 0x80
LLKHF_INJECTED = 0x10
LLMHF_INJECTED = 0x01

LRESULT = ctypes.c_ssize_t
HMENU = getattr(wt, "HMENU", wt.HANDLE)


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wt.DWORD),
        ("scanCode", wt.DWORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", wt.POINT),
        ("mouseData", wt.DWORD),
        ("flags", wt.DWORD),
        ("time", wt.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


if IS_WINDOWS:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    winmm = ctypes.WinDLL("winmm", use_last_error=True)
    winmm.timeBeginPeriod.argtypes = winmm.timeEndPeriod.argtypes = [wt.UINT]
    user32.GetKeyboardState.argtypes = [ctypes.POINTER(ctypes.c_ubyte)]
    user32.GetCursorPos.argtypes = [ctypes.POINTER(wt.POINT)]
    user32.UnregisterClassW.argtypes = [wt.LPCWSTR, wt.HINSTANCE]
    KeyboardProc = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)
    MouseProc = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wt.WPARAM, wt.LPARAM)


    user32.CallNextHookEx.argtypes = [wt.HHOOK, ctypes.c_int, wt.WPARAM, wt.LPARAM]
    user32.CallNextHookEx.restype = LRESULT
    user32.GetSystemMetrics.argtypes = [ctypes.c_int]
    user32.GetSystemMetrics.restype = ctypes.c_int
    user32.ToUnicodeEx.argtypes = [
        wt.UINT, wt.UINT, ctypes.POINTER(ctypes.c_ubyte), wt.LPWSTR,
        ctypes.c_int, wt.UINT, ctypes.c_void_p,
    ]
    user32.ToUnicodeEx.restype = ctypes.c_int
    user32.GetKeyboardLayout.argtypes = [wt.DWORD]
    user32.GetKeyboardLayout.restype = ctypes.c_void_p
    user32.GetWindowThreadProcessId.argtypes = [wt.HWND, ctypes.POINTER(wt.DWORD)]
    user32.GetWindowThreadProcessId.restype = wt.DWORD
    user32.GetForegroundWindow.restype = wt.HWND
    user32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    user32.DefWindowProcW.restype = LRESULT
    user32.PostMessageW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
    kernel32.GetModuleHandleW.argtypes = [wt.LPCWSTR]
    kernel32.GetModuleHandleW.restype = wt.HINSTANCE
    user32.RegisterClassW.argtypes = [ctypes.POINTER(WNDCLASSW)]
    user32.RegisterClassW.restype = wt.ATOM
    user32.CreateWindowExW.argtypes = [
        wt.DWORD, wt.LPCWSTR, wt.LPCWSTR, wt.DWORD,
        ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
        wt.HWND, HMENU, wt.HINSTANCE, ctypes.c_void_p,
    ]
    user32.CreateWindowExW.restype = wt.HWND
    user32.DestroyWindow.argtypes = [wt.HWND]
    user32.GetMessageW.argtypes = [ctypes.POINTER(wt.MSG), wt.HWND, wt.UINT, wt.UINT]
    user32.GetMessageW.restype = ctypes.c_int
    user32.TranslateMessage.argtypes = [ctypes.POINTER(wt.MSG)]
    user32.TranslateMessage.restype = wt.BOOL
    user32.DispatchMessageW.argtypes = [ctypes.POINTER(wt.MSG)]
    user32.DispatchMessageW.restype = LRESULT
    user32.SetWindowsHookExW.argtypes = [ctypes.c_int, ctypes.c_void_p, wt.HINSTANCE, wt.DWORD]
    user32.SetWindowsHookExW.restype = wt.HHOOK
    user32.UnhookWindowsHookEx.argtypes = [wt.HHOOK]
    user32.UnhookWindowsHookEx.restype = wt.BOOL
    user32.ShowCursor.argtypes = [wt.BOOL]
    user32.ShowCursor.restype = ctypes.c_int


_BUTTONS = {
    WM_LBUTTONDOWN: ("left", True), WM_LBUTTONUP: ("left", False),
    WM_RBUTTONDOWN: ("right", True), WM_RBUTTONUP: ("right", False),
    WM_MBUTTONDOWN: ("middle", True), WM_MBUTTONUP: ("middle", False),
    WM_XBUTTONDOWN: ("back", True), WM_XBUTTONUP: ("back", False),
}


class InputCapture(Capture):
    def __init__(
        self,
        on_toggle: Callable[[], None],
        on_emergency: Callable[[], None],
        on_error: Optional[Callable[[str], None]] = None,
    ) -> None:
        super().__init__(on_toggle, on_emergency, on_error)
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._failed = False
        self._thread: threading.Thread | None = None
        self._dispatcher: threading.Thread | None = None
        self._commands: queue.SimpleQueue = queue.SimpleQueue()
        self._hwnd: int | None = None
        self._cursor_decrements = 0
        self._timer_active = False
        self._pending_caps: int | None = None
        self._screen = (0, 0, 1, 1)
        self._refresh_screen()

    @property
    def running(self) -> bool:
        return bool(not self._failed and self._ready.is_set() and self._thread and self._thread.is_alive()
                    and self._dispatcher and self._dispatcher.is_alive())

    def set_routing(self, keyboard: bool, mouse: bool, route_id: int = 0) -> None:
        self._route = (keyboard, mouse, route_id)
        if self._hwnd:
            user32.PostMessageW(self._hwnd, WM_CURSOR, 0, 0)

    def _sync_cursor(self, active: bool) -> None:
        # ShowCursor maintains a counter. Balance exactly on the same thread.
        if active and not self._cursor_decrements:
            self._timer_active = winmm.timeBeginPeriod(1) == 0
            for _ in range(32):
                self._cursor_decrements += 1
                if user32.ShowCursor(False) < 0:
                    break
        if not active:
            while self._cursor_decrements:
                user32.ShowCursor(True)
                self._cursor_decrements -= 1
            if self._timer_active:
                winmm.timeEndPeriod(1)
                self._timer_active = False

    def _refresh_screen(self) -> None:
        if IS_WINDOWS:
            self._screen = (
                user32.GetSystemMetrics(SM_XVIRTUALSCREEN), user32.GetSystemMetrics(SM_YVIRTUALSCREEN),
                max(1, user32.GetSystemMetrics(SM_CXVIRTUALSCREEN) - 1),
                max(1, user32.GetSystemMetrics(SM_CYVIRTUALSCREEN) - 1),
            )

    def refresh_screen(self) -> None:
        if self._hwnd:
            user32.PostMessageW(self._hwnd, WM_METRICS, 0, 0)

    def _point(self, pt: wt.POINT) -> dict:
        left, top, width, height = self._screen
        return {
            "x": min(1.0, max(0.0, (pt.x - left) / width)),
            "y": min(1.0, max(0.0, (pt.y - top) / height)),
        }

    def _window_proc(self, hwnd, msg, wp, lp):
        if msg == WM_CURSOR:
            _, mouse, route_id = self._route
            self._sync_cursor(mouse)
            if mouse:
                self._refresh_screen()
                pt = wt.POINT()
                if user32.GetCursorPos(ctypes.byref(pt)):
                    self._enqueue(route_id, {"kind": "pointer", "action": "move", **self._point(pt)})
            return 0
        if msg == WM_METRICS:
            self._refresh_screen()
            return 0
        return user32.DefWindowProcW(hwnd, msg, wp, lp)

    def start(self) -> None:
        if not IS_WINDOWS:
            raise OSError("Windows input hooks require Windows")
        if self.running:
            return
        self._stop.clear()
        self._ready.clear()
        self._failed = False
        self._commands = queue.SimpleQueue()
        self._dispatcher = threading.Thread(target=self._dispatch, name="input-shortcuts", daemon=True)
        self._dispatcher.start()
        self._thread = threading.Thread(target=self._run, name="input-hooks", daemon=True)
        self._thread.start()
        if not self._ready.wait(5) or self._failed:
            self.stop()
            raise RuntimeError("Input hooks unavailable. Restart InputBridge to try again.")

    def stop(self) -> None:
        self._stop.set()
        self._route = (False, False, 0)
        self._commands.put(None)
        if self._hwnd:
            user32.PostMessageW(self._hwnd, WM_QUIT, 0, 0)
        for thread in (self._thread, self._dispatcher):
            if thread and thread is not threading.current_thread():
                thread.join(timeout=2)
        self._ready.clear()
        self.clear_pending_input()

    def _dispatch(self) -> None:
        while (callback := self._commands.get()) is not None:
            if self._stop.is_set():
                return
            try:
                callback()
            except Exception:
                self._fail_safe("Shortcut failed. Local input restored.")

    def _invoke(self, callback: Callable[[], None]) -> None:
        if self._dispatcher:
            self._commands.put(callback)
        else:
            callback()

    def _run(self) -> None:
        hinst = kernel32.GetModuleHandleW(None)
        wndproc_type = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        wnd_proc = wndproc_type(self._window_proc)
        wc = WNDCLASSW()
        wc.lpfnWndProc = ctypes.cast(wnd_proc, ctypes.c_void_p).value
        wc.hInstance = hinst
        wc.lpszClassName = "InputBridgeHookWndClass"
        hooks = []
        try:
            if not user32.RegisterClassW(ctypes.byref(wc)):
                raise OSError("Could not register the input window")
            self._hwnd = user32.CreateWindowExW(
                0, wc.lpszClassName, None, 0, 0, 0, 0, 0, -3, 0, hinst, None,
            )
            if not self._hwnd:
                raise OSError("Could not create the input window")
            # Keep strong references until both callbacks are unregistered.
            keyboard = KeyboardProc(self._keyboard_proc)
            mouse = MouseProc(self._mouse_proc)
            for kind, proc in ((WH_KEYBOARD_LL, keyboard), (WH_MOUSE_LL, mouse)):
                hook = user32.SetWindowsHookExW(kind, proc, hinst, 0)
                if not hook:
                    raise OSError("Could not install Windows input hooks")
                hooks.append(hook)
            self._ready.set()
            message = wt.MSG()
            while not self._stop.is_set():
                result = user32.GetMessageW(ctypes.byref(message), None, 0, 0)
                if result <= 0:
                    break
                user32.TranslateMessage(ctypes.byref(message))
                user32.DispatchMessageW(ctypes.byref(message))
        except Exception:
            self._failed = True
            if self.on_error:
                self.on_error("Windows input capture stopped.")
        finally:
            for hook in hooks:
                user32.UnhookWindowsHookEx(hook)
            self._sync_cursor(False)
            if self._hwnd:
                user32.DestroyWindow(self._hwnd)
                self._hwnd = None
            user32.UnregisterClassW(wc.lpszClassName, hinst)
            if not self._stop.is_set():
                self._failed = True
                self._ready.set()
                self._invoke(self.on_emergency)

    def _keyboard_proc(self, nCode: int, wParam: int, lParam: int) -> int:
        if nCode >= 0 and not self._stop.is_set():
            try:
                info = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
                if not info.flags & LLKHF_INJECTED and self._key(info, wParam in (WM_KEYDOWN, WM_SYSKEYDOWN)):
                    return 1
            except Exception:
                self._fail_safe("Keyboard hook failed. Local input restored.")
        return user32.CallNextHookEx(None, nCode, wParam, lParam)

    def _key(self, info: KBDLLHOOKSTRUCT, down: bool) -> bool:
        if IS_WINE:
            # Wine's X11 driver synchronizes lock LEDs by inserting a synthetic
            # Caps down/up pair with one timestamp just before another key.
            # Resolve the pending press when the next event disambiguates it.
            # Native Windows keeps its ordinary immediate hook path.
            caps = int(info.vkCode) == VK_CAPITAL
            if self._pending_caps is not None:
                stamp, self._pending_caps = self._pending_caps, None
                if caps and not down and stamp == int(info.time):
                    return True
                if self._available:
                    self._process_key(VK_CAPITAL, True)
            if caps and down and self._available and (self._route[0] or self._mods() == {"Shift"}):
                self._pending_caps = int(info.time)
                return True
        return self._process_key(int(info.vkCode), down, int(info.scanCode))

    def _mouse_proc(self, nCode: int, wParam: int, lParam: int) -> int:
        if nCode >= 0 and not self._stop.is_set():
            try:
                info = ctypes.cast(lParam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
                if not info.flags & LLMHF_INJECTED and self._mouse(info, wParam):
                    return 1
            except Exception:
                self._fail_safe("Mouse hook failed. Local input restored.")
        return user32.CallNextHookEx(None, nCode, wParam, lParam)

    def _mouse(self, info: MSLLHOOKSTRUCT, message: int) -> bool:
        _, mouse, route_id = self._route
        if message in _BUTTONS:
            button, down = _BUTTONS[message]
            if button == "back" and info.mouseData >> 16 == 2:
                button = "forward"
            return self._button(button, down, self._point(info.pt))

        if not mouse:
            return False
        if message == WM_MOUSEMOVE:
            self._enqueue(route_id, {"kind": "pointer", "action": "move", **self._point(info.pt)})
            # Blocking movement here freezes the next absolute Windows position.
            return False
        if message in (WM_MOUSEWHEEL, WM_MOUSEHWHEEL):
            delta = ctypes.c_short((info.mouseData >> 16) & 0xFFFF).value
            return self._wheel(delta, message == WM_MOUSEHWHEEL, self._point(info.pt))
        return False

    def _to_unicode(self, vk: int, scan: int, mods: frozenset[str]) -> str:
        if not IS_WINDOWS:
            return ""
        state = (ctypes.c_ubyte * 256)()
        user32.GetKeyboardState(state)
        # Capture applies the phone's own Caps Lock after layout translation.
        state[VK_CAPITAL] = 0
        for code, name in MODIFIER_KEYS.items():
            pressed = name in mods if code in (VK_CONTROL, VK_MENU, VK_SHIFT) else code in self._modifiers
            state[code] = 0x80 if pressed else 0
        state[vk] |= 0x80
        tid = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
        buf = ctypes.create_unicode_buffer(8)
        count = user32.ToUnicodeEx(vk, scan, state, buf, len(buf), 4, user32.GetKeyboardLayout(tid))
        return buf[:count] if count > 0 else ""
