"""Privacy-safe plain-text diagnostic report builder and Win32 clipboard helper for Qdek.

No analytics, no tracking, no network calls. Data only leaves the machine when the
user explicitly copies and pastes it into a GitHub issue.
"""

from __future__ import annotations

import ctypes
import os
import re
import winreg
from ctypes import wintypes
from pathlib import Path
from typing import Any, Optional

from core import __version__
from core.logger import LOG_PATH

CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

_USER_PATH_RE = re.compile(r"[A-Za-z]:[\\/]+Users[\\/]+[^\\/\s'\"<>|]+", re.IGNORECASE)
_SERIAL_RE = re.compile(r"\b(serial|sn|uuid)\s*[:=]\s*[^\s,;]+", re.IGNORECASE)
_ERROR_KEYWORDS = ("error", "exception", "traceback", "fatal", "fail")


def _sanitize_text(text: str) -> str:
    """Strip Windows user profile paths, username, and serial-like strings."""
    if not text:
        return ""
    cleaned = _USER_PATH_RE.sub("<USER_DIR>", text)
    user_profile = os.environ.get("USERPROFILE", "")
    if user_profile:
        cleaned = re.sub(re.escape(user_profile), "<USER_DIR>", cleaned, flags=re.IGNORECASE)
    username = os.environ.get("USERNAME", "")
    if username and len(username) >= 2:
        cleaned = re.sub(rf"\b{re.escape(username)}\b", "<USER>", cleaned, flags=re.IGNORECASE)
    cleaned = _SERIAL_RE.sub(r"\1=<REDACTED>", cleaned)
    return cleaned.strip()


def _get_windows_version() -> str:
    try:
        with winreg.OpenKey(
            winreg.HKEY_LOCAL_MACHINE,
            r"SOFTWARE\Microsoft\Windows NT\CurrentVersion",
            0,
            winreg.KEY_READ,
        ) as key:
            def _rv(name: str, default: str = "") -> str:
                try:
                    val, _ = winreg.QueryValueEx(key, name)
                    return str(val).strip()
                except OSError:
                    return default

            product = _rv("ProductName", "Windows")
            display_ver = _rv("DisplayVersion") or _rv("ReleaseId")
            build = _rv("CurrentBuildNumber") or _rv("CurrentBuild")
            ubr = _rv("UBR")
            try:
                if build and int(build) >= 22000 and product.startswith("Windows 10"):
                    product = product.replace("Windows 10", "Windows 11", 1)
            except ValueError:
                pass
            full_build = f"{build}.{ubr}" if build and ubr else (build or "unknown")
            parts = [p for p in (product, display_ver) if p]
            return f"{' '.join(parts)} (Build {full_build})"
    except Exception:
        return "unknown"


def _query_wmi_system_and_driver(vendor_id: str, product_id: str) -> tuple[str, str, str]:
    """Query laptop manufacturer, model, and touchpad driver version in one COM scope."""
    manufacturer = "unknown"
    model = "unknown"
    driver_version = "unknown"
    pythoncom = None
    co_inited = False
    try:
        import pythoncom as _pythoncom
        import win32com.client

        pythoncom = _pythoncom
        try:
            pythoncom.CoInitialize()
            co_inited = True
        except Exception:
            co_inited = False

        def _inner() -> tuple[str, str, str]:
            mfr = "unknown"
            mdl = "unknown"
            drv = "unknown"
            wmi = win32com.client.GetObject("winmgmts:root/CIMV2")

            try:
                cs_list = list(wmi.InstancesOf("Win32_ComputerSystem"))
                if cs_list:
                    cs = cs_list[0]
                    v_mfr = str(getattr(cs, "Manufacturer", "") or "").strip()
                    v_mdl = str(getattr(cs, "Model", "") or "").strip()
                    if v_mfr:
                        mfr = v_mfr
                    if v_mdl:
                        mdl = v_mdl
            except Exception:
                pass

            if mfr == "unknown" or mdl == "unknown":
                try:
                    csp_list = list(wmi.InstancesOf("Win32_ComputerSystemProduct"))
                    if csp_list:
                        csp = csp_list[0]
                        if mfr == "unknown":
                            v = str(getattr(csp, "Vendor", "") or "").strip()
                            if v:
                                mfr = v
                        if mdl == "unknown":
                            n = str(getattr(csp, "Name", "") or "").strip()
                            if n:
                                mdl = n
                except Exception:
                    pass

            vid_hex = vendor_id.replace("0x", "").replace("0X", "").upper()
            pid_hex = product_id.replace("0x", "").replace("0X", "").upper()
            needle_vid = f"VID_{vid_hex}" if vid_hex and vid_hex != "0000" else ""
            needle_pid = f"PID_{pid_hex}" if pid_hex and pid_hex != "0000" else ""
            try:
                rows = wmi.ExecQuery(
                    "SELECT DeviceID, Description, DriverVersion FROM Win32_PnPSignedDriver "
                    "WHERE DeviceClass = 'HIDClass' OR DeviceClass = 'Mouse'"
                )
                fallback = ""
                for row in rows:
                    did = str(getattr(row, "DeviceID", "") or "").upper()
                    desc = str(getattr(row, "Description", "") or "").upper()
                    ver = str(getattr(row, "DriverVersion", "") or "").strip()
                    if not ver:
                        continue
                    if needle_vid and needle_pid and needle_vid in did and needle_pid in did:
                        drv = ver
                        break
                    if not fallback and ("TOUCHPAD" in desc or "ELAN" in did or "SYNA" in did):
                        fallback = ver
                if drv == "unknown" and fallback:
                    drv = fallback
            except Exception:
                pass

            return mfr, mdl, drv

        manufacturer, model, driver_version = _inner()
    except Exception:
        pass
    finally:
        # Inner scope has returned, so all COM proxies are already released.
        if co_inited and pythoncom is not None:
            try:
                pythoncom.CoUninitialize()
            except Exception:
                pass
    return (
        _sanitize_text(manufacturer) or "unknown",
        _sanitize_text(model) or "unknown",
        _sanitize_text(driver_version) or "unknown",
    )


def _get_last_log_error(log_path: Path = LOG_PATH) -> str:
    try:
        if not log_path.exists():
            return "none"
        lines = log_path.read_text(encoding="utf-8", errors="replace").splitlines()
        for line in reversed(lines[-400:]):
            low = line.lower()
            if any(k in low for k in _ERROR_KEYWORDS):
                cleaned = _sanitize_text(line)
                return cleaned[:300] if cleaned else "none"
        return "none"
    except Exception:
        return "unknown"


def _fmt_edge_action(edges_cfg: dict[str, Any], edge: str) -> str:
    try:
        ec = edges_cfg.get(edge, {})
        if not ec.get("enabled", False):
            return "disabled"
        action = str(ec.get("action", "none") or "none")
        return "disabled" if action == "none" else action
    except Exception:
        return "unknown"


def build_diagnostic_report(
    config: Optional[dict[str, Any]],
    device_info: Any = None,
    log_path: Path = LOG_PATH,
) -> str:
    """Build a readable, privacy-safe plain-text diagnostic report. Never raises."""
    try:
        qdek_version = f"v{__version__}"
    except Exception:
        qdek_version = "unknown"

    win_version = _get_windows_version()

    tp_name = "unknown"
    tp_vid = "unknown"
    tp_pid = "unknown"
    is_ptp = "unknown"
    abs_pos = "unknown"
    driver_version = "unknown"
    connected = False

    try:
        if device_info is not None:
            dev = device_info.to_dict() if hasattr(device_info, "to_dict") else dict(device_info)
            connected = bool(dev.get("connected", False))
            tp_name = _sanitize_text(str(dev.get("name", "unknown") or "unknown"))
            tp_vid = str(dev.get("vendor_id", "unknown") or "unknown")
            tp_pid = str(dev.get("product_id", "unknown") or "unknown")
            is_ptp = "yes" if connected else "no"
            lx = int(dev.get("logical_max_x", 0) or 0)
            ly = int(dev.get("logical_max_y", 0) or 0)
            abs_pos = "yes" if (connected and lx > 0 and ly > 0) else "no"
    except Exception:
        pass

    manufacturer, model, queried_drv = _query_wmi_system_and_driver(
        tp_vid if connected else "",
        tp_pid if connected else "",
    )
    if connected:
        driver_version = queried_drv

    cal_completed = "unknown"
    edge_widths = "unknown"
    hold_key = "unknown"
    edge_summary = {e: "unknown" for e in ("top", "bottom", "left", "right")}

    try:
        if isinstance(config, dict):
            cal = config.get("calibration", {})
            b = cal.get("bounds", {})
            bounds_changed = any(
                abs(float(b.get(k, default)) - default) > 1e-4
                for k, default in (("min_x", 0.0), ("max_x", 1.0), ("min_y", 0.0), ("max_y", 1.0))
            )
            cal_completed = "yes" if bounds_changed else "no"

            sw = cal.get("strip_width", {})
            parts = []
            for e in ("top", "bottom", "left", "right"):
                val = sw.get(e)
                parts.append(f"{e}={float(val) * 100:.1f}%" if val is not None else f"{e}=unknown")
            edge_widths = ", ".join(parts)

            hk = config.get("hotkey", {})
            hold_key = str(hk.get("label", "unknown") or "unknown")

            edges = config.get("edges", {})
            for e in ("top", "bottom", "left", "right"):
                edge_summary[e] = _fmt_edge_action(edges, e)
    except Exception:
        pass

    last_error = _get_last_log_error(log_path)

    lines = [
        "=== Qdek Diagnostic Report ===",
        f"Qdek version: {qdek_version}",
        f"Windows version: {win_version}",
        f"Laptop manufacturer: {manufacturer}",
        f"Laptop model: {model}",
        f"Touchpad name: {tp_name}",
        f"Touchpad vendor ID: {tp_vid}",
        f"Touchpad product ID: {tp_pid}",
        f"Touchpad driver version: {driver_version}",
        f"Precision Touchpad: {is_ptp}",
        f"Absolute position detected: {abs_pos}",
        f"Calibration completed: {cal_completed}",
        f"Edge width setting: {edge_widths}",
        f"Hold key: {hold_key}",
        f"Edge actions: top={edge_summary['top']}, bottom={edge_summary['bottom']}, left={edge_summary['left']}, right={edge_summary['right']}",
        f"Last error: {last_error}",
    ]
    return "\n".join(lines)


def copy_to_clipboard(text: str) -> bool:
    """Copy plain text to the Windows clipboard using native Win32 APIs."""
    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, ctypes.c_void_p]
    user32.SetClipboardData.restype = ctypes.c_void_p
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL

    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = ctypes.c_void_p
    kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [ctypes.c_void_p]
    kernel32.GlobalFree.restype = ctypes.c_void_p

    if not user32.OpenClipboard(None):
        return False
    hmem = None
    try:
        user32.EmptyClipboard()
        encoded = text.encode("utf-16-le") + b"\x00\x00"
        hmem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
        if not hmem:
            return False
        ptr = kernel32.GlobalLock(hmem)
        if not ptr:
            kernel32.GlobalFree(hmem)
            hmem = None
            return False
        try:
            ctypes.memmove(ptr, encoded, len(encoded))
        finally:
            kernel32.GlobalUnlock(hmem)
        if not user32.SetClipboardData(CF_UNICODETEXT, hmem):
            kernel32.GlobalFree(hmem)
            hmem = None
            return False
        hmem = None  # Clipboard owns the memory now
        return True
    except Exception:
        if hmem:
            kernel32.GlobalFree(hmem)
        return False
    finally:
        user32.CloseClipboard()
