"""Validated non-secret preferences, kept separate from the pairing store."""
from __future__ import annotations

import json
import math
import re
import sys
from pathlib import Path
from typing import Any, Dict

from inputbridge.protocol import DEFAULT_PORT, HEARTBEAT_TIMEOUT
from inputbridge.identity import atomic_write
from inputbridge.hotkey import DEFAULTS as SHORTCUTS, validate, normalize

THEMES = ("system", "light", "dark")
ACCENTS = ("blue", "teal", "violet", "amber", "slate")
POINTER_RATES = (30, 60, 120)
CURSOR_SHAPES = ("arrow", "compact", "dot", "crosshair")
CURSOR_SIZES = ("small", "medium", "large")
RIGHT_BUTTON_ACTIONS = ("context", "back", "none")
MIDDLE_BUTTON_ACTIONS = ("none", "recents", "home")
PROFILES = ("custom", "work", "phone", "typing", "navigation")
PHONE_MODE_VALUES = ("PHONE_BOTH", "PHONE_KEYBOARD", "PHONE_MOUSE")

DEFAULT_CONFIG: Dict[str, Any] = {
    "host": "",
    "port": DEFAULT_PORT,
    "device_name": "Windows laptop" if sys.platform == "win32" else "Linux computer",
    "override_phone": False,
    "default_mode": "PHONE_BOTH",
    "auto_connect": True,
    "toggle_shortcut_display": SHORTCUTS["toggle"],
    "emergency_shortcut_display": SHORTCUTS["emergency"],
    "notifications": True,
    "phone_name": "Android phone",
    "theme": "system",
    "accent": "blue",
    "compact_mode": False,
    "pointer_rate_hz": 120,
    "scroll_direction": 1,
    "scroll_sensitivity": 1.0,
    "right_button_action": "context",
    "middle_button_action": "none",
    "cursor_shape": "arrow",
    "cursor_size": "medium",
    "cursor_fill": "#FFFFFF",
    "cursor_outline": "#1B2430",
    "cursor_trail": False,
    "click_ripple": False,
    "profile": "custom",
    "start_minimized": False,
    "diagnostics_enabled": True,
    "connection_timeout": HEARTBEAT_TIMEOUT,
}


def config_path() -> Path:
    base = Path.home() / ".inputbridge"
    base.mkdir(parents=True, exist_ok=True)
    return base / "config.json"


def normalize_config(cfg: Dict[str, Any]) -> Dict[str, Any]:
    result = DEFAULT_CONFIG.copy()
    result.update({k: v for k, v in cfg.items() if k in DEFAULT_CONFIG})

    result["host"] = str(result.get("host") or DEFAULT_CONFIG["host"]).strip()
    result["device_name"] = str(result.get("device_name") or DEFAULT_CONFIG["device_name"]).strip()
    result["phone_name"] = str(result.get("phone_name") or DEFAULT_CONFIG["phone_name"]).strip()
    for key in ("device_name", "phone_name"):
        result[key] = " ".join(result[key].split())[:48] or DEFAULT_CONFIG[key]

    try:
        port = int(result.get("port", DEFAULT_PORT))
    except (TypeError, ValueError, OverflowError):
        port = DEFAULT_PORT
    result["port"] = port if 1 <= port <= 65535 else DEFAULT_PORT

    for key, allowed in (
        ("theme", THEMES),
        ("accent", ACCENTS),
        ("cursor_shape", CURSOR_SHAPES),
        ("cursor_size", CURSOR_SIZES),
        ("right_button_action", RIGHT_BUTTON_ACTIONS),
        ("middle_button_action", MIDDLE_BUTTON_ACTIONS),
        ("profile", PROFILES),
    ):
        if str(result.get(key, "")).lower() not in allowed:
            result[key] = DEFAULT_CONFIG[key]
        else:
            result[key] = str(result[key]).lower()

    if result["default_mode"] not in PHONE_MODE_VALUES:
        result["default_mode"] = DEFAULT_CONFIG["default_mode"]

    try:
        rate = int(result["pointer_rate_hz"])
    except (TypeError, ValueError, OverflowError):
        rate = DEFAULT_CONFIG["pointer_rate_hz"]
    result["pointer_rate_hz"] = rate if rate in POINTER_RATES else DEFAULT_CONFIG["pointer_rate_hz"]

    try:
        direction = int(result.get("scroll_direction", 1))
    except (TypeError, ValueError, OverflowError):
        direction = 1
    result["scroll_direction"] = 1 if direction >= 0 else -1

    try:
        sensitivity = float(result.get("scroll_sensitivity", 1.0))
    except (TypeError, ValueError, OverflowError):
        sensitivity = 1.0
    result["scroll_sensitivity"] = round(min(3.0, max(0.25, sensitivity)), 2)

    try:
        timeout = float(result.get("connection_timeout", HEARTBEAT_TIMEOUT))
    except (TypeError, ValueError, OverflowError):
        timeout = HEARTBEAT_TIMEOUT
    result["connection_timeout"] = round(min(15.0, max(3.0, timeout)), 1) if math.isfinite(timeout) else HEARTBEAT_TIMEOUT

    for key in ("cursor_fill", "cursor_outline"):
        value = str(result.get(key) or DEFAULT_CONFIG[key]).strip()
        result[key] = value if re.fullmatch(r"#[0-9a-fA-F]{6}", value) else DEFAULT_CONFIG[key]

    for key in (
        "override_phone",
        "auto_connect",
        "notifications",
        "compact_mode",
        "cursor_trail",
        "click_ripple",
        "start_minimized",
        "diagnostics_enabled",
    ):
        if type(result[key]) is not bool:
            result[key] = DEFAULT_CONFIG[key]

    for key in ("toggle_shortcut_display", "emergency_shortcut_display"):
        value = str(result.get(key) or "").split(" / ")[0].split(" (")[0].strip()
        result[key] = normalize(value)
    # Linux may consume Ctrl+Alt+F12 to switch virtual terminals before a
    # client sees it. Migrate the original Windows-derived default on Linux.
    if (sys.platform.startswith("linux") and result["emergency_shortcut_display"] == "Ctrl+Alt+F12"
            and result["toggle_shortcut_display"] != SHORTCUTS["emergency"]):
        result["emergency_shortcut_display"] = SHORTCUTS["emergency"]
    if validate(result["toggle_shortcut_display"], result["emergency_shortcut_display"]):
        result["toggle_shortcut_display"] = DEFAULT_CONFIG["toggle_shortcut_display"]
        result["emergency_shortcut_display"] = DEFAULT_CONFIG["emergency_shortcut_display"]
    return result


def load_config() -> Dict[str, Any]:
    p = config_path()
    if not p.exists():
        cfg = normalize_config({})
        save_config(cfg)
        return cfg
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("config root is not an object")
        cfg = normalize_config(data)
        if "paired_token" in data:
            # Legacy releases transmitted this credential in cleartext.
            save_config(cfg)
        return cfg
    except (OSError, ValueError, TypeError):
        return normalize_config({})


def save_config(cfg: Dict[str, Any]) -> None:
    p = config_path()
    atomic_write(p, json.dumps(normalize_config(cfg), indent=2, allow_nan=False).encode("utf-8"))
