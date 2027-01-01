# STAVITEL_WIN_APP: PmCbDispecer
"""Kvantove invaze (KI) — vstup z mesta pres RT, kalibrace Shift+F7, KI automat uzlu (F6), odmeny a dalkovy klik."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import random
import threading
import time
from typing import Any

from src.win32_input import IS_WIN
from src.worlds_meta import get_world_spec, normalize_world_letter

MOD_SHIFT, MOD_NOREPEAT, WM_HOTKEY = 0x0004, 0x4000, 0x0312
KEYEVENTF_KEYUP = 0x0002
VK_ESCAPE, VK_SPACE, VK_SHIFT = 0x1B, 0x20, 0x10
VK_F6, VK_F7 = 0x75, 0x76
HK_ID_F6, HK_ID_SHIFT_F7 = 201, 202

KI_OFFSET_FROM_CB_X = 133
KI_OFFSET_FROM_CB_Y = 37
KI_BACK_TO_CITY_X, KI_BACK_TO_CITY_Y = 24, 973

ACTIVE_COL_STARTS = (638, 705, 772, 839)
ACTIVE_ROW_BAR_YS = (449, 518)
ACTIVE_ROW_CLICK_YS = (416, 485)

POOL0_BAR_X, POOL0_BAR_Y = 713, 660
POOL0_CLICK_X, POOL0_CLICK_Y = 736, 626
ARTILLERY_TAB_X, ARTILLERY_TAB_Y = 897, 574
SAFE_PARK_X, SAFE_PARK_Y = 922, 495


class _PT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int32), ("y", ctypes.c_int32)]


def _is_orange(r: int, g: int, b: int) -> bool:
    return 115 <= r <= 248 and 52 <= g <= 190 and 10 <= b <= 95 and (r - b) >= 72 and (r - g) >= 32 and (g - b) >= 18


def _is_green(r: int, g: int, b: int) -> bool:
    return 85 <= g <= 245 and r <= 185 and b <= 120 and (g - b) >= 42 and (g - r) >= 16


def _is_red(r: int, g: int, b: int) -> bool:
    return 100 <= r <= 230 and 12 <= g <= 78 and 8 <= b <= 62 and (r - g) >= 58 and (r - b) >= 65


def _is_parchment(r: int, g: int, b: int) -> bool:
    return r >= 182 and g >= 158 and b >= 112 and (r - b) >= 20 and (r - g) >= 8


def _is_crimson(r: int, g: int, b: int) -> bool:
    return 55 <= r <= 168 and 12 <= g <= 70 and 5 <= b <= 60 and (r - g) >= 30 and (r - b) >= 35


def _is_red_velvet(r: int, g: int, b: int) -> bool:
    return r >= 85 and g <= 45 and b <= 48 and (r - g) >= 62 and (r - b) >= 58


def _is_red_ribbon(r: int, g: int, b: int) -> bool:
    return r >= 115 and g <= 68 and b <= 68 and (r - g) >= 64 and (r - b) >= 62


def _is_buy_card_bg(r: int, g: int, b: int) -> bool:
    return r >= 182 and g >= 138 and b >= 68 and r >= g and g >= b and (r - b) >= 14


def _is_light_info_box(r: int, g: int, b: int) -> bool:
    return r >= 185 and g >= 175 and b >= 145 and (r - b) >= 16


def _is_teal_compass(r: int, g: int, b: int) -> bool:
    return g >= 105 and b >= 80 and (g - r) >= 16


def _is_wood_bar(r: int, g: int, b: int) -> bool:
    return 55 <= r <= 125 and 32 <= g <= 82 and 12 <= b <= 52 and (r - b) >= 22 and not _is_orange(r, g, b)


class KiAutopilot:
    """Stavovy automat Kvantovych invazi s pixelovou vymenou Artilerie (10/10 zdravi, 0 diamantu), odmenami a dalkovym klikem."""

    def __init__(self, engine: Any) -> None:
        self.engine = engine
        self._lock = getattr(engine, "_lock", None) or threading.RLock()
        self._running = True
        self.active = False
        self._nav_busy = False
        self._calib_busy = False

        if not isinstance(self.engine.config.get("ki_entry_by_world"), dict):
            self.engine.config["ki_entry_by_world"] = {}

        self.session_fights = 0
        self._in_ki_map = False
        self._screen_state = "NONE"
        self._note = "Připraveno — otevři bojový uzel v KI a stiskni F6"
        self._reward_close_x = 960
        self._reward_close_y = 701
        self._buy_actions_close_x = 1219
        self._buy_actions_close_y = 368
        self._art_clicks_in_open = 0
        self._pool_retry_count = 0
        self._disabled_streak = 0
        self._last_result_ok_at = 0.0
        self._started_at = 0.0
        self._ever_saw_ki_dialog = False
        self._last_hud_probe_at = 0.0

        self._worker = threading.Thread(target=self._ki_loop, daemon=True)
        self._hk_thread = threading.Thread(target=self._hotkey_loop, daemon=True)
        self.attach_to_engine()

    def attach_to_engine(self) -> None:
        self.engine.ki = self
        orig_snap = self.engine.get_status_snapshot
        orig_set_auto = self.engine.set_auto_toggle
        orig_man = self.engine.toggle_manual_clicker
        orig_stop = self.engine.emergency_stop
        orig_sel = self.engine.select_world
        orig_shut = self.engine.shutdown

        def _wrapped_snapshot(requested_world: str | None = None) -> dict[str, Any]:
            snap = orig_snap(requested_world=requested_world)
            snap["ki"] = self.get_status_dict(snap.get("viewWorld") or snap.get("activeWorld"))
            return snap

        def _wrapped_set_auto(
            enabled: bool | None = None,
            from_remote: bool = False,
            world: str | None = None,
            from_hotkey: bool = False,
        ) -> bool:
            if enabled is None:
                if world:
                    tgt_w = normalize_world_letter(world, self.engine.active_world)
                elif from_hotkey and hasattr(self.engine, "scheduler"):
                    tgt_w = self.engine.scheduler.detect_foreground_foe_world()
                else:
                    tgt_w = self.engine.active_world
                cur_on = (
                    self.engine.is_world_watched(tgt_w)
                    if hasattr(self.engine, "is_world_watched")
                    else bool(self.engine.auto_toggle)
                )
                will_enable = not cur_on
            else:
                will_enable = bool(enabled)
            if will_enable and self.active:
                self.set_active(False, reason="Přepnuto na CB F9")
            return orig_set_auto(
                enabled=enabled,
                from_remote=from_remote,
                world=world,
                from_hotkey=from_hotkey,
            )

        def _wrapped_manual() -> bool:
            if not self.engine.manual_toggle and self.active:
                self.set_active(False, reason="Přepnuto na Shift+F9")
            return orig_man()

        def _wrapped_stop(source: str = "Ctrl+Esc") -> None:
            if self.active:
                self.set_active(False, reason=f"Nouzový STOP ({source})", silent_beep=True)
            orig_stop(source=source)

        def _wrapped_select_world(world: str | None, focus_window: bool = True) -> str:
            ltr = normalize_world_letter(world, self.engine.active_world)
            if ltr != self.engine.active_world and self.active:
                self.set_active(False, reason="Přepnutí světa")
            return orig_sel(world, focus_window=focus_window)

        def _wrapped_shutdown() -> None:
            self.shutdown()
            orig_shut()

        self.engine.get_status_snapshot = _wrapped_snapshot
        self.engine.set_auto_toggle = _wrapped_set_auto
        self.engine.toggle_manual_clicker = _wrapped_manual
        self.engine.emergency_stop = _wrapped_stop
        self.engine.select_world = _wrapped_select_world
        self.engine.shutdown = _wrapped_shutdown

    def start(self) -> None:
        if not self._worker.is_alive():
            self._worker.start()
        if not self._hk_thread.is_alive():
            self._hk_thread.start()

    def shutdown(self) -> None:
        self._running = False
        self.active = False

    def get_world_ki_entry(self, world: str | None = None) -> tuple[int, int]:
        ltr = self.engine.resolve_world(world)
        with self.engine._lock:
            by_w = self.engine.config.get("ki_entry_by_world") or {}
            pair = by_w.get(ltr)
            if isinstance(pair, (list, tuple)) and len(pair) >= 2:
                return int(pair[0]), int(pair[1])
        cb_x, cb_y = self.engine.get_world_cb_entry(ltr)
        return min(1810, cb_x + KI_OFFSET_FROM_CB_X), max(140, min(920, cb_y + KI_OFFSET_FROM_CB_Y))

    def _set_world_ki_entry(self, world: str, lx: int, ly: int) -> None:
        ltr = normalize_world_letter(world, self.engine.active_world)
        with self.engine._lock:
            by_w = dict(self.engine.config.get("ki_entry_by_world") or {})
            by_w[ltr] = [int(lx), int(ly)]
            self.engine.config["ki_entry_by_world"] = by_w
            self.engine.save_config()

    def get_status_dict(self, world: str | None = None) -> dict[str, Any]:
        kx, ky = self.get_world_ki_entry(world)
        with self._lock:
            return {
                "supported": True,
                "active": bool(self.active),
                "inKiMap": bool(self._in_ki_map),
                "state": self._screen_state,
                "sessionFights": int(self.session_fights),
                "kiEntryX": kx,
                "kiEntryY": ky,
                "note": self._note,
            }

    def set_active(
        self,
        enabled: bool | None = None,
        world: str | None = None,
        reason: str = "",
        silent_beep: bool = False,
    ) -> bool:
        if world:
            self.engine.select_world(world, focus_window=False)
        next_val = (not self.active) if enabled is None else bool(enabled)
        w_title = get_world_spec(self.engine.active_world)["title"]

        if not next_val:
            with self._lock:
                was_on = self.active
                self.active = False
                if reason:
                    self._note = reason
                elif was_on:
                    self._note = f"KI Automat pozastaven ({w_title})"
            self.engine.ctrl.release_r()
            self.engine.sync_wake_lock()
            if was_on and not silent_beep:
                self.engine.ctrl.beep(440, 110)
            if was_on:
                self.engine.log(f"⚡ KI Automat VYPNUT ({w_title})" + (f" — {reason}" if reason else ""))
            return False

        has_watched = bool(
            hasattr(self.engine, "get_watched_worlds") and self.engine.get_watched_worlds()
        )
        if self.engine.auto_toggle or self.engine.manual_toggle or has_watched:
            if hasattr(self.engine, "disarm_all_worlds"):
                self.engine.disarm_all_worlds(notify_browser=True)
            else:
                self.engine.queue_browser_patch({"armed": False}, world=self.engine.active_world)
            self.engine.auto_toggle = False
            self.engine.manual_toggle = False
            self.engine.ctrl.release_r()

        self.engine.ctrl.wake_displays()
        self.engine.ctrl.enable_wake_lock()
        now = time.monotonic()
        with self._lock:
            self.active = True
            self._art_clicks_in_open = 0
            self._pool_retry_count = 0
            self._disabled_streak = 0
            self._last_result_ok_at = 0.0
            self._started_at = now
            self._ever_saw_ki_dialog = False
            self._note = f"⚡ KI Automat ZAPNUT ({w_title}) — kontroluji uzel a armádu..."

        hwnd, _ = self.engine.ensure_world_window_ready(self.engine.active_world, launch_if_missing=False)
        if hwnd:
            self.engine._sync_monitor_for_hwnd(hwnd)
            self.engine.ctrl.bring_to_foreground(hwnd)
        if not silent_beep:
            self.engine.ctrl.beep(780, 75)
            self.engine.ctrl.beep(1040, 95)
        self.engine.log(f"⚡ KI Automat ZAPNUT ({w_title}) — filtr Artilerie + 10/10 zdraví (F6)")
        return True

    def perform_remote_click(self, nx: float, ny: float, world: str | None = None) -> dict[str, Any]:
        """Provede vzdaleny klik z ziveho nahledu v mobilu na presny bod monitoru s FoE."""
        clean_nx = max(0.0, min(1.0, float(nx)))
        clean_ny = max(0.0, min(1.0, float(ny)))
        target_world = self.engine.resolve_world(world)
        if world:
            self.engine.select_world(target_world, focus_window=False)

        self.engine.ctrl.wake_displays()
        self.engine.ctrl.release_r()
        hwnd, _ = self.engine.ensure_world_window_ready(target_world, launch_if_missing=False)
        if hwnd and not self.engine.ctrl.is_foe_foreground(hwnd):
            self.engine.ctrl.bring_to_foreground(hwnd)
            time.sleep(0.14)

        mx, my, mw, mh = self.engine.ctrl.get_monitor_rect(hwnd)
        lx = max(2, min(mw - 3, int(round(clean_nx * mw))))
        ly = max(2, min(mh - 3, int(round(clean_ny * mh))))
        self.engine.ctrl.click_at(mx + lx, my + ly, hold_ms=22)
        w_title = get_world_spec(target_world)["title"]
        self.engine.log(f"👆 Dálkový klik ({w_title}): X={lx}, Y={ly}")
        return {"ok": True, "world": target_world, "x": lx, "y": ly}

    def _probe_ki_hud_pixels(self, mx: int, my: int) -> bool:
        """Overi horni a spodni listu mapy KI pres GDI — funguje pri plnem i zcela prazdnem teplomeru Kvantovych akci."""
        if not IS_WIN:
            return False
        u32 = ctypes.windll.user32
        gdi = ctypes.windll.gdi32
        hdc = u32.GetDC(None)
        if not hdc:
            return False
        try:
            def _px(lx: int, ly: int) -> tuple[int, int, int]:
                c = int(gdi.GetPixel(ctypes.c_void_p(hdc), int(mx + lx), int(my + ly)))
                if c < 0:
                    return (0, 0, 0)
                return (c & 0xFF, (c >> 8) & 0xFF, (c >> 16) & 0xFF)

            ko_hits = 0
            for kx in (70, 110, 150):
                rk, gk, bk = _px(kx, 955)
                if 82 <= rk <= 162 and 48 <= gk <= 118 and 10 <= bk <= 60 and (rk - bk) >= 45:
                    ko_hits += 1
            if ko_hits < 2:
                return False

            teal_bar = any(
                (r <= 34 and 18 <= g <= 125 and 8 <= b <= 95 and g > r)
                for (r, g, b) in (_px(185, 136), _px(185, 140), _px(185, 144))
            )
            if teal_bar:
                return True

            r_tr, g_tr, b_tr = _px(215, 136)
            empty_track = 10 <= r_tr <= 46 and 5 <= g_tr <= 34 and b_tr <= 24 and r_tr >= g_tr
            banner_hits = sum(
                (42 <= r <= 118 and 10 <= g <= 54 and 4 <= b <= 40 and (r - g) >= 22)
                for (r, g, b) in (_px(185, 168), _px(215, 168), _px(245, 168))
            )
            return empty_track and banner_hits >= 2
        finally:
            u32.ReleaseDC(None, ctypes.c_void_p(hdc))

    def _tap_escape_if_foe_foreground(self, hwnd: int) -> None:
        if not IS_WIN or not hwnd:
            return
        if not self.engine.ctrl.is_foe_foreground(hwnd):
            return
        u32 = ctypes.windll.user32
        u32.keybd_event(VK_ESCAPE, 0, 0, 0)
        time.sleep(0.03)
        u32.keybd_event(VK_ESCAPE, 0, KEYEVENTF_KEYUP, 0)

    def _find_buy_actions_close_btn(self) -> tuple[int, int]:
        """Detekuje okno 'Koupit Kvantove akce' na ostrem 1920x1080 monitoru (17px pasmo pro 2px predelovniky karet) a vrati modry krizek [X]."""
        sc = self.engine.scanner
        for hy in range(295, 435, 2):
            left_cr = any(_is_crimson(*sc.get_rgb(lx, hy)) for lx in (730, 750, 770))
            right_cr = any(_is_crimson(*sc.get_rgb(rx, hy)) for rx in (1140, 1158, 1175))
            if not (left_cr and right_cr):
                continue

            cy_upper = hy + 60
            cy_lower = hy + 282
            cards_ok = False
            for cy in (cy_upper, cy_lower):
                if cy >= 875:
                    continue
                c1 = sum(_is_buy_card_bg(*sc.get_rgb(x, cy)) for x in (745, 780, 815)) >= 2
                c2 = sum(_is_buy_card_bg(*sc.get_rgb(x, cy)) for x in (925, 960, 995)) >= 2
                c3 = sum(_is_buy_card_bg(*sc.get_rgb(x, cy)) for x in (1105, 1140, 1175)) >= 2
                if c1 and c2 and c3:
                    d1 = min(sc.get_rgb(dx, cy)[0] for dx in range(864, 881))
                    d2 = min(sc.get_rgb(dx, cy)[0] for dx in range(1044, 1061))
                    if d1 < 135 and d2 < 135:
                        cards_ok = True
                        break
            if not cards_ok:
                continue

            rib2 = any(
                _is_red_ribbon(*sc.get_rgb(rx, hy + dy))
                for dy in range(34, 80, 5)
                for rx in range(990, 1043, 4)
            )
            rib3 = any(
                _is_red_ribbon(*sc.get_rgb(rx, hy + dy))
                for dy in range(34, 80, 5)
                for rx in range(1170, 1223, 4)
            )
            info_y = hy + 414
            info_ok = info_y < 876 and (
                sum(_is_light_info_box(*sc.get_rgb(px, info_y)) for px in (745, 830, 960, 1090, 1175)) >= 3
            )
            compass_cards = sum(
                any(
                    _is_teal_compass(*sc.get_rgb(cx + dx, hy + dy))
                    for dy in (155, 168, 182, 195)
                    for dx in (-22, -8, 8, 22)
                )
                for cx in (780, 960, 1140)
            )
            if not (
                (rib2 and rib3)
                or (info_ok and compass_cards >= 2)
                or (rib2 and compass_cards >= 2)
                or (rib3 and compass_cards >= 2)
            ):
                continue

            hdr_ys = [
                y
                for y in range(max(230, hy - 8), min(875, hy + 28), 2)
                if any(_is_crimson(*sc.get_rgb(lx, y)) for lx in (735, 755))
                and any(_is_crimson(*sc.get_rgb(rx, y)) for rx in (1145, 1165))
            ]
            cy_hdr = int(round(sum(hdr_ys) / len(hdr_ys))) if hdr_ys else (hy + 8)

            bxs: list[int] = []
            bys: list[int] = []
            for by in range(max(230, cy_hdr - 12), min(875, cy_hdr + 14), 2):
                for bx in range(1206, 1232, 2):
                    r, g, b = sc.get_rgb(bx, by)
                    if b >= r + 8 and b >= 68:
                        bxs.append(bx)
                        bys.append(by)
            if len(bxs) >= 5:
                return (int(round(sum(bxs) / len(bxs))), int(round(sum(bys) / len(bys))))
            return (1219, cy_hdr)
        return (0, 0)

    def _exit_ki_to_city_and_stop(self, hwnd: int, mx: int, my: int, reason_msg: str, from_buy_popup: bool) -> None:
        """Bezpecne zavre okno Koupit Kvantove akce (bez nakupu), vrati se sipkou vlevo dole do mesta a vypne KI boje."""
        with self._lock:
            self._note = "⏳ Došly Kvantové akce — zavírám okno bez nákupu a vracím se do města..."
        self.engine.log("🛑 KI: Došly Kvantové akce — zavírám okno křížkem bez nákupu a odcházím do města...")

        if from_buy_popup and self._buy_actions_close_x > 0 and self._buy_actions_close_y > 0:
            self.engine._click_local(
                self._buy_actions_close_x + random.randint(-2, 2),
                self._buy_actions_close_y + random.randint(-2, 2),
                hold_ms=24,
            )
            time.sleep(0.04)
            self.engine._move_local(SAFE_PARK_X, SAFE_PARK_Y)
            time.sleep(0.48)

        for attempt in range(3):
            self.engine.scanner.refresh_snapshot()
            bx, by = self._find_buy_actions_close_btn()
            if bx <= 0 or by <= 0:
                break
            if attempt < 2:
                self.engine._click_local(bx + random.randint(-2, 2), by + random.randint(-2, 2), hold_ms=24)
                time.sleep(0.04)
                self.engine._move_local(SAFE_PARK_X, SAFE_PARK_Y)
            else:
                self._tap_escape_if_foe_foreground(hwnd)
            time.sleep(0.48)

        self.engine.scanner.refresh_snapshot()
        under_st = self._classify_ki_screen()
        if under_st == "REWARD_POPUP":
            self.engine._click_local(self._reward_close_x, self._reward_close_y, hold_ms=22)
            time.sleep(0.04)
            self.engine._move_local(SAFE_PARK_X, SAFE_PARK_Y)
            time.sleep(0.48)
        elif under_st in ("NODE_DISABLED", "NODE_READY", "ARMY_MGMT"):
            self._tap_escape_if_foe_foreground(hwnd)
            time.sleep(0.48)

        self.engine._click_local(
            KI_BACK_TO_CITY_X + random.randint(-2, 2),
            KI_BACK_TO_CITY_Y + random.randint(-2, 2),
            hold_ms=24,
        )
        time.sleep(0.04)
        self.engine._move_local(SAFE_PARK_X, SAFE_PARK_Y)

        wait_until = time.monotonic() + 3.8
        retried_click = False
        while time.monotonic() < wait_until and self._running:
            time.sleep(0.30)
            if not self._probe_ki_hud_pixels(mx, my):
                break
            if not retried_click and (wait_until - time.monotonic()) < 1.8:
                retried_click = True
                self.engine._click_local(KI_BACK_TO_CITY_X, KI_BACK_TO_CITY_Y, hold_ms=24)
                time.sleep(0.04)
                self.engine._move_local(SAFE_PARK_X, SAFE_PARK_Y)

        still_in_ki = self._probe_ki_hud_pixels(mx, my)
        with self._lock:
            self._in_ki_map = still_in_ki
            self._screen_state = "NONE"

        self.engine.ctrl.beep(600, 110)
        self.engine.ctrl.beep(420, 150)
        self.set_active(False, reason=reason_msg, silent_beep=True)

    def enter_ki_from_city(self, world: str | None = None) -> str:
        """Srovna mesto na doraz RT (mimo bocni ikony) a klikne na portal Kvantovych invazi."""
        if self._nav_busy or self.engine._cb_nav_busy:
            return "busy"
        self._nav_busy = True
        try:
            target_world = self.engine.resolve_world(world)
            if world:
                self.engine.select_world(target_world, focus_window=False)
            self.engine.ctrl.wake_displays()

            hwnd, _ = self.engine.ensure_world_window_ready(
                target_world, launch_if_missing=True, wait_city_load=True
            )
            if not hwnd:
                self.engine.log(f"Okno pro Svet {target_world} se zatim nenacetlo — zkus Vstoupit do KI za chvili znovu")
                return "launched_waiting"

            mx, my, _, _ = self.engine._sync_monitor_for_hwnd(hwnd)
            self.engine.ctrl.bring_to_foreground(hwnd)
            time.sleep(0.26)
            self.engine.ctrl.reset_browser_zoom_100(hwnd)

            if self._probe_ki_hud_pixels(mx, my):
                with self._lock:
                    self._in_ki_map = True
                    self._note = f"Mapa KI (Svět {target_world}) už je otevřená — vyber uzel a zapni F6"
                self.engine.log(f"Mapa Kvantovych invazi (Svet {target_world}) uz je otevrena")
                return "already_in_ki"

            if self.engine._is_already_in_cb("", target_world, hwnd=hwnd):
                self.engine.log(f"Svet {target_world} je aktualne v mape CB — nejprve se vrat do mesta")
                return "in_cb_map"

            ki_x, ki_y = self.get_world_ki_entry(target_world)
            self.engine.log(f"Srovnavam mesto (Svet {target_world}) na RT a oteviram portal KI ({ki_x}, {ki_y})...")
            self.engine._align_city_to_rt_for_cb(hwnd)
            self.engine._click_local(ki_x, ki_y, hold_ms=24)

            wait_until = time.monotonic() + 5.2
            while time.monotonic() < wait_until and self._running:
                time.sleep(0.25)
                if self._probe_ki_hud_pixels(mx, my):
                    with self._lock:
                        self._in_ki_map = True
                        self._note = f"Mapa KI otevřená (Svět {target_world}) — klikni na uzel a zapni F6"
                    self.engine.ctrl.beep(900, 90)
                    self.engine.log(f"Vstup do Kvantovych invazi (Svet {target_world}) uspesny — mapa KI aktivni")
                    return "entered_ki"

            with self._lock:
                self._note = f"Kliknuto na portál KI ({ki_x}, {ki_y}) — případně dolaď přes Shift+F7"
            self.engine.log(f"Kliknuto na portal KI ({ki_x}, {ki_y}) na Svete {target_world} (kalibrace: Shift+F7)")
            return "clicked_ki"
        finally:
            self._nav_busy = False

    def calibrate_ki_portal(self, world: str | None = None) -> None:
        """Jednorazova kalibrace pozice portalu KI ve meste po srovnani na RT (Shift+F7 -> Mezernik)."""
        if self._calib_busy or self.engine._cb_calib_busy:
            return
        self._calib_busy = True
        try:
            if world:
                ltr = normalize_world_letter(world, self.engine.active_world)
            elif hasattr(self.engine, "scheduler"):
                ltr = normalize_world_letter(None, self.engine.scheduler.detect_foreground_foe_world())
            else:
                ltr = self.engine.active_world
            if hasattr(self.engine, "_set_active_world_quiet"):
                self.engine._set_active_world_quiet(ltr)
            else:
                self.engine.select_world(ltr, focus_window=False)
            spec = get_world_spec(ltr)
            if self.active:
                self.set_active(False)
            if hasattr(self.engine, "is_world_watched") and self.engine.is_world_watched(ltr):
                self.engine.set_auto_toggle(False, world=ltr)
            elif self.engine.auto_toggle and not hasattr(self.engine, "is_world_watched"):
                self.engine.set_auto_toggle(False)

            hwnd, _ = self.engine.ensure_world_window_ready(ltr, launch_if_missing=False)
            if not hwnd:
                self.engine.log(f"Kalibrace KI (Shift+F7): Nejprve otevri {spec['title']} ve meste")
                self.engine.ctrl.beep(360, 140)
                return

            mx, my, _, _ = self.engine._sync_monitor_for_hwnd(hwnd)
            self.engine.ctrl.bring_to_foreground(hwnd)
            time.sleep(0.22)
            self.engine.ctrl.reset_browser_zoom_100(hwnd)
            self.engine._align_city_to_rt_for_cb(hwnd)
            cur_x, cur_y = self.get_world_ki_entry(ltr)
            self.engine._move_local(cur_x, cur_y)
            self.engine.ctrl.beep(820, 80)
            self.engine.log(f"Kalibrace KI ({spec['title']}): Najed mysi na portal KI a stiskni MEZERNIK")
            if not IS_WIN:
                return
            u32 = ctypes.windll.user32
            while u32.GetAsyncKeyState(VK_SPACE) & 0x8000:
                time.sleep(0.03)
            deadline = time.monotonic() + 25.0
            while time.monotonic() < deadline and self._running:
                if u32.GetAsyncKeyState(VK_ESCAPE) & 0x8000:
                    self.engine.ctrl.beep(360, 120)
                    self.engine.log("Kalibrace portalu KI zrusena")
                    return
                if u32.GetAsyncKeyState(VK_SPACE) & 0x8000:
                    pt = _PT()
                    u32.GetCursorPos(ctypes.byref(pt))
                    lx, ly = int(pt.x) - mx, int(pt.y) - my
                    self._set_world_ki_entry(ltr, lx, ly)
                    self.engine.ctrl.beep(880, 80)
                    self.engine.ctrl.beep(1180, 110)
                    self.engine.log(f"Pozice portalu KI ({spec['title']}) ulozena: X={lx}, Y={ly}")
                    return
                time.sleep(0.03)
            self.engine.log("Kalibrace portalu KI vyprsela (25 s bez Mezerniku)")
        finally:
            self._calib_busy = False

    def _find_reward_popup_close_btn(self) -> tuple[int, int]:
        """Rozpozna okno 'Tve odmeny' (cervena sametova opona + pergamen + tlacitko Zavrit) i pri vice radcich odmen."""
        sc = self.engine.scanner
        hit_ys: list[int] = []
        for sy in range(640, 845, 3):
            if not (_is_orange(*sc.get_rgb(912, sy)) and _is_orange(*sc.get_rgb(1008, sy))):
                continue
            if not (_is_wood_bar(*sc.get_rgb(820, sy)) and _is_wood_bar(*sc.get_rgb(1100, sy))):
                continue
            py = sy - 65
            if py < 300:
                continue
            parch_margins = sum(_is_parchment(*sc.get_rgb(px, py)) for px in (715, 760, 1160, 1205))
            if parch_margins < 3:
                continue
            left_drape = any(
                _is_red_velvet(*sc.get_rgb(cx, cy))
                for cy in (sy, sy + 12, sy + 24, min(875, sy + 32))
                for cx in (660, 682)
            )
            right_drape = any(
                _is_red_velvet(*sc.get_rgb(cx, cy))
                for cy in (sy, sy + 12, sy + 24, min(875, sy + 32))
                for cx in (1238, 1260)
            )
            if left_drape and right_drape:
                hit_ys.append(sy)

        if len(hit_ys) >= 2:
            return (960, int(round(sum(hit_ys) / len(hit_ys))))
        return (0, 0)

    def _classify_ki_screen(self) -> str:
        sc = self.engine.scanner

        bx, by = self._find_buy_actions_close_btn()
        if bx > 0 and by > 0:
            self._buy_actions_close_x, self._buy_actions_close_y = bx, by
            return "BUY_ACTIONS_POPUP"

        rx, ry = self._find_reward_popup_close_btn()
        if rx > 0 and ry > 0:
            self._reward_close_x, self._reward_close_y = rx, ry
            return "REWARD_POPUP"

        w2_rows = 0
        for sy in range(814, 833, 3):
            g_ok = sum(_is_green(*sc.get_rgb(sx, sy)) for sx in (715, 775, 840)) >= 2
            o_ok = sum(_is_orange(*sc.get_rgb(sx, sy)) for sx in (895, 960, 1025)) >= 2
            r_ok = sum(_is_red(*sc.get_rgb(sx, sy)) for sx in (1085, 1145, 1205)) >= 2
            if g_ok and o_ok and r_ok:
                w2_rows += 1
        if w2_rows >= 2:
            return "RESULT_WAVE2"

        ok_rows = 0
        for sy in range(772, 793, 3):
            g_mid = sum(_is_green(*sc.get_rgb(sx, sy)) for sx in (895, 935, 985, 1025)) >= 3
            no_ora = not _is_orange(*sc.get_rgb(1090, sy)) and not _is_orange(*sc.get_rgb(775, sy))
            no_grn = not _is_green(*sc.get_rgb(750, sy)) and not _is_green(*sc.get_rgb(1120, sy))
            if g_mid and no_ora and no_grn:
                ok_rows += 1
        if ok_rows >= 2:
            return "RESULT_OK"

        hdr_ok = any(_is_crimson(*sc.get_rgb(680, hy)) and _is_crimson(*sc.get_rgb(1220, hy)) for hy in range(295, 332, 5))
        if hdr_ok and not _is_parchment(*sc.get_rgb(960, 540)):
            arm_rows = 0
            for sy in range(775, 797, 3):
                g_left = sum(_is_green(*sc.get_rgb(sx, sy)) for sx in (825, 885, 955)) >= 2
                o_right = sum(_is_orange(*sc.get_rgb(sx, sy)) for sx in (1005, 1070, 1135)) >= 2
                if g_left and o_right:
                    arm_rows += 1
            if arm_rows >= 2:
                return "ARMY_MGMT"

        node_hdr = any(_is_crimson(*sc.get_rgb(720, hy)) and _is_crimson(*sc.get_rgb(1240, hy)) for hy in range(398, 434, 4))
        node_parch = sum(_is_parchment(*sc.get_rgb(sx, 708)) for sx in (740, 820, 1140, 1220)) >= 3
        if node_hdr and node_parch:
            boj_ora = 0
            for sy in range(706, 729, 3):
                if sum(_is_orange(*sc.get_rgb(sx, sy)) for sx in (960, 995, 1038, 1050)) >= 3:
                    boj_ora += 1
            return "NODE_READY" if boj_ora >= 2 else "NODE_DISABLED"

        return "NONE"

    def _is_artillery_tab_active(self) -> bool:
        sc = self.engine.scanner
        pts = [(x, y) for y in (560, 564, 584) for x in (884, 892, 904, 910)]
        avg_rg = sum(sc.get_rgb(x, y)[0] + sc.get_rgb(x, y)[1] for x, y in pts) / float(len(pts))
        return avg_rg >= 132.0

    def _classify_unit_slot(self, bx: int, hy: int) -> str:
        """Rozlisi 'HEALTHY' (10/10), 'DAMAGED' (1..9/10) a 'EMPTY' na 48px prouzku zdravi."""
        sc = self.engine.scanner
        has_pip1 = False
        for dy in (-1, 0, 1):
            for dx in range(1, 7):
                r, g, b = sc.get_rgb(bx + dx, hy + dy)
                if g >= 112 and (g - b) >= 34 and (g - r) >= 12:
                    has_pip1 = True
                    break
            if has_pip1:
                break
        if not has_pip1:
            return "EMPTY"

        best_g_r, best_r_g = -999, -999
        for dy in (-1, 0, 1):
            for dx in range(42, 47):
                r, g, b = sc.get_rgb(bx + dx, hy + dy)
                if g >= 112 and (g - b) >= 34:
                    best_g_r = max(best_g_r, g - r)
                if r >= 95 and (r - b) >= 38:
                    best_r_g = max(best_r_g, r - g)
        return "HEALTHY" if (best_g_r >= 15 and best_r_g < 35) else "DAMAGED"

    def _handle_army_mgmt_step(self) -> None:
        """Jeden opatrny krok ve Sprave armady: filtr Artilerie -> odebrat zranene -> doplnit 10/10 -> Auto bitva."""
        if not self._is_artillery_tab_active() and self._art_clicks_in_open < 2:
            self._art_clicks_in_open += 1
            with self._lock:
                self._note = "🎯 Správa armády: přepínám filtr na Artilerii..."
            self.engine._click_local(ARTILLERY_TAB_X, ARTILLERY_TAB_Y, hold_ms=20)
            time.sleep(0.04)
            self.engine._move_local(SAFE_PARK_X, SAFE_PARK_Y)
            time.sleep(0.24)
            return

        healthy_cnt = 0
        first_damaged_xy: tuple[int, int] | None = None
        for r_idx in range(2):
            hy = ACTIVE_ROW_BAR_YS[r_idx]
            cy = ACTIVE_ROW_CLICK_YS[r_idx]
            for c_idx in range(4):
                bx = ACTIVE_COL_STARTS[c_idx]
                st = self._classify_unit_slot(bx, hy)
                if st == "HEALTHY":
                    healthy_cnt += 1
                elif st == "DAMAGED" and first_damaged_xy is None:
                    first_damaged_xy = (bx + 23, cy)

        if first_damaged_xy is not None:
            self._pool_retry_count = 0
            with self._lock:
                self._note = f"🩹 Odebírám zraněnou jednotku ({healthy_cnt}/8 zdravých)..."
            self.engine._click_local(first_damaged_xy[0], first_damaged_xy[1], hold_ms=20)
            time.sleep(0.035)
            self.engine._move_local(SAFE_PARK_X, SAFE_PARK_Y)
            time.sleep(0.23)
            return

        if healthy_cnt < 8:
            pool_state = self._classify_unit_slot(POOL0_BAR_X, POOL0_BAR_Y)
            if pool_state != "HEALTHY":
                self._pool_retry_count += 1
                self.engine._move_local(SAFE_PARK_X, SAFE_PARK_Y)
                if self._pool_retry_count <= 2:
                    time.sleep(0.28)
                    return
                self.engine.ctrl.beep(520, 120)
                self.engine.ctrl.beep(360, 180)
                self.set_active(False, reason="🛑 Došly 100% zdravé jednotky Artilerie!", silent_beep=True)
                return

            self._pool_retry_count = 0
            with self._lock:
                self._note = f"➕ Doplňuji zdravou Artilerii ({healthy_cnt + 1}/8)..."
            self.engine._click_local(POOL0_CLICK_X + random.randint(-4, 4), POOL0_CLICK_Y + random.randint(-4, 4), hold_ms=20)
            time.sleep(0.035)
            self.engine._move_local(SAFE_PARK_X, SAFE_PARK_Y)
            time.sleep(0.23)
            return

        self._pool_retry_count = 0
        with self._lock:
            self._note = "⚔️ Armáda 8/8 zdravá (10/10) — spouštím Automatickou bitvu..."
        self.engine._click_local(random.randint(1052, 1092), random.randint(783, 789), hold_ms=22)
        time.sleep(0.38)

    def _ki_loop(self) -> None:
        while self._running:
            try:
                if self._nav_busy or self._calib_busy:
                    time.sleep(0.18)
                    continue

                now = time.monotonic()
                if not self.active:
                    if (now - self._last_hud_probe_at) >= 1.5 and not self.engine.auto_toggle:
                        self._last_hud_probe_at = now
                        hwnd, _, _ = self.engine.ctrl.find_foe_window(self.engine.active_world)
                        if hwnd and self.engine.ctrl.is_foe_foreground(hwnd):
                            mx, my, _, _ = self.engine.ctrl.get_monitor_rect(hwnd)
                            in_ki = self._probe_ki_hud_pixels(mx, my)
                            with self._lock:
                                self._in_ki_map = in_ki
                    time.sleep(0.22)
                    continue

                self.engine.ctrl.enable_wake_lock()
                hwnd, _, _ = self.engine.ctrl.find_foe_window(self.engine.active_world)
                if not hwnd:
                    time.sleep(0.35)
                    continue

                mx, my, _, _ = self.engine._sync_monitor_for_hwnd(hwnd)
                if not self.engine.ctrl.is_foe_foreground(hwnd):
                    self.engine.ctrl.wake_displays()
                    self.engine.ctrl.bring_to_foreground(hwnd)
                    time.sleep(0.22)

                self.engine.scanner.refresh_snapshot()
                st = self._classify_ki_screen()
                with self._lock:
                    self._screen_state = st
                    if st != "NONE":
                        self._in_ki_map = True
                        if st not in ("REWARD_POPUP", "BUY_ACTIONS_POPUP"):
                            self._ever_saw_ki_dialog = True

                if st != "ARMY_MGMT":
                    self._art_clicks_in_open = 0
                    self._pool_retry_count = 0
                if st != "NODE_DISABLED":
                    self._disabled_streak = 0

                if st == "BUY_ACTIONS_POPUP":
                    self._exit_ki_to_city_and_stop(
                        hwnd,
                        mx,
                        my,
                        "Došly Kvantové akce — okno zavřeno bez nákupu, návrat do města",
                        from_buy_popup=True,
                    )
                    continue

                if st == "REWARD_POPUP":
                    with self._lock:
                        rx, ry = self._reward_close_x, self._reward_close_y
                        if self._last_result_ok_at > 0 or self._ever_saw_ki_dialog:
                            self._last_result_ok_at = now
                        self._note = "🎁 Odměna v KI vybrána — zavírám okno Tvé odměny..."
                    self.engine._click_local(rx + random.randint(-18, 18), ry + random.randint(-3, 3), hold_ms=22)
                    time.sleep(0.035)
                    self.engine._move_local(SAFE_PARK_X, SAFE_PARK_Y)
                    time.sleep(0.42)
                    continue

                if st == "NODE_READY":
                    self._last_result_ok_at = 0.0
                    with self._lock:
                        self._note = f"🌀 Uzel KI: zahajuji boj #{self.session_fights + 1} (3 500 | Boj)..."
                    self.engine._click_local(random.randint(1018, 1044), random.randint(713, 720), hold_ms=22)
                    time.sleep(0.38)
                    continue

                if st == "NODE_DISABLED":
                    self._disabled_streak += 1
                    if self._disabled_streak >= 3:
                        self._exit_ki_to_city_and_stop(
                            hwnd,
                            mx,
                            my,
                            "Došly Kvantové akce (Boj neaktivní) — návrat do města",
                            from_buy_popup=False,
                        )
                    else:
                        time.sleep(0.28)
                    continue

                if st == "ARMY_MGMT":
                    self._last_result_ok_at = 0.0
                    self._handle_army_mgmt_step()
                    continue

                if st == "RESULT_WAVE2":
                    self._last_result_ok_at = 0.0
                    with self._lock:
                        self._note = "⚔️ Výsledek 1. vlny — spouštím Automatickou bitvu 2. vlny..."
                    self.engine._click_local(random.randint(942, 978), random.randint(821, 827), hold_ms=22)
                    time.sleep(0.42)
                    continue

                if st == "RESULT_OK":
                    with self._lock:
                        self.session_fights += 1
                        cnt = self.session_fights
                        self._last_result_ok_at = now
                        self._note = f"✅ Vítězství #{cnt} — potvrzuji OK..."
                    self.engine._click_local(random.randint(942, 978), random.randint(779, 786), hold_ms=22)
                    time.sleep(0.45)
                    continue

                if self.engine.scanner.find_modal_popup() == 1:
                    mcx = int(self.engine.scanner.modal_click_x)
                    mcy = int(self.engine.scanner.modal_click_y)
                    side_shop_btns = (
                        235 <= mcy <= 870
                        and 740 <= mcx <= 1180
                        and any(_is_orange(*self.engine.scanner.get_rgb(mcx - 180, mcy + dy)) for dy in (-6, -2, 0, 2, 6))
                        and any(_is_orange(*self.engine.scanner.get_rgb(mcx + 180, mcy + dy)) for dy in (-6, -2, 0, 2, 6))
                    )
                    if side_shop_btns:
                        self._buy_actions_close_x = 1219
                        self._buy_actions_close_y = max(300, mcy - 370)
                        self._exit_ki_to_city_and_stop(
                            hwnd,
                            mx,
                            my,
                            "Došly Kvantové akce — blokován nákup, návrat do města",
                            from_buy_popup=True,
                        )
                        continue
                    self.engine._click_local(mcx, mcy, hold_ms=20)
                    time.sleep(0.35)
                    continue

                if self._last_result_ok_at > 0 and (now - self._last_result_ok_at) >= 3.2:
                    if self._probe_ki_hud_pixels(mx, my):
                        self.engine.ctrl.beep(880, 90)
                        self.engine.ctrl.beep(1160, 120)
                        self.set_active(
                            False,
                            reason=f"✅ Uzel KI dokončen (vybojováno {self.session_fights} bojů)",
                            silent_beep=True,
                        )
                        continue

                if not self._ever_saw_ki_dialog:
                    if (now - self._started_at) >= 22.0:
                        self.set_active(False, reason="Nebyl otevřen žádný bojový uzel KI (22 s)")
                    else:
                        rem = max(1, int(round(22.0 - (now - self._started_at))))
                        with self._lock:
                            self._note = f"⏳ Čekám na otevření bojového uzlu KI ({rem} s)..."
                time.sleep(0.24)
            except Exception as exc:
                self.engine.log(f"Chyba KI smycky: {exc}")
                time.sleep(0.35)

    def _hotkey_loop(self) -> None:
        if not IS_WIN:
            return
        u32 = ctypes.windll.user32
        reg_f6 = bool(u32.RegisterHotKey(None, HK_ID_F6, MOD_NOREPEAT, VK_F6))
        reg_sf7 = bool(u32.RegisterHotKey(None, HK_ID_SHIFT_F7, MOD_SHIFT | MOD_NOREPEAT, VK_F7))
        msg = wintypes.MSG()
        prev_f6, prev_sf7 = False, False
        try:
            while self._running:
                while u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                    if msg.message == WM_HOTKEY:
                        hid = int(msg.wParam)
                        if hid == HK_ID_F6:
                            fg_w = (
                                self.engine.scheduler.detect_foreground_foe_world()
                                if (not self.active and hasattr(self.engine, "scheduler"))
                                else None
                            )
                            self.set_active(None, world=fg_w)
                        elif hid == HK_ID_SHIFT_F7:
                            threading.Thread(target=self.calibrate_ki_portal, daemon=True).start()

                if not reg_f6:
                    f6_down = bool(u32.GetAsyncKeyState(VK_F6) & 0x8000)
                    if f6_down and not prev_f6:
                        fg_w = (
                            self.engine.scheduler.detect_foreground_foe_world()
                            if (not self.active and hasattr(self.engine, "scheduler"))
                            else None
                        )
                        self.set_active(None, world=fg_w)
                    prev_f6 = f6_down
                if not reg_sf7:
                    sf7_down = bool(u32.GetAsyncKeyState(VK_SHIFT) & 0x8000) and bool(u32.GetAsyncKeyState(VK_F7) & 0x8000)
                    if sf7_down and not prev_sf7:
                        threading.Thread(target=self.calibrate_ki_portal, daemon=True).start()
                    prev_sf7 = sf7_down
                time.sleep(0.04)
        finally:
            if reg_f6:
                u32.UnregisterHotKey(None, HK_ID_F6)
            if reg_sf7:
                u32.UnregisterHotKey(None, HK_ID_SHIFT_F7)
