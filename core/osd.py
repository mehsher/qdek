"""Minimal sleek click-through floating pill OSD using pure Win32 (zero Tkinter)."""

from __future__ import annotations

import ctypes
import queue
import threading
import time
from ctypes import wintypes
from typing import Optional

user32 = ctypes.windll.user32
gdi32 = ctypes.windll.gdi32
kernel32 = ctypes.windll.kernel32

WS_POPUP = 0x80000000
WS_EX_LAYERED = 0x00080000
WS_EX_TRANSPARENT = 0x00000020
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_TOPMOST = 0x00000008
WS_EX_NOACTIVATE = 0x08000000

LWA_ALPHA = 0x00000002
SW_SHOWNOACTIVATE = 4
SW_HIDE = 0
SM_CXSCREEN = 0
SM_CYSCREEN = 1

DT_LEFT = 0x00000000
DT_RIGHT = 0x00000002
DT_VCENTER = 0x00000004
DT_SINGLELINE = 0x00000020
TRANSPARENT = 1
PS_SOLID = 0

FW_SEMIBOLD = 600
FW_NORMAL = 400
CLEARTYPE_QUALITY = 5


class WNDCLASSW(ctypes.Structure):
    _fields_ = [
        ("style", wintypes.UINT),
        ("lpfnWndProc", ctypes.c_void_p),
        ("cbClsExtra", ctypes.c_int),
        ("cbWndExtra", ctypes.c_int),
        ("hInstance", wintypes.HINSTANCE),
        ("hIcon", wintypes.HICON),
        ("hCursor", wintypes.HANDLE),
        ("hbrBackground", wintypes.HBRUSH),
        ("lpszMenuName", wintypes.LPCWSTR),
        ("lpszClassName", wintypes.LPCWSTR),
    ]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", wintypes.LONG),
        ("top", wintypes.LONG),
        ("right", wintypes.LONG),
        ("bottom", wintypes.LONG),
    ]


# Explicit pointer-safe Win32/GDI prototypes
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE

user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = ctypes.c_ssize_t
user32.RegisterClassW.argtypes = [ctypes.c_void_p]
user32.RegisterClassW.restype = wintypes.ATOM
user32.CreateWindowExW.argtypes = [
    wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
]
user32.CreateWindowExW.restype = wintypes.HWND
user32.DestroyWindow.argtypes = [wintypes.HWND]
user32.DestroyWindow.restype = wintypes.BOOL
user32.GetSystemMetrics.argtypes = [ctypes.c_int]
user32.GetSystemMetrics.restype = ctypes.c_int
user32.SetLayeredWindowAttributes.argtypes = [wintypes.HWND, wintypes.COLORREF, wintypes.BYTE, wintypes.DWORD]
user32.SetLayeredWindowAttributes.restype = wintypes.BOOL
user32.SetWindowRgn.argtypes = [wintypes.HWND, wintypes.HANDLE, wintypes.BOOL]
user32.SetWindowRgn.restype = ctypes.c_int
user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
user32.ShowWindow.restype = wintypes.BOOL
user32.GetDC.argtypes = [wintypes.HWND]
user32.GetDC.restype = wintypes.HDC
user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
user32.ReleaseDC.restype = ctypes.c_int
user32.DrawTextW.argtypes = [wintypes.HDC, wintypes.LPCWSTR, ctypes.c_int, ctypes.POINTER(RECT), wintypes.UINT]
user32.DrawTextW.restype = ctypes.c_int
user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
user32.PeekMessageW.restype = wintypes.BOOL

gdi32.CreateRoundRectRgn.argtypes = [ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
gdi32.CreateRoundRectRgn.restype = wintypes.HANDLE
gdi32.CreateSolidBrush.argtypes = [wintypes.COLORREF]
gdi32.CreateSolidBrush.restype = wintypes.HBRUSH
gdi32.CreatePen.argtypes = [ctypes.c_int, ctypes.c_int, wintypes.COLORREF]
gdi32.CreatePen.restype = wintypes.HANDLE
gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HANDLE]
gdi32.SelectObject.restype = wintypes.HANDLE
gdi32.DeleteObject.argtypes = [wintypes.HANDLE]
gdi32.DeleteObject.restype = wintypes.BOOL
gdi32.Ellipse.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
gdi32.Ellipse.restype = wintypes.BOOL
gdi32.RoundRect.argtypes = [wintypes.HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int]
gdi32.RoundRect.restype = wintypes.BOOL
gdi32.SetBkMode.argtypes = [wintypes.HDC, ctypes.c_int]
gdi32.SetBkMode.restype = ctypes.c_int
gdi32.SetTextColor.argtypes = [wintypes.HDC, wintypes.COLORREF]
gdi32.SetTextColor.restype = wintypes.COLORREF
gdi32.CreateFontW.argtypes = [
    ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
    wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
    wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.LPCWSTR,
]
gdi32.CreateFontW.restype = wintypes.HANDLE


def _rgb(r: int, g: int, b: int) -> int:
    return r | (g << 8) | (b << 16)


class FloatingOSD:
    """Tiny non-activating Win32 pill toast shown briefly at bottom-center when adjusting an edge."""

    def __init__(self) -> None:
        self._q: queue.Queue[Optional[tuple[str, str, Optional[int], str]]] = queue.Queue()
        self._thread: Optional[threading.Thread] = None
        self._enabled = True

    def set_enabled(self, enabled: bool) -> None:
        self._enabled = bool(enabled)

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, name="Qdek-OSD", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._q.put(None)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=1.5)

    def show(self, edge: str, label: str, value: Optional[int], detail: str) -> None:
        if not self._enabled:
            return
        self._q.put((edge, label, value, detail))

    def _paint(
        self,
        hwnd: int,
        w: int,
        h: int,
        edge: str,
        label: str,
        val_text: str,
        font_bold,
        font_reg,
    ) -> None:
        hdc = user32.GetDC(hwnd)
        if not hdc:
            return
        try:
            bg_brush = gdi32.CreateSolidBrush(_rgb(18, 21, 27))
            border_pen = gdi32.CreatePen(PS_SOLID, 1, _rgb(46, 54, 68))
            old_b = gdi32.SelectObject(hdc, bg_brush)
            old_p = gdi32.SelectObject(hdc, border_pen)
            gdi32.RoundRect(hdc, 0, 0, w, h, 18, 18)

            # Accent dot (sky blue for corner buttons, emerald for edge slides)
            dot_color = _rgb(96, 165, 250) if "_" in edge else _rgb(52, 211, 153)
            dot_brush = gdi32.CreateSolidBrush(dot_color)
            dot_pen = gdi32.CreatePen(PS_SOLID, 1, dot_color)
            gdi32.SelectObject(hdc, dot_brush)
            gdi32.SelectObject(hdc, dot_pen)
            gdi32.Ellipse(hdc, 15, h // 2 - 4, 23, h // 2 + 4)

            gdi32.SetBkMode(hdc, TRANSPARENT)

            # Label text
            old_f = gdi32.SelectObject(hdc, font_bold)
            gdi32.SetTextColor(hdc, _rgb(243, 244, 246))
            rc_lbl = RECT(32, 0, w - 70, h)
            user32.DrawTextW(hdc, label, -1, ctypes.byref(rc_lbl), DT_LEFT | DT_VCENTER | DT_SINGLELINE)

            # Value / detail text
            gdi32.SelectObject(hdc, font_reg)
            gdi32.SetTextColor(hdc, _rgb(156, 163, 175))
            rc_val = RECT(32, 0, w - 16, h)
            user32.DrawTextW(hdc, val_text, -1, ctypes.byref(rc_val), DT_RIGHT | DT_VCENTER | DT_SINGLELINE)

            gdi32.SelectObject(hdc, old_f)
            gdi32.SelectObject(hdc, old_b)
            gdi32.SelectObject(hdc, old_p)
            gdi32.DeleteObject(bg_brush)
            gdi32.DeleteObject(border_pen)
            gdi32.DeleteObject(dot_brush)
            gdi32.DeleteObject(dot_pen)
        finally:
            user32.ReleaseDC(hwnd, hdc)

    def _run(self) -> None:
        hinst = kernel32.GetModuleHandleW(None)
        class_name = f"QdekOSD_{id(self)}"
        wc = WNDCLASSW()
        wc.lpfnWndProc = ctypes.cast(user32.DefWindowProcW, ctypes.c_void_p)
        wc.hInstance = hinst
        wc.lpszClassName = class_name
        user32.RegisterClassW(ctypes.byref(wc))

        w, h = 236, 44
        sw = user32.GetSystemMetrics(SM_CXSCREEN)
        sh = user32.GetSystemMetrics(SM_CYSCREEN)
        x = (sw - w) // 2
        y = sh - 108

        ex_style = WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_TOPMOST | WS_EX_NOACTIVATE
        hwnd = user32.CreateWindowExW(
            ex_style, class_name, "Qdek_OSD", WS_POPUP, x, y, w, h, None, None, hinst, None
        )
        if not hwnd:
            return

        rgn = gdi32.CreateRoundRectRgn(0, 0, w + 1, h + 1, 18, 18)
        user32.SetWindowRgn(hwnd, rgn, False)
        user32.SetLayeredWindowAttributes(hwnd, 0, 238, LWA_ALPHA)

        font_bold = gdi32.CreateFontW(-14, 0, 0, 0, FW_SEMIBOLD, 0, 0, 0, 1, 0, 0, CLEARTYPE_QUALITY, 0, "Segoe UI")
        font_reg = gdi32.CreateFontW(-13, 0, 0, 0, FW_NORMAL, 0, 0, 0, 1, 0, 0, CLEARTYPE_QUALITY, 0, "Segoe UI")

        msg = wintypes.MSG()
        visible = False
        hide_at = 0.0

        try:
            while True:
                try:
                    item = self._q.get(timeout=0.05)
                except queue.Empty:
                    item = "TICK"

                # Drain queued messages without blocking
                if item == "TICK":
                    latest = None
                elif item is None:
                    break
                else:
                    latest = item
                    while True:
                        try:
                            nxt = self._q.get_nowait()
                            if nxt is None:
                                return
                            latest = nxt
                        except queue.Empty:
                            break

                # Drain own hwnd messages only (never DispatchMessageW)
                while user32.PeekMessageW(ctypes.byref(msg), hwnd, 0, 0, 1):
                    pass

                if latest is not None and self._enabled:
                    edge, label, value, detail = latest
                    val_text = f"{value}%" if value is not None else detail
                    if not visible:
                        user32.ShowWindow(hwnd, SW_SHOWNOACTIVATE)
                        visible = True
                    self._paint(hwnd, w, h, edge, label, val_text, font_bold, font_reg)
                    hide_at = time.monotonic() + 1.05

                if visible and time.monotonic() >= hide_at:
                    user32.ShowWindow(hwnd, SW_HIDE)
                    visible = False
        finally:
            gdi32.DeleteObject(font_bold)
            gdi32.DeleteObject(font_reg)
            user32.DestroyWindow(hwnd)
