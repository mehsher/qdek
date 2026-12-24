"""Minimalist dynamic system tray icon for Qdek using pystray + Pillow."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Callable, Optional

import pystray
from PIL import Image, ImageDraw

_ICON_ASSET = Path(__file__).resolve().parent.parent / "ui" / "qdek-icon.png"
_BASE_ICON: Optional[Image.Image] = None


def _get_base_icon() -> Image.Image:
    global _BASE_ICON
    if _BASE_ICON is None:
        try:
            if _ICON_ASSET.exists():
                _BASE_ICON = Image.open(_ICON_ASSET).convert("RGBA").resize((64, 64), Image.Resampling.LANCZOS)
        except Exception:
            _BASE_ICON = None
    if _BASE_ICON is not None:
        return _BASE_ICON.copy()
    # Fallback dark badge
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([4, 4, 60, 60], radius=14, fill=(14, 16, 21, 255), outline=(62, 70, 84, 255), width=2)
    return img


def _render_icon(state: str = "idle") -> Image.Image:
    """Render the Qdek tray icon with a tiny corner status indicator dot."""
    img = _get_base_icon()
    d = ImageDraw.Draw(img)
    dot_color = {
        "active": (52, 211, 153, 255),   # bright emerald
        "armed": (96, 165, 250, 255),    # sky blue
        "paused": (113, 113, 122, 255),  # muted zinc
    }.get(state, (52, 211, 153, 220))
    # Subtle bottom-right status badge
    d.ellipse([42, 42, 62, 62], fill=(10, 12, 16, 255))
    d.ellipse([45, 45, 59, 59], fill=dot_color)
    return img


class TrayManager:
    """Manages the Windows notification area icon and menu."""

    def __init__(
        self,
        on_show: Callable[[], None],
        on_toggle_enabled: Callable[[], bool],
        on_quit: Callable[[], None],
    ) -> None:
        self._on_show = on_show
        self._on_toggle_enabled = on_toggle_enabled
        self._on_quit = on_quit
        self._icon: Optional[pystray.Icon] = None
        self._thread: Optional[threading.Thread] = None
        self._enabled = True

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._icon = pystray.Icon(
            "Qdek",
            _render_icon("idle"),
            "Qdek",
            menu=pystray.Menu(
                pystray.MenuItem("Open Qdek", lambda icon, item: self._on_show(), default=True),
                pystray.MenuItem(
                    lambda item: "Pause Qdek" if self._enabled else "Resume Qdek",
                    lambda icon, item: self._toggle(),
                ),
                pystray.Menu.SEPARATOR,
                pystray.MenuItem("Quit", lambda icon, item: self._quit()),
            ),
        )
        self._thread = threading.Thread(target=self._icon.run, name="Qdek-Tray", daemon=True)
        self._thread.start()

    def _toggle(self) -> None:
        self._enabled = self._on_toggle_enabled()
        self.set_state("idle" if self._enabled else "paused")

    def _quit(self) -> None:
        if self._icon:
            self._icon.stop()
        self._on_quit()

    def set_state(self, state: str, enabled: Optional[bool] = None) -> None:
        if enabled is not None:
            self._enabled = enabled
        if self._icon:
            try:
                effective = state if self._enabled else "paused"
                self._icon.icon = _render_icon(effective)
                tooltip = {
                    "idle": "Qdek — Ready",
                    "armed": "Qdek — Armed",
                    "active": "Qdek — Active",
                    "paused": "Qdek — Paused",
                }.get(effective, "Qdek")
                self._icon.title = tooltip
            except Exception:
                pass

    def stop(self) -> None:
        if self._icon:
            try:
                self._icon.stop()
            except Exception:
                pass
