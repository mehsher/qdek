"""Native Windows Precision Touchpad Raw Input reader using Win32 HID APIs.

Reads real-time finger contacts, exact physical dimensions (mm), logical bounds,
and clickpad button state directly from any Windows Precision Touchpad (UP=0x0D, U=0x05).
"""

from __future__ import annotations

import ctypes
import threading
import time
from ctypes import wintypes
from dataclasses import dataclass
from typing import Callable, Optional

from core.logger import log

user32 = ctypes.windll.user32
kernel32 = ctypes.windll.kernel32
hid = ctypes.windll.hid

# Win32 constants
WM_DESTROY = 0x0002
WM_INPUT = 0x00FF
WM_INPUT_DEVICE_CHANGE = 0x00FE
WM_USER = 0x0400
WM_STOP = WM_USER + 101

HWND_MESSAGE = wintypes.HWND(-3)

RIM_TYPEMOUSE = 0
RIM_TYPEHID = 2
RID_INPUT = 0x10000003
RIDEV_INPUTSINK = 0x00000100
RIDEV_DEVNOTIFY = 0x00002000

RIDI_PREPARSEDDATA = 0x20000005
RIDI_DEVICENAME = 0x20000007
RIDI_DEVICEINFO = 0x2000000B

HIDP_INPUT = 0
HIDP_STATUS_SUCCESS = 0x00110000

USAGE_PAGE_GENERIC = 0x01
USAGE_PAGE_BUTTON = 0x09
USAGE_PAGE_DIGITIZER = 0x0D

USAGE_X = 0x30
USAGE_Y = 0x31
USAGE_TOUCH_PAD = 0x05
USAGE_FINGER = 0x22
USAGE_TIP_SWITCH = 0x42
USAGE_CONFIDENCE = 0x47
USAGE_CONTACT_ID = 0x51
USAGE_CONTACT_COUNT = 0x54
USAGE_SCAN_TIME = 0x56
USAGE_MOUSE = 0x02

LRESULT = ctypes.c_ssize_t
NTSTATUS = ctypes.c_uint32

# Explicit 64-bit safe prototypes for ALL Win32 and HID functions
user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.DefWindowProcW.restype = LRESULT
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
user32.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostMessageW.restype = wintypes.BOOL
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = ctypes.c_int
user32.GetRawInputDeviceList.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.UINT), wintypes.UINT]
user32.GetRawInputDeviceList.restype = wintypes.UINT
user32.RegisterRawInputDevices.argtypes = [ctypes.c_void_p, wintypes.UINT, wintypes.UINT]
user32.RegisterRawInputDevices.restype = wintypes.BOOL
user32.GetRawInputData.argtypes = [
    wintypes.HANDLE, wintypes.UINT, ctypes.c_void_p, ctypes.POINTER(wintypes.UINT), wintypes.UINT,
]
user32.GetRawInputData.restype = wintypes.UINT
user32.GetRawInputDeviceInfoW.argtypes = [
    wintypes.HANDLE, wintypes.UINT, ctypes.c_void_p, ctypes.POINTER(wintypes.UINT),
]
user32.GetRawInputDeviceInfoW.restype = wintypes.UINT
kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
kernel32.GetModuleHandleW.restype = wintypes.HMODULE

hid.HidP_GetCaps.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
hid.HidP_GetCaps.restype = NTSTATUS
hid.HidP_GetLinkCollectionNodes.argtypes = [ctypes.c_void_p, ctypes.POINTER(wintypes.ULONG), ctypes.c_void_p]
hid.HidP_GetLinkCollectionNodes.restype = NTSTATUS
hid.HidP_GetValueCaps.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(wintypes.USHORT), ctypes.c_void_p]
hid.HidP_GetValueCaps.restype = NTSTATUS
hid.HidP_GetUsageValue.argtypes = [
    ctypes.c_int, wintypes.USHORT, wintypes.USHORT, wintypes.USHORT,
    ctypes.POINTER(wintypes.ULONG), ctypes.c_void_p, ctypes.c_void_p, wintypes.ULONG,
]
hid.HidP_GetUsageValue.restype = NTSTATUS
hid.HidP_GetUsages.argtypes = [
    ctypes.c_int, wintypes.USHORT, wintypes.USHORT, ctypes.c_void_p,
    ctypes.POINTER(wintypes.ULONG), ctypes.c_void_p, ctypes.c_void_p, wintypes.ULONG,
]
hid.HidP_GetUsages.restype = NTSTATUS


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


class RAWINPUTDEVICE(ctypes.Structure):
    _fields_ = [
        ("usUsagePage", wintypes.USHORT),
        ("usUsage", wintypes.USHORT),
        ("dwFlags", wintypes.DWORD),
        ("hwndTarget", wintypes.HWND),
    ]


class RAWINPUTDEVICELIST(ctypes.Structure):
    _fields_ = [("hDevice", wintypes.HANDLE), ("dwType", wintypes.DWORD)]


class RID_DEVICE_INFO_MOUSE(ctypes.Structure):
    _fields_ = [
        ("dwId", wintypes.DWORD),
        ("dwNumberOfButtons", wintypes.DWORD),
        ("dwSampleRate", wintypes.DWORD),
        ("fHasHorizontalWheel", wintypes.BOOL),
    ]


class RID_DEVICE_INFO_KEYBOARD(ctypes.Structure):
    _fields_ = [
        ("dwType", wintypes.DWORD),
        ("dwSubType", wintypes.DWORD),
        ("dwKeyboardMode", wintypes.DWORD),
        ("dwNumberOfFunctionKeys", wintypes.DWORD),
        ("dwNumberOfIndicators", wintypes.DWORD),
        ("dwNumberOfKeysTotal", wintypes.DWORD),
    ]


class RID_DEVICE_INFO_HID(ctypes.Structure):
    _fields_ = [
        ("dwVendorId", wintypes.DWORD),
        ("dwProductId", wintypes.DWORD),
        ("dwVersionNumber", wintypes.DWORD),
        ("usUsagePage", wintypes.USHORT),
        ("usUsage", wintypes.USHORT),
    ]


class RID_DEVICE_INFO_UNION(ctypes.Union):
    _fields_ = [
        ("mouse", RID_DEVICE_INFO_MOUSE),
        ("keyboard", RID_DEVICE_INFO_KEYBOARD),
        ("hid", RID_DEVICE_INFO_HID),
    ]


class RID_DEVICE_INFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.DWORD), ("dwType", wintypes.DWORD), ("u", RID_DEVICE_INFO_UNION)]


class RAWINPUTHEADER(ctypes.Structure):
    _fields_ = [
        ("dwType", wintypes.DWORD),
        ("dwSize", wintypes.DWORD),
        ("hDevice", wintypes.HANDLE),
        ("wParam", wintypes.WPARAM),
    ]


class HIDP_CAPS(ctypes.Structure):
    _fields_ = [
        ("Usage", wintypes.USHORT),
        ("UsagePage", wintypes.USHORT),
        ("InputReportByteLength", wintypes.USHORT),
        ("OutputReportByteLength", wintypes.USHORT),
        ("FeatureReportByteLength", wintypes.USHORT),
        ("Reserved", wintypes.USHORT * 17),
        ("NumberLinkCollectionNodes", wintypes.USHORT),
        ("NumberInputButtonCaps", wintypes.USHORT),
        ("NumberInputValueCaps", wintypes.USHORT),
        ("NumberInputDataIndices", wintypes.USHORT),
        ("NumberOutputButtonCaps", wintypes.USHORT),
        ("NumberOutputValueCaps", wintypes.USHORT),
        ("NumberOutputDataIndices", wintypes.USHORT),
        ("NumberFeatureButtonCaps", wintypes.USHORT),
        ("NumberFeatureValueCaps", wintypes.USHORT),
        ("NumberFeatureDataIndices", wintypes.USHORT),
    ]


class HIDP_LINK_COLLECTION_NODE(ctypes.Structure):
    _fields_ = [
        ("LinkUsage", wintypes.USHORT),
        ("LinkUsagePage", wintypes.USHORT),
        ("Parent", wintypes.USHORT),
        ("NumberOfChildren", wintypes.USHORT),
        ("NextSibling", wintypes.USHORT),
        ("FirstChild", wintypes.USHORT),
        ("BitFields", wintypes.ULONG),
        ("UserContext", ctypes.c_void_p),
    ]


class HIDP_VALUE_CAPS(ctypes.Structure):
    _fields_ = [
        ("UsagePage", wintypes.USHORT),
        ("ReportID", ctypes.c_ubyte),
        ("IsAlias", ctypes.c_ubyte),
        ("BitField", wintypes.USHORT),
        ("LinkCollection", wintypes.USHORT),
        ("LinkUsage", wintypes.USHORT),
        ("LinkUsagePage", wintypes.USHORT),
        ("IsRange", ctypes.c_ubyte),
        ("IsStringRange", ctypes.c_ubyte),
        ("IsDesignatorRange", ctypes.c_ubyte),
        ("IsAbsolute", ctypes.c_ubyte),
        ("HasNull", ctypes.c_ubyte),
        ("Reserved", ctypes.c_ubyte),
        ("BitSize", wintypes.USHORT),
        ("ReportCount", wintypes.USHORT),
        ("Reserved2", wintypes.USHORT * 5),
        ("UnitsExp", ctypes.c_int32),
        ("Units", wintypes.ULONG),
        ("LogicalMin", ctypes.c_int32),
        ("LogicalMax", ctypes.c_int32),
        ("PhysicalMin", ctypes.c_int32),
        ("PhysicalMax", ctypes.c_int32),
        ("UsageMin", wintypes.USHORT),
        ("UsageMax", wintypes.USHORT),
        ("StringMin", wintypes.USHORT),
        ("StringMax", wintypes.USHORT),
        ("DesignatorMin", wintypes.USHORT),
        ("DesignatorMax", wintypes.USHORT),
        ("DataIndexMin", wintypes.USHORT),
        ("DataIndexMax", wintypes.USHORT),
    ]


def _units_to_mm(phys_min: int, phys_max: int, units: int, units_exp: int) -> float:
    span = phys_max - phys_min
    if span <= 0 or units == 0:
        return 0.0
    # HID Unit Exponent is a signed 4-bit nibble
    exp = units_exp & 0x0F
    if exp >= 8:
        exp -= 16
    scale = 10.0 ** exp
    val = span * scale
    # Length nibble: 0x01 = SI Linear (cm), 0x03 = English Linear (inch)
    length_nibble = (units >> 4) & 0x0F
    if (units & 0x0F) == 1 and length_nibble == 1:
        return val * 10.0  # cm -> mm
    if (units & 0x0F) == 3 and length_nibble == 1:
        return val * 25.4  # inch -> mm
    return 0.0


@dataclass
class TouchpadDeviceInfo:
    connected: bool = False
    name: str = "No Precision Touchpad detected"
    device_path: str = ""
    vendor_id: int = 0
    product_id: int = 0
    logical_max_x: int = 1000
    logical_max_y: int = 630
    physical_width_mm: float = 120.0
    physical_height_mm: float = 75.0
    aspect_ratio: float = 1.6
    max_contacts: int = 5
    report_rate_hz: float = 0.0

    def to_dict(self) -> dict:
        return {
            "connected": self.connected,
            "name": self.name,
            "vendor_id": f"0x{self.vendor_id:04X}",
            "product_id": f"0x{self.product_id:04X}",
            "logical_max_x": self.logical_max_x,
            "logical_max_y": self.logical_max_y,
            "physical_width_mm": round(self.physical_width_mm, 1),
            "physical_height_mm": round(self.physical_height_mm, 1),
            "aspect_ratio": round(self.aspect_ratio, 4),
            "max_contacts": self.max_contacts,
            "report_rate_hz": round(self.report_rate_hz, 1),
        }


class _ParsedDevice:
    def __init__(self, handle: int) -> None:
        self.handle = handle
        self.preparsed: Optional[ctypes.Array] = None
        self.finger_lcs: list[int] = []
        self.logical_min_x = 0
        self.logical_max_x = 1000
        self.logical_min_y = 0
        self.logical_max_y = 630
        self.has_contact_count = False
        self.has_scan_time = False
        self.info = TouchpadDeviceInfo()
        self._init_descriptor()

    def _init_descriptor(self) -> None:
        info = RID_DEVICE_INFO(cbSize=ctypes.sizeof(RID_DEVICE_INFO))
        sz = wintypes.UINT(info.cbSize)
        if user32.GetRawInputDeviceInfoW(self.handle, RIDI_DEVICEINFO, ctypes.byref(info), ctypes.byref(sz)) == ctypes.c_uint(-1).value:
            return
        if info.dwType != RIM_TYPEHID:
            return
        if info.u.hid.usUsagePage != USAGE_PAGE_DIGITIZER or info.u.hid.usUsage != USAGE_TOUCH_PAD:
            return

        nsz = wintypes.UINT(0)
        user32.GetRawInputDeviceInfoW(self.handle, RIDI_DEVICENAME, None, ctypes.byref(nsz))
        nbuf = ctypes.create_unicode_buffer(max(1, nsz.value))
        user32.GetRawInputDeviceInfoW(self.handle, RIDI_DEVICENAME, nbuf, ctypes.byref(nsz))
        path = nbuf.value

        psz = wintypes.UINT(0)
        user32.GetRawInputDeviceInfoW(self.handle, RIDI_PREPARSEDDATA, None, ctypes.byref(psz))
        if psz.value == 0:
            return
        pp = (ctypes.c_ubyte * psz.value)()
        user32.GetRawInputDeviceInfoW(self.handle, RIDI_PREPARSEDDATA, pp, ctypes.byref(psz))
        self.preparsed = pp

        caps = HIDP_CAPS()
        if hid.HidP_GetCaps(pp, ctypes.byref(caps)) != HIDP_STATUS_SUCCESS:
            return

        # Discover Finger link collections (UP=0x0D, U=0x22)
        if caps.NumberLinkCollectionNodes > 0:
            nodes = (HIDP_LINK_COLLECTION_NODE * caps.NumberLinkCollectionNodes)()
            nlen = wintypes.ULONG(caps.NumberLinkCollectionNodes)
            if hid.HidP_GetLinkCollectionNodes(nodes, ctypes.byref(nlen), pp) == HIDP_STATUS_SUCCESS:
                for idx in range(nlen.value):
                    if nodes[idx].LinkUsagePage == USAGE_PAGE_DIGITIZER and nodes[idx].LinkUsage == USAGE_FINGER:
                        self.finger_lcs.append(idx)
        if not self.finger_lcs:
            self.finger_lcs = [1]

        phys_w = 0.0
        phys_h = 0.0
        if caps.NumberInputValueCaps > 0:
            vcaps = (HIDP_VALUE_CAPS * caps.NumberInputValueCaps)()
            vlen = wintypes.USHORT(caps.NumberInputValueCaps)
            if hid.HidP_GetValueCaps(HIDP_INPUT, vcaps, ctypes.byref(vlen), pp) == HIDP_STATUS_SUCCESS:
                for v in vcaps[: vlen.value]:
                    if v.LinkCollection in self.finger_lcs:
                        if v.UsagePage == USAGE_PAGE_GENERIC and v.UsageMin == USAGE_X:
                            self.logical_min_x = v.LogicalMin
                            self.logical_max_x = max(v.LogicalMin + 1, v.LogicalMax)
                            w = _units_to_mm(v.PhysicalMin, v.PhysicalMax, v.Units, v.UnitsExp)
                            if w > 0:
                                phys_w = w
                        elif v.UsagePage == USAGE_PAGE_GENERIC and v.UsageMin == USAGE_Y:
                            self.logical_min_y = v.LogicalMin
                            self.logical_max_y = max(v.LogicalMin + 1, v.LogicalMax)
                            h = _units_to_mm(v.PhysicalMin, v.PhysicalMax, v.Units, v.UnitsExp)
                            if h > 0:
                                phys_h = h
                    elif v.LinkCollection == 0:
                        if v.UsagePage == USAGE_PAGE_DIGITIZER and v.UsageMin == USAGE_CONTACT_COUNT:
                            self.has_contact_count = True
                        elif v.UsagePage == USAGE_PAGE_DIGITIZER and v.UsageMin == USAGE_SCAN_TIME:
                            self.has_scan_time = True

        vid = info.u.hid.dwVendorId
        pid = info.u.hid.dwProductId
        if phys_w <= 0 or phys_h <= 0:
            log_w = self.logical_max_x - self.logical_min_x
            log_h = self.logical_max_y - self.logical_min_y
            ratio = log_w / max(1.0, log_h)
            phys_w = 120.0
            phys_h = phys_w / max(0.8, min(2.6, ratio))

        vendor_name = {
            0x04F3: "ELAN",
            0x06CB: "Synaptics",
            0x044E: "Alps",
            0x045E: "Microsoft",
            0x05AC: "Apple",
            0x27C6: "Goodix",
        }.get(vid, "Precision")

        self.info = TouchpadDeviceInfo(
            connected=True,
            name=f"{vendor_name} Precision Touchpad",
            device_path=path,
            vendor_id=vid,
            product_id=pid,
            logical_max_x=self.logical_max_x,
            logical_max_y=self.logical_max_y,
            physical_width_mm=phys_w,
            physical_height_mm=phys_h,
            aspect_ratio=phys_w / max(1.0, phys_h),
            max_contacts=max(len(self.finger_lcs), 5),
        )


class PrecisionTouchpadReader:
    """Background Win32 Raw Input reader for Precision Touchpads."""

    def __init__(
        self,
        on_frame: Callable[[list[dict], bool, TouchpadDeviceInfo], None],
        on_mouse_source: Optional[Callable[[bool], None]] = None,
    ) -> None:
        self._on_frame = on_frame
        self._on_mouse_source = on_mouse_source

        self._thread: Optional[threading.Thread] = None
        self._hwnd: Optional[int] = None
        self._ready = threading.Event()
        self._stop_flag = False
        self._logged_first_contact = False
        self._logged_raw_err = False
        self._logged_xy_err = False

        self._devices: dict[int, _ParsedDevice] = {}
        self._mouse_is_touchpad: dict[int, bool] = {}
        self._active_dev: Optional[_ParsedDevice] = None
        self._device_info = TouchpadDeviceInfo()

        # Contact tracking for hybrid (1-contact-per-report) and parallel touchpads
        self._contacts: dict[int, dict] = {}
        self._expected_contacts: int = 0
        self._collected_in_frame: int = 0
        self._last_scan_time: int = -1
        self._last_button: bool = False
        self._frame_times: list[float] = []
        self._lock = threading.RLock()

    @property
    def device_info(self) -> TouchpadDeviceInfo:
        with self._lock:
            now = time.monotonic()
            cutoff = now - 1.0
            while self._frame_times and self._frame_times[0] < cutoff:
                self._frame_times.pop(0)
            self._device_info.report_rate_hz = float(len(self._frame_times))
            return self._device_info

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._stop_flag = False
        self._ready.clear()
        self._thread = threading.Thread(target=self._run_loop, name="Qdek-RawInput", daemon=True)
        self._thread.start()
        self._ready.wait(timeout=3.0)

    def stop(self) -> None:
        self._stop_flag = True
        if self._hwnd:
            user32.PostMessageW(self._hwnd, WM_STOP, 0, 0)
        if self._thread and self._thread.is_alive():
            self._thread.join(timeout=2.0)

    def _enumerate_devices(self) -> None:
        n = wintypes.UINT(0)
        user32.GetRawInputDeviceList(None, ctypes.byref(n), ctypes.sizeof(RAWINPUTDEVICELIST))
        if n.value == 0:
            return
        devs = (RAWINPUTDEVICELIST * n.value)()
        user32.GetRawInputDeviceList(devs, ctypes.byref(n), ctypes.sizeof(RAWINPUTDEVICELIST))

        found_tp: dict[int, _ParsedDevice] = {}
        mouse_map: dict[int, bool] = {}
        for d in devs:
            h = d.hDevice
            if not h:
                continue
            try:
                if d.dwType == RIM_TYPEHID:
                    pd = _ParsedDevice(h)
                    if pd.info.connected and pd.preparsed is not None:
                        found_tp[h] = pd
                        log(
                            f"PTP matched: {pd.info.name} {pd.info.physical_width_mm:.1f}x{pd.info.physical_height_mm:.1f}mm "
                            f"VID={pd.info.vendor_id:#06x} PID={pd.info.product_id:#06x} lcs={pd.finger_lcs}"
                        )
                    else:
                        log(f"HID skipped (not PTP digitizer): handle={h}")
                elif d.dwType == RIM_TYPEMOUSE:
                    nsz = wintypes.UINT(0)
                    user32.GetRawInputDeviceInfoW(h, RIDI_DEVICENAME, None, ctypes.byref(nsz))
                    nbuf = ctypes.create_unicode_buffer(max(1, nsz.value))
                    user32.GetRawInputDeviceInfoW(h, RIDI_DEVICENAME, nbuf, ctypes.byref(nsz))
                    name_up = nbuf.value.upper()
                    mouse_map[h] = any(
                        marker in name_up
                        for marker in ("ELAN", "SYNA", "ALP", "MSFT0001", "DLL", "GXTP", "PNP0F")
                    )
                    log(f"Mouse device: handle={h} is_touchpad={mouse_map[h]}")
            except Exception as exc:
                log(f"Device enum error for handle={h} type={d.dwType}: {exc!r}")

        # Cross-reference exact hardware ID prefix (e.g. ELAN07FB)
        tp_prefixes = []
        for pd in found_tp.values():
            parts = pd.info.device_path.upper().split("#")
            if len(parts) > 1:
                tp_prefixes.append(parts[1].split("&")[0])
        if tp_prefixes:
            for d in devs:
                if d.dwType == RIM_TYPEMOUSE and d.hDevice:
                    nsz = wintypes.UINT(0)
                    user32.GetRawInputDeviceInfoW(d.hDevice, RIDI_DEVICENAME, None, ctypes.byref(nsz))
                    nbuf = ctypes.create_unicode_buffer(max(1, nsz.value))
                    user32.GetRawInputDeviceInfoW(d.hDevice, RIDI_DEVICENAME, nbuf, ctypes.byref(nsz))
                    up = nbuf.value.upper()
                    if any(pref in up for pref in tp_prefixes if pref):
                        mouse_map[d.hDevice] = True

        with self._lock:
            self._devices = found_tp
            self._mouse_is_touchpad = mouse_map
            if found_tp:
                self._active_dev = next(iter(found_tp.values()))
                self._device_info = self._active_dev.info
            else:
                self._active_dev = None
                self._device_info = TouchpadDeviceInfo()

    def _run_loop(self) -> None:
        # Use native DefWindowProcW (no Python WNDPROC callback) and pump only own hwnd messages.
        class_name = f"QdekRawInput_{id(self)}"
        hinst = kernel32.GetModuleHandleW(None)

        wc = WNDCLASSW()
        wc.lpfnWndProc = ctypes.cast(user32.DefWindowProcW, ctypes.c_void_p)
        wc.hInstance = hinst
        wc.lpszClassName = class_name
        user32.RegisterClassW(ctypes.byref(wc))

        hwnd = user32.CreateWindowExW(
            0, class_name, "Qdek_RawInput", 0, 0, 0, 0, 0, HWND_MESSAGE, None, hinst, None
        )
        self._hwnd = hwnd
        log(f"RawInput message-only hwnd={hwnd} err={ctypes.GetLastError()}")

        self._enumerate_devices()

        rids = (RAWINPUTDEVICE * 2)()
        # Precision Touchpad (UP=0x0D, U=0x05)
        rids[0].usUsagePage = USAGE_PAGE_DIGITIZER
        rids[0].usUsage = USAGE_TOUCH_PAD
        rids[0].dwFlags = RIDEV_INPUTSINK | RIDEV_DEVNOTIFY
        rids[0].hwndTarget = hwnd
        # Mouse stream solely to identify internal touchpad vs external USB mouse source
        rids[1].usUsagePage = USAGE_PAGE_GENERIC
        rids[1].usUsage = USAGE_MOUSE
        rids[1].dwFlags = RIDEV_INPUTSINK
        rids[1].hwndTarget = hwnd

        ok = user32.RegisterRawInputDevices(rids, 2, ctypes.sizeof(RAWINPUTDEVICE))
        log(f"RegisterRawInputDevices ok={bool(ok)} err={ctypes.GetLastError()}")
        self._ready.set()

        msg = wintypes.MSG()
        while not self._stop_flag:
            ret = user32.GetMessageW(ctypes.byref(msg), hwnd, 0, 0)
            if ret <= 0:
                break
            if msg.message == WM_INPUT:
                try:
                    self._handle_raw_input(ctypes.c_void_p(msg.lParam))
                except Exception as exc:
                    if not self._logged_raw_err:
                        self._logged_raw_err = True
                        log(f"_handle_raw_input error: {exc!r}")
            elif msg.message == WM_INPUT_DEVICE_CHANGE:
                self._enumerate_devices()
            elif msg.message == WM_STOP:
                break

        if hwnd:
            user32.DestroyWindow(hwnd)
        self._hwnd = None

    def _handle_raw_input(self, hraw) -> None:
        header_sz = ctypes.sizeof(RAWINPUTHEADER)
        size = wintypes.UINT(0)
        user32.GetRawInputData(hraw, RID_INPUT, None, ctypes.byref(size), header_sz)
        if size.value == 0:
            return
        buf = (ctypes.c_ubyte * size.value)()
        if user32.GetRawInputData(hraw, RID_INPUT, buf, ctypes.byref(size), header_sz) != size.value:
            return

        hdr = RAWINPUTHEADER.from_buffer(buf)
        if hdr.dwType == RIM_TYPEMOUSE:
            if self._on_mouse_source is not None:
                is_tp = self._mouse_is_touchpad.get(hdr.hDevice, False)
                self._on_mouse_source(is_tp)
            return

        if hdr.dwType != RIM_TYPEHID:
            return

        dev = self._devices.get(hdr.hDevice)
        if dev is None:
            dev = _ParsedDevice(hdr.hDevice)
            if dev.info.connected and dev.preparsed is not None:
                with self._lock:
                    self._devices[hdr.hDevice] = dev
                    self._active_dev = dev
                    self._device_info = dev.info
            else:
                return

        # RAWHID starts immediately after RAWINPUTHEADER (aligned at 24 bytes on x64)
        dw_size_hid = ctypes.c_uint32.from_buffer(buf, header_sz).value
        dw_count = ctypes.c_uint32.from_buffer(buf, header_sz + 4).value
        raw_offset = header_sz + 8

        for i in range(dw_count):
            start = raw_offset + i * dw_size_hid
            end = start + dw_size_hid
            if end > size.value:
                break
            report = (ctypes.c_ubyte * dw_size_hid).from_buffer(buf, start)
            self._parse_hid_report(dev, report, dw_size_hid)

    def _parse_hid_report(self, dev: _ParsedDevice, report, report_len: int) -> None:
        pp = dev.preparsed
        now = time.monotonic()

        # Frame-level values
        contact_count = wintypes.ULONG(0)
        if dev.has_contact_count:
            hid.HidP_GetUsageValue(
                HIDP_INPUT, USAGE_PAGE_DIGITIZER, 0, USAGE_CONTACT_COUNT,
                ctypes.byref(contact_count), pp, report, report_len,
            )

        scan_time = wintypes.ULONG(0)
        if dev.has_scan_time:
            hid.HidP_GetUsageValue(
                HIDP_INPUT, USAGE_PAGE_DIGITIZER, 0, USAGE_SCAN_TIME,
                ctypes.byref(scan_time), pp, report, report_len,
            )

        # Physical button (clickpad press)
        btn_usage_len = wintypes.ULONG(4)
        btn_usages = (wintypes.USHORT * 4)()
        button_down = False
        if (
            hid.HidP_GetUsages(
                HIDP_INPUT, USAGE_PAGE_BUTTON, 0, btn_usages,
                ctypes.byref(btn_usage_len), pp, report, report_len,
            )
            == HIDP_STATUS_SUCCESS
        ):
            for idx in range(btn_usage_len.value):
                if btn_usages[idx] == 1:
                    button_down = True
                    break

        is_new_frame = (contact_count.value > 0) or (
            dev.has_scan_time and scan_time.value != self._last_scan_time
        )
        if is_new_frame:
            self._expected_contacts = int(contact_count.value)
            self._collected_in_frame = 0
            self._last_scan_time = int(scan_time.value)

        seen_ids: set[int] = set()
        for lc in dev.finger_lcs:
            cid = wintypes.ULONG(0)
            vx = wintypes.ULONG(0)
            vy = wintypes.ULONG(0)
            st_id = hid.HidP_GetUsageValue(
                HIDP_INPUT, USAGE_PAGE_DIGITIZER, lc, USAGE_CONTACT_ID,
                ctypes.byref(cid), pp, report, report_len,
            )
            st_x = hid.HidP_GetUsageValue(
                HIDP_INPUT, USAGE_PAGE_GENERIC, lc, USAGE_X,
                ctypes.byref(vx), pp, report, report_len,
            )
            st_y = hid.HidP_GetUsageValue(
                HIDP_INPUT, USAGE_PAGE_GENERIC, lc, USAGE_Y,
                ctypes.byref(vy), pp, report, report_len,
            )
            if st_x != HIDP_STATUS_SUCCESS or st_y != HIDP_STATUS_SUCCESS:
                if not self._logged_xy_err:
                    self._logged_xy_err = True
                    log(f"HidP X/Y parse failed: lc={lc} st_x={st_x:#x} st_y={st_y:#x} len={report_len}")
                continue

            ulen = wintypes.ULONG(8)
            usages = (wintypes.USHORT * 8)()
            tip = False
            confidence = True
            if (
                hid.HidP_GetUsages(
                    HIDP_INPUT, USAGE_PAGE_DIGITIZER, lc, usages,
                    ctypes.byref(ulen), pp, report, report_len,
                )
                == HIDP_STATUS_SUCCESS
            ):
                active_usages = {usages[k] for k in range(ulen.value)}
                tip = USAGE_TIP_SWITCH in active_usages
                if USAGE_CONFIDENCE in active_usages:
                    confidence = True
                else:
                    # Only mark low-confidence if hardware actually reports confidence bit
                    confidence = False

            contact_id = int(cid.value) if st_id == HIDP_STATUS_SUCCESS else lc
            seen_ids.add(contact_id)
            self._collected_in_frame += 1

            if tip:
                nx = (vx.value - dev.logical_min_x) / max(1.0, dev.logical_max_x - dev.logical_min_x)
                ny = (vy.value - dev.logical_min_y) / max(1.0, dev.logical_max_y - dev.logical_min_y)
                nx = max(0.0, min(1.0, nx))
                ny = max(0.0, min(1.0, ny))
                self._contacts[contact_id] = {
                    "id": contact_id,
                    "x": round(nx, 5),
                    "y": round(ny, 5),
                    "x_mm": round(nx * dev.info.physical_width_mm, 2),
                    "y_mm": round(ny * dev.info.physical_height_mm, 2),
                    "confidence": confidence,
                    "ts": now,
                }
                if not self._logged_first_contact:
                    self._logged_first_contact = True
                    log(
                        f"First contact parsed: id={contact_id} raw=({vx.value},{vy.value}) "
                        f"norm=({nx:.3f},{ny:.3f}) conf={confidence}"
                    )
            else:
                self._contacts.pop(contact_id, None)

        # Prune stale contacts (dropped lift events)
        stale = [cid for cid, c in self._contacts.items() if now - c["ts"] > 0.35]
        for cid in stale:
            self._contacts.pop(cid, None)

        self._last_button = button_down

        # Update report rate (Hz)
        with self._lock:
            self._frame_times.append(now)
            cutoff = now - 1.0
            while self._frame_times and self._frame_times[0] < cutoff:
                self._frame_times.pop(0)
            self._device_info.report_rate_hz = float(len(self._frame_times))

        # Emit once per complete logical frame (hybrid reports complete when collected >= expected)
        if not dev.has_contact_count or self._expected_contacts == 0 or self._collected_in_frame >= self._expected_contacts:
            snapshot = [
                {k: v for k, v in c.items() if k != "ts"}
                for c in sorted(self._contacts.values(), key=lambda c: c["id"])
            ]
            self._on_frame(snapshot, self._last_button, self.device_info)
