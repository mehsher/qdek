"""Qdek — native Windows desktop application entry point."""

from __future__ import annotations

import asyncio
import json
import os
import socket
import sys
import threading
import time
import webbrowser
from pathlib import Path
from typing import Any, Optional

import webview

from core import APP_NAME, __version__
from core.actions import ActionDispatcher
from core.config import (
    AVAILABLE_ACTIONS,
    BUTTON_ACTIONS,
    CONFIG_PATH,
    HOLD_KEY_PRESETS,
    PRESETS,
    ConfigManager,
)
from core.diagnostics import build_diagnostic_report, copy_to_clipboard
from core.edge_engine import EdgeControlEngine
from core.hid_touchpad import PrecisionTouchpadReader, TouchpadDeviceInfo
from core.input_hooks import InputHooksManager
from core.logger import init_logging, log
from core.osd import FloatingOSD
from core.startup import (
    acquire_single_instance,
    is_startup_enabled,
    release_single_instance,
    set_startup_enabled,
    signal_existing_instance,
    wait_for_show_signal,
)
from core.tray import TrayManager, _render_icon

BASE_DIR = Path(__file__).resolve().parent
UI_DIR = BASE_DIR / "ui"
ICON_PATH = UI_DIR / "app.ico"


def _ensure_icon() -> None:
    try:
        if not ICON_PATH.exists():
            ICON_PATH.parent.mkdir(parents=True, exist_ok=True)
            img = _render_icon("idle")
            img.save(ICON_PATH, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64)])
    except Exception:
        pass


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class TelemetryServer:
    """Tiny loopback WebSocket broadcaster pushing 60fps live trackpad snapshots to the UI."""

    def __init__(self, port: int) -> None:
        self.port = port
        self._loop: Optional[asyncio.AbstractEventLoop] = None
        self._thread: Optional[threading.Thread] = None
        self._clients: set[Any] = set()
        self._ready = threading.Event()
        self._latest_state: Optional[dict[str, Any]] = None
        self._dirty = threading.Event()
        self._stop_flag = False
        self._event_queue: list[dict[str, Any]] = []
        self._ev_lock = threading.Lock()
        self.ui_visible = True

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="Qdek-TelemetryWS", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3.0)

    def stop(self) -> None:
        self._stop_flag = True
        self._dirty.set()
        if self._loop and self._loop.is_running():
            self._loop.call_soon_threadsafe(lambda: None)

    def push_frame(self, payload: dict[str, Any]) -> None:
        if not self.ui_visible:
            return
        self._latest_state = payload
        if self._clients:
            self._dirty.set()

    def push_event(self, event: dict[str, Any]) -> None:
        if not self._clients:
            return
        with self._ev_lock:
            self._event_queue.append(event)
        self._dirty.set()

    def _run(self) -> None:
        asyncio.run(self._main())

    async def _main(self) -> None:
        import websockets

        self._loop = asyncio.get_running_loop()

        async def handler(ws):
            self._clients.add(ws)
            try:
                if self._latest_state is not None:
                    await ws.send(json.dumps(self._latest_state))
                async for _ in ws:
                    pass
            except Exception:
                pass
            finally:
                self._clients.discard(ws)

        async def broadcaster():
            while not self._stop_flag:
                await asyncio.sleep(0.016)  # ~60 Hz cap
                if not self._clients:
                    self._dirty.clear()
                    await asyncio.sleep(0.04)
                    continue

                # Drain discrete events first
                events = []
                with self._ev_lock:
                    if self._event_queue:
                        events = self._event_queue[:]
                        self._event_queue.clear()

                messages: list[str] = [json.dumps(ev) for ev in events]
                if self._dirty.is_set() and self._latest_state is not None:
                    self._dirty.clear()
                    messages.append(json.dumps(self._latest_state))

                if not messages:
                    continue

                dead = []
                for ws in list(self._clients):
                    for msg in messages:
                        try:
                            await ws.send(msg)
                        except Exception:
                            dead.append(ws)
                            break
                for ws in dead:
                    self._clients.discard(ws)

        async with websockets.serve(handler, "127.0.0.1", self.port, ping_interval=None):
            self._ready.set()
            await broadcaster()


class TrackpadControlApp:
    """Orchestrates hardware reader, hooks, edge engine, actions, OSD, tray, and UI."""

    def __init__(self, start_minimized_arg: bool = False) -> None:
        self.config = ConfigManager(CONFIG_PATH)
        self.ws_port = _find_free_port()
        self.telemetry = TelemetryServer(self.ws_port)
        self.osd = FloatingOSD()
        self.osd.set_enabled(bool(self.config.get()["app"].get("show_osd", True)))

        self.window: Optional[webview.Window] = None
        self._quitting = False
        self._last_contacts: list[dict] = []
        self._last_button = False
        self._last_tray_state = "idle"
        self._start_minimized_arg = start_minimized_arg

        self.hooks = InputHooksManager(
            get_config=self.config.snapshot,
            on_armed_changed=self._on_armed_changed,
            is_edge_engaged=lambda: self.engine.active_edge is not None or self.engine.active_corner is not None,
            on_toggle_enabled=self._on_shortcut_toggle_enabled,
        )
        self.actions = ActionDispatcher(
            on_feedback=self._on_action_feedback,
            on_force_release=self.hooks.force_release,
        )
        self.engine = EdgeControlEngine(
            get_config=self.config.snapshot,
            on_step=self.actions.handle_step,
            on_button=self.actions.handle_button,
        )
        self.reader = PrecisionTouchpadReader(
            on_frame=self._on_touch_frame,
            on_mouse_source=self.hooks.notify_mouse_source,
        )
        self.tray = TrayManager(
            on_show=self.show_window,
            on_toggle_enabled=self.toggle_enabled,
            on_quit=self.quit_app,
        )

    def _on_action_feedback(self, edge: str, label: str, value: Optional[int], detail: str) -> None:
        self.osd.show(edge, label, value, detail)
        self.telemetry.push_event({
            "type": "action",
            "edge": edge,
            "label": label,
            "value": value,
            "detail": detail,
            "ts": time.time(),
        })

    def _on_shortcut_toggle_enabled(self) -> None:
        enabled = self.toggle_enabled()
        self.osd.show("top" if enabled else "bottom", APP_NAME, None, "Active" if enabled else "Paused")
        log(f"Pause/resume shortcut toggled enabled={enabled}")

    def _on_armed_changed(self, armed: bool) -> None:
        log(f"Control mode armed={armed}")
        self.engine.set_armed(armed)
        self._update_tray_state()
        self._emit_telemetry()

    def _on_touch_frame(self, contacts: list[dict], button_down: bool, info: TouchpadDeviceInfo) -> None:
        self._last_contacts = contacts
        self._last_button = button_down
        self.engine.process_contacts(contacts)
        self._update_tray_state()
        self._emit_telemetry(info)

    def _update_tray_state(self) -> None:
        enabled = bool(self.config.snapshot().get("enabled", True))
        if not enabled:
            state = "paused"
        elif self.engine.active_edge is not None or self.engine.active_corner is not None:
            state = "active"
        elif self.engine.armed:
            state = "armed"
        else:
            state = "idle"
        if state != self._last_tray_state:
            self._last_tray_state = state
            self.tray.set_state(state, enabled=enabled)

    def _emit_telemetry(self, info: Optional[TouchpadDeviceInfo] = None) -> None:
        dev = info or self.reader.device_info
        cfg = self.config.snapshot()
        hover_zone = "idle"
        hover_edge = None
        if self._last_contacts:
            c0 = self._last_contacts[0]
            hover_zone, hover_edge = self.engine.classify_zone(
                c0["x"], c0["y"], cfg["calibration"]
            )
        self.telemetry.push_frame({
            "type": "frame",
            "contacts": self._last_contacts,
            "button_down": self._last_button,
            "engine": self.engine.status(hover_zone, hover_edge),
            "device": dev.to_dict(),
            "enabled": bool(cfg.get("enabled", True)),
        })

    def show_window(self) -> None:
        if self.window:
            self.telemetry.ui_visible = True
            try:
                self.window.show()
                self.window.restore()
            except Exception:
                pass
            self._emit_telemetry()

    def hide_to_tray(self) -> None:
        if self.window:
            self.telemetry.ui_visible = False
            try:
                self.window.hide()
            except Exception:
                pass

    def toggle_enabled(self) -> bool:
        cur = bool(self.config.get().get("enabled", True))
        updated = self.config.update({"enabled": not cur})
        if not updated["enabled"]:
            self.hooks.force_release()
            self.engine.reset()
        self._update_tray_state()
        self._emit_telemetry()
        self.telemetry.push_event({"type": "config", "config": updated})
        return bool(updated["enabled"])

    def quit_app(self) -> None:
        if self._quitting:
            return
        self._quitting = True
        try:
            self.hooks.force_release()
            self.hooks.stop()
            self.reader.stop()
            self.actions.stop()
            self.osd.stop()
            self.telemetry.stop()
            self.tray.stop()
        except Exception:
            pass
        if self.window:
            try:
                self.window.destroy()
            except Exception:
                pass
        release_single_instance()
        os._exit(0)

    def _on_window_closing(self) -> bool:
        if self._quitting:
            return True
        action = self.config.snapshot()["app"].get("close_action", "ask")
        if action == "tray":
            self.hide_to_tray()
            return False
        if action == "quit":
            self._quitting = True
            return True
        if self.telemetry._clients:
            self.telemetry.push_event({"type": "close_prompt"})
            return False
        return True

    def start_services(self) -> None:
        # Sync startup config with actual Windows registry state
        real_startup = is_startup_enabled()
        if self.config.get()["app"].get("launch_on_startup") != real_startup:
            self.config.update({"app": {"launch_on_startup": real_startup}})

        self.telemetry.start()
        self.osd.start()
        self.reader.start()
        self.hooks.start()
        self.tray.start()
        self._update_tray_state()
        threading.Thread(target=self._watch_show_signal, name="Qdek-ShowSignal", daemon=True).start()

    def _watch_show_signal(self) -> None:
        while not self._quitting:
            if wait_for_show_signal(500):
                log("Received show-window signal from second launch")
                self.show_window()

    def build_api(self) -> "BridgeAPI":
        return BridgeAPI(self)


class BridgeAPI:
    """JavaScript <-> Python bridge exposed cleanly to the sleek WebView2 frontend."""

    def __init__(self, app: TrackpadControlApp) -> None:
        self._app = app

    def get_bootstrap(self) -> dict[str, Any]:
        cfg = self._app.config.get()
        cfg["app"]["launch_on_startup"] = is_startup_enabled()
        return {
            "app_name": APP_NAME,
            "version": __version__,
            "ws_port": self._app.ws_port,
            "config_path": str(CONFIG_PATH),
            "config": cfg,
            "device": self._app.reader.device_info.to_dict(),
            "actions": AVAILABLE_ACTIONS,
            "button_actions": BUTTON_ACTIONS,
            "presets": PRESETS,
            "hotkey_presets": HOLD_KEY_PRESETS,
        }

    def save_config(self, patch: dict[str, Any]) -> dict[str, Any]:
        updated = self._app.config.update(patch)
        self._app.osd.set_enabled(bool(updated["app"].get("show_osd", True)))
        if not updated.get("enabled", True):
            self._app.hooks.force_release()
            self._app.engine.reset()
        self._app._update_tray_state()
        self._app._emit_telemetry()
        return updated

    def apply_preset(self, preset_id: str) -> dict[str, Any]:
        updated = self._app.config.apply_preset(preset_id)
        self._app._emit_telemetry()
        return updated

    def reset_config(self) -> dict[str, Any]:
        updated = self._app.config.reset()
        self._app.osd.set_enabled(bool(updated["app"].get("show_osd", True)))
        self._app._update_tray_state()
        self._app._emit_telemetry()
        return updated

    def set_startup(self, enabled: bool) -> dict[str, Any]:
        minimized = bool(self._app.config.get()["app"].get("start_minimized", True))
        actual = set_startup_enabled(bool(enabled), Path(__file__).resolve(), minimized=minimized)
        updated = self._app.config.update({"app": {"launch_on_startup": actual}})
        return {"enabled": actual, "config": updated}

    def start_key_capture(self) -> bool:
        def _captured(vk: int, label: str) -> None:
            updated = self._app.config.update({"hotkey": {"vk": vk, "label": label}})
            self._app.telemetry.push_event({
                "type": "key_captured",
                "vk": vk,
                "label": label,
                "config": updated,
            })

        self._app.hooks.start_key_capture(_captured)
        return True

    def cancel_key_capture(self) -> bool:
        self._app.hooks.cancel_key_capture()
        return True

    def start_pause_key_capture(self) -> bool:
        def _captured(vk: int, ctrl: bool, shift: bool, alt: bool, label: str) -> None:
            updated = self._app.config.update({
                "pause_hotkey": {
                    "enabled": True,
                    "vk": vk,
                    "ctrl": ctrl,
                    "shift": shift,
                    "alt": alt,
                    "label": label,
                }
            })
            self._app.telemetry.push_event({
                "type": "pause_key_captured",
                "label": label,
                "config": updated,
            })

        self._app.hooks.start_pause_key_capture(_captured)
        return True

    def cancel_pause_key_capture(self) -> bool:
        self._app.hooks.cancel_pause_key_capture()
        return True

    def open_url(self, url: str) -> bool:
        if isinstance(url, str) and url.startswith("https://"):
            try:
                webbrowser.open(url)
                return True
            except Exception:
                return False
        return False

    def submit_feedback(self, kind: str) -> dict[str, Any]:
        urls = {
            "works": "https://github.com/mehsher/qdek/issues/new?template=works_on_my_laptop.yml",
            "bug": "https://github.com/mehsher/qdek/issues/new?template=bug_report.yml",
        }
        url = urls.get(kind)
        if not url:
            return {"ok": False, "copied": False, "url": ""}
        report = build_diagnostic_report(
            config=self._app.config.snapshot(),
            device_info=self._app.reader.device_info,
        )
        copied = copy_to_clipboard(report)
        opened = self.open_url(url)
        return {"ok": opened, "copied": copied, "url": url, "report": report}

    def toggle_enabled(self) -> dict[str, Any]:
        enabled = self._app.toggle_enabled()
        return {"enabled": enabled}

    def open_config_folder(self) -> bool:
        try:
            CONFIG_PATH.parent.mkdir(parents=True, exist_ok=True)
            os.startfile(str(CONFIG_PATH.parent))
            return True
        except Exception:
            return False

    def hide_to_tray(self) -> None:
        self._app.hide_to_tray()

    def quit_app(self) -> None:
        self._app.quit_app()


def main() -> None:
    init_logging()
    if not acquire_single_instance():
        signaled = signal_existing_instance()
        log(f"Another instance is already running; signaled_show={signaled}; exiting.")
        return

    _ensure_icon()
    start_minimized_arg = "--minimized" in sys.argv
    app = TrackpadControlApp(start_minimized_arg=start_minimized_arg)
    app.start_services()

    cfg = app.config.get()
    should_hide = start_minimized_arg or bool(cfg["app"].get("start_minimized", False))
    app.telemetry.ui_visible = not should_hide

    index_url = (UI_DIR / "index.html").resolve().as_uri()
    window = webview.create_window(
        title=APP_NAME,
        url=index_url,
        js_api=app.build_api(),
        width=1040,
        height=720,
        min_size=(880, 620),
        background_color="#0A0B0E",
        hidden=should_hide,
        resizable=True,
    )
    app.window = window
    window.events.closing += app._on_window_closing

    def _on_closed() -> None:
        if not app._quitting:
            app.quit_app()

    window.events.closed += _on_closed

    try:
        webview.start(debug=False, gui="edgechromium")
    finally:
        app.quit_app()


if __name__ == "__main__":
    main()
