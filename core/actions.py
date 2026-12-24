"""Action dispatcher for the 10 edge slide actions and corner button actions."""

from __future__ import annotations

import ctypes
import queue
import threading
import time
from ctypes import wintypes
from typing import Any, Callable, Optional

from core.edge_engine import CornerButtonEvent, EdgeStepEvent
from core.input_hooks import TCP_INJECT_TAG
from core.logger import log

user32 = ctypes.windll.user32
user32.SendInput.argtypes = [wintypes.UINT, ctypes.c_void_p, ctypes.c_int]
user32.SendInput.restype = wintypes.UINT
user32.LockWorkStation.argtypes = []
user32.LockWorkStation.restype = wintypes.BOOL

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1

KEYEVENTF_EXTENDEDKEY = 0x0001
KEYEVENTF_KEYUP = 0x0002

MOUSEEVENTF_WHEEL = 0x0800
MOUSEEVENTF_HWHEEL = 0x01000
WHEEL_DELTA = 120

# Virtual key codes
VK_TAB = 0x09
VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_LEFT = 0x25
VK_RIGHT = 0x27
VK_C = 0x43
VK_D = 0x44
VK_S = 0x53
VK_T = 0x54
VK_V = 0x56
VK_W = 0x57
VK_Y = 0x59
VK_Z = 0x5A
VK_LWIN = 0x5B
VK_F11 = 0x7A
VK_VOLUME_MUTE = 0xAD
VK_VOLUME_DOWN = 0xAE
VK_VOLUME_UP = 0xAF
VK_MEDIA_NEXT_TRACK = 0xB0
VK_MEDIA_PREV_TRACK = 0xB1
VK_MEDIA_PLAY_PAUSE = 0xB3
VK_OEM_PERIOD = 0xBE
VK_OEM_4 = 0xDB  # '['
VK_OEM_6 = 0xDD  # ']'

EXTENDED_VKS = {
    VK_LEFT,
    VK_RIGHT,
    VK_LWIN,
    VK_VOLUME_MUTE,
    VK_VOLUME_DOWN,
    VK_VOLUME_UP,
    VK_MEDIA_NEXT_TRACK,
    VK_MEDIA_PREV_TRACK,
    VK_MEDIA_PLAY_PAUSE,
}


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", wintypes.LONG),
        ("dy", wintypes.LONG),
        ("mouseData", wintypes.DWORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", wintypes.WORD),
        ("wScan", wintypes.WORD),
        ("dwFlags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class INPUT_UNION(ctypes.Union):
    _fields_ = [("mi", MOUSEINPUT), ("ki", KEYBDINPUT)]


class INPUT(ctypes.Structure):
    _fields_ = [("type", wintypes.DWORD), ("u", INPUT_UNION)]


def _send_key_combo(vks: list[int]) -> None:
    if not vks:
        return
    arr = (INPUT * (len(vks) * 2))()
    idx = 0
    for vk in vks:
        flags = KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0
        arr[idx].type = INPUT_KEYBOARD
        arr[idx].u.ki = KEYBDINPUT(vk, 0, flags, 0, TCP_INJECT_TAG)
        idx += 1
    for vk in reversed(vks):
        flags = KEYEVENTF_KEYUP | (KEYEVENTF_EXTENDEDKEY if vk in EXTENDED_VKS else 0)
        arr[idx].type = INPUT_KEYBOARD
        arr[idx].u.ki = KEYBDINPUT(vk, 0, flags, 0, TCP_INJECT_TAG)
        idx += 1
    user32.SendInput(len(arr), arr, ctypes.sizeof(INPUT))


def _send_wheel(delta: int, horizontal: bool = False, with_ctrl: bool = False) -> None:
    inputs: list[INPUT] = []
    if with_ctrl:
        i_dn = INPUT(type=INPUT_KEYBOARD)
        i_dn.u.ki = KEYBDINPUT(VK_CONTROL, 0, 0, 0, TCP_INJECT_TAG)
        inputs.append(i_dn)

    i_wh = INPUT(type=INPUT_MOUSE)
    flag = MOUSEEVENTF_HWHEEL if horizontal else MOUSEEVENTF_WHEEL
    i_wh.u.mi = MOUSEINPUT(0, 0, ctypes.c_uint32(delta).value, flag, 0, TCP_INJECT_TAG)
    inputs.append(i_wh)

    if with_ctrl:
        i_up = INPUT(type=INPUT_KEYBOARD)
        i_up.u.ki = KEYBDINPUT(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0, TCP_INJECT_TAG)
        inputs.append(i_up)

    arr = (INPUT * len(inputs))(*inputs)
    user32.SendInput(len(arr), arr, ctypes.sizeof(INPUT))


# Pure hotkey button table: action_id -> (osd_label, osd_detail, vk_combo)
_BUTTON_HOTKEYS: dict[str, tuple[str, str, list[int]]] = {
    "play_pause": ("Media", "Play / Pause", [VK_MEDIA_PLAY_PAUSE]),
    "next_track": ("Track", "Next", [VK_MEDIA_NEXT_TRACK]),
    "prev_track": ("Track", "Previous", [VK_MEDIA_PREV_TRACK]),
    "mute": ("Volume", "Mute", [VK_VOLUME_MUTE]),
    "screenshot_snip": ("Snip", "Clipboard", [VK_LWIN, VK_SHIFT, VK_S]),
    "copy": ("Copy", "Ctrl+C", [VK_CONTROL, VK_C]),
    "paste": ("Paste", "Ctrl+V", [VK_CONTROL, VK_V]),
    "undo": ("Undo", "Ctrl+Z", [VK_CONTROL, VK_Z]),
    "redo": ("Redo", "Ctrl+Y", [VK_CONTROL, VK_Y]),
    "new_tab": ("Tab", "New", [VK_CONTROL, VK_T]),
    "close_tab": ("Tab", "Closed", [VK_CONTROL, VK_W]),
    "reopen_tab": ("Tab", "Reopened", [VK_CONTROL, VK_SHIFT, VK_T]),
    "fullscreen": ("Window", "Fullscreen", [VK_F11]),
    "task_view": ("Desktop", "Task View", [VK_LWIN, VK_TAB]),
    "show_desktop": ("Desktop", "Show / Hide", [VK_LWIN, VK_D]),
    "clipboard_history": ("Clipboard", "History", [VK_LWIN, VK_V]),
    "emoji_picker": ("Emoji", "Picker", [VK_LWIN, VK_OEM_PERIOD]),
}


class _BrightnessWorker:
    """Dedicated COM/WMI worker thread for instant smooth laptop display brightness."""

    def __init__(self) -> None:
        self._q: queue.Queue[Optional[int]] = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self.current: Optional[int] = None
        self._pending_delta = 0
        self._last_set_ts = 0.0
        self._logged_err = False
        self._lock = threading.Lock()
        self.available = False

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, name="TCP-Brightness", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._q.put(None)

    def adjust(self, delta: int) -> Optional[int]:
        with self._lock:
            now = time.monotonic()
            if self.current is not None:
                target = max(0, min(100, self.current + delta))
                self.current = target
            else:
                self._pending_delta += delta
                target = None
            self._last_set_ts = now
        self._q.put(delta)
        return target

    @staticmethod
    def _set_wmi_brightness(method: Any, target: int) -> None:
        in_params = method.Methods_("WmiSetBrightness").InParameters.SpawnInstance_()
        in_params.Brightness = int(max(0, min(100, target)))
        in_params.Timeout = 0
        method.ExecMethod_("WmiSetBrightness", in_params)

    def _run(self) -> None:
        try:
            import pythoncom
            import win32com.client
            pythoncom.CoInitialize()
            wmi = win32com.client.GetObject("winmgmts:root/WMI")
            try:
                cur = list(wmi.InstancesOf("WmiMonitorBrightness"))[0]
                method = list(wmi.InstancesOf("WmiMonitorBrightnessMethods"))[0]
                with self._lock:
                    self.current = int(cur.CurrentBrightness)
                self.available = True
                log(f"Brightness WMI ready: current={self.current}%")
            except Exception as exc:
                log(f"Brightness WMI unavailable: {exc!r}")
                return

            last_apply = 0.0
            while True:
                item = self._q.get()
                if item is None:
                    break
                total_delta = item
                while True:
                    try:
                        nxt = self._q.get_nowait()
                        if nxt is None:
                            return
                        total_delta += nxt
                    except queue.Empty:
                        break
                try:
                    now = time.monotonic()
                    if (now - last_apply) > 2.0:
                        cur = list(wmi.InstancesOf("WmiMonitorBrightness"))[0]
                        hw_val = int(cur.CurrentBrightness)
                        with self._lock:
                            target = max(0, min(100, hw_val + total_delta + self._pending_delta))
                            self.current = target
                            self._pending_delta = 0
                    else:
                        with self._lock:
                            if self.current is not None:
                                target = max(0, min(100, self.current))
                            else:
                                cur = list(wmi.InstancesOf("WmiMonitorBrightness"))[0]
                                target = max(0, min(100, int(cur.CurrentBrightness) + total_delta + self._pending_delta))
                                self.current = target
                                self._pending_delta = 0
                    try:
                        self._set_wmi_brightness(method, target)
                    except Exception:
                        method = list(wmi.InstancesOf("WmiMonitorBrightnessMethods"))[0]
                        self._set_wmi_brightness(method, target)
                    last_apply = time.monotonic()
                except Exception as exc:
                    if not self._logged_err:
                        self._logged_err = True
                        log(f"Brightness WmiSetBrightness error: {exc!r}")
        except Exception as exc:
            log(f"Brightness worker init error: {exc!r}")


class ActionDispatcher:
    """Executes the 10 edge slide actions and corner button actions."""

    def __init__(
        self,
        on_feedback: Callable[[str, str, Optional[int], str], None],
        on_force_release: Optional[Callable[[], None]] = None,
    ) -> None:
        self._on_feedback = on_feedback
        self._on_force_release = on_force_release
        self._brightness = _BrightnessWorker()
        self._brightness.start()

    def stop(self) -> None:
        self._brightness.stop()

    def handle_step(self, ev: EdgeStepEvent) -> None:
        action = ev.action
        d = ev.direction
        steps = ev.steps
        label = ""
        value: Optional[int] = None

        if action == "volume":
            vk = VK_VOLUME_UP if d > 0 else VK_VOLUME_DOWN
            for _ in range(steps):
                _send_key_combo([vk])
            label = "Volume"
            detail = "▲" if d > 0 else "▼"
        elif action == "brightness":
            step_pct = 2 * d * steps
            val = self._brightness.adjust(step_pct)
            label = "Brightness"
            value = val
            detail = f"{val}%" if val is not None else ("▲" if d > 0 else "▼")
        elif action == "scroll_vertical":
            _send_wheel(-WHEEL_DELTA * d * steps, horizontal=False)
            label = "Scroll"
            detail = "↓" if d > 0 else "↑"
        elif action == "scroll_horizontal":
            _send_wheel(WHEEL_DELTA * d * steps, horizontal=True)
            label = "H-Scroll"
            detail = "→" if d > 0 else "←"
        elif action == "media_seek":
            vk = VK_RIGHT if d > 0 else VK_LEFT
            for _ in range(steps):
                _send_key_combo([vk])
            label = "Media Scrub"
            detail = "Forward" if d > 0 else "Back"
        elif action == "zoom":
            _send_wheel(WHEEL_DELTA * d * steps, horizontal=False, with_ctrl=True)
            label = "Zoom"
            detail = "In" if d > 0 else "Out"
        elif action == "browser_tab":
            combo = [VK_CONTROL, VK_TAB] if d > 0 else [VK_CONTROL, VK_SHIFT, VK_TAB]
            _send_key_combo(combo)
            label = "Tab"
            detail = "Next" if d > 0 else "Prev"
        elif action == "virtual_desktop":
            combo = [VK_LWIN, VK_CONTROL, VK_RIGHT if d > 0 else VK_LEFT]
            _send_key_combo(combo)
            label = "Desktop"
            detail = "Right" if d > 0 else "Left"
        elif action == "brush_size":
            vk = VK_OEM_6 if d > 0 else VK_OEM_4  # ] / [
            for _ in range(steps):
                _send_key_combo([vk])
            label = "Brush Size"
            detail = "+" if d > 0 else "−"
        elif action == "timeline_scrub":
            vk = VK_RIGHT if d > 0 else VK_LEFT
            for _ in range(steps):
                _send_key_combo([vk])
            label = "Timeline"
            detail = "Forward" if d > 0 else "Back"
        else:
            return

        self._on_feedback(ev.edge, label, value, detail)

    def handle_button(self, ev: CornerButtonEvent) -> None:
        if ev.action == "lock_pc":
            if self._on_force_release is not None:
                self._on_force_release()
            self._on_feedback(ev.corner, "System", None, "Locked")
            user32.LockWorkStation()
            return

        entry = _BUTTON_HOTKEYS.get(ev.action)
        if not entry:
            return
        label, detail, vks = entry
        _send_key_combo(vks)
        self._on_feedback(ev.corner, label, None, detail)
