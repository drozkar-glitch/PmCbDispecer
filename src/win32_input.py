# STAVITEL_WIN_APP: PmCbDispecer
"""Nizkourovnove Win32 ovladani mysi, klavesy R, vice oken Chrome podle sveta, displeje a S3 spanku."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import re
import subprocess
import sys
import time
from typing import Any
import webbrowser

from src.worlds_meta import extract_world_from_title

IS_WIN = sys.platform == "win32"

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_MOVE = 0x0001
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_WHEEL = 0x0800
KEYEVENTF_KEYUP = 0x0002
KEYEVENTF_UNICODE = 0x0004
VK_BACK = 0x08
VK_RETURN = 0x0D
VK_SHIFT = 0x10
VK_R = 0x52
VK_A = 0x41
VK_C = 0x43
VK_V = 0x56
VK_LBUTTON = 0x01
VK_RBUTTON = 0x02
VK_TAB = 0x09
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_ESCAPE = 0x1B
VK_UNASSIGNED_WAKE = 0xE8
VK_0 = 0x30
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002
SW_MAXIMIZE = 3
SW_RESTORE = 9
SW_MINIMIZE = 6
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_SHOWWINDOW = 0x0040
SPI_GETFOREGROUNDLOCKTIMEOUT = 0x2000
SPI_SETFOREGROUNDLOCKTIMEOUT = 0x2001
SPIF_SENDCHANGE = 0x0002
MONITOR_DEFAULTTONEAREST = 2

HWND_BROADCAST = 0xFFFF
WM_SYSCOMMAND = 0x0112
SC_MONITORPOWER = 0xF170
SC_RESTORE = 0xF120
ASFW_ANY = 0xFFFFFFFF

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002

CB_TITLE_RE = re.compile(r"\[CB:([^\]]+)\]")
WORLD_TAG_RE = re.compile(r"\[W:([A-H])\]")
ULONG_PTR = ctypes.c_uint64 if ctypes.sizeof(ctypes.c_void_p) == 8 else ctypes.c_uint32


class MOUSEINPUT(ctypes.Structure):
    _fields_ = [
        ("dx", ctypes.c_int32),
        ("dy", ctypes.c_int32),
        ("mouseData", ctypes.c_uint32),
        ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ULONG_PTR),
    ]


class KEYBDINPUT(ctypes.Structure):
    _fields_ = [
        ("wVk", ctypes.c_uint16),
        ("wScan", ctypes.c_uint16),
        ("dwFlags", ctypes.c_uint32),
        ("time", ctypes.c_uint32),
        ("dwExtraInfo", ULONG_PTR),
    ]


class HARDWAREINPUT(ctypes.Structure):
    _fields_ = [
        ("uMsg", ctypes.c_uint32),
        ("wParamL", ctypes.c_uint16),
        ("wParamH", ctypes.c_uint16),
    ]


class _INPUT_UNION(ctypes.Union):
    _fields_ = [
        ("mi", MOUSEINPUT),
        ("ki", KEYBDINPUT),
        ("hi", HARDWAREINPUT),
    ]


class INPUT(ctypes.Structure):
    _fields_ = [
        ("type", ctypes.c_uint32),
        ("u", _INPUT_UNION),
    ]


class RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_int32),
        ("top", ctypes.c_int32),
        ("right", ctypes.c_int32),
        ("bottom", ctypes.c_int32),
    ]


class POINT(ctypes.Structure):
    _fields_ = [
        ("x", ctypes.c_int32),
        ("y", ctypes.c_int32),
    ]


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint32),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", ctypes.c_uint32),
    ]


class Win32Controller:
    """Zajistuje klikani bez Esc, drzeni R, rozliseni oken sveta FoE, probouzeni displeje a S3 spanek."""

    def __init__(self) -> None:
        self.r_is_down = False
        self.wake_lock_active = False
        self.wake_lock_mode = "off"
        self._last_wake_refresh = 0.0
        self.last_foe_hwnd = 0
        self.world_hwnds: dict[str, int] = {}
        self.telemetry_seen_at: dict[str, float] = {}

        if IS_WIN:
            self._u32 = ctypes.windll.user32
            self._k32 = ctypes.windll.kernel32
            self._u32.SendInput.argtypes = [ctypes.c_uint, ctypes.POINTER(INPUT), ctypes.c_int]
            self._u32.SendInput.restype = ctypes.c_uint
            self._u32.MapVirtualKeyW.argtypes = [ctypes.c_uint, ctypes.c_uint]
            self._u32.MapVirtualKeyW.restype = ctypes.c_uint
            self._u32.GetForegroundWindow.argtypes = []
            self._u32.GetForegroundWindow.restype = wintypes.HWND
            self._u32.IsWindow.argtypes = [wintypes.HWND]
            self._u32.IsWindow.restype = wintypes.BOOL
            self._u32.IsWindowVisible.argtypes = [wintypes.HWND]
            self._u32.IsWindowVisible.restype = wintypes.BOOL
            self._u32.IsIconic.argtypes = [wintypes.HWND]
            self._u32.IsIconic.restype = wintypes.BOOL
            self._u32.IsZoomed.argtypes = [wintypes.HWND]
            self._u32.IsZoomed.restype = wintypes.BOOL
            self._u32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
            self._u32.ShowWindow.restype = wintypes.BOOL
            self._u32.ShowWindowAsync.argtypes = [wintypes.HWND, ctypes.c_int]
            self._u32.ShowWindowAsync.restype = wintypes.BOOL
            self._u32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
            self._u32.AllowSetForegroundWindow.restype = wintypes.BOOL
            self._u32.GetShellWindow.argtypes = []
            self._u32.GetShellWindow.restype = wintypes.HWND
            self._u32.PostMessageW.argtypes = [
                wintypes.HWND,
                ctypes.c_uint,
                wintypes.WPARAM,
                wintypes.LPARAM,
            ]
            self._u32.PostMessageW.restype = wintypes.BOOL
            self._u32.BringWindowToTop.argtypes = [wintypes.HWND]
            self._u32.BringWindowToTop.restype = wintypes.BOOL
            self._u32.SetForegroundWindow.argtypes = [wintypes.HWND]
            self._u32.SetForegroundWindow.restype = wintypes.BOOL
            self._u32.SwitchToThisWindow.argtypes = [wintypes.HWND, wintypes.BOOL]
            self._u32.SwitchToThisWindow.restype = None
            self._u32.SetWindowPos.argtypes = [
                wintypes.HWND,
                wintypes.HWND,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_int,
                ctypes.c_uint,
            ]
            self._u32.SetWindowPos.restype = wintypes.BOOL
            self._u32.GetWindowThreadProcessId.argtypes = [
                wintypes.HWND,
                ctypes.POINTER(wintypes.DWORD),
            ]
            self._u32.GetWindowThreadProcessId.restype = wintypes.DWORD
            self._u32.AttachThreadInput.argtypes = [wintypes.DWORD, wintypes.DWORD, wintypes.BOOL]
            self._u32.AttachThreadInput.restype = wintypes.BOOL
            self._u32.SystemParametersInfoW.argtypes = [
                ctypes.c_uint,
                ctypes.c_uint,
                ctypes.c_void_p,
                ctypes.c_uint,
            ]
            self._u32.SystemParametersInfoW.restype = wintypes.BOOL
            self._k32.GetCurrentThreadId.argtypes = []
            self._k32.GetCurrentThreadId.restype = wintypes.DWORD
            self._u32.OpenClipboard.argtypes = [wintypes.HWND]
            self._u32.OpenClipboard.restype = wintypes.BOOL
            self._u32.CloseClipboard.argtypes = []
            self._u32.CloseClipboard.restype = wintypes.BOOL
            self._u32.EmptyClipboard.argtypes = []
            self._u32.EmptyClipboard.restype = wintypes.BOOL
            self._u32.GetClipboardData.argtypes = [ctypes.c_uint]
            self._u32.GetClipboardData.restype = ctypes.c_void_p
            self._u32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
            self._u32.SetClipboardData.restype = ctypes.c_void_p
            self._k32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
            self._k32.GlobalAlloc.restype = ctypes.c_void_p
            self._k32.GlobalLock.argtypes = [ctypes.c_void_p]
            self._k32.GlobalLock.restype = ctypes.c_void_p
            self._k32.GlobalUnlock.argtypes = [ctypes.c_void_p]
            self._k32.GlobalUnlock.restype = wintypes.BOOL
            self._u32.GetCursorPos.argtypes = [ctypes.POINTER(POINT)]
            self._u32.GetCursorPos.restype = wintypes.BOOL
            self._k32.GlobalFree.argtypes = [ctypes.c_void_p]
            self._k32.GlobalFree.restype = ctypes.c_void_p

    def beep(self, freq: int, dur_ms: int) -> None:
        if not IS_WIN:
            return
        try:
            self._k32.Beep(max(120, min(8000, int(freq))), max(20, min(1000, int(dur_ms))))
        except Exception:
            pass

    def enable_wake_lock(self) -> None:
        if not IS_WIN:
            return
        now = time.monotonic()
        if (
            not self.wake_lock_active
            or self.wake_lock_mode != "full"
            or (now - self._last_wake_refresh) >= 30.0
        ):
            try:
                self._k32.SetThreadExecutionState(
                    ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED
                )
            except Exception:
                pass
            self.wake_lock_active = True
            self.wake_lock_mode = "full"
            self._last_wake_refresh = now

    def enable_system_only_wake_lock(self) -> None:
        """Zabrani prechodu PC do S3 spanku pri cekani na ctvrtecni start CB, ale necha normalne zhasinat monitor."""
        if not IS_WIN:
            return
        now = time.monotonic()
        if (
            not self.wake_lock_active
            or self.wake_lock_mode != "system"
            or (now - self._last_wake_refresh) >= 30.0
        ):
            try:
                self._k32.SetThreadExecutionState(ES_CONTINUOUS | ES_SYSTEM_REQUIRED)
            except Exception:
                pass
            self.wake_lock_active = True
            self.wake_lock_mode = "system"
            self._last_wake_refresh = now

    def disable_wake_lock(self) -> None:
        if IS_WIN and (self.wake_lock_active or self.wake_lock_mode != "off"):
            try:
                self._k32.SetThreadExecutionState(ES_CONTINUOUS)
            except Exception:
                pass
        self.wake_lock_active = False
        self.wake_lock_mode = "off"
        self._last_wake_refresh = 0.0

    def is_lbutton_pressed(self) -> bool:
        if not IS_WIN:
            return False
        return bool(self._u32.GetAsyncKeyState(VK_LBUTTON) & 0x8000)

    def _send_mouse_flag(self, flags: int, data: int = 0) -> None:
        if not IS_WIN:
            return
        inp = INPUT()
        inp.type = INPUT_MOUSE
        inp.u.mi.dwFlags = flags
        inp.u.mi.mouseData = ctypes.c_uint32(data).value
        self._u32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def _send_vk(self, vk: int, key_up: bool = False) -> None:
        if not IS_WIN:
            return
        inp = INPUT()
        inp.type = INPUT_KEYBOARD
        inp.u.ki.wVk = vk
        inp.u.ki.wScan = self._u32.MapVirtualKeyW(vk, 0)
        inp.u.ki.dwFlags = KEYEVENTF_KEYUP if key_up else 0
        self._u32.SendInput(1, ctypes.byref(inp), ctypes.sizeof(INPUT))

    def ensure_r_down(self) -> None:
        self._send_vk(VK_R, key_up=False)
        self.r_is_down = True

    def release_r(self) -> None:
        if not IS_WIN:
            self.r_is_down = False
            return
        is_pressed = bool(self._u32.GetAsyncKeyState(VK_R) & 0x8000)
        if self.r_is_down or is_pressed:
            self._send_vk(VK_R, key_up=True)
        self.r_is_down = False

    def tap_vk(self, vk: int, hold_ms: int = 24) -> None:
        """Stiskne a uvolni zadanou klavesu (napr. C pro Centrum zprav)."""
        if not IS_WIN:
            return
        self._send_vk(int(vk), key_up=False)
        time.sleep(max(0.014, float(hold_ms) / 1000.0))
        self._send_vk(int(vk), key_up=True)

    def tap_c(self) -> None:
        """Otevre Centrum zprav ve FoE (funguje v mape CB i ve meste)."""
        self.tap_vk(VK_C, hold_ms=26)

    def clear_and_paste_ctrl_v(self) -> None:
        """Smaze pripadny rozpracovany text (Ctrl+A -> Backspace) a vlozi text ze schranky (Ctrl+V)."""
        if not IS_WIN:
            return
        self._send_vk(VK_CONTROL, key_up=False)
        time.sleep(0.018)
        self._send_vk(VK_A, key_up=False)
        time.sleep(0.018)
        self._send_vk(VK_A, key_up=True)
        time.sleep(0.015)
        self._send_vk(VK_CONTROL, key_up=True)
        time.sleep(0.025)
        self.tap_vk(VK_BACK, hold_ms=20)
        time.sleep(0.035)
        self._send_vk(VK_CONTROL, key_up=False)
        time.sleep(0.020)
        self._send_vk(VK_V, key_up=False)
        time.sleep(0.022)
        self._send_vk(VK_V, key_up=True)
        time.sleep(0.016)
        self._send_vk(VK_CONTROL, key_up=True)

    def clear_input_ctrl_a_back(self) -> None:
        """Vycisti textove pole (Ctrl+A -> Backspace)."""
        if not IS_WIN:
            return
        self._send_vk(VK_CONTROL, key_up=False)
        time.sleep(0.018)
        self._send_vk(VK_A, key_up=False)
        time.sleep(0.018)
        self._send_vk(VK_A, key_up=True)
        time.sleep(0.015)
        self._send_vk(VK_CONTROL, key_up=True)
        time.sleep(0.024)
        self.tap_vk(VK_BACK, hold_ms=20)
        time.sleep(0.030)

    def type_unicode_multiline(self, text: str) -> None:
        """Zalozni vlozeni UTF-16 textu (vcetne emotikonu 🏹 / ⚔️ / 🛡️ a Shift+Enter) primo pres KEYEVENTF_UNICODE."""
        if not IS_WIN or not text:
            return
        self.clear_input_ctrl_a_back()
        lines = str(text).splitlines()
        for idx, line in enumerate(lines):
            raw_u16 = line.encode("utf-16-le")
            units = [int.from_bytes(raw_u16[i : i + 2], "little") for i in range(0, len(raw_u16), 2)]
            if units:
                arr_t = INPUT * (len(units) * 2)
                arr = arr_t()
                for u_i, code_u in enumerate(units):
                    dn = arr[u_i * 2]
                    dn.type = INPUT_KEYBOARD
                    dn.u.ki.wVk = 0
                    dn.u.ki.wScan = code_u
                    dn.u.ki.dwFlags = KEYEVENTF_UNICODE
                    up = arr[u_i * 2 + 1]
                    up.type = INPUT_KEYBOARD
                    up.u.ki.wVk = 0
                    up.u.ki.wScan = code_u
                    up.u.ki.dwFlags = KEYEVENTF_UNICODE | KEYEVENTF_KEYUP
                self._u32.SendInput(len(units) * 2, arr, ctypes.sizeof(INPUT))
                time.sleep(0.025)
            if idx < len(lines) - 1:
                self._send_vk(VK_SHIFT, key_up=False)
                time.sleep(0.014)
                self.tap_vk(VK_RETURN, hold_ms=18)
                time.sleep(0.014)
                self._send_vk(VK_SHIFT, key_up=True)
                time.sleep(0.022)

    def get_clipboard_text(self) -> str | None:
        """Precte aktualni Unicode text z Windows schranky (pro obnoveni po odeslani zpravy)."""
        if not IS_WIN:
            return None
        for _ in range(5):
            if self._u32.OpenClipboard(None):
                try:
                    h_data = self._u32.GetClipboardData(CF_UNICODETEXT)
                    if not h_data:
                        return None
                    ptr = self._k32.GlobalLock(h_data)
                    if not ptr:
                        return None
                    try:
                        return ctypes.wstring_at(ptr)
                    finally:
                        self._k32.GlobalUnlock(h_data)
                except Exception:
                    return None
                finally:
                    self._u32.CloseClipboard()
            time.sleep(0.018)
        return None

    def set_clipboard_text(self, text: str) -> bool:
        """Ulozi plny UTF-16LE Unicode text (vcetne barevnych emotikonu 🏹 / ⚔️ / 🛡️) do Windows schranky."""
        if not IS_WIN:
            return False
        raw = (str(text or "") + "\x00").encode("utf-16-le")
        for _ in range(6):
            if self._u32.OpenClipboard(None):
                h_mem = 0
                try:
                    self._u32.EmptyClipboard()
                    h_mem = self._k32.GlobalAlloc(GMEM_MOVEABLE, len(raw))
                    if not h_mem:
                        return False
                    ptr = self._k32.GlobalLock(h_mem)
                    if not ptr:
                        self._k32.GlobalFree(h_mem)
                        h_mem = 0
                        return False
                    ctypes.memmove(ptr, raw, len(raw))
                    self._k32.GlobalUnlock(h_mem)
                    if not self._u32.SetClipboardData(CF_UNICODETEXT, h_mem):
                        self._k32.GlobalFree(h_mem)
                        return False
                    h_mem = 0
                    return True
                except Exception:
                    if h_mem:
                        try:
                            self._k32.GlobalFree(h_mem)
                        except Exception:
                            pass
                    return False
                finally:
                    self._u32.CloseClipboard()
            time.sleep(0.020)
        return False

    def get_cursor_pos(self) -> tuple[int, int]:
        if not IS_WIN:
            return (0, 0)
        pt = POINT()
        if self._u32.GetCursorPos(ctypes.byref(pt)):
            return (int(pt.x), int(pt.y))
        return (0, 0)

    def is_user_abort_pressed(self) -> bool:
        if not IS_WIN:
            return False
        return bool(
            (self._u32.GetAsyncKeyState(VK_RBUTTON) & 0x8000)
            or (self._u32.GetAsyncKeyState(VK_ESCAPE) & 0x8000)
        )

    def move_mouse(self, gx: int, gy: int) -> None:
        if IS_WIN:
            self._u32.SetCursorPos(int(gx), int(gy))

    def human_move_mouse(
        self, gx: int, gy: int, duration_s: float = 0.24, check_yank: bool = True
    ) -> tuple[bool, str]:
        """Plynuly lidsky prejezd kurzoru po jemne zakrivene trajektorii s okamzitym prerusenim pri pohybu rukou / Esc / pravem tlacitku."""
        if not IS_WIN:
            return (True, "ok")
        import math
        import random

        sx, sy = self.get_cursor_pos()
        tx, ty = int(gx), int(gy)
        dx, dy = float(tx - sx), float(ty - sy)
        dist = math.hypot(dx, dy)
        if dist < 2.0:
            self.move_mouse(tx, ty)
            return (True, "ok")

        dur = max(0.055, min(0.65, float(duration_s)))
        steps = max(7, min(28, int(round(dur / 0.011))))
        step_dt = dur / float(steps)
        nx_perp, ny_perp = -dy / dist, dx / dist
        arc_mag = random.uniform(-1.0, 1.0) * min(18.0, max(2.5, dist * 0.045))

        last_x, last_y = sx, sy
        for i in range(1, steps + 1):
            if self.is_user_abort_pressed():
                return (False, "aborted_key")
            if check_yank and i > 1:
                cx_now, cy_now = self.get_cursor_pos()
                if math.hypot(cx_now - last_x, cy_now - last_y) > 95.0:
                    return (False, "aborted_mouse")
            u = i / float(steps)
            s = u * u * (3.0 - 2.0 * u)
            arc = math.sin(math.pi * u) * arc_mag
            px = int(round(sx + dx * s + nx_perp * arc))
            py = int(round(sy + dy * s + ny_perp * arc))
            if i == steps:
                px, py = tx, ty
            self.move_mouse(px, py)
            last_x, last_y = px, py
            time.sleep(step_dt * random.uniform(0.88, 1.12))
        return (True, "ok")

    def human_drag_mouse(
        self, gx1: int, gy1: int, gx2: int, gy2: int, duration_s: float = 0.20
    ) -> tuple[bool, str]:
        """Lidsky posun mapy mesta tazenim mysi se zastavenim setrvacnosti kamery na konci."""
        if not IS_WIN:
            return (True, "ok")
        import math
        import random

        ok_mv, reason = self.human_move_mouse(gx1, gy1, duration_s=random.uniform(0.11, 0.16))
        if not ok_mv:
            return (False, reason)
        time.sleep(random.uniform(0.022, 0.036))
        if self.is_user_abort_pressed():
            return (False, "aborted_key")

        dx, dy = float(int(gx2) - int(gx1)), float(int(gy2) - int(gy1))
        steps = max(10, min(20, int(round(max(0.12, duration_s) / 0.012))))
        step_dt = max(0.12, duration_s) / float(steps)
        last_x, last_y = int(gx1), int(gy1)

        self.mouse_down()
        try:
            time.sleep(random.uniform(0.020, 0.032))
            for i in range(1, steps + 1):
                if self.is_user_abort_pressed():
                    return (False, "aborted_key")
                cx_now, cy_now = self.get_cursor_pos()
                if math.hypot(cx_now - last_x, cy_now - last_y) > 110.0:
                    return (False, "aborted_mouse")
                u = i / float(steps)
                s = 1.0 - (1.0 - u) * (1.0 - u)
                px = int(round(gx1 + dx * s))
                py = int(round(gy1 + dy * s))
                self.move_mouse(px, py)
                last_x, last_y = px, py
                time.sleep(step_dt * random.uniform(0.90, 1.10))
            time.sleep(random.uniform(0.075, 0.105))
        finally:
            self.mouse_up()
        time.sleep(0.035)
        return (True, "ok")

    def mouse_down(self) -> None:
        self._send_mouse_flag(MOUSEEVENTF_LEFTDOWN)

    def mouse_up(self) -> None:
        self._send_mouse_flag(MOUSEEVENTF_LEFTUP)

    def click_at(self, gx: int, gy: int, hold_ms: int = 16) -> None:
        self.move_mouse(gx, gy)
        time.sleep(0.014)
        self.mouse_down()
        time.sleep(max(0.008, hold_ms / 1000.0))
        self.mouse_up()

    def wheel_down(self, ticks: int = 8) -> None:
        delta = ctypes.c_uint32(-120 & 0xFFFFFFFF).value
        for _ in range(max(1, ticks)):
            self._send_mouse_flag(MOUSEEVENTF_WHEEL, delta)
            time.sleep(0.016)

    def wheel_up(self, ticks: int = 8) -> None:
        delta = ctypes.c_uint32(120).value
        for _ in range(max(1, ticks)):
            self._send_mouse_flag(MOUSEEVENTF_WHEEL, delta)
            time.sleep(0.016)

    def _get_window_title(self, hwnd: int) -> str:
        if not IS_WIN or not hwnd:
            return ""
        ln = self._u32.GetWindowTextLengthW(wintypes.HWND(hwnd))
        if ln <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(ln + 2)
        self._u32.GetWindowTextW(wintypes.HWND(hwnd), buf, ln + 2)
        return buf.value or ""

    def list_foe_windows(self) -> list[dict[str, Any]]:
        """Vypise vsechna otevrena okna prohlizece s FoE vcetne znacky sveta [W:X] a povelu [CB:...]."""
        if not IS_WIN:
            return []
        fg = int(self._u32.GetForegroundWindow() or 0)
        items: list[dict[str, Any]] = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def _enum_cb(hwnd: int, _lparam: int) -> bool:
            if not self._u32.IsWindowVisible(hwnd):
                return True
            t = self._get_window_title(hwnd)
            if not t:
                return True
            m_cb = CB_TITLE_RE.search(t)
            w_ltr = extract_world_from_title(t)
            is_foe = bool(m_cb or w_ltr or ("forge of empires" in t.lower()))
            if not is_foe:
                return True
            h_int = int(hwnd)
            if w_ltr:
                for stale_k in [k for k, v in self.world_hwnds.items() if v == h_int and k != w_ltr]:
                    self.world_hwnds.pop(stale_k, None)
                self.world_hwnds[w_ltr] = h_int
            items.append(
                {
                    "hwnd": h_int,
                    "title": t,
                    "cmd": m_cb.group(1) if m_cb else "",
                    "world": w_ltr,
                    "foreground": h_int == fg,
                }
            )
            return True

        self._u32.EnumWindows(_enum_cb, 0)
        items.sort(key=lambda x: (0 if x["foreground"] else 1, 0 if x["cmd"] else 1))
        return items

    def note_world_telemetry(self, world: str, ts: float | None = None) -> None:
        """Zaznamena cas posledni telemetrie sveta, aby neoznacene okno jineho sveta nebylo zameno."""
        ltr = (world or "").strip().upper()
        if ltr:
            self.telemetry_seen_at[ltr] = float(ts if ts is not None else time.time())

    def find_foe_window(self, preferred_world: str | None = None) -> tuple[int, str, str]:
        """Najde okno prohlizece pro zadany svet — NIKDY nevrati okno jineho beziciho sveta."""
        if not IS_WIN:
            return (0, "", "")

        want = (preferred_world or "").strip().upper()
        wins = self.list_foe_windows()
        if not wins:
            return (0, "", "")

        if want:
            for item in wins:
                if item["world"] == want:
                    self.last_foe_hwnd = item["hwnd"]
                    return (item["hwnd"], item["title"], item["cmd"])

            now = time.time()
            other_live = any(
                (w != want and (now - ts) < 15.0) for w, ts in self.telemetry_seen_at.items()
            )
            other_tagged = any((item["world"] and item["world"] != want) for item in wins)
            if other_live or other_tagged:
                return (0, "", "")

            want_live = (now - self.telemetry_seen_at.get(want, 0.0)) < 8.5
            untagged = [item for item in wins if not item["world"]]
            if len(untagged) == 1 and len(wins) == 1 and (want_live or not self.telemetry_seen_at):
                pick = untagged[0]
                self.last_foe_hwnd = pick["hwnd"]
                return (pick["hwnd"], pick["title"], pick["cmd"])

            return (0, "", "")

        pick = wins[0]
        self.last_foe_hwnd = pick["hwnd"]
        return (pick["hwnd"], pick["title"], pick["cmd"])

    def reset_browser_zoom_100(self, hwnd: int) -> None:
        """Srovna lupu aktivni zalozky Chrome na 100 % (Ctrl+0)."""
        if not IS_WIN or not hwnd or not self.is_foe_foreground(hwnd):
            return
        try:
            self._send_vk(VK_CONTROL, key_up=False)
            time.sleep(0.02)
            self._send_vk(VK_0, key_up=False)
            time.sleep(0.02)
            self._send_vk(VK_0, key_up=True)
        finally:
            time.sleep(0.02)
            self._send_vk(VK_CONTROL, key_up=True)
        time.sleep(0.06)

    def switch_chrome_tab_to_world(
        self, target_world: str, max_tabs: int = 9
    ) -> tuple[int, str, str]:
        """Pokud svet bezi na pozadi jako vedlejsi zalozka v otevrenem okne Chrome, prepne na nej pres Ctrl+Tab."""
        if not IS_WIN:
            return (0, "", "")
        want = (target_world or "").strip().upper()
        if not want:
            return (0, "", "")

        direct = self.find_foe_window(want)
        if direct[0]:
            return direct

        wins = self.list_foe_windows()
        for item in wins:
            hwnd = int(item["hwnd"])
            if not hwnd or not self._u32.IsWindow(wintypes.HWND(hwnd)):
                continue
            if not self.bring_to_foreground(hwnd):
                continue
            time.sleep(0.10)
            start_title = self._get_window_title(hwnd)
            if extract_world_from_title(start_title) == want:
                m_cb = CB_TITLE_RE.search(start_title)
                self.world_hwnds[want] = hwnd
                self.last_foe_hwnd = hwnd
                return (hwnd, start_title, m_cb.group(1) if m_cb else "")

            for step in range(max(1, int(max_tabs))):
                try:
                    self._send_vk(VK_CONTROL, key_up=False)
                    time.sleep(0.02)
                    self._send_vk(VK_TAB, key_up=False)
                    time.sleep(0.02)
                    self._send_vk(VK_TAB, key_up=True)
                finally:
                    time.sleep(0.02)
                    self._send_vk(VK_CONTROL, key_up=True)
                time.sleep(0.17)

                cur_title = self._get_window_title(hwnd)
                if extract_world_from_title(cur_title) == want:
                    for stale_k in [k for k, v in self.world_hwnds.items() if v == hwnd and k != want]:
                        self.world_hwnds.pop(stale_k, None)
                    self.world_hwnds[want] = hwnd
                    self.last_foe_hwnd = hwnd
                    m_cb = CB_TITLE_RE.search(cur_title)
                    return (hwnd, cur_title, m_cb.group(1) if m_cb else "")
                if step >= 1 and cur_title and cur_title == start_title:
                    break
        return (0, "", "")

    def is_foe_foreground(self, hwnd: int) -> bool:
        if not IS_WIN or not hwnd:
            return False
        return int(self._u32.GetForegroundWindow() or 0) == int(hwnd)

    def is_window_minimized(self, hwnd: int) -> bool:
        if not IS_WIN or not hwnd:
            return False
        h_wnd = wintypes.HWND(int(hwnd))
        return bool(self._u32.IsWindow(h_wnd) and self._u32.IsIconic(h_wnd))

    def _send_alt_tap_atomic(self) -> None:
        """Atomicky tap klavesy Alt v jednom SendInput(2) poli pro odemceni Windows 11 ForegroundLockTimeout z --tray."""
        if not IS_WIN or (self._u32.GetAsyncKeyState(VK_MENU) & 0x8000):
            return
        arr_type = INPUT * 2
        arr = arr_type()
        scan = self._u32.MapVirtualKeyW(VK_MENU, 0)
        arr[0].type = INPUT_KEYBOARD
        arr[0].u.ki.wVk = VK_MENU
        arr[0].u.ki.wScan = scan
        arr[0].u.ki.dwFlags = 0
        arr[1].type = INPUT_KEYBOARD
        arr[1].u.ki.wVk = VK_MENU
        arr[1].u.ki.wScan = scan
        arr[1].u.ki.dwFlags = KEYEVENTF_KEYUP
        self._u32.SendInput(2, arr, ctypes.sizeof(INPUT))

    def get_monitor_rect(self, hwnd: int = 0) -> tuple[int, int, int, int]:
        """Vrati (mon_x, mon_y, mon_w, mon_h) monitoru, na kterem lezi okno FoE."""
        if not IS_WIN:
            return (0, 0, 1920, 1080)
        target = hwnd or self.last_foe_hwnd or self._u32.GetForegroundWindow()
        if target:
            hmon = self._u32.MonitorFromWindow(wintypes.HWND(target), MONITOR_DEFAULTTONEAREST)
            if hmon:
                mi = MONITORINFO()
                mi.cbSize = ctypes.sizeof(MONITORINFO)
                if self._u32.GetMonitorInfoW(ctypes.c_void_p(hmon), ctypes.byref(mi)):
                    rc = mi.rcMonitor
                    return (rc.left, rc.top, rc.right - rc.left, rc.bottom - rc.top)
        return (0, 0, self._u32.GetSystemMetrics(0) or 1920, self._u32.GetSystemMetrics(1) or 1080)

    def ensure_maximized(
        self, hwnd: int, mon_rect: tuple[int, int, int, int] | None = None
    ) -> bool:
        """Zajisti, ze okno Chrome neni minimalizovane ani zmensene — vzdy ho maximalizuje na cilovem monitoru."""
        if not IS_WIN or not hwnd or not self._u32.IsWindow(wintypes.HWND(hwnd)):
            return False
        try:
            if self._u32.IsIconic(wintypes.HWND(hwnd)):
                self._u32.ShowWindow(wintypes.HWND(hwnd), SW_RESTORE)
                time.sleep(0.08)

            if mon_rect is not None:
                mx, my, mw, mh = mon_rect
                if self.get_monitor_rect(hwnd)[:2] != (mx, my):
                    if self._u32.IsZoomed(wintypes.HWND(hwnd)):
                        self._u32.ShowWindow(wintypes.HWND(hwnd), SW_RESTORE)
                        time.sleep(0.05)
                    self._u32.MoveWindow(
                        wintypes.HWND(hwnd), mx + 40, my + 40, min(1280, mw), min(800, mh), True
                    )
                    time.sleep(0.06)

            if not self._u32.IsZoomed(wintypes.HWND(hwnd)):
                _, _, mw_cur, mh_cur = self.get_monitor_rect(hwnd)
                rc = RECT()
                is_fullscreen = False
                if self._u32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(rc)):
                    is_fullscreen = (rc.right - rc.left) >= mw_cur and (rc.bottom - rc.top) >= mh_cur
                if not is_fullscreen:
                    self._u32.ShowWindow(wintypes.HWND(hwnd), SW_MAXIMIZE)
                    time.sleep(0.10)
            return bool(self._u32.IsZoomed(wintypes.HWND(hwnd)))
        except Exception:
            return False

    def bring_to_foreground(self, hwnd: int) -> bool:
        """Spolehlive vytahne minimalizovane, zmensene nebo zakryte okno Chrome s FoE do popredi i z ticheho --tray procesu."""
        if not IS_WIN or not hwnd:
            return False
        h_wnd = wintypes.HWND(int(hwnd))
        if not self._u32.IsWindow(h_wnd):
            return False
        if (
            self.is_foe_foreground(hwnd)
            and not self._u32.IsIconic(h_wnd)
            and bool(self._u32.IsZoomed(h_wnd))
        ):
            return True

        try:
            was_iconic = bool(self._u32.IsIconic(h_wnd))
            fg = self._u32.GetForegroundWindow() or self._u32.GetShellWindow()
            cur_tid = int(self._k32.GetCurrentThreadId() or 0)
            fg_tid = int(self._u32.GetWindowThreadProcessId(fg, None) or 0) if fg else 0
            tgt_tid = int(self._u32.GetWindowThreadProcessId(h_wnd, None) or 0)

            # Odemknout Windows 11 ForegroundLockTimeout PRED volanim ShowWindow(SW_RESTORE), jinak OS jen rozblika ikonu na liste
            try:
                self._u32.AllowSetForegroundWindow(ASFW_ANY)
            except Exception:
                pass
            self._send_alt_tap_atomic()

            att_fg = False
            att_tgt = False
            if fg_tid and fg_tid != cur_tid:
                att_fg = bool(self._u32.AttachThreadInput(cur_tid, fg_tid, True))
            if tgt_tid and tgt_tid not in (cur_tid, fg_tid):
                att_tgt = bool(self._u32.AttachThreadInput(cur_tid, tgt_tid, True))
            try:
                self._u32.SystemParametersInfoW(SPI_SETFOREGROUNDLOCKTIMEOUT, 0, ctypes.c_void_p(0), 0)
                if self._u32.IsIconic(h_wnd):
                    self._u32.ShowWindow(h_wnd, SW_RESTORE)
                self._u32.BringWindowToTop(h_wnd)
                self._u32.SetForegroundWindow(h_wnd)
                if was_iconic or not self.is_foe_foreground(hwnd):
                    self._u32.SwitchToThisWindow(h_wnd, True)
            finally:
                if att_tgt:
                    self._u32.AttachThreadInput(cur_tid, tgt_tid, False)
                if att_fg:
                    self._u32.AttachThreadInput(cur_tid, fg_tid, False)

            time.sleep(0.11 if was_iconic else 0.05)
            if self._u32.IsIconic(h_wnd):
                self._u32.ShowWindowAsync(h_wnd, SW_RESTORE)
                self._u32.PostMessageW(h_wnd, WM_SYSCOMMAND, SC_RESTORE, 0)
                time.sleep(0.10)

            if not self.is_foe_foreground(hwnd):
                self._send_alt_tap_atomic()
                swp_flags = SWP_NOMOVE | SWP_NOSIZE | SWP_SHOWWINDOW
                self._u32.SetWindowPos(h_wnd, wintypes.HWND(-1), 0, 0, 0, 0, swp_flags)
                self._u32.SetWindowPos(h_wnd, wintypes.HWND(-2), 0, 0, 0, 0, swp_flags)
                self._u32.SwitchToThisWindow(h_wnd, True)
                self._u32.BringWindowToTop(h_wnd)
                self._u32.SetForegroundWindow(h_wnd)
                time.sleep(0.05)

            self.ensure_maximized(hwnd)
        except Exception:
            pass
        return self.is_foe_foreground(hwnd) and not bool(self._u32.IsIconic(h_wnd))

    def minimize_window(self, hwnd: int) -> None:
        if IS_WIN and hwnd and self._u32.IsWindow(wintypes.HWND(hwnd)):
            try:
                self._u32.ShowWindow(wintypes.HWND(hwnd), SW_MINIMIZE)
            except Exception:
                pass

    def launch_browser_foe(self, url: str, new_window: bool = True) -> bool:
        """Spusti Google Chrome v samostatnem novem okne (--new-window) na zvoleny svet FoE."""
        clean_url = (url or "https://cz8.forgeofempires.com/game/index").strip()
        if IS_WIN:
            candidates = [
                os.path.expandvars(r"%ProgramFiles%\Google\Chrome\Application\chrome.exe"),
                os.path.expandvars(r"%ProgramFiles(x86)%\Google\Chrome\Application\chrome.exe"),
                os.path.expandvars(r"%LocalAppData%\Google\Chrome\Application\chrome.exe"),
            ]
            for exe in candidates:
                if os.path.isfile(exe):
                    try:
                        args = (
                            [exe, "--new-window", "--start-maximized", clean_url]
                            if new_window
                            else [exe, "--start-maximized", clean_url]
                        )
                        subprocess.Popen(args)
                        return True
                    except Exception:
                        pass
        try:
            webbrowser.open(clean_url, new=1 if new_window else 2)
            return True
        except Exception:
            return False

    def turn_off_displays(self) -> bool:
        """Zhasne displej notebooku i externi monitor (Wi-Fi i server zustavaji bezet na pozadi)."""
        if not IS_WIN:
            return False
        try:
            self._u32.PostMessageW(wintypes.HWND(HWND_BROADCAST), WM_SYSCOMMAND, SC_MONITORPOWER, 2)
            return True
        except Exception:
            return False

    def wake_displays(self) -> bool:
        """Rozsviti zhasnuty displej pred vzdalenym bojem nebo nahledem obrazovky."""
        if not IS_WIN:
            return False
        try:
            self._u32.PostMessageW(wintypes.HWND(HWND_BROADCAST), WM_SYSCOMMAND, SC_MONITORPOWER, -1)
            self._send_mouse_flag(MOUSEEVENTF_MOVE, 0)
            return True
        except Exception:
            return False

    def put_pc_to_sleep(self) -> bool:
        """Uspi notebook do rezimu S3 Spanku (nikoliv hibernace) se zachovanim probuzeni pres Wake-on-LAN."""
        if not IS_WIN:
            return False
        self.release_r()
        self.disable_wake_lock()
        try:
            powr = ctypes.windll.powrprof
            powr.SetSuspendState.argtypes = [ctypes.c_ubyte, ctypes.c_ubyte, ctypes.c_ubyte]
            powr.SetSuspendState.restype = ctypes.c_ubyte
            return bool(powr.SetSuspendState(0, 0, 0))
        except Exception:
            return False
