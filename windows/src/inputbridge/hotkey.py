"""The low-level hook owns shortcuts, including while Windows input is suppressed."""
from __future__ import annotations

from dataclasses import dataclass
import sys

DEFAULTS = {"toggle": "Shift+CapsLock",
            "emergency": "Ctrl+Alt+Esc" if sys.platform.startswith("linux") else "Ctrl+Alt+F12"}
MODIFIER_KEYS = {
    0x10: "Shift", 0xA0: "Shift", 0xA1: "Shift",
    0x11: "Ctrl", 0xA2: "Ctrl", 0xA3: "Ctrl",
    0x12: "Alt", 0xA4: "Alt", 0xA5: "Alt",
    0x5B: "Win", 0x5C: "Win",
}
_MODIFIERS = {"ctrl": "Ctrl", "control": "Ctrl", "alt": "Alt", "shift": "Shift",
              "win": "Win", "windows": "Win", "meta": "Win", "super": "Win"}
_NAMES = {
    **{chr(v): v for v in (*range(0x41, 0x5B), *range(0x30, 0x3A))},
    **{f"F{i}": 0x6F + i for i in range(1, 25)},
    "CapsLock": 0x14, "Tab": 9, "Esc": 27, "Space": 32, "Enter": 13,
    "End": 35, "Home": 36, "Insert": 45, "Delete": 46, "Pause": 19,
    "ScrollLock": 145, "PageUp": 33, "PageDown": 34,
}
_ALIASES = {name.lower(): name for name in _NAMES}
_ALIASES.update({"escape": "Esc", "del": "Delete", "return": "Enter"})
_RESERVED = {"Ctrl+Alt+Delete", "Alt+F4", "Win+L", "Ctrl+Shift+Esc", "Ctrl+Alt+Tab",
             "Alt+Tab", "Win+Tab", "Win+D", "Ctrl+Esc"}


def normalize(text: str) -> str:
    parts = [part.strip().lower() for part in text.split("+")]
    mods = {_MODIFIERS[key] for key in parts if key in _MODIFIERS}
    keys = [_ALIASES.get(key, key) for key in parts if key not in _MODIFIERS]
    return "+".join([mod for mod in ("Ctrl", "Alt", "Shift", "Win") if mod in mods] + keys)


def parse(text: str) -> tuple[frozenset[str], str] | None:
    *mods, key = normalize(text).split("+")
    if key not in _NAMES or any(mod not in _MODIFIERS.values() for mod in mods):
        return None
    return frozenset(mods), key


def validate(toggle: str, emergency: str) -> list[str]:
    errors = []
    for label, text in (("Toggle", toggle), ("Emergency", emergency)):
        parsed = parse(text)
        if not parsed:
            errors.append(f"{label} needs a supported key, such as Shift+CapsLock or Ctrl+F10.")
        elif not parsed[0] and not (label == "Toggle" and parsed[1] == "CapsLock"):
            errors.append(f"Use a modifier for {label.lower()} so ordinary keys still work.")
        elif normalize(text) in _RESERVED:
            errors.append(f"{label} conflicts with a reserved shortcut.")
    binding = parse(toggle)
    if (normalize(toggle) == normalize(emergency) or normalize(emergency) == DEFAULTS["toggle"]
            or (binding and binding[1] == "F12" and {"Ctrl", "Alt"} <= binding[0])):
        errors.append("Keep the toggle separate from the emergency shortcuts.")
    return errors


@dataclass(frozen=True)
class Binding:
    modifiers: frozenset[str]
    vk: int

    @classmethod
    def from_text(cls, text: str) -> Binding:
        parsed = parse(text)
        if not parsed:
            raise ValueError("Invalid shortcut")
        mods, name = parsed
        return cls(mods, _NAMES[name])

    def matches(self, vk: int, mods: frozenset[str]) -> bool:
        return self.vk == vk and self.modifiers == mods
