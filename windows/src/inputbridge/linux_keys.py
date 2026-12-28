"""Translate desktop XKB names without loading a window toolkit."""
from inputbridge.capture import VK_CAPITAL, VK_GRAVE


_KEYSYM = {
    "Shift_L": 0xA0, "Shift_R": 0xA1, "Control_L": 0xA2, "Control_R": 0xA3,
    "Alt_L": 0xA4, "Alt_R": 0xA5, "Meta_L": 0x5B, "Meta_R": 0x5C,
    "Super_L": 0x5B, "Super_R": 0x5C, "ISO_Level3_Shift": 0xA5,
    "BackSpace": 8, "Tab": 9, "ISO_Left_Tab": 9, "Return": 13, "KP_Enter": 13,
    "Pause": 19, "Caps_Lock": VK_CAPITAL, "Escape": 27, "space": 32,
    "grave": VK_GRAVE, "asciitilde": VK_GRAVE,
    "Prior": 33, "Next": 34, "End": 35, "Home": 36, "Left": 37,
    "Up": 38, "Right": 39, "Down": 40, "Insert": 45, "Delete": 46,
    "Scroll_Lock": 145, "XF86Back": 166, "XF86HomePage": 172,
    **{f"F{i}": 0x6F + i for i in range(1, 25)},
    **{f"KP_{i}": 0x60 + i for i in range(10)},
}


def virtual_key(keysym: str) -> int:
    if len(keysym) == 1 and keysym.isascii() and keysym.isalnum():
        return ord(keysym.upper())
    # Printable punctuation and non-Latin characters carry their actual text.
    return _KEYSYM.get(keysym, 0xE7)
