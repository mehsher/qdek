"""Low-level Win32 keyboard & mouse hooks for hold-key activation and cursor suppression."""

from __future__ import annotations

import ctypes
import queue
import threading
import time
from ctypes import wintypes
from typing import Any, Callable, Optional

from core.logger import log

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32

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

LLMHF_INJECTED = 0x00000001
LLKHF_INJECTED = 0x00000010

WM_QUIT = 0x0012
WM_USER = 0x0400

# Magic dwExtraInfo tag so our own SendInput events are never suppressed
TCP_INJECT_TAG = 0x54435031  # "TCP1"

LRESULT = ctypes.c_ssize_t
HOOKPROC = ctypes.WINFUNCTYPE(LRESULT, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM)

user32.SetWindowsHookExW.argtypes = [ctypes.c_int, HOOKPROC, wintypes.HINSTANCE, wintypes.DWORD]
user32.SetWindowsHookExW.restype = ctypes.c_void_p
user32.UnhookWindowsHookEx.argtypes = [ctypes.c_void_p]
user32.UnhookWindowsHookEx.restype = wintypes.BOOL
user32.CallNextHookEx.argtypes = [ctypes.c_void_p, ctypes.c_int, wintypes.WPARAM, wintypes.LPARAM]
user32.CallNextHookEx.restype = LRESULT
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostThreadMessageW.restype = wintypes.BOOL
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = ctypes.c_int
user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.TranslateMessage.restype = wintypes.BOOL
user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
user32.DispatchMessageW.restype = LRESULT
kernel32.GetCurrentThreadId.restype = wintypes.DWORD
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE


class KBDLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("vkCode", wintypes.DWORD),
        ("scanCode", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


class POINT(ctypes.Structure):
    _fields_ = [("x", wintypes.LONG), ("y", wintypes.LONG)]


class MSLLHOOKSTRUCT(ctypes.Structure):
    _fields_ = [
        ("pt", POINT),
        ("mouseData", wintypes.DWORD),
        ("flags", wintypes.DWORD),
        ("time", wintypes.DWORD),
        ("dwExtraInfo", ctypes.c_size_t),
    ]


VK_NAMES: dict[int, str] = {
    0x08: "Backspace",
    0x09: "Tab",
    0x0D: "Enter",
    0x10: "Shift",
    0x11: "Ctrl",
    0x12: "Alt",
    0x13: "Pause",
    0x14: "CapsLock",
    0x1B: "Esc",
    0x20: "Space",
    0x21: "Page Up",
    0x22: "Page Down",
    0x23: "End",
    0x24: "Home",
    0x2D: "Insert",
    0x2E: "Delete",
    0x5B: "Left Win",
    0x5C: "Right Win",
    0x5D: "Menu",
    0x90: "Num Lock",
    0x91: "Scroll Lock",
    0xA0: "Left Shift",
    0xA1: "Right Shift",
    0xA2: "Left Ctrl",
    0xA3: "Right Ctrl",
    0xA4: "Left Alt",
    0xA5: "Right Alt",
    0xC0: "`",
    0xDB: "[",
    0xDD: "]",
    0xBA: ";",
    0xDE: "'",
    0xBC: ",",
    0xBE: ".",
    0xBF: "/",
    0xBD: "-",
    0xBB: "=",
    0xDC: "\\",
}
for _i in range(1, 25):
    VK_NAMES[0x6F + _i] = f"F{_i}"
for _c in range(ord("A"), ord("Z") + 1):
    VK_NAMES[_c] = chr(_c)
for _d in range(ord("0"), ord("9") + 1):
    VK_NAMES[_d] = chr(_d)


def vk_to_label(vk: int) -> str:
    return VK_NAMES.get(vk, f"Key 0x{vk:02X}")


MODIFIER_VKS = {0x10, 0x11, 0x12, 0xA0, 0xA1, 0xA2, 0xA3, 0xA4, 0xA5, 0x5B, 0x5C}


def format_shortcut_label(vk: int, ctrl: bool = False, shift: bool = False, alt: bool = False) -> str:
    parts: list[str] = []
    if ctrl:
        parts.append("Ctrl")
    if shift:
        parts.append("Shift")
    if alt:
        parts.append("Alt")
    parts.append(vk_to_label(vk))
    return "+".join(parts)


class InputHooksManager:
    """Installs low-level keyboard and mouse hooks on a dedicated Win32 thread."""

    def __init__(
        self,
        get_config: Callable[[], dict[str, Any]],
        on_armed_changed: Callable[[bool], None],
        is_edge_engaged: Callable[[], bool],
        on_toggle_enabled: Optional[Callable[[], None]] = None,
    ) -> None:
        self._get_config = get_config
        self._on_armed_changed = on_armed_changed
        self._is_edge_engaged = is_edge_engaged
        self._on_toggle_enabled = on_toggle_enabled

        self._thread: Optional[threading.Thread] = None
        self._watchdog_thread: Optional[threading.Thread] = None
        self._thread_id: int = 0
        self._ready = threading.Event()
        self._stop_flag = False

        self._kb_hook = None
        self._ms_hook = None
        self._kb_proc_ref = None
        self._ms_proc_ref = None

        self._key_held = False
        self._armed = False
        self._suppressed_vk: Optional[int] = None

        # Track whether latest raw mouse move came from internal touchpad vs external mouse
        self._last_mouse_is_touchpad = True
        self._last_external_mouse_ts = 0.0
        self._last_lbutton_suppressed = False
        self._last_rbutton_suppressed = False

        # One-shot key capture callbacks (Hold Key / Pause-Resume Shortcut)
        self._capture_cb: Optional[Callable[[int, str], None]] = None
        self._pause_capture_cb: Optional[Callable[[int, bool, bool, bool, str], None]] = None
        self._capture_lock = threading.Lock()
        self._pause_key_held = False

        # Off-hook dispatcher so callbacks (logging/tray/WS) never stall WH_KEYBOARD_LL
        self._dispatch_q: queue.Queue[Optional[tuple[str, Any]]] = queue.Queue()
        self._dispatch_thread: Optional[threading.Thread] = None

    def notify_mouse_source(self, is_touchpad: bool) -> None:
        self._last_mouse_is_touchpad = is_touchpad
        if not is_touchpad:
            self._last_external_mouse_ts = time.monotonic()

    def start_key_capture(self, callback: Callable[[int, str], None]) -> None:
        with self._capture_lock:
            self._pause_capture_cb = None
            self._capture_cb = callback

    def cancel_key_capture(self) -> None:
        with self._capture_lock:
            self._capture_cb = None

    def start_pause_key_capture(self, callback: Callable[[int, bool, bool, bool, str], None]) -> None:
        with self._capture_lock:
            self._capture_cb = None
            self._pause_capture_cb = callback

    def cancel_pause_key_capture(self) -> None:
        with self._capture_lock:
            self._pause_capture_cb = None

    @property
    def is_armed(self) -> bool:
        return self._armed

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_flag = False
        self._ready.clear()
        self._thread = threading.Thread(target=self._hook_loop, name="Qdek-Hooks", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3.0)

        self._watchdog_thread = threading.Thread(target=self._watchdog_loop, name="Qdek-HookWatchdog", daemon=True)
        self._watchdog_thread.start()

        self._dispatch_thread = threading.Thread(target=self._dispatch_loop, name="Qdek-HookDispatch", daemon=True)
        self._dispatch_thread.start()

    def stop(self) -> None:
        self._stop_flag = True
        self._set_armed(False)
        self._dispatch_q.put(None)
        if self._thread_id:
            user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def force_release(self) -> None:
        self._key_held = False
        self._suppressed_vk = None
        self._set_armed(False)

    def _dispatch_loop(self) -> None:
        while True:
            item = self._dispatch_q.get()
            if item is None:
                break
            kind, payload = item
            try:
                if kind == "armed":
                    self._on_armed_changed(payload)
                elif kind == "toggle" and self._on_toggle_enabled is not None:
                    self._on_toggle_enabled()
            except Exception as exc:
                log(f"hook dispatch ({kind}) error: {exc!r}")

    def _set_armed(self, armed: bool) -> None:
        armed = bool(armed)
        if armed == self._armed:
            return
        self._armed = armed
        self._dispatch_q.put(("armed", armed))

    def _watchdog_loop(self) -> None:
        """Safety net: prevents stuck Control Mode if a key-up is ever lost (UAC/sleep/lock)."""
        while not self._stop_flag:
            time.sleep(0.15)
            if not self._key_held:
                continue
            cfg = self._get_config()
            if not cfg.get("enabled", True):
                self.force_release()
                continue
            hk = cfg["hotkey"]
            if not hk.get("suppress_key", True):
                state = user32.GetAsyncKeyState(hk["vk"])
                if not (state & 0x8000):
                    self.force_release()

    def _hook_loop(self) -> None:
        self._thread_id = kernel32.GetCurrentThreadId()
        hinst = kernel32.GetModuleHandleW(None)
        self._kb_proc_ref = HOOKPROC(self._kb_proc)
        self._ms_proc_ref = HOOKPROC(self._ms_proc)

        self._kb_hook = user32.SetWindowsHookExW(WH_KEYBOARD_LL, self._kb_proc_ref, hinst, 0)
        self._ms_hook = user32.SetWindowsHookExW(WH_MOUSE_LL, self._ms_proc_ref, hinst, 0)
        log(f"Hooks installed: kb={self._kb_hook} ms={self._ms_hook} err={ctypes.GetLastError()}")
        self._ready.set()

        msg = wintypes.MSG()
        while not self._stop_flag:
            ret = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
            if ret <= 0:
                break
            user32.TranslateMessage(ctypes.byref(msg))
            user32.DispatchMessageW(ctypes.byref(msg))

        if self._kb_hook:
            user32.UnhookWindowsHookEx(self._kb_hook)
            self._kb_hook = None
        if self._ms_hook:
            user32.UnhookWindowsHookEx(self._ms_hook)
            self._ms_hook = None

    def _kb_proc(self, nCode: int, wParam: int, lParam: int) -> int:
        if nCode >= 0:
            kb = ctypes.cast(lParam, ctypes.POINTER(KBDLLHOOKSTRUCT)).contents
            if kb.flags & LLKHF_INJECTED or kb.dwExtraInfo == TCP_INJECT_TAG:
                return user32.CallNextHookEx(self._kb_hook, nCode, wParam, lParam)

            vk = int(kb.vkCode)
            is_down = wParam in (WM_KEYDOWN, WM_SYSKEYDOWN)
            is_up = wParam in (WM_KEYUP, WM_SYSKEYUP)

            # One-shot hotkey recording modes
            with self._capture_lock:
                cb = self._capture_cb
                if cb is not None and is_down:
                    self._capture_cb = None
                    label = vk_to_label(vk)
                    threading.Thread(target=cb, args=(vk, label), daemon=True).start()
                    return 1
                pcb = self._pause_capture_cb
                if pcb is not None and is_down:
                    # Wait for a non-modifier key so combos like Ctrl+Shift+P record cleanly
                    if vk in MODIFIER_VKS:
                        return user32.CallNextHookEx(self._kb_hook, nCode, wParam, lParam)
                    self._pause_capture_cb = None
                    cfg_now = self._get_config()
                    ctrl = bool(user32.GetAsyncKeyState(0x11) & 0x8000) or (
                        self._key_held and int(cfg_now["hotkey"].get("vk", 0xA2)) in (0xA2, 0xA3, 0x11)
                    )
                    shift = bool(user32.GetAsyncKeyState(0x10) & 0x8000)
                    alt = bool(user32.GetAsyncKeyState(0x12) & 0x8000)
                    label = format_shortcut_label(vk, ctrl, shift, alt)
                    threading.Thread(target=pcb, args=(vk, ctrl, shift, alt, label), daemon=True).start()
                    return 1

            cfg = self._get_config()

            # Pause / Resume shortcut works even when Qdek is currently paused
            phk = cfg.get("pause_hotkey", {})
            if phk.get("enabled", False) and self._on_toggle_enabled is not None:
                p_vk = int(phk.get("vk", 0x50))
                if vk == p_vk:
                    if is_up:
                        self._pause_key_held = False
                    elif is_down:
                        ctrl_down = bool(user32.GetAsyncKeyState(0x11) & 0x8000) or (
                            self._key_held and int(cfg["hotkey"].get("vk", 0xA2)) in (0xA2, 0xA3, 0x11)
                        )
                        shift_down = bool(user32.GetAsyncKeyState(0x10) & 0x8000)
                        alt_down = bool(user32.GetAsyncKeyState(0x12) & 0x8000)
                        if (
                            ctrl_down == bool(phk.get("ctrl", False))
                            and shift_down == bool(phk.get("shift", False))
                            and alt_down == bool(phk.get("alt", False))
                        ):
                            if not self._pause_key_held:
                                self._pause_key_held = True
                                self._dispatch_q.put(("toggle", None))
                            return 1

            if not cfg.get("enabled", True):
                if self._key_held:
                    self.force_release()
                return user32.CallNextHookEx(self._kb_hook, nCode, wParam, lParam)

            hk = cfg["hotkey"]
            target_vk = int(hk.get("vk", 0xA2))
            suppress = bool(hk.get("suppress_key", True))

            # Safety escape: if Shift + CapsLock is pressed, allow native CapsLock toggle
            if vk == 0x14 and target_vk == 0x14 and not self._key_held:
                if (user32.GetAsyncKeyState(0x10) & 0x8000):
                    return user32.CallNextHookEx(self._kb_hook, nCode, wParam, lParam)

            if vk == target_vk:
                if is_down:
                    if not self._key_held:
                        self._key_held = True
                        self._suppressed_vk = vk if suppress else None
                        self._set_armed(True)
                    if suppress:
                        return 1
                elif is_up:
                    was_suppressed = self._suppressed_vk == vk
                    self._key_held = False
                    self._suppressed_vk = None
                    self._set_armed(False)
                    if suppress or was_suppressed:
                        return 1
            elif is_down and self._key_held and vk == 0x1B:
                # Esc safety release just in case
                self.force_release()

        return user32.CallNextHookEx(self._kb_hook, nCode, wParam, lParam)

    def _ms_proc(self, nCode: int, wParam: int, lParam: int) -> int:
        if nCode >= 0 and self._armed:
            ms = ctypes.cast(lParam, ctypes.POINTER(MSLLHOOKSTRUCT)).contents
            if (ms.flags & LLMHF_INJECTED) or (ms.dwExtraInfo == TCP_INJECT_TAG):
                return user32.CallNextHookEx(self._ms_hook, nCode, wParam, lParam)

            cfg = self._get_config()
            if cfg.get("enabled", True):
                hk = cfg["hotkey"]
                mode = hk.get("suppress_cursor_mode", "while_held")
                allow_ext = bool(hk.get("allow_external_mouse", True))

                # Allow external USB/Bluetooth mouse to keep working normally
                if allow_ext and not self._last_mouse_is_touchpad:
                    if time.monotonic() - self._last_external_mouse_ts < 0.25:
                        return user32.CallNextHookEx(self._ms_hook, nCode, wParam, lParam)

                should_block = (mode == "while_held") or self._is_edge_engaged()
                if should_block:
                    if wParam in (WM_MOUSEMOVE, WM_MOUSEWHEEL, WM_MOUSEHWHEEL):
                        return 1
                    if wParam == WM_LBUTTONDOWN:
                        self._last_lbutton_suppressed = True
                        return 1
                    if wParam == WM_LBUTTONUP and self._last_lbutton_suppressed:
                        self._last_lbutton_suppressed = False
                        return 1
                    if wParam == WM_RBUTTONDOWN:
                        self._last_rbutton_suppressed = True
                        return 1
                    if wParam == WM_RBUTTONUP and self._last_rbutton_suppressed:
                        self._last_rbutton_suppressed = False
                        return 1

        # Always pass unmatched button-up safely
        if wParam == WM_LBUTTONUP:
            self._last_lbutton_suppressed = False
        if wParam == WM_RBUTTONUP:
            self._last_rbutton_suppressed = False

        return user32.CallNextHookEx(self._ms_hook, nCode, wParam, lParam)
