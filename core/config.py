"""Configuration management, presets, and validation for Qdek."""

from __future__ import annotations

import copy
import json
import os
import shutil
import threading
from pathlib import Path
from typing import Any

_APPDATA = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
APP_DATA_DIR = _APPDATA / "Qdek"
LEGACY_APP_DATA_DIR = _APPDATA / "TrackpadControlPad"
CONFIG_PATH = APP_DATA_DIR / "config.json"

EDGE_NAMES = ("top", "bottom", "left", "right")
CORNER_NAMES = ("top_left", "top_right", "bottom_left", "bottom_right")

AVAILABLE_ACTIONS = [
    {"id": "none", "label": "Disabled", "category": "General"},
    {"id": "volume", "label": "Volume Up / Down", "category": "System"},
    {"id": "brightness", "label": "Brightness Up / Down", "category": "System"},
    {"id": "scroll_vertical", "label": "Scroll Up / Down", "category": "Navigation"},
    {"id": "scroll_horizontal", "label": "Horizontal Scroll", "category": "Navigation"},
    {"id": "media_seek", "label": "Media Scrub Back / Forward", "category": "Media"},
    {"id": "zoom", "label": "Zoom In / Out", "category": "Navigation"},
    {"id": "browser_tab", "label": "Switch Tabs", "category": "Navigation"},
    {"id": "virtual_desktop", "label": "Switch Desktop", "category": "Navigation"},
    {"id": "brush_size", "label": "Brush Size Up / Down", "category": "Creative"},
    {"id": "timeline_scrub", "label": "Timeline Scrub", "category": "Creative"},
]

BUTTON_ACTIONS = [
    {"id": "none", "label": "Disabled", "category": "General"},
    {"id": "play_pause", "label": "Play / Pause", "category": "Media"},
    {"id": "next_track", "label": "Next Track", "category": "Media"},
    {"id": "prev_track", "label": "Previous Track", "category": "Media"},
    {"id": "mute", "label": "Mute / Unmute", "category": "System"},
    {"id": "screenshot_snip", "label": "Screenshot Snip (Clipboard)", "category": "System"},
    {"id": "copy", "label": "Copy (Ctrl+C)", "category": "Editing"},
    {"id": "paste", "label": "Paste (Ctrl+V)", "category": "Editing"},
    {"id": "undo", "label": "Undo (Ctrl+Z)", "category": "Editing"},
    {"id": "redo", "label": "Redo (Ctrl+Y)", "category": "Editing"},
    {"id": "new_tab", "label": "New Tab (Ctrl+T)", "category": "Browser"},
    {"id": "close_tab", "label": "Close Tab (Ctrl+W)", "category": "Browser"},
    {"id": "reopen_tab", "label": "Reopen Tab (Ctrl+Shift+T)", "category": "Browser"},
    {"id": "fullscreen", "label": "Toggle Fullscreen (F11)", "category": "Window"},
    {"id": "task_view", "label": "Task View (Win+Tab)", "category": "Window"},
    {"id": "show_desktop", "label": "Show Desktop (Win+D)", "category": "Window"},
    {"id": "clipboard_history", "label": "Clipboard History (Win+V)", "category": "System"},
    {"id": "emoji_picker", "label": "Emoji Picker (Win+.)", "category": "System"},
    {"id": "lock_pc", "label": "Lock PC", "category": "System"},
]

VALID_EDGE_ACTION_IDS = {a["id"] for a in AVAILABLE_ACTIONS}
VALID_BUTTON_ACTION_IDS = {a["id"] for a in BUTTON_ACTIONS}

HOLD_KEY_PRESETS = [
    {"vk": 0xA2, "label": "Left Ctrl", "note": "Default hold key next to the trackpad"},
    {"vk": 0xA3, "label": "Right Ctrl", "note": "Clean dedicated hold key on right side"},
    {"vk": 0x14, "label": "CapsLock", "note": "Suppressed while held so Caps won't toggle"},
    {"vk": 0xA5, "label": "Right Alt", "note": "Watch AltGr on international layouts"},
    {"vk": 0xA4, "label": "Left Alt", "note": "Easy thumb hold next to spacebar"},
    {"vk": 0x7C, "label": "F13", "note": "Dedicated extra key if mapped on keyboard"},
    {"vk": 0x91, "label": "Scroll Lock", "note": "Rarely used toggle key"},
]

DEFAULT_CONFIG: dict[str, Any] = {
    "version": 2,
    "enabled": True,
    "hotkey": {
        "vk": 0xA2,  # Left Ctrl default
        "label": "Left Ctrl",
        "suppress_key": True,
        "suppress_cursor_mode": "while_held",  # "while_held" | "on_edge"
        "allow_external_mouse": True,
    },
    "pause_hotkey": {
        "enabled": False,
        "vk": 0x50,  # P -> Ctrl+Shift+P default
        "ctrl": True,
        "shift": True,
        "alt": False,
        "label": "Ctrl+Shift+P",
    },
    "calibration": {
        "bounds": {
            "min_x": 0.0,
            "max_x": 1.0,
            "min_y": 0.0,
            "max_y": 1.0,
        },
        "strip_width": {
            "top": 0.14,
            "bottom": 0.14,
            "left": 0.11,
            "right": 0.11,
        },
        # Size of each corner button as percentage of usable trackpad span
        "corner_dead_zone": 0.16,
    },
    "edges": {
        "top": {
            "enabled": True,
            "action": "brightness",
            "sensitivity": 1.0,
            "invert": False,
            "step_threshold": 0.025,
        },
        "bottom": {
            "enabled": True,
            "action": "media_seek",
            "sensitivity": 1.0,
            "invert": False,
            "step_threshold": 0.032,
        },
        "left": {
            "enabled": True,
            "action": "scroll_vertical",
            "sensitivity": 1.2,
            "invert": False,
            "step_threshold": 0.022,
        },
        "right": {
            "enabled": True,
            "action": "volume",
            "sensitivity": 1.1,
            "invert": True,  # Slide UP on right edge -> Volume UP
            "step_threshold": 0.022,
        },
    },
    "corners": {
        "top_left": {"enabled": True, "action": "screenshot_snip"},
        "top_right": {"enabled": True, "action": "mute"},
        "bottom_left": {"enabled": True, "action": "play_pause"},
        "bottom_right": {"enabled": True, "action": "next_track"},
    },
    "app": {
        "start_minimized": False,
        "launch_on_startup": False,
        "close_action": "ask",  # "ask" | "tray" | "quit"
        "show_osd": True,
        "show_trails_in_ui": True,
    },
}

PRESETS: dict[str, dict[str, Any]] = {
    "media_system": {
        "label": "Media & System",
        "description": "Brightness top, media scrub bottom, scroll left, volume right",
        "edges": {
            "top": {"enabled": True, "action": "brightness", "invert": False, "sensitivity": 1.0, "step_threshold": 0.025},
            "bottom": {"enabled": True, "action": "media_seek", "invert": False, "sensitivity": 1.0, "step_threshold": 0.032},
            "left": {"enabled": True, "action": "scroll_vertical", "invert": False, "sensitivity": 1.2, "step_threshold": 0.022},
            "right": {"enabled": True, "action": "volume", "invert": True, "sensitivity": 1.1, "step_threshold": 0.022},
        },
    },
    "creative_editing": {
        "label": "Creative & Video",
        "description": "Zoom top, timeline scrub bottom, brush size left, volume right",
        "edges": {
            "top": {"enabled": True, "action": "zoom", "invert": False, "sensitivity": 1.0, "step_threshold": 0.035},
            "bottom": {"enabled": True, "action": "timeline_scrub", "invert": False, "sensitivity": 1.4, "step_threshold": 0.018},
            "left": {"enabled": True, "action": "brush_size", "invert": True, "sensitivity": 1.1, "step_threshold": 0.032},
            "right": {"enabled": True, "action": "volume", "invert": True, "sensitivity": 1.1, "step_threshold": 0.022},
        },
    },
    "reading_web": {
        "label": "Reading & Web",
        "description": "Switch tabs top, horizontal scroll bottom, vertical scroll left, zoom right",
        "edges": {
            "top": {"enabled": True, "action": "browser_tab", "invert": False, "sensitivity": 1.0, "step_threshold": 0.09},
            "bottom": {"enabled": True, "action": "scroll_horizontal", "invert": False, "sensitivity": 1.1, "step_threshold": 0.024},
            "left": {"enabled": True, "action": "scroll_vertical", "invert": False, "sensitivity": 1.3, "step_threshold": 0.02},
            "right": {"enabled": True, "action": "zoom", "invert": True, "sensitivity": 1.0, "step_threshold": 0.04},
        },
    },
    "minimal": {
        "label": "Minimal Dual",
        "description": "Brightness top and volume right only; left and bottom disabled",
        "edges": {
            "top": {"enabled": True, "action": "brightness", "invert": False, "sensitivity": 1.0, "step_threshold": 0.025},
            "bottom": {"enabled": False, "action": "none"},
            "left": {"enabled": False, "action": "none"},
            "right": {"enabled": True, "action": "volume", "invert": True, "sensitivity": 1.1, "step_threshold": 0.022},
        },
    },
}


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in override.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, float(val)))


def validate_config(cfg: dict[str, Any]) -> dict[str, Any]:
    merged = _deep_merge(DEFAULT_CONFIG, cfg if isinstance(cfg, dict) else {})

    # Drop any removed legacy keys cleanly
    merged["version"] = 2
    cal = merged["calibration"]
    cal.pop("edge_lock_hysteresis", None)

    bounds = cal["bounds"]
    min_x = _clamp(bounds.get("min_x", 0.0), 0.0, 0.30)
    max_x = _clamp(bounds.get("max_x", 1.0), 0.70, 1.0)
    min_y = _clamp(bounds.get("min_y", 0.0), 0.0, 0.30)
    max_y = _clamp(bounds.get("max_y", 1.0), 0.70, 1.0)
    if max_x - min_x < 0.4:
        min_x, max_x = 0.0, 1.0
    if max_y - min_y < 0.4:
        min_y, max_y = 0.0, 1.0
    cal["bounds"] = {
        "min_x": round(min_x, 4),
        "max_x": round(max_x, 4),
        "min_y": round(min_y, 4),
        "max_y": round(max_y, 4),
    }

    for edge in EDGE_NAMES:
        cal["strip_width"][edge] = round(_clamp(cal["strip_width"].get(edge, 0.12), 0.04, 0.28), 4)
        ec = merged["edges"][edge]
        for legacy in ("tap_action", "custom_dec", "custom_inc", "custom_tap"):
            ec.pop(legacy, None)
        ec["enabled"] = bool(ec.get("enabled", True))
        ec["invert"] = bool(ec.get("invert", False))
        ec["sensitivity"] = round(_clamp(ec.get("sensitivity", 1.0), 0.2, 3.0), 2)
        ec["step_threshold"] = round(_clamp(ec.get("step_threshold", 0.025), 0.008, 0.25), 4)
        if ec.get("action") not in VALID_EDGE_ACTION_IDS:
            ec["action"] = "none"

    for corner in CORNER_NAMES:
        cc = merged["corners"][corner]
        cc["enabled"] = bool(cc.get("enabled", True))
        if cc.get("action") not in VALID_BUTTON_ACTION_IDS:
            cc["action"] = "none"

    cal["corner_dead_zone"] = round(_clamp(cal.get("corner_dead_zone", 0.16), 0.08, 0.32), 4)

    hk = merged["hotkey"]
    hk["vk"] = int(hk.get("vk", 0xA2)) & 0xFF
    if hk["vk"] == 0:
        hk["vk"] = 0xA2
        hk["label"] = "Left Ctrl"
    if hk.get("suppress_cursor_mode") not in ("while_held", "on_edge"):
        hk["suppress_cursor_mode"] = "while_held"

    phk = merged["pause_hotkey"]
    phk["enabled"] = bool(phk.get("enabled", False))
    phk["vk"] = int(phk.get("vk", 0x50)) & 0xFF
    phk["ctrl"] = bool(phk.get("ctrl", True))
    phk["shift"] = bool(phk.get("shift", True))
    phk["alt"] = bool(phk.get("alt", False))
    if phk["vk"] == 0:
        phk["vk"] = 0x50
        phk["ctrl"] = True
        phk["shift"] = True
        phk["alt"] = False
        phk["label"] = "Ctrl+Shift+P"
    if not phk.get("label"):
        phk["label"] = "Ctrl+Shift+P"

    app = merged["app"]
    for legacy in ("run_in_background", "haptic_pulse", "theme"):
        app.pop(legacy, None)
    app["start_minimized"] = bool(app.get("start_minimized", False))
    app["launch_on_startup"] = bool(app.get("launch_on_startup", False))
    if app.get("close_action") not in ("ask", "tray", "quit"):
        app["close_action"] = "ask"
    app["show_osd"] = bool(app.get("show_osd", True))
    app["show_trails_in_ui"] = bool(app.get("show_trails_in_ui", True))

    return merged


class ConfigManager:
    """Thread-safe JSON config store."""

    def __init__(self, path: Path = CONFIG_PATH) -> None:
        self.path = path
        self._lock = threading.RLock()
        self._data = self._load()

    def _load(self) -> dict[str, Any]:
        # One-time seamless migration from legacy TrackpadControlPad config folder
        if not self.path.exists() and self.path == CONFIG_PATH:
            legacy_cfg = LEGACY_APP_DATA_DIR / "config.json"
            if legacy_cfg.exists():
                try:
                    self.path.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(legacy_cfg, self.path)
                except Exception:
                    pass
        if self.path.exists():
            try:
                raw = json.loads(self.path.read_text(encoding="utf-8"))
                return validate_config(raw)
            except Exception:
                pass
        data = validate_config(DEFAULT_CONFIG)
        self._write(data)
        return data

    def _write(self, data: dict[str, Any]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(self.path)

    def get(self) -> dict[str, Any]:
        with self._lock:
            return copy.deepcopy(self._data)

    def snapshot(self) -> dict[str, Any]:
        """Return the current config dict reference for lock-free read-only hot paths."""
        return self._data

    def update(self, patch: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self._data = validate_config(_deep_merge(self._data, patch))
            self._write(self._data)
            return copy.deepcopy(self._data)

    def reset(self) -> dict[str, Any]:
        with self._lock:
            self._data = validate_config(DEFAULT_CONFIG)
            self._write(self._data)
            return copy.deepcopy(self._data)

    def apply_preset(self, preset_id: str) -> dict[str, Any]:
        preset = PRESETS.get(preset_id)
        if not preset:
            return self.get()
        with self._lock:
            patch = {"edges": {edge: dict(ec) for edge, ec in preset["edges"].items()}}
            self._data = validate_config(_deep_merge(self._data, patch))
            self._write(self._data)
            return copy.deepcopy(self._data)
