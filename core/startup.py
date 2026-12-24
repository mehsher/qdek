"""Windows startup registry integration and single-instance mutex."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import sys
import winreg
from pathlib import Path

RUN_KEY_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
RUN_VALUE_NAME = "Qdek"
LEGACY_RUN_VALUE_NAME = "TrackpadControlPad"
MUTEX_NAME = "Local\\Qdek_SingleInstance_v1"
SHOW_EVENT_NAME = "Local\\Qdek_ShowWindow_v1"

_ERROR_ALREADY_EXISTS = 183
_WAIT_OBJECT_0 = 0
_EVENT_MODIFY_STATE = 0x0002
_mutex_handle = None
_show_event_handle = None

_kernel32 = ctypes.windll.kernel32
_kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.CreateMutexW.restype = ctypes.c_void_p
_kernel32.CreateEventW.argtypes = [ctypes.c_void_p, wintypes.BOOL, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.CreateEventW.restype = ctypes.c_void_p
_kernel32.OpenEventW.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.LPCWSTR]
_kernel32.OpenEventW.restype = ctypes.c_void_p
_kernel32.SetEvent.argtypes = [ctypes.c_void_p]
_kernel32.SetEvent.restype = wintypes.BOOL
_kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, wintypes.DWORD]
_kernel32.WaitForSingleObject.restype = wintypes.DWORD
_kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
_kernel32.CloseHandle.restype = wintypes.BOOL
_kernel32.GetLastError.argtypes = []
_kernel32.GetLastError.restype = wintypes.DWORD


def acquire_single_instance() -> bool:
    """Return True if this is the first running instance, False otherwise."""
    global _mutex_handle, _show_event_handle
    handle = _kernel32.CreateMutexW(None, False, MUTEX_NAME)
    if not handle:
        return True
    if _kernel32.GetLastError() == _ERROR_ALREADY_EXISTS:
        _kernel32.CloseHandle(handle)
        return False
    _mutex_handle = handle
    _show_event_handle = _kernel32.CreateEventW(None, False, False, SHOW_EVENT_NAME)
    return True


def signal_existing_instance() -> bool:
    """Ask an already-running instance to show and restore its main window."""
    h = _kernel32.OpenEventW(_EVENT_MODIFY_STATE, False, SHOW_EVENT_NAME)
    if not h:
        return False
    try:
        return bool(_kernel32.SetEvent(h))
    finally:
        _kernel32.CloseHandle(h)


def wait_for_show_signal(timeout_ms: int = 500) -> bool:
    """Wait briefly for another launch to request showing the window."""
    if not _show_event_handle:
        return False
    return _kernel32.WaitForSingleObject(_show_event_handle, timeout_ms) == _WAIT_OBJECT_0


def release_single_instance() -> None:
    global _mutex_handle, _show_event_handle
    if _show_event_handle:
        try:
            _kernel32.CloseHandle(_show_event_handle)
        except Exception:
            pass
        _show_event_handle = None
    if _mutex_handle:
        try:
            _kernel32.CloseHandle(_mutex_handle)
        except Exception:
            pass
        _mutex_handle = None


def _get_pythonw_path() -> str:
    exe = Path(sys.executable)
    pythonw = exe.with_name("pythonw.exe")
    return str(pythonw if pythonw.exists() else exe)


def build_startup_command(script_path: Path, minimized: bool = True) -> str:
    exe = _get_pythonw_path()
    flag = " --minimized" if minimized else ""
    return f'"{exe}" "{script_path.resolve()}"{flag}'


def is_startup_enabled() -> bool:
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY_PATH, 0, winreg.KEY_READ) as key:
            val, _ = winreg.QueryValueEx(key, RUN_VALUE_NAME)
            return bool(val)
    except OSError:
        return False


def set_startup_enabled(enabled: bool, script_path: Path, minimized: bool = True) -> bool:
    try:
        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            RUN_KEY_PATH,
            0,
            winreg.KEY_SET_VALUE | winreg.KEY_READ,
        ) as key:
            # Clean up legacy entry if present
            try:
                winreg.DeleteValue(key, LEGACY_RUN_VALUE_NAME)
            except FileNotFoundError:
                pass
            if enabled:
                cmd = build_startup_command(script_path, minimized=minimized)
                winreg.SetValueEx(key, RUN_VALUE_NAME, 0, winreg.REG_SZ, cmd)
            else:
                try:
                    winreg.DeleteValue(key, RUN_VALUE_NAME)
                except FileNotFoundError:
                    pass
        return is_startup_enabled()
    except OSError:
        return False
