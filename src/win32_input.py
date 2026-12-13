# STAVITEL_WIN_APP: PmCbDispecer
"""Nizkourovnove Win32 ovladani mysi, klavesy R, probouzeni okna Chrome a 2 monitoru."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import os
import re
import subprocess
import sys
import time
import webbrowser

IS_WIN = sys.platform == "win32"

INPUT_MOUSE = 0
INPUT_KEYBOARD = 1
MOUSEEVENTF_LEFTDOWN = 0x0002
MOUSEEVENTF_LEFTUP = 0x0004
MOUSEEVENTF_WHEEL = 0x0800
KEYEVENTF_KEYUP = 0x0002
VK_R = 0x52
VK_LBUTTON = 0x01
SW_RESTORE = 9
SW_MINIMIZE = 6
MONITOR_DEFAULTTONEAREST = 2

ES_CONTINUOUS = 0x80000000
ES_SYSTEM_REQUIRED = 0x00000001
ES_DISPLAY_REQUIRED = 0x00000002

CB_TITLE_RE = re.compile(r"\[CB:([^\]]+)\]")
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


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", ctypes.c_uint32),
        ("rcMonitor", RECT),
        ("rcWork", RECT),
        ("dwFlags", ctypes.c_uint32),
    ]


class Win32Controller:
    """Zajistuje klikani bez Esc, drzeni R, probuzeni prohlizece z pozadi a detekci monitoru."""

    def __init__(self) -> None:
        self.r_is_down = False
        self.wake_lock_active = False
        self._last_wake_refresh = 0.0
        self.last_foe_hwnd = 0

        if IS_WIN:
            self._u32 = ctypes.windll.user32
            self._k32 = ctypes.windll.kernel32
            self._u32.SendInput.argtypes = [ctypes.c_uint, ctypes.POINTER(INPUT), ctypes.c_int]
            self._u32.SendInput.restype = ctypes.c_uint
            self._u32.MapVirtualKeyW.argtypes = [ctypes.c_uint, ctypes.c_uint]
            self._u32.MapVirtualKeyW.restype = ctypes.c_uint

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
        if not self.wake_lock_active or (now - self._last_wake_refresh) >= 30.0:
            try:
                self._k32.SetThreadExecutionState(
                    ES_CONTINUOUS | ES_SYSTEM_REQUIRED | ES_DISPLAY_REQUIRED
                )
            except Exception:
                pass
            self.wake_lock_active = True
            self._last_wake_refresh = now

    def disable_wake_lock(self) -> None:
        if IS_WIN and self.wake_lock_active:
            try:
                self._k32.SetThreadExecutionState(ES_CONTINUOUS)
            except Exception:
                pass
        self.wake_lock_active = False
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

    def move_mouse(self, gx: int, gy: int) -> None:
        if IS_WIN:
            self._u32.SetCursorPos(int(gx), int(gy))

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

    def _get_window_title(self, hwnd: int) -> str:
        if not IS_WIN or not hwnd:
            return ""
        ln = self._u32.GetWindowTextLengthW(wintypes.HWND(hwnd))
        if ln <= 0:
            return ""
        buf = ctypes.create_unicode_buffer(ln + 2)
        self._u32.GetWindowTextW(wintypes.HWND(hwnd), buf, ln + 2)
        return buf.value or ""

    def find_foe_window(self) -> tuple[int, str, str]:
        """Najde okno prohlizece s FoE i na pozadi nebo na 2. monitoru. Vraci (hwnd, title, cmd)."""
        if not IS_WIN:
            return (0, "", "")

        fg = self._u32.GetForegroundWindow()
        if fg:
            fg_title = self._get_window_title(fg)
            m = CB_TITLE_RE.search(fg_title)
            if m:
                self.last_foe_hwnd = fg
                return (fg, fg_title, m.group(1))

        found_cb: list[tuple[int, str, str]] = []
        found_foe: list[tuple[int, str]] = []

        @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def _enum_cb(hwnd: int, _lparam: int) -> bool:
            if not self._u32.IsWindowVisible(hwnd):
                return True
            t = self._get_window_title(hwnd)
            if not t:
                return True
            m = CB_TITLE_RE.search(t)
            if m:
                found_cb.append((int(hwnd), t, m.group(1)))
            elif "forge of empires" in t.lower():
                found_foe.append((int(hwnd), t))
            return True

        self._u32.EnumWindows(_enum_cb, 0)

        if found_cb:
            hwnd, title, cmd = found_cb[0]
            self.last_foe_hwnd = hwnd
            return (hwnd, title, cmd)

        if found_foe:
            hwnd, title = found_foe[0]
            self.last_foe_hwnd = hwnd
            return (hwnd, title, "")

        if self.last_foe_hwnd and self._u32.IsWindow(wintypes.HWND(self.last_foe_hwnd)):
            t = self._get_window_title(self.last_foe_hwnd)
            m = CB_TITLE_RE.search(t)
            return (self.last_foe_hwnd, t, m.group(1) if m else "")

        return (0, "", "")

    def is_foe_foreground(self, hwnd: int) -> bool:
        if not IS_WIN or not hwnd:
            return False
        return int(self._u32.GetForegroundWindow() or 0) == int(hwnd)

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

    def bring_to_foreground(self, hwnd: int) -> bool:
        """Spolehlive vytahne minimalizovane nebo zakryte okno Chrome s FoE do popredi."""
        if not IS_WIN or not hwnd or not self._u32.IsWindow(wintypes.HWND(hwnd)):
            return False
        if self.is_foe_foreground(hwnd) and not self._u32.IsIconic(wintypes.HWND(hwnd)):
            return True

        try:
            if self._u32.IsIconic(wintypes.HWND(hwnd)):
                self._u32.ShowWindow(wintypes.HWND(hwnd), SW_RESTORE)
                time.sleep(0.08)

            fg = self._u32.GetForegroundWindow()
            cur_tid = self._k32.GetCurrentThreadId()
            fg_tid = self._u32.GetWindowThreadProcessId(wintypes.HWND(fg), None) if fg else 0

            attached = False
            if fg_tid and fg_tid != cur_tid:
                attached = bool(self._u32.AttachThreadInput(cur_tid, fg_tid, True))
            try:
                self._u32.BringWindowToTop(wintypes.HWND(hwnd))
                self._u32.SetForegroundWindow(wintypes.HWND(hwnd))
            finally:
                if attached:
                    self._u32.AttachThreadInput(cur_tid, fg_tid, False)
            time.sleep(0.06)
        except Exception:
            pass
        return self.is_foe_foreground(hwnd)

    def minimize_window(self, hwnd: int) -> None:
        if IS_WIN and hwnd and self._u32.IsWindow(wintypes.HWND(hwnd)):
            try:
                self._u32.ShowWindow(wintypes.HWND(hwnd), SW_MINIMIZE)
            except Exception:
                pass

    def launch_browser_foe(self, url: str) -> bool:
        """Spusti Google Chrome (nebo vychozi prohlizec) na zadany svet FoE."""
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
                        subprocess.Popen([exe, "--new-window", clean_url])
                        return True
                    except Exception:
                        pass
        try:
            webbrowser.open(clean_url, new=1)
            return True
        except Exception:
            return False
