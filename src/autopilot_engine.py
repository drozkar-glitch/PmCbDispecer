# STAVITEL_WIN_APP: PmCbDispecer
"""Hlavni autopilot engine, soubezne hlidani vybranych svetu FoE (priorita H), WoL, F7 kalibrace a zkratky."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import json
import os
import random
import re
import threading
import time
from typing import Any

from src.autopilot_actions import (
    AutopilotActionsMixin,
    DEFAULT_CB_ENTRY_X,
    DEFAULT_CB_ENTRY_Y,
    FIGHT_X1,
    FIGHT_X2,
    FIGHT_Y1,
    FIGHT_Y2,
)
from src.app_updater import get_current_version_info
from src.browser_watchdog import get_system_idle_seconds
from src.cb_season_calendar import (
    format_day_key_short_cz,
    get_current_cb_round_info,
    is_cb_off_season_break,
)
from src.multiworld_scheduler import MultiWorldScheduler
from src.win32_input import IS_WIN, Win32Controller
from src.win32_pixels import ScreenScanner
from src.worlds_meta import (
    FOE_WORLDS,
    detect_world_from_payload,
    detect_world_from_url,
    get_world_spec,
    get_world_url,
    normalize_world_letter,
    probe_wol_network_info,
)

MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT, WM_HOTKEY = 0x0002, 0x0004, 0x4000, 0x0312
VK_ESCAPE, VK_SPACE, VK_CONTROL, VK_SHIFT = 0x1B, 0x20, 0x11, 0x10
VK_F7, VK_F8, VK_F9 = 0x76, 0x77, 0x78
HK_ID_F9, HK_ID_SHIFT_F9, HK_ID_F8, HK_ID_CTRL_ESC, HK_ID_F7 = 101, 102, 103, 104, 105

OPEN_RE = re.compile(r"^OPEN:(\d+):([A-Z0-9_]+):(-?\d+):(-?\d+)$")
PREP_RE = re.compile(r"^PREP:(\d+):([A-Z0-9_]+):(-?\d+):(-?\d+)$")
BUILD_RE = re.compile(r"^BUILD:(\d+):([A-Z0-9_]+):(-?\d+):(-?\d+):(\d+)$")
SIGNAL_RE = re.compile(r"^SIGNAL:(MARK|UNMARK|HOLD_STOP|UNSTOP):(\d+):([A-Z0-9_]+):(-?\d+):(-?\d+)$")

CITY_IDLE_PEEK_INTERVAL_SEC = 20 * 60.0
CITY_IDLE_USER_MIN_SEC = 20.0
PRE_SWITCH_WARNING_SEC = 5.0
PRE_FIGHT_WARN_LEAD_SEC = 65.0


class _CURSOR_PT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int32), ("y", ctypes.c_int32)]


def get_config_path() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    cfg_dir = os.path.join(base, "PmCbDispecer")
    os.makedirs(cfg_dir, exist_ok=True)
    return os.path.join(cfg_dir, "config.json")


class AutopilotEngine(AutopilotActionsMixin):
    """Spojuje Win32 klikac bez Esc, vice-svetovy planovac (priorita H), telemetrii A-H a WoL/S3 spanek."""

    def __init__(self) -> None:
        self.ctrl = Win32Controller()
        self.scanner = ScreenScanner()
        self._lock = threading.RLock()
        self._running = True
        self.config = self._load_config()

        init_world = str(self.config.get("active_world") or "").strip()
        if not init_world:
            init_world = detect_world_from_url(str(self.config.get("default_foe_url") or "")) or "H"
        self.active_world = normalize_world_letter(init_world, "H")

        self.auto_toggle = False
        self.manual_toggle = False
        self.was_in_fight = False
        self.manual_dialog_latched = False
        self._cb_nav_busy = False
        self._cb_calib_busy = False
        self.last_helper_cmd = ""
        self.last_open_sig, self.last_open_attempt_at = "", 0.0
        self.last_build_sig, self.last_build_attempt_at = "", 0.0
        self.last_signal_sig, self.last_signal_attempt_at = "", 0.0
        self.last_chat_sig, self.last_chat_attempt_at = "", 0.0
        self.last_handled_next = ""
        self.last_manual_click_at, self.last_auto_action_at = 0.0, 0.0

        self.prepped_stop, self.prepped_sig, self.prepped_at = "", "", 0.0
        self.known_camera_stop, self.known_camera_at = "", 0.0
        self.map_zoomed_out, self.last_zoom_out_at = False, 0.0
        self.fight_tick_counter = 0
        self.blocked_ignore_id, self.blocked_ignore_until = -1, 0.0
        self.blocked_build_id, self.blocked_build_until = -1, 0.0

        self.woke_from_background = False
        self.last_wake_attempt_at = 0.0
        self.engine_note = "Pripraveno — zapni hlidani v otevrenem CB (F9 nebo tlacitko v panelu)"
        self.last_cmd_seen = "IDLE"

        self.telemetry: dict[str, Any] = {}
        self.telemetry_at = 0.0
        self._worlds_telemetry: dict[str, dict[str, Any]] = {}
        self._worlds_telemetry_at: dict[str, float] = {}
        self._last_raw_fights_by_tab: dict[str, int] = {}
        self._world_gg_tab: dict[str, tuple[str, float]] = {}
        self._world_armed_at: dict[str, tuple[float, bool]] = {}
        self._world_left_cb_at: dict[str, float] = {}
        self._world_city_since: dict[str, float] = {}
        self._world_peek_snooze_until: dict[str, float] = {}
        self._warned_prefight_epoch: dict[str, float] = {}
        self._last_triple_beep_at: float = 0.0
        self._world_auto_enter_at: dict[str, float] = {}
        self._world_auto_enter_fails: dict[str, int] = {}
        self._pending_browser_patch: dict[str, Any] = {}
        self._pending_patches_by_world: dict[str, dict[str, Any]] = {}
        self._profile_synced_tabs: dict[str, str] = {}
        self._ally_synced_tabs: dict[str, str] = {}
        self._wol_info: dict[str, Any] = {
            "mac": str(self.config.get("wol_mac") or ""),
            "ip": "",
            "port": 9,
            "adapter": "",
            "isWifi": True,
            "wakeArmed": False,
            "note": "Nacitam stav sitove karty pro Wake-on-LAN...",
        }
        self._logs: list[str] = []
        self.scheduler = MultiWorldScheduler(self)

        self._worker_thread = threading.Thread(target=self._autopilot_loop, daemon=True)
        self._hotkey_thread = threading.Thread(target=self._hotkey_loop, daemon=True)

    def _load_config(self) -> dict[str, Any]:
        defaults: dict[str, Any] = {
            "port": 17580,
            "active_world": "H",
            "default_foe_url": "https://cz8.forgeofempires.com/game/index",
            "auto_wake_browser": True,
            "auto_minimize_after_fight": False,
            "theme_mode": "auto",
            "cb_entry_x": DEFAULT_CB_ENTRY_X,
            "cb_entry_y": DEFAULT_CB_ENTRY_Y,
            "cb_entry_by_world": {},
            "wol_mac": "",
        }
        path = get_config_path()
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8") as f:
                    loaded = json.load(f)
                if isinstance(loaded, dict):
                    defaults.update(loaded)
            except Exception:
                pass
        if not isinstance(defaults.get("cb_entry_by_world"), dict):
            defaults["cb_entry_by_world"] = {}
        defaults.pop("daily_fights_by_world", None)
        defaults.pop("daily_fights_day", None)
        if not isinstance(defaults.get("daily_fights_v2_by_world"), dict):
            defaults["daily_fights_v2_by_world"] = {}
        if not isinstance(defaults.get("season_fights_by_world"), dict):
            defaults["season_fights_by_world"] = {}
        if not isinstance(defaults.get("season_fights_day_by_world"), dict):
            defaults["season_fights_day_by_world"] = {}
        if not isinstance(defaults.get("day_start_season_by_world"), dict):
            defaults["day_start_season_by_world"] = {}
        if not isinstance(defaults.get("manual_fights_stamp_by_world"), dict):
            defaults["manual_fights_stamp_by_world"] = {}
        if not isinstance(defaults.get("world_cb_profiles"), dict):
            defaults["world_cb_profiles"] = {}
        if not isinstance(defaults.get("cb_allies_by_world"), dict):
            defaults["cb_allies_by_world"] = {}
        if not isinstance(defaults.get("world_priority_order"), list):
            defaults["world_priority_order"] = ["H", "A", "B", "C", "D", "E", "F", "G"]
        return defaults

    def save_config(self) -> None:
        try:
            with open(get_config_path(), "w", encoding="utf-8") as f:
                json.dump(self.config, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    def log(self, msg: str) -> None:
        stamp = time.strftime("%H:%M:%S")
        with self._lock:
            self.engine_note = msg
            self._logs.append(f"[{stamp}] {msg}")
            if len(self._logs) > 80:
                self._logs = self._logs[-80:]
            self._append_log_file(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] {msg}")

    def _append_log_file(self, line: str) -> None:
        """Zapise radek logu do %LOCALAPPDATA%\\PmCbDispecer\\dispecer.log (rotace po 1 MB do dispecer.log.1)."""
        try:
            path = os.path.join(os.path.dirname(get_config_path()), "dispecer.log")
            if os.path.isfile(path) and os.path.getsize(path) > 1_000_000:
                old = path + ".1"
                if os.path.isfile(old):
                    os.remove(old)
                os.replace(path, old)
            with open(path, "a", encoding="utf-8") as f:
                f.write(line + "\n")
        except Exception:
            pass

    def start(self) -> None:
        self._worker_thread.start()
        self._hotkey_thread.start()
        self.refresh_wol_info_async()
        self.log("Server i zkratky aktivni (F9 zapne/vypne aktualni svet • priorita H • Ctrl+Esc STOP)")

    def shutdown(self) -> None:
        self._running = False
        self.scheduler.disarm_all(notify_browser=False)
        self.auto_toggle = False
        self.manual_toggle = False
        self.ctrl.release_r()
        self.ctrl.disable_wake_lock()
        self.scanner.cleanup()

    def refresh_wol_info_async(self, preferred_ip: str = "") -> None:
        def _job() -> None:
            info = probe_wol_network_info(preferred_ip=preferred_ip, saved_mac=str(self.config.get("wol_mac") or ""))
            with self._lock:
                self._wol_info = info
                if info.get("mac") and self.config.get("wol_mac") != info["mac"]:
                    self.config["wol_mac"] = info["mac"]
                    self.save_config()

        threading.Thread(target=_job, daemon=True).start()

    def resolve_world(self, world: str | None = None) -> str:
        with self._lock:
            return normalize_world_letter(world, self.active_world) if world else self.active_world

    def is_world_watched(self, world: str | None = None) -> bool:
        return self.scheduler.is_world_watched(world)

    def get_watched_worlds(self) -> list[str]:
        return self.scheduler.ordered_watched()

    def disarm_all_worlds(self, notify_browser: bool = True) -> None:
        self.scheduler.disarm_all(notify_browser=notify_browser)

    def get_world_foe_url(self, world: str | None = None) -> str:
        return get_world_url(self.resolve_world(world))

    def get_world_cb_entry(self, world: str | None = None) -> tuple[int, int]:
        ltr = self.resolve_world(world)
        with self._lock:
            by_w = self.config.get("cb_entry_by_world") or {}
            pair = by_w.get(ltr)
            if isinstance(pair, (list, tuple)) and len(pair) >= 2:
                return int(pair[0]), int(pair[1])
            return int(self.config.get("cb_entry_x") or DEFAULT_CB_ENTRY_X), int(self.config.get("cb_entry_y") or DEFAULT_CB_ENTRY_Y)

    def _set_world_cb_entry(self, world: str, lx: int, ly: int) -> None:
        ltr = normalize_world_letter(world, self.active_world)
        with self._lock:
            by_w = dict(self.config.get("cb_entry_by_world") or {})
            by_w[ltr] = [int(lx), int(ly)]
            self.config["cb_entry_by_world"] = by_w
            self.config["cb_entry_x"] = int(lx)
            self.config["cb_entry_y"] = int(ly)
            self.save_config()

    def _get_world_tel_pair(self, world: str | None = None) -> tuple[dict[str, Any], float]:
        with self._lock:
            ltr = self.resolve_world(world)
            if ltr in self._worlds_telemetry:
                return dict(self._worlds_telemetry[ltr]), float(self._worlds_telemetry_at.get(ltr, 0.0))
            if ltr == self.active_world:
                return dict(self.telemetry), float(self.telemetry_at)
            return {}, 0.0

    def _set_active_world_quiet(self, world: str | None) -> str:
        """Nastavi aktivni svet v pameti/konfiguraci BEZ vypnuti soubezne hlidanych F9 svetu."""
        with self._lock:
            ltr = normalize_world_letter(world, self.active_world)
            changed = ltr != self.active_world
            self.active_world = ltr
            self.telemetry = dict(self._worlds_telemetry.get(ltr) or {})
            self.telemetry_at = float(self._worlds_telemetry_at.get(ltr) or 0.0)
            self.last_cmd_seen = str(self.telemetry.get("cmd") or "IDLE")
            if changed:
                self.config["active_world"] = ltr
                self.config["default_foe_url"] = get_world_url(ltr)
                cx, cy = self.get_world_cb_entry(ltr)
                self.config["cb_entry_x"], self.config["cb_entry_y"] = cx, cy
                self.save_config()
        return ltr

    def select_world(self, world: str | None, focus_window: bool = True) -> str:
        """Prepne zobrazeny/aktivni svet, aniz by shodil F9 hlidani na ostatnich zapnutych svetech."""
        ltr = normalize_world_letter(world, self.active_world)
        spec = get_world_spec(ltr)
        with self._lock:
            prev_world = self.active_world
            changed = ltr != prev_world
            if changed and self.manual_toggle:
                self.manual_toggle = False
                self.ctrl.release_r()
                self.sync_wake_lock()
            exec_running = bool(self.auto_toggle and self.scheduler.exec_world)

        if focus_window:
            self.scheduler.note_manual_world_select(14.0)
        elif not exec_running:
            self.scheduler.note_manual_world_select(5.0)

        if not exec_running or focus_window:
            self._set_active_world_quiet(ltr)

        if changed and (focus_window or not exec_running):
            if focus_window and ltr != self.scheduler.exec_world:
                self.ctrl.release_r()
                self.was_in_fight = False
                self.manual_dialog_latched = False
                self.last_open_sig, self.last_build_sig, self.last_signal_sig = "", "", ""
                self.invalidate_camera_state()
            watched = self.get_watched_worlds()
            w_note = f" (F9 hlídá: {', '.join(watched)})" if watched else ""
            self.log(f"Zvolen {spec['title']} ({spec['czCode']}){w_note}")

        if focus_window:
            hwnd, _, _ = self.ctrl.find_foe_window(ltr)
            if hwnd:
                self.ctrl.wake_displays()
                self._sync_monitor_for_hwnd(hwnd)
                self.ctrl.bring_to_foreground(hwnd)
            else:
                _, tel_at = self._get_world_tel_pair(ltr)
                if (time.time() - tel_at) < 8.5:
                    threading.Thread(target=self.ensure_world_window_ready, args=(ltr, False, False), daemon=True).start()
        return ltr

    def ensure_world_window_ready(
        self,
        world: str | None = None,
        launch_if_missing: bool = False,
        wait_city_load: bool = False,
        custom_url: str | None = None,
    ) -> tuple[int, bool]:
        """Najde okno [W:X], pripadne prepne zalozku pres Ctrl+Tab nebo spusti nove okno pro dany svet."""
        ltr = self.resolve_world(world)
        spec = get_world_spec(ltr)

        hwnd, _, _ = self.ctrl.find_foe_window(ltr)
        if hwnd:
            self.ctrl.wake_displays()
            self._sync_monitor_for_hwnd(hwnd)
            self.ctrl.bring_to_foreground(hwnd)
            return hwnd, False

        _, tel_at = self._get_world_tel_pair(ltr)
        if (time.time() - tel_at) < 8.5:
            self.ctrl.wake_displays()
            tab_h, _, _ = self.ctrl.switch_chrome_tab_to_world(ltr)
            if tab_h:
                self._sync_monitor_for_hwnd(tab_h)
                self.ctrl.bring_to_foreground(tab_h)
                self.log(f"Prepnuta zalozka Chrome na {spec['title']} ({spec['czCode']})")
                return tab_h, False

        if not launch_if_missing:
            return 0, False

        self.ctrl.wake_displays()
        existing_hwnds = {w["hwnd"] for w in self.ctrl.list_foe_windows()}
        launch_epoch = time.time()
        target_url = (custom_url or "").strip() or get_world_url(ltr)
        self.ctrl.launch_browser_foe(target_url, new_window=True)
        self.log(f"Spoustim {spec['title']} ({spec['czCode']}) v novem maximalizovanem okne Chrome...")

        new_hwnd, bridge_ready, maximized_early, first_seen_at = 0, False, False, 0.0
        deadline = time.monotonic() + 28.0
        while time.monotonic() < deadline and self._running:
            time.sleep(0.45)
            for w in self.ctrl.list_foe_windows():
                if w["world"] == ltr or (w["hwnd"] not in existing_hwnds and w["world"] in ("", ltr)):
                    new_hwnd = int(w["hwnd"])
                    self.ctrl.world_hwnds[ltr] = new_hwnd
                    if first_seen_at <= 0.0:
                        first_seen_at = time.monotonic()
                    break
            if new_hwnd and not maximized_early:
                self.ctrl.ensure_maximized(new_hwnd)
                maximized_early = True
            if self._get_world_tel_pair(ltr)[1] >= launch_epoch:
                bridge_ready = True
                if new_hwnd:
                    break
            if new_hwnd and not wait_city_load:
                break
            if new_hwnd and first_seen_at > 0.0 and (time.monotonic() - first_seen_at) >= 13.0:
                break

        if not new_hwnd:
            new_hwnd, _, _ = self.ctrl.find_foe_window(ltr)
        if new_hwnd:
            self._sync_monitor_for_hwnd(new_hwnd)
            self.ctrl.bring_to_foreground(new_hwnd)
            if wait_city_load and self._running:
                settle_s = 7.5 if bridge_ready else 5.5
                self.log(f"Cekam na dokresleni mesta ({spec['title']})...")
                end_settle = time.monotonic() + settle_s
                while time.monotonic() < end_settle and self._running:
                    time.sleep(0.35)
                self.ctrl.bring_to_foreground(new_hwnd)
        return new_hwnd, True

    def open_world_window(self, world: str | None = None, url: str | None = None, new_window: bool = True) -> str:
        ltr = self.select_world(world, focus_window=False)
        spec = get_world_spec(ltr)
        self.ctrl.wake_displays()
        target_url = (url or "").strip() or get_world_url(ltr)
        if not new_window:
            hwnd, launched = self.ensure_world_window_ready(ltr, launch_if_missing=True, wait_city_load=False, custom_url=target_url)
            if hwnd and not launched:
                self.log(f"Okno {spec['title']} ({spec['czCode']}) vytazeno do popredi")
                return "woken"
            return "launched"
        self.ctrl.launch_browser_foe(target_url, new_window=True)
        self.log(f"Oteviram {spec['title']} ({spec['czCode']}) v novem okne Chrome")
        return "launched"

    @staticmethod
    def _day_key_diff_days(older_day: str, newer_day: str) -> int:
        try:
            import datetime as _dt

            d1 = _dt.date.fromisoformat(str(older_day or "").strip())
            d2 = _dt.date.fromisoformat(str(newer_day or "").strip())
            return (d2 - d1).days
        except Exception:
            return 999

    def _get_world_cb_round_stats_snapshot_locked(
        self, w_ltr: str, round_info: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Sestavi prehled boju a postavenych oblehu za aktualni 11denni kolo CB (vcetne rozpisu po dnech)."""
        r_info = round_info or get_current_cb_round_info()
        cur_round_key = str(r_info["roundKey"])
        today = str(r_info["todayKey"])
        round_lbl = str(r_info["labelCz"])
        all_rs = self.config.get("cb_round_stats_by_world")
        w_rs = (all_rs.get(w_ltr) if isinstance(all_rs, dict) else None) or {}
        if not isinstance(w_rs, dict) or str(w_rs.get("roundKey") or "") != cur_round_key:
            daily_today = 0
            if str(self.config.get("daily_fights_v2_day") or "") == today:
                daily_today = max(0, int((self.config.get("daily_fights_v2_by_world") or {}).get(w_ltr) or 0))
            days_list = [
                {
                    "dayKey": today,
                    "label": format_day_key_short_cz(today),
                    "isToday": True,
                    "fights": daily_today,
                    "camps": 0,
                }
            ]
            return {
                "roundKey": cur_round_key,
                "roundLabel": round_lbl,
                "totalFights": daily_today,
                "totalCamps": 0,
                "todayFights": daily_today,
                "todayCamps": 0,
                "fromServer": False,
                "playerRank": None,
                "days": days_list,
            }

        raw_days = w_rs.get("days") if isinstance(w_rs.get("days"), dict) else {}
        clean_days: dict[str, dict[str, int]] = {}
        for dk, dv in raw_days.items():
            if not isinstance(dk, str) or dk < cur_round_key or not isinstance(dv, dict):
                continue
            clean_days[dk] = {
                "fights": max(0, int(dv.get("fights") or 0)),
                "camps": max(0, int(dv.get("camps") or 0)),
            }
        if today >= cur_round_key and today not in clean_days:
            clean_days[today] = {"fights": 0, "camps": 0}

        sum_fights = sum(v["fights"] for v in clean_days.values())
        sum_camps = sum(v["camps"] for v in clean_days.values())
        srv_sf = w_rs.get("serverSeasonFights")
        has_srv = isinstance(srv_sf, (int, float)) and int(srv_sf) >= 0
        total_fights = max(int(srv_sf), sum_fights) if has_srv else sum_fights
        today_entry = clean_days.get(today) or {"fights": 0, "camps": 0}
        rank_val = w_rs.get("playerRank")
        clean_rank = int(rank_val) if isinstance(rank_val, (int, float)) and int(rank_val) > 0 else None

        days_out = [
            {
                "dayKey": dk,
                "label": format_day_key_short_cz(dk),
                "isToday": dk == today,
                "fights": clean_days[dk]["fights"],
                "camps": clean_days[dk]["camps"],
            }
            for dk in sorted(clean_days.keys(), reverse=True)
            if clean_days[dk]["fights"] > 0 or clean_days[dk]["camps"] > 0 or dk == today
        ]
        return {
            "roundKey": cur_round_key,
            "roundLabel": round_lbl,
            "totalFights": total_fights,
            "totalCamps": sum_camps,
            "todayFights": today_entry["fights"],
            "todayCamps": today_entry["camps"],
            "fromServer": has_srv,
            "playerRank": clean_rank,
            "days": days_out,
        }

    def _reconcile_world_fights_locked(self, w_ltr: str, enriched: dict[str, Any]) -> dict[str, Any]:
        """Udrzuje denni i celokolovou statistiku boju a oblehu s automatickym vynulovanim pri startu noveho kola CB."""
        round_info = get_current_cb_round_info()
        cur_round_key = str(round_info["roundKey"])
        today = str(round_info["todayKey"])
        dirty = False
        if "daily_fights_by_world" in self.config or "daily_fights_day" in self.config:
            self.config.pop("daily_fights_by_world", None)
            self.config.pop("daily_fights_day", None)
            dirty = True

        # Pri prechodu na nove 11denni kolo CB (napr. Ct 31.12. 08:00) okamzite zahodime stare sezonni soucty z minuleho kola!
        prev_round_cfg = str(self.config.get("season_fights_round_key") or "").strip()
        if prev_round_cfg != cur_round_key:
            self.config["season_fights_round_key"] = cur_round_key
            self.config["season_fights_by_world"] = {}
            self.config["season_fights_day_by_world"] = {}
            self.config["day_start_season_by_world"] = {}
            dirty = True

        season_map = dict(self.config.get("season_fights_by_world") or {})
        season_day_map = dict(self.config.get("season_fights_day_by_world") or {})
        prev_cfg_day = str(self.config.get("daily_fights_v2_day") or "").strip()

        if prev_cfg_day != today:
            new_day_start: dict[str, int] = {}
            if today > cur_round_key and self._day_key_diff_days(prev_cfg_day, today) == 1:
                for sw, sf_val in season_map.items():
                    if not season_day_map or season_day_map.get(sw) == prev_cfg_day:
                        try:
                            new_day_start[sw] = max(0, int(sf_val))
                        except Exception:
                            pass
            self.config["daily_fights_v2_day"] = today
            self.config["daily_fights_v2_by_world"] = {}
            self.config["day_start_season_by_world"] = new_day_start
            self._last_raw_fights_by_tab.clear()
            dirty = True

        daily_map = dict(self.config.get("daily_fights_v2_by_world") or {})
        day_start_map = dict(self.config.get("day_start_season_by_world") or {})
        manual_stamp_map = dict(self.config.get("manual_fights_stamp_by_world") or {})

        raw_session = max(0, int(enriched.get("sessionFights") or 0))
        stored_daily = max(0, int(daily_map.get(w_ltr) or 0))
        tab_id = str(enriched.get("tabId") or "").strip()
        tab_key = f"{w_ltr}:{tab_id or 'legacy'}"
        fights_persisted = bool(enriched.get("fightsPersisted"))
        payload_day = str(enriched.get("fightsDayKey") or "").strip()
        payload_round_key = str(enriched.get("statsRoundKey") or "").strip()
        prev_tab_raw = self._last_raw_fights_by_tab.get(tab_key)
        is_stale_day_pkt = bool(payload_day and payload_day != today)

        manual_stamp = max(0, int(enriched.get("manualFightsStamp") or 0))
        stored_manual_stamp = max(0, int(manual_stamp_map.get(w_ltr) or 0))
        is_new_manual_override = (not is_stale_day_pkt) and (manual_stamp > stored_manual_stamp)

        delta = 0
        if is_stale_day_pkt:
            new_daily = stored_daily
        elif is_new_manual_override:
            new_daily = raw_session
            manual_stamp_map[w_ltr] = manual_stamp
            self.config["manual_fights_stamp_by_world"] = manual_stamp_map
            self._last_raw_fights_by_tab[tab_key] = raw_session
            dirty = True
        elif fights_persisted:
            if raw_session >= stored_daily:
                delta = max(0, raw_session - stored_daily) if (prev_tab_raw is not None and (raw_session - prev_tab_raw) <= 5) else 0
                new_daily = raw_session
            elif prev_tab_raw is not None and 0 < (raw_session - prev_tab_raw) <= 5:
                delta = raw_session - prev_tab_raw
                new_daily = stored_daily + delta
            else:
                new_daily = stored_daily
            self._last_raw_fights_by_tab[tab_key] = raw_session
        else:
            if prev_tab_raw is None:
                new_daily = max(stored_daily, raw_session) if (stored_daily == 0 and raw_session <= 3) else stored_daily
            elif 0 < (raw_session - prev_tab_raw) <= 5:
                delta = raw_session - prev_tab_raw
                new_daily = stored_daily + delta
            elif prev_tab_raw > 0 and raw_session == 1:
                delta = 1
                new_daily = stored_daily + 1
            else:
                new_daily = stored_daily
            self._last_raw_fights_by_tab[tab_key] = raw_session

        # Prijmeme seasonFights z prohlizece jen pokud uz patri do aktualniho kola CB (ne 53894 z minuleho kola!)
        raw_season = enriched.get("seasonFights")
        browser_round_valid = (payload_round_key == cur_round_key) or (
            not payload_round_key
            and isinstance(raw_season, (int, float))
            and not (today == cur_round_key and int(raw_season) > (max(new_daily, raw_session) + 500))
        )
        if not browser_round_valid:
            raw_season = None

        clean_sf: int | None = None
        if isinstance(raw_season, (int, float)) and int(raw_season) >= 0:
            clean_sf = int(raw_season)
            if season_map.get(w_ltr) != clean_sf or season_day_map.get(w_ltr) != today:
                season_map[w_ltr] = clean_sf
                season_day_map[w_ltr] = today
                self.config["season_fights_by_world"] = season_map
                self.config["season_fights_day_by_world"] = season_day_map
                dirty = True
        elif w_ltr in season_map:
            upd_sf = max(0, int(season_map[w_ltr])) + max(0, delta)
            clean_sf = upd_sf
            if upd_sf != season_map[w_ltr] or (delta > 0 and season_day_map.get(w_ltr) != today):
                season_map[w_ltr] = upd_sf
                if delta > 0:
                    season_day_map[w_ltr] = today
                    self.config["season_fights_day_by_world"] = season_day_map
                self.config["season_fights_by_world"] = season_map
                dirty = True

        raw_payload_ds = enriched.get("dayStartSeasonFights") if browser_round_valid else None
        payload_ds: int | None = int(raw_payload_ds) if (isinstance(raw_payload_ds, (int, float)) and int(raw_payload_ds) >= 0) else None

        if not is_stale_day_pkt:
            if today == cur_round_key:
                # 1. den noveho kola CB (startovni ctvrtek): na startu v 08:00 je pocet boju v kole vzdy 0
                if day_start_map.get(w_ltr) != 0:
                    day_start_map[w_ltr] = 0
                    self.config["day_start_season_by_world"] = day_start_map
                    dirty = True
            elif is_new_manual_override and clean_sf is not None:
                if clean_sf < new_daily:
                    clean_sf = new_daily
                    season_map[w_ltr] = clean_sf
                    self.config["season_fights_by_world"] = season_map
                day_start_map[w_ltr] = clean_sf - new_daily
                self.config["day_start_season_by_world"] = day_start_map
                dirty = True
            elif w_ltr not in day_start_map:
                if payload_ds is not None and (clean_sf is None or payload_ds <= clean_sf):
                    day_start_map[w_ltr] = payload_ds
                    self.config["day_start_season_by_world"] = day_start_map
                    dirty = True
                elif clean_sf is not None and clean_sf >= new_daily:
                    day_start_map[w_ltr] = clean_sf - new_daily
                    self.config["day_start_season_by_world"] = day_start_map
                    dirty = True

            day_start = day_start_map.get(w_ltr)
            if clean_sf is not None and day_start is not None:
                if clean_sf < day_start:
                    day_start = max(0, clean_sf - new_daily)
                    day_start_map[w_ltr] = day_start
                    self.config["day_start_season_by_world"] = day_start_map
                    dirty = True
                else:
                    from_season = clean_sf - int(day_start)
                    if from_season > new_daily:
                        new_daily = from_season

        if clean_sf is not None and new_daily > clean_sf:
            new_daily = raw_session if (fights_persisted and raw_session <= clean_sf) else clean_sf

        if new_daily != stored_daily:
            daily_map[w_ltr] = new_daily
            self.config["daily_fights_v2_by_world"] = daily_map
            dirty = True

        # --- Denni a celokolova statistika boju + postavenych oblehu (cb_round_stats_by_world) ---
        all_rs = dict(self.config.get("cb_round_stats_by_world") or {})
        raw_w_rs = all_rs.get(w_ltr)
        if not isinstance(raw_w_rs, dict) or str(raw_w_rs.get("roundKey") or "") != cur_round_key:
            w_rs: dict[str, Any] = {
                "roundKey": cur_round_key,
                "serverSeasonFights": None,
                "playerRank": None,
                "days": {},
            }
            dirty = True
        else:
            w_rs = {
                "roundKey": cur_round_key,
                "serverSeasonFights": raw_w_rs.get("serverSeasonFights"),
                "playerRank": raw_w_rs.get("playerRank"),
                "days": dict(raw_w_rs.get("days") or {}),
            }

        days_map: dict[str, dict[str, int]] = {
            dk: {
                "fights": max(0, int((dv or {}).get("fights") or 0)),
                "camps": max(0, int((dv or {}).get("camps") or 0)),
            }
            for dk, dv in (w_rs.get("days") or {}).items()
            if isinstance(dk, str) and dk >= cur_round_key and isinstance(dv, dict)
        }
        prev_today_rec = days_map.get(today) or {"fights": 0, "camps": 0}
        raw_camps = max(0, int(enriched.get("sessionCampsBuilt") or 0))
        stored_today_camps = prev_today_rec["camps"]
        new_today_camps = stored_today_camps if is_stale_day_pkt else max(stored_today_camps, raw_camps)

        new_today_rec = {"fights": new_daily, "camps": new_today_camps}
        if days_map.get(today) != new_today_rec:
            days_map[today] = new_today_rec
            dirty = True
        w_rs["days"] = days_map

        if clean_sf is not None:
            if w_rs.get("serverSeasonFights") != clean_sf:
                w_rs["serverSeasonFights"] = clean_sf
                dirty = True
        raw_rank = enriched.get("playerRank") if browser_round_valid else None
        if isinstance(raw_rank, (int, float)) and int(raw_rank) > 0 and w_rs.get("playerRank") != int(raw_rank):
            w_rs["playerRank"] = int(raw_rank)
            dirty = True

        if all_rs.get(w_ltr) != w_rs:
            all_rs[w_ltr] = w_rs
            self.config["cb_round_stats_by_world"] = all_rs
            dirty = True

        if dirty:
            self.save_config()

        cb_stats = self._get_world_cb_round_stats_snapshot_locked(w_ltr, round_info)
        enriched["sessionFights"] = new_daily
        enriched["sessionCampsBuilt"] = new_today_camps
        enriched["seasonFights"] = cb_stats["totalFights"]
        enriched["seasonCamps"] = cb_stats["totalCamps"]
        enriched["cbRoundStats"] = cb_stats
        if not browser_round_valid:
            enriched["playerRank"] = cb_stats["playerRank"]
        if w_ltr in day_start_map:
            enriched["dayStartSeasonFights"] = int(day_start_map[w_ltr])

        sync_patch: dict[str, Any] = {}
        if not browser_round_valid or (payload_round_key and payload_round_key != cur_round_key):
            sync_patch["resetSeasonRoundKey"] = cur_round_key
        if not is_stale_day_pkt and fights_persisted:
            cur_ds = day_start_map.get(w_ltr)
            need_f_sync = new_daily > raw_session or (cur_ds is not None and payload_ds != int(cur_ds))
            need_c_sync = new_today_camps > raw_camps
            if need_f_sync or need_c_sync:
                sync_patch["syncDayKey"] = today
                sync_patch["syncTodayFights"] = new_daily
                sync_patch["syncTodayCamps"] = new_today_camps
                if cur_ds is not None:
                    sync_patch["syncDayStartSeason"] = int(cur_ds)
        return sync_patch

    def ingest_telemetry(self, payload: dict[str, Any]) -> dict[str, Any]:
        now = time.time()
        in_cmd = str(payload.get("cmd") or "").strip()
        in_tab_id = str(payload.get("tabId") or "").strip()
        in_map = str(payload.get("activeMap") or "").strip()
        preview_w = detect_world_from_payload(payload, self.active_world)
        self.ctrl.note_world_telemetry(preview_w, now)
        if in_cmd.startswith(("CALIB:", "TEST:")) and preview_w != self.active_world:
            self.last_helper_cmd = ""
            self._set_active_world_quiet(preview_w)

        with self._lock:
            if not self._worlds_telemetry and self.telemetry_at == 0.0:
                first_w = detect_world_from_payload(payload, self.active_world)
                self.active_world = first_w
                self.config["active_world"] = first_w
            w_ltr = detect_world_from_payload(payload, self.active_world)
            self.ctrl.note_world_telemetry(w_ltr, now)

            # Ochrana proti druhe vedlejsi zalozce tehoz sveta ve meste (WAIT:MIMO_CB), kdyz hlavni zalozka bezi v CB (gg)
            prev_gg = self._world_gg_tab.get(w_ltr)
            if in_map == "gg":
                if in_tab_id:
                    self._world_gg_tab[w_ltr] = (in_tab_id, now)
            elif prev_gg is not None and not in_cmd.startswith(("CALIB:", "TEST:")):
                prev_gg_tab, prev_gg_at = prev_gg
                if in_tab_id and prev_gg_tab and in_tab_id != prev_gg_tab and (now - prev_gg_at) < 2.8:
                    return {"ok": True, "world": w_ltr, "ignoredDuplicateTab": True, "patch": {"pcAutoToggle": False}}
                if in_tab_id and in_tab_id == prev_gg_tab:
                    self._world_gg_tab.pop(w_ltr, None)

            enriched = dict(payload)
            enriched["worldLetter"] = w_ltr
            if not enriched.get("worldLabel"):
                enriched["worldLabel"] = get_world_spec(w_ltr)["title"]
            prev_w_tel = self._worlds_telemetry.get(w_ltr)
            prev_w_map = str(prev_w_tel.get("activeMap") or "").strip() if prev_w_tel else ""
            if in_map == "gg":
                self._world_left_cb_at.pop(w_ltr, None)
                self._world_city_since.pop(w_ltr, None)
                self._world_auto_enter_fails.pop(w_ltr, None)
                self._world_peek_snooze_until.pop(w_ltr, None)
            elif in_map and in_map != "gg":
                now_mono = time.monotonic()
                if prev_w_map == "gg":
                    self._world_left_cb_at[w_ltr] = now_mono
                    self._world_city_since[w_ltr] = now_mono
                elif w_ltr not in self._world_city_since:
                    self._world_city_since[w_ltr] = now_mono
            fight_sync_patch = self._reconcile_world_fights_locked(w_ltr, enriched)
            self._worlds_telemetry[w_ltr] = enriched
            self._worlds_telemetry_at[w_ltr] = now

            sched_patch = self.scheduler.on_telemetry(w_ltr, enriched)

            is_active = w_ltr == self.active_world
            if is_active:
                self.telemetry = enriched
                self.telemetry_at = now
                world_url = str(enriched.get("worldUrl") or "").strip()
                if world_url.startswith("http") and self.config.get("default_foe_url") != world_url:
                    self.config["default_foe_url"] = world_url
                    self.save_config()

            patch: dict[str, Any] = {}
            if fight_sync_patch:
                patch.update(fight_sync_patch)

            prof_sync_patch = self._reconcile_world_profile_on_telemetry_locked(w_ltr, in_tab_id, enriched)
            if prof_sync_patch:
                patch.update(prof_sync_patch)

            ally_sync_patch = self._reconcile_world_allies_on_telemetry_locked(w_ltr, in_tab_id, enriched)
            if ally_sync_patch:
                patch.update(ally_sync_patch)
            self._worlds_telemetry[w_ltr] = enriched
            if is_active:
                self.telemetry = enriched

            if is_active and self._pending_browser_patch:
                patch.update(self._pending_browser_patch)
                self._pending_browser_patch.clear()
            w_queue = self._pending_patches_by_world.pop(w_ltr, None)
            if w_queue:
                patch.update(w_queue)
            for sk, sv in sched_patch.items():
                if sk == "armed" and "armed" in patch:
                    continue
                patch[sk] = sv
            cbt_snap = dict(enriched)

        cbt = getattr(self, "cb_trial", None)
        if cbt is not None and hasattr(cbt, "sync_from_world_telemetry"):
            cbt.sync_from_world_telemetry(w_ltr, cbt_snap)

        return {"ok": True, "world": w_ltr, "patch": patch}

    WORLD_PROFILE_KEYS: tuple[str, ...] = (
        "autoBuildCamps",
        "campBuildMode",
        "fightUnmarked",
        "guardCenterRings",
        "autoMarkTarget20",
        "autoAnnounceCbChat",
        "ignoreLimits",
        "maxPenalty",
        "maxAttrition",
        "stopMargin",
        "panelHidden",
    )

    @staticmethod
    def normalize_camp_build_mode(raw: Any) -> str:
        s = str(raw or "").strip().lower()
        if s in ("vp", "points", "body"):
            return "vp"
        if s in ("goods", "surky", "treasury"):
            return "goods"
        return "classic"

    @staticmethod
    def _default_world_profile(ltr: str) -> dict[str, Any]:
        return {
            "autoBuildCamps": False,
            "campBuildMode": "classic",
            "fightUnmarked": True,
            "guardCenterRings": False,
            "autoMarkTarget20": False,
            "autoAnnounceCbChat": False,
            "ignoreLimits": False,
            "maxPenalty": 20,
            "maxAttrition": 110 if ltr == "H" else 40,
            "stopMargin": 0,
            "panelHidden": True,
            "userConfigured": False,
        }

    @classmethod
    def _sanitize_world_profile_dict(cls, ltr: str, raw: dict[str, Any] | None) -> dict[str, Any]:
        defs = cls._default_world_profile(ltr)
        src = raw if isinstance(raw, dict) else {}
        try:
            pen = max(0, min(100, int(src.get("maxPenalty", defs["maxPenalty"]))))
        except Exception:
            pen = defs["maxPenalty"]
        try:
            att = max(1, min(5000, int(src.get("maxAttrition", defs["maxAttrition"]))))
        except Exception:
            att = defs["maxAttrition"]
        try:
            mar = max(0, min(50, int(src.get("stopMargin", defs["stopMargin"]))))
        except Exception:
            mar = defs["stopMargin"]
        return {
            "autoBuildCamps": bool(src.get("autoBuildCamps", defs["autoBuildCamps"])),
            "campBuildMode": cls.normalize_camp_build_mode(src.get("campBuildMode", defs["campBuildMode"])),
            "fightUnmarked": bool(src.get("fightUnmarked", defs["fightUnmarked"])),
            "guardCenterRings": bool(src.get("guardCenterRings", defs["guardCenterRings"])),
            "autoMarkTarget20": bool(src.get("autoMarkTarget20", defs["autoMarkTarget20"])),
            "autoAnnounceCbChat": bool(src.get("autoAnnounceCbChat", defs["autoAnnounceCbChat"])),
            "ignoreLimits": bool(src.get("ignoreLimits", defs["ignoreLimits"])),
            "maxPenalty": pen,
            "maxAttrition": att,
            "stopMargin": mar,
            "panelHidden": bool(src.get("panelHidden", defs["panelHidden"])),
            "userConfigured": bool(src.get("userConfigured", False)),
        }

    def get_world_profile(self, world: str | None = None) -> dict[str, Any]:
        ltr = normalize_world_letter(world, self.active_world) if world else self.active_world
        with self._lock:
            all_p = self.config.get("world_cb_profiles")
            raw = all_p.get(ltr) if isinstance(all_p, dict) else None
            return self._sanitize_world_profile_dict(ltr, raw)

    def get_all_world_profiles(self) -> dict[str, dict[str, Any]]:
        with self._lock:
            all_p = self.config.get("world_cb_profiles")
            src = all_p if isinstance(all_p, dict) else {}
            return {spec["letter"]: self._sanitize_world_profile_dict(spec["letter"], src.get(spec["letter"])) for spec in FOE_WORLDS}

    def _apply_patch_to_stored_profile_locked(self, ltr: str, patch: dict[str, Any]) -> bool:
        profile_keys = self.WORLD_PROFILE_KEYS
        if not any(k in patch for k in profile_keys):
            return False
        all_p = dict(self.config.get("world_cb_profiles") or {})
        cur = self._sanitize_world_profile_dict(ltr, all_p.get(ltr))
        merged = dict(cur)
        for k in profile_keys:
            if k in patch and patch[k] is not None:
                merged[k] = patch[k]
        merged["userConfigured"] = True
        clean = self._sanitize_world_profile_dict(ltr, merged)
        if all_p.get(ltr) != clean:
            all_p[ltr] = clean
            self.config["world_cb_profiles"] = all_p
            self.save_config()
            return True
        return False

    def update_world_profile(
        self,
        world: str | None,
        patch: dict[str, Any],
        push_to_browser: bool = True,
    ) -> dict[str, Any]:
        """Ulozi trvaly bojovy profil sveta A-H (i kdyz je Chrome zavreny) a odesle ho do hry, pokud bezi."""
        ltr = normalize_world_letter(world, self.active_world) if world else self.active_world
        profile_keys = self.WORLD_PROFILE_KEYS
        filtered = {k: patch[k] for k in profile_keys if isinstance(patch, dict) and k in patch and patch[k] is not None}
        with self._lock:
            self._apply_patch_to_stored_profile_locked(ltr, filtered)
            saved = self.get_world_profile(ltr)
            # Aktualizujeme i ulozeny snapshot telemetrie pro okamzite prekresleni UI u offline/online sveta
            if ltr in self._worlds_telemetry:
                wt = dict(self._worlds_telemetry[ltr])
                for k in profile_keys:
                    if k in saved:
                        wt[k] = saved[k]
                self._worlds_telemetry[ltr] = wt
                if ltr == self.active_world:
                    self.telemetry = wt
            if push_to_browser and filtered:
                bucket = dict(self._pending_patches_by_world.get(ltr) or {})
                bucket.update({k: saved[k] for k in filtered})
                self._pending_patches_by_world[ltr] = bucket
        return saved

    def _reconcile_world_profile_on_telemetry_locked(
        self, w_ltr: str, in_tab_id: str, enriched: dict[str, Any]
    ) -> dict[str, Any]:
        """Pri pripojeni nove zalozky sveta nahraje ulozeny profil do Stitu; u jiz synchronni zalozky prebira zmeny ze hry."""
        profile_keys = self.WORLD_PROFILE_KEYS
        all_p = dict(self.config.get("world_cb_profiles") or {})
        prof = self._sanitize_world_profile_dict(w_ltr, all_p.get(w_ltr))
        tab_token = in_tab_id or "legacy"
        prev_tab = self._profile_synced_tabs.get(w_ltr)
        pending_w = self._pending_patches_by_world.get(w_ltr) or {}
        has_pending_prof = any(k in pending_w for k in profile_keys)

        if prev_tab != tab_token and prof.get("userConfigured"):
            self._profile_synced_tabs[w_ltr] = tab_token
            out_patch: dict[str, Any] = {}
            for k in profile_keys:
                if k not in pending_w:
                    out_patch[k] = prof[k]
                    enriched[k] = prof[k]
            return out_patch

        self._profile_synced_tabs[w_ltr] = tab_token
        if has_pending_prof:
            return {}

        changed = False
        updated_raw = dict(prof)
        for k in profile_keys:
            if k in enriched and enriched[k] is not None:
                updated_raw[k] = enriched[k]
        clean_from_tel = self._sanitize_world_profile_dict(w_ltr, updated_raw)
        for k in profile_keys:
            if clean_from_tel[k] != prof[k]:
                changed = True
                break
        if changed or w_ltr not in all_p:
            all_p[w_ltr] = clean_from_tel
            self.config["world_cb_profiles"] = all_p
            self.save_config()
        return {}

    @staticmethod
    def _sanitize_cb_guilds_list(raw_list: Any) -> list[dict[str, Any]]:
        if not isinstance(raw_list, list):
            return []
        seen: set[int] = set()
        out: list[dict[str, Any]] = []
        for item in raw_list:
            if not isinstance(item, dict):
                continue
            try:
                gid = int(item.get("guildId") or 0)
            except Exception:
                gid = 0
            if gid <= 0 or gid in seen:
                continue
            seen.add(gid)
            name = str(item.get("name") or "").strip() or f"Cech #{gid}"
            spawn_sh = str(item.get("spawnShort") or "").strip()
            raw_nb = item.get("neighborShorts")
            nb_shorts = (
                [str(x).strip() for x in raw_nb if str(x).strip()]
                if isinstance(raw_nb, list)
                else []
            )
            out.append(
                {
                    "guildId": gid,
                    "name": name,
                    "spawnShort": spawn_sh,
                    "neighborShorts": nb_shorts,
                }
            )
        return out

    @staticmethod
    def _sanitize_ally_ids(raw_ids: Any, valid_gids: set[int] | None = None) -> list[int]:
        if not isinstance(raw_ids, list):
            return []
        seen: set[int] = set()
        out: list[int] = []
        for item in raw_ids:
            try:
                gid = int(item)
            except Exception:
                continue
            if gid <= 0 or gid in seen:
                continue
            if valid_gids is not None and gid not in valid_gids:
                continue
            seen.add(gid)
            out.append(gid)
        return out

    def _get_world_allies_state_locked(
        self, w_ltr: str, round_info: dict[str, Any] | None = None
    ) -> dict[str, Any]:
        """Vrati ulozeny seznam cechu a vybranych spojencu pro aktualni kolo CB (po skončení kola automaticky vycisti)."""
        r_info = round_info or get_current_cb_round_info()
        cur_rk = str(r_info["roundKey"])
        in_break = bool(r_info.get("isBreak"))
        all_al = dict(self.config.get("cb_allies_by_world") or {})

        if in_break:
            if w_ltr in all_al:
                all_al.pop(w_ltr, None)
                self.config["cb_allies_by_world"] = all_al
                self.save_config()
            return {"roundKey": "", "allyGuildIds": [], "allyEditStamp": 0, "cbGuilds": []}

        rec = all_al.get(w_ltr)
        if not isinstance(rec, dict) or str(rec.get("roundKey") or "") != cur_rk:
            if w_ltr in all_al:
                all_al.pop(w_ltr, None)
                self.config["cb_allies_by_world"] = all_al
                self.save_config()
            return {"roundKey": cur_rk, "allyGuildIds": [], "allyEditStamp": 0, "cbGuilds": []}

        cb_guilds = self._sanitize_cb_guilds_list(rec.get("cbGuilds"))
        valid_gids = {g["guildId"] for g in cb_guilds} if cb_guilds else None
        ally_ids = self._sanitize_ally_ids(rec.get("allyGuildIds"), valid_gids)
        try:
            stamp = max(0, int(rec.get("allyEditStamp") or 0))
        except Exception:
            stamp = 0
        return {
            "roundKey": cur_rk,
            "allyGuildIds": ally_ids,
            "allyEditStamp": stamp,
            "cbGuilds": cb_guilds,
        }

    def _reconcile_world_allies_on_telemetry_locked(
        self, w_ltr: str, in_tab_id: str, enriched: dict[str, Any]
    ) -> dict[str, Any]:
        """Synchronizuje cechy a spojence aktualniho kola CB mezi Stitem a Dispecerem (s automatickym koncem po kole CB)."""
        r_info = get_current_cb_round_info()
        cur_rk = str(r_info["roundKey"])
        st = self._get_world_allies_state_locked(w_ltr, r_info)
        if bool(r_info.get("isBreak")):
            had_browser_allies = bool(enriched.get("allyGuildIds"))
            enriched["allyRoundKey"] = ""
            enriched["allyGuildIds"] = []
            enriched["cbGuilds"] = []
            return {"allyGuildIds": [], "allyRoundKey": ""} if had_browser_allies else {}

        in_guilds = self._sanitize_cb_guilds_list(enriched.get("cbGuilds"))
        cb_guilds = in_guilds if in_guilds else st["cbGuilds"]
        valid_gids = {g["guildId"] for g in cb_guilds} if cb_guilds else None

        in_rk = str(enriched.get("allyRoundKey") or "").strip()
        in_ids = (
            self._sanitize_ally_ids(enriched.get("allyGuildIds"), valid_gids)
            if (not in_rk or in_rk == cur_rk)
            else []
        )
        try:
            in_stamp = max(0, int(enriched.get("allyEditStamp") or 0)) if (not in_rk or in_rk == cur_rk) else 0
        except Exception:
            in_stamp = 0

        stored_ids = self._sanitize_ally_ids(st["allyGuildIds"], valid_gids)
        stored_stamp = int(st["allyEditStamp"] or 0)
        tab_token = in_tab_id or "legacy"
        prev_tab = self._ally_synced_tabs.get(w_ltr)
        pending_w = self._pending_patches_by_world.get(w_ltr) or {}
        out_patch: dict[str, Any] = {}

        if in_rk and in_rk != cur_rk:
            final_ids, final_stamp = stored_ids, stored_stamp
            out_patch = {"allyGuildIds": final_ids, "allyRoundKey": cur_rk}
        elif "allyGuildIds" in pending_w:
            final_ids, final_stamp = stored_ids, stored_stamp
        elif prev_tab != tab_token and (stored_stamp > 0 or stored_ids):
            final_ids, final_stamp = stored_ids, stored_stamp
            if in_ids != final_ids:
                out_patch = {"allyGuildIds": final_ids, "allyRoundKey": cur_rk}
        elif in_stamp > stored_stamp:
            final_ids, final_stamp = in_ids, in_stamp
        elif stored_stamp > in_stamp:
            final_ids, final_stamp = stored_ids, stored_stamp
            if in_ids != final_ids:
                out_patch = {"allyGuildIds": final_ids, "allyRoundKey": cur_rk}
        else:
            final_ids = in_ids if in_ids else stored_ids
            final_stamp = stored_stamp

        self._ally_synced_tabs[w_ltr] = tab_token
        new_rec = {
            "roundKey": cur_rk,
            "allyGuildIds": final_ids,
            "allyEditStamp": final_stamp,
            "cbGuilds": cb_guilds,
        }
        all_al = dict(self.config.get("cb_allies_by_world") or {})
        if all_al.get(w_ltr) != new_rec and (cb_guilds or final_ids or w_ltr in all_al):
            all_al[w_ltr] = new_rec
            self.config["cb_allies_by_world"] = all_al
            self.save_config()

        enriched["allyRoundKey"] = cur_rk
        enriched["allyGuildIds"] = final_ids
        enriched["cbGuilds"] = cb_guilds
        return out_patch

    def toggle_world_ally_guild(
        self,
        world: str | None,
        guild_id: int,
        enabled: bool | None = None,
    ) -> dict[str, Any]:
        """Zapne nebo vypne ochranu okoli domecku spojeneckeho cechu pro aktualni kolo CB."""
        ltr = normalize_world_letter(world, self.active_world) if world else self.active_world
        r_info = get_current_cb_round_info()
        if bool(r_info.get("isBreak")):
            return {
                "ok": False,
                "world": ltr,
                "error": "Mimo běžící 11denní kolo CB nelze zapnout spojence.",
                "allyGuildIds": [],
                "cbGuilds": [],
            }
        cur_rk = str(r_info["roundKey"])
        gid = int(guild_id or 0)
        with self._lock:
            st = self._get_world_allies_state_locked(ltr, r_info)
            cb_guilds = list(st["cbGuilds"])
            valid_gids = {g["guildId"] for g in cb_guilds} if cb_guilds else None
            cur_ids = list(st["allyGuildIds"])
            guild_name = f"ID {gid}"
            nb_note = ""
            for g in cb_guilds:
                if g["guildId"] == gid:
                    guild_name = str(g["name"])
                    if g.get("neighborShorts"):
                        nb_note = f" ({', '.join(g['neighborShorts'])})"
                    break

            if gid <= 0 and enabled is False:
                next_ids: list[int] = []
                action_log = f"🤝 Spojenci ({get_world_spec(ltr)['title']}): všichni spojenci pro toto CB vypnuti"
            else:
                if gid <= 0 or (valid_gids is not None and gid not in valid_gids):
                    return {
                        "ok": False,
                        "world": ltr,
                        "error": "Vybraný cech není v seznamu aktuálního kola CB.",
                        "allyGuildIds": cur_ids,
                        "cbGuilds": cb_guilds,
                    }
                turn_on = (gid not in cur_ids) if enabled is None else bool(enabled)
                if turn_on:
                    next_ids = cur_ids if gid in cur_ids else (cur_ids + [gid])
                else:
                    next_ids = [x for x in cur_ids if x != gid]
                action_log = (
                    f"🤝 Spojenec ({get_world_spec(ltr)['title']}): {guild_name}{nb_note} = "
                    + ("NEZAVÍRAT okolí domečku (jen toto kolo CB)" if turn_on else "VYPNUTO (zavírat normálně)")
                )

            stamp = int(time.time() * 1000)
            new_rec = {
                "roundKey": cur_rk,
                "allyGuildIds": next_ids,
                "allyEditStamp": stamp,
                "cbGuilds": cb_guilds,
            }
            all_al = dict(self.config.get("cb_allies_by_world") or {})
            all_al[ltr] = new_rec
            self.config["cb_allies_by_world"] = all_al
            self.save_config()

            if ltr in self._worlds_telemetry:
                wt = dict(self._worlds_telemetry[ltr])
                wt["allyRoundKey"] = cur_rk
                wt["allyGuildIds"] = next_ids
                wt["allyEditStamp"] = stamp
                wt["cbGuilds"] = cb_guilds
                self._worlds_telemetry[ltr] = wt
                if ltr == self.active_world:
                    self.telemetry = wt

            bucket = dict(self._pending_patches_by_world.get(ltr) or {})
            bucket["allyGuildIds"] = next_ids
            bucket["allyRoundKey"] = cur_rk
            self._pending_patches_by_world[ltr] = bucket

        self.log(action_log)
        return {
            "ok": True,
            "world": ltr,
            "roundKey": cur_rk,
            "allyGuildIds": next_ids,
            "cbGuilds": cb_guilds,
        }

    def get_world_priority_order(self) -> list[str]:
        return self.scheduler.get_priority_order()

    def set_world_priority_order(self, order: list[str]) -> list[str]:
        return self.scheduler.set_priority_order(order)

    def move_world_priority(self, world: str, direction: str) -> list[str]:
        return self.scheduler.move_world_priority(world, direction)

    def sort_worlds_by_priority(self, worlds: Any) -> list[str]:
        return self.scheduler.sort_worlds(worlds)

    def queue_browser_patch(self, patch: dict[str, Any], world: str | None = None) -> None:
        with self._lock:
            ltr = normalize_world_letter(world, self.active_world) if world else self.active_world
            if isinstance(patch, dict):
                self._apply_patch_to_stored_profile_locked(ltr, patch)
                if ltr in self._worlds_telemetry:
                    wt = dict(self._worlds_telemetry[ltr])
                    for k in self.WORLD_PROFILE_KEYS:
                        if k in patch and patch[k] is not None:
                            wt[k] = self.normalize_camp_build_mode(patch[k]) if k == "campBuildMode" else patch[k]
                    self._worlds_telemetry[ltr] = wt
                    if ltr == self.active_world:
                        self.telemetry = wt
            bucket = dict(self._pending_patches_by_world.get(ltr) or {})
            if isinstance(patch, dict) and isinstance(patch.get("suppressFhBoxesSec"), (int, float)) and patch["suppressFhBoxesSec"] <= 0:
                if "closeFhStamp" not in patch:
                    bucket.pop("closeFhStamp", None)
            bucket.update(patch)
            self._pending_patches_by_world[ltr] = bucket

    def get_status_snapshot(self, requested_world: str | None = None) -> dict[str, Any]:
        wins = self.ctrl.list_foe_windows()
        win_by_world = {w["world"]: w for w in wins if w.get("world")}
        now = time.time()

        round_info = get_current_cb_round_info(now)
        with self._lock:
            act_w = self.active_world
            view_w = normalize_world_letter(requested_world, act_w) if requested_world else act_w
            prio_order = self.scheduler.get_priority_order()
            prio_rank_map = {w: idx + 1 for idx, w in enumerate(prio_order)}
            all_profiles = self.get_all_world_profiles()
            watched_list = self.scheduler.ordered_watched()
            watched_set = set(watched_list)
            exec_w = self.scheduler.exec_world if self.scheduler.exec_world in watched_set else (watched_list[0] if watched_list else "")
            worlds_out: list[dict[str, Any]] = []
            any_live_world = False
            for spec in FOE_WORLDS:
                ltr = spec["letter"]
                wtel = self._worlds_telemetry.get(ltr) or {}
                wprof = all_profiles.get(ltr) or self._default_world_profile(ltr)
                w_cb_stats = self._get_world_cb_round_stats_snapshot_locked(ltr, round_info)
                w_allies = self._get_world_allies_state_locked(ltr, round_info)
                wat = float(self._worlds_telemetry_at.get(ltr) or 0.0)
                w_online = (now - wat) < 4.8 if wat > 0 else False
                if w_online:
                    any_live_world = True
                win_item = win_by_world.get(ltr)
                w_win = bool(win_item) or w_online
                w_cmd = (str(wtel.get("cmd") or "") if w_online else "") or (str(win_item["cmd"]) if win_item and win_item.get("cmd") else "IDLE")
                w_incb = (str(wtel.get("activeMap") or "") == "gg") if w_online else bool(win_item and w_cmd not in ("WAIT:MIMO_CB", "IDLE", ""))
                cx, cy = self.get_world_cb_entry(ltr)
                eff_max_att = int(wtel.get("maxAttrition") if (w_online and wtel.get("maxAttrition") is not None) else wprof["maxAttrition"])
                eff_max_pen = int(wtel.get("maxPenalty") if (w_online and wtel.get("maxPenalty") is not None) else wprof["maxPenalty"])
                eff_stop_mar = int(wtel.get("stopMargin") if (w_online and wtel.get("stopMargin") is not None) else wprof["stopMargin"])
                eff_ignore = bool(wtel.get("ignoreLimits")) if (w_online and "ignoreLimits" in wtel) else bool(wprof["ignoreLimits"])
                eff_unmarked = bool(wtel.get("fightUnmarked")) if (w_online and "fightUnmarked" in wtel) else bool(wprof["fightUnmarked"])
                eff_guard_center = (
                    bool(wtel.get("guardCenterRings"))
                    if (w_online and "guardCenterRings" in wtel)
                    else bool(wprof.get("guardCenterRings", False))
                )
                eff_auto_mark20 = (
                    bool(wtel.get("autoMarkTarget20"))
                    if (w_online and "autoMarkTarget20" in wtel)
                    else bool(wprof.get("autoMarkTarget20", False))
                )
                eff_auto_chat_cb = (
                    bool(wtel.get("autoAnnounceCbChat"))
                    if (w_online and "autoAnnounceCbChat" in wtel)
                    else bool(wprof.get("autoAnnounceCbChat", False))
                )
                eff_camps = bool(wtel.get("autoBuildCamps")) if (w_online and "autoBuildCamps" in wtel) else bool(wprof["autoBuildCamps"])
                eff_camp_mode = self.normalize_camp_build_mode(
                    wtel.get("campBuildMode") if (w_online and wtel.get("campBuildMode")) else wprof.get("campBuildMode", "classic")
                )
                eff_panel_hid = bool(wtel.get("panelHidden")) if (w_online and "panelHidden" in wtel) else bool(wprof["panelHidden"])
                w_st_txt = str(wtel.get("statusText") or "") if w_online else ""
                if (ltr in watched_set) and w_st_txt.startswith("Hlídač pozastaven"):
                    w_st_txt = "⏳ Synchronizuji F9 hlídač s prohlížečem..."
                worlds_out.append({
                    "letter": ltr,
                    "czCode": spec["czCode"],
                    "title": spec["title"],
                    "priorityRank": prio_rank_map.get(ltr, 8),
                    "online": w_online,
                    "windowOpen": w_win,
                    "inCbMap": w_incb,
                    "f9Armed": ltr in watched_set,
                    "pendingCamps": int(wtel.get("pendingCampsCount") or 0) if w_online else 0,
                    "attrition": wtel.get("attrition") if w_online else None,
                    "activeTrial": wtel.get("activeTrial") if w_win else None,
                    "selectedTrial": wtel.get("selectedTrial") if w_win else None,
                    "sessionFights": int(w_cb_stats["todayFights"]),
                    "seasonFights": int(w_cb_stats["totalFights"]),
                    "sessionCampsBuilt": int(w_cb_stats["todayCamps"]),
                    "seasonCamps": int(w_cb_stats["totalCamps"]),
                    "cbRoundStats": w_cb_stats,
                    "maxAttrition": eff_max_att,
                    "maxPenalty": eff_max_pen,
                    "stopMargin": eff_stop_mar,
                    "ignoreLimits": eff_ignore,
                    "fightUnmarked": eff_unmarked,
                    "guardCenterRings": eff_guard_center,
                    "autoMarkTarget20": eff_auto_mark20,
                    "autoAnnounceCbChat": eff_auto_chat_cb,
                    "autoBuildCamps": eff_camps,
                    "campBuildMode": eff_camp_mode,
                    "panelHidden": eff_panel_hid,
                    "allyGuildIds": w_allies["allyGuildIds"],
                    "cbGuilds": w_allies["cbGuilds"],
                    "statusText": w_st_txt,
                    "cmd": w_cmd,
                    "cbEntryX": cx,
                    "cbEntryY": cy,
                })

            tel = dict(self._worlds_telemetry.get(view_w) or {})
            view_cb_stats = self._get_world_cb_round_stats_snapshot_locked(view_w, round_info)
            view_allies = self._get_world_allies_state_locked(view_w, round_info)
            view_prof = dict(all_profiles.get(view_w) or self._default_world_profile(view_w))
            tel_at = float(self._worlds_telemetry_at.get(view_w) or 0.0)
            tel_age = (now - tel_at) if tel_at > 0 else 9999.0
            bridge_online = tel_age < 4.8
            cfg_copy = dict(self.config)
            vx, vy = self.get_world_cb_entry(view_w)
            cfg_copy["cb_entry_x"], cfg_copy["cb_entry_y"] = vx, vy
            wol_copy = dict(self._wol_info)
            logs_copy = list(self._logs[-18:])
            note_copy = self.engine_note
            auto_on = bool(self.auto_toggle and watched_list)
            man_on = self.manual_toggle
            fallback_cmd = self.last_cmd_seen if view_w == act_w else "IDLE"

        hwnd, title, title_cmd = self.ctrl.find_foe_window(view_w)
        if hwnd and not bridge_online and any_live_world and view_w not in win_by_world:
            hwnd, title, title_cmd = 0, "", ""

        mon_x, mon_y, mon_w, mon_h = self.ctrl.get_monitor_rect(hwnd)
        cmd = (str(tel.get("cmd") or "") if bridge_online else "") or (
            title_cmd if (view_w in win_by_world or not any_live_world) else ""
        ) or (fallback_cmd if (hwnd and view_w in win_by_world) else "IDLE")
        in_cb = (str(tel.get("activeMap") or "") == "gg") if bridge_online else bool(view_w in win_by_world and title_cmd not in ("WAIT:MIMO_CB", "IDLE", ""))
        if not tel:
            v_spec = get_world_spec(view_w)
            tel = {"worldLetter": view_w, "worldLabel": v_spec["title"], "worldUrl": get_world_url(view_w)}
        tel["sessionFights"] = int(view_cb_stats["todayFights"])
        tel["seasonFights"] = int(view_cb_stats["totalFights"])
        tel["sessionCampsBuilt"] = int(view_cb_stats["todayCamps"])
        tel["seasonCamps"] = int(view_cb_stats["totalCamps"])
        tel["cbRoundStats"] = view_cb_stats
        tel["allyRoundKey"] = view_allies["roundKey"]
        tel["allyGuildIds"] = view_allies["allyGuildIds"]
        tel["cbGuilds"] = view_allies["cbGuilds"]
        if view_cb_stats.get("playerRank") is not None and tel.get("playerRank") is None:
            tel["playerRank"] = view_cb_stats["playerRank"]
        if (view_w in watched_set) and str(tel.get("statusText") or "").startswith("Hlídač pozastaven"):
            tel["statusText"] = "⏳ Synchronizuji F9 hlídač s prohlížečem..."
        if not bridge_online:
            for pk in self.WORLD_PROFILE_KEYS:
                tel[pk] = view_prof[pk]
        else:
            for pk in self.WORLD_PROFILE_KEYS:
                if pk not in tel or tel[pk] is None:
                    tel[pk] = view_prof[pk]
            tel["campBuildMode"] = self.normalize_camp_build_mode(tel.get("campBuildMode"))

        return {
            "appVersion": str(get_current_version_info().get("full_version") or "1.0"),
            "activeWorld": act_w,
            "viewWorld": view_w,
            "execWorld": exec_w,
            "worldPriorityOrder": prio_order,
            "worldProfiles": all_profiles,
            "watchedWorlds": watched_list,
            "worldWatched": view_w in watched_set,
            "autoToggle": auto_on,
            "manualToggle": man_on,
            "bridgeOnline": bridge_online,
            "inCbMap": in_cb,
            "telemetryAgeSec": round(tel_age, 1),
            "foeWindowFound": bool(hwnd),
            "foeForeground": self.ctrl.is_foe_foreground(hwnd) if hwnd else False,
            "monitor": {"x": mon_x, "y": mon_y, "w": mon_w, "h": mon_h},
            "cmd": cmd,
            "windowTitle": title,
            "engineNote": note_copy,
            "logs": logs_copy,
            "config": cfg_copy,
            "wol": wol_copy,
            "worlds": worlds_out,
            "telemetry": tel,
        }

    def capture_preview_jpeg(self) -> bytes:
        hwnd = self.ctrl.find_foe_window(self.active_world)[0] or self.ctrl.find_foe_window(None)[0]
        mx, my, mw, mh = self.ctrl.get_monitor_rect(hwnd)
        return self.scanner.capture_monitor_jpeg(mx, my, mw, mh, max_w=960)

    def reset_prep_state(self) -> None:
        self.prepped_stop, self.prepped_sig, self.prepped_at = "", "", 0.0

    def invalidate_camera_state(self) -> None:
        self.reset_prep_state()
        self.known_camera_stop, self.known_camera_at, self.map_zoomed_out = "", 0.0, False

    def sync_wake_lock(self) -> None:
        if self.auto_toggle or self.manual_toggle:
            self.ctrl.enable_wake_lock()
        else:
            self.ctrl.disable_wake_lock()

    def set_auto_toggle(
        self,
        enabled: bool | None = None,
        from_remote: bool = False,
        world: str | None = None,
        from_hotkey: bool = False,
    ) -> bool:
        """Zapne nebo vypne F9 hlidani pro zvoleny svet (nebo okno v popredi pri F9), ostatni zapnute svety bezi dal."""
        if from_hotkey or world:
            self.scheduler.note_manual_world_select(8.0)
        return self.scheduler.toggle_world(
            enabled=enabled,
            world=world,
            from_remote=from_remote,
            from_hotkey=from_hotkey,
        )

    def toggle_manual_clicker(self) -> bool:
        if self.auto_toggle or self.get_watched_worlds():
            self.scheduler.disarm_all(notify_browser=True)
        self.auto_toggle = False
        self.invalidate_camera_state()
        self.manual_toggle = not self.manual_toggle
        if not self.manual_toggle:
            self.ctrl.release_r()
            self.sync_wake_lock()
            self.ctrl.beep(420, 110)
            self.log("Rucni klikac VYPNUT (Shift+F9)")
            return False
        self.ctrl.enable_wake_lock()
        self.ctrl.beep(660, 90)
        self.log("Rucni klikac ZAPNUT (Shift+F9)")
        return True

    def emergency_stop(self, source: str = "Ctrl+Esc") -> None:
        self.scheduler.disarm_all(notify_browser=True)
        self.auto_toggle, self.manual_toggle = False, False
        self.was_in_fight, self.manual_dialog_latched, self.woke_from_background = False, False, False
        self.invalidate_camera_state()
        self.ctrl.release_r()
        self.ctrl.disable_wake_lock()
        self.ctrl.beep(350, 150)
        self.log(f"NOUZOVE ZASTAVENI ({source}) — vsechny svety vypnuty, klavesa R uvolnena")

    def align_map_lt_manual(self, world: str | None = None) -> None:
        target_w = normalize_world_letter(world, self.active_world) if world else normalize_world_letter(None, self.scheduler.detect_foreground_foe_world())
        self._set_active_world_quiet(target_w)
        spec = get_world_spec(target_w)
        hwnd, _ = self.ensure_world_window_ready(target_w, launch_if_missing=False)
        if not hwnd:
            self.ctrl.beep(360, 120)
            self.log(f"Srovnani LT (F8): Okno pro {spec['title']} neni otevrene")
            return
        self.ctrl.release_r()
        self.invalidate_camera_state()
        self.close_any_center_dialogs(5)
        self.zoom_out_map()
        self.move_camera_to_stop("LT")
        self.ctrl.beep(760, 70)
        self.log(f"Mapa ({spec['title']}) srovnana na doraz LT (F8)")

    def wake_or_launch_foe(self, world: str | None = None, url: str | None = None) -> str:
        ltr = self.select_world(world, focus_window=False) if world else self.active_world
        spec = get_world_spec(ltr)
        hwnd, launched = self.ensure_world_window_ready(ltr, launch_if_missing=True, wait_city_load=False, custom_url=url)
        if hwnd and not launched:
            self.log(f"Okno prohlizece ({spec['title']}) vytazeno do popredi")
            return "woken"
        return "launched"

    def turn_off_pc_displays(self) -> bool:
        ok = self.ctrl.turn_off_displays()
        self.log("Displej notebooku zhasnut (Wi-Fi i server zustavaji aktivni)")
        return ok

    def schedule_pc_sleep(self, delay_s: float = 0.65) -> None:
        if self.auto_toggle or self.manual_toggle or self.get_watched_worlds():
            self.scheduler.disarm_all(notify_browser=True)
            self.auto_toggle = False
            self.manual_toggle = False
            self.ctrl.release_r()
            self.sync_wake_lock()
        self.log("Uspavam notebook do rezimu Spanku (S3) — probuzeni z mobilu pres WoL")

        def _sleep_worker() -> None:
            time.sleep(max(0.2, delay_s))
            self.ctrl.put_pc_to_sleep()

        threading.Thread(target=_sleep_worker, daemon=True).start()

    def calibrate_cb_building(self, world: str | None = None) -> None:
        """Jednorazova kalibrace pozice budovy CB ve meste (F7 -> najet mysi -> Mezernik) pro aktivni svet."""
        if self._cb_calib_busy:
            return
        self._cb_calib_busy = True
        try:
            ltr = normalize_world_letter(world, self.active_world) if world else normalize_world_letter(None, self.scheduler.detect_foreground_foe_world())
            self._set_active_world_quiet(ltr)
            spec = get_world_spec(ltr)
            if self.is_world_watched(ltr):
                self.set_auto_toggle(False, world=ltr)
            hwnd, _ = self.ensure_world_window_ready(ltr, launch_if_missing=False)
            if not hwnd:
                self.log(f"Kalibrace CB (F7): Nejprve otevri {spec['title']} ve meste")
                self.ctrl.beep(360, 140)
                return
            mx, my, _, _ = self._sync_monitor_for_hwnd(hwnd)
            self.ctrl.bring_to_foreground(hwnd)
            time.sleep(0.22)
            self.ctrl.reset_browser_zoom_100(hwnd)
            if self._is_already_in_cb("", ltr, hwnd=hwnd):
                self.log(f"Kalibrace CB (F7): Prepni {spec['title']} do mesta (mimo CB) a stiskni F7 znovu")
                self.ctrl.beep(380, 140)
                return
            self._align_city_to_rt_for_cb(hwnd)
            cur_x, cur_y = self.get_world_cb_entry(ltr)
            self._move_local(cur_x, cur_y)
            self.ctrl.beep(780, 80)
            self.log(f"Kalibrace CB ({spec['title']}): Najed mysi na budovu CB a stiskni MEZERNIK")
            if not IS_WIN:
                return
            u32 = ctypes.windll.user32
            while u32.GetAsyncKeyState(VK_SPACE) & 0x8000:
                time.sleep(0.03)
            deadline = time.monotonic() + 25.0
            while time.monotonic() < deadline and self._running:
                if u32.GetAsyncKeyState(VK_ESCAPE) & 0x8000:
                    self.ctrl.beep(360, 120)
                    self.log("Kalibrace budovy CB zrusena")
                    return
                if u32.GetAsyncKeyState(VK_SPACE) & 0x8000:
                    pt = _CURSOR_PT()
                    u32.GetCursorPos(ctypes.byref(pt))
                    lx, ly = int(pt.x) - mx, int(pt.y) - my
                    self._set_world_cb_entry(ltr, lx, ly)
                    self.ctrl.beep(880, 80)
                    self.ctrl.beep(1160, 110)
                    self.log(f"Pozice budovy CB ({spec['title']}) ulozena: X={lx}, Y={ly}")
                    return
                time.sleep(0.03)
            self.log("Kalibrace budovy CB vyprsela (25 s bez stisku Mezerniku)")
        finally:
            self._cb_calib_busy = False

    def _find_calib_or_test_on_other_world(self) -> tuple[str, int, str]:
        """Zkontroluje, zda v jinem otevrenem okne FoE prave nebezi pruvodce CALIB:, TEST: nebo rucni CHAT_MANUAL:."""
        now = time.time()
        for item in self.ctrl.list_foe_windows():
            t_cmd = str(item.get("cmd") or "").strip()
            w_ltr = str(item.get("world") or "").strip()
            if t_cmd.startswith(("CALIB:", "TEST:")):
                return w_ltr, int(item["hwnd"]), t_cmd
        with self._lock:
            for w_ltr, w_tel in self._worlds_telemetry.items():
                if (now - float(self._worlds_telemetry_at.get(w_ltr, 0.0))) < 3.4:
                    t_cmd = str(w_tel.get("cmd") or "").strip()
                    if t_cmd.startswith(("CALIB:", "TEST:")):
                        h_cand, _, _ = self.ctrl.find_foe_window(w_ltr)
                        return w_ltr, h_cand, t_cmd
                    ca = w_tel.get("chatAnnounce")
                    if isinstance(ca, dict) and bool(ca.get("wantSend")) and bool(ca.get("manual")):
                        h_cand, _, _ = self.ctrl.find_foe_window(w_ltr)
                        task_id = str(ca.get("taskId") or "manual")
                        return w_ltr, h_cand, f"CHAT_MANUAL:{task_id}"
        return "", 0, ""

    def trigger_manual_cb_chat_announce(self, world: str | None = None) -> dict[str, Any]:
        """Pozada PmCbStit na zvolenem svete o okamzite vypsani zamcenych 🎯 20% sektoru do vlakna Cechovni bitvy."""
        ltr = self.resolve_world(world)
        spec = get_world_spec(ltr)
        stamp = int(time.time() * 1000)
        self.queue_browser_patch({"forceChatAnnounceStamp": stamp}, world=ltr)
        self.log(f"📢 Požadavek na zápis časů 🎯 20% sektorů do Cechovní bitvy odeslán ({spec['title']})")
        return {"ok": True, "world": ltr, "stamp": stamp}

    def _get_current_command(self) -> tuple[int, str]:
        """Cteni aktualniho povelu uvnitr dilcich akci (vcetne okamziteho preruseni pri priorite Sveta H)."""
        return self.scheduler.resolve_step_command(in_action_step=True)

    def note_world_armed(self, world: str, immediate_user: bool = True) -> None:
        ltr = normalize_world_letter(world, self.active_world)
        with self._lock:
            self._world_armed_at[ltr] = (time.monotonic(), bool(immediate_user))
            self._world_auto_enter_fails.pop(ltr, None)
            if immediate_user:
                self._world_auto_enter_at.pop(ltr, None)
                self._world_peek_snooze_until.pop(ltr, None)

    def play_triple_warning_beep(self) -> None:
        """Tri zretelna pipnuti (3x 880 Hz) jako upozorneni 5 s pred prepnutim nebo 1 min pred bojem."""
        now_m = time.monotonic()
        with self._lock:
            if (now_m - self._last_triple_beep_at) < 1.1:
                return
            self._last_triple_beep_at = now_m
        for idx in range(3):
            if not self._running:
                break
            self.ctrl.beep(880, 80)
            if idx < 2:
                time.sleep(0.11)

    def _get_world_unlock_timing(self, world: str) -> tuple[float, float, bool]:
        """Vrati (unlock_in_sec, raw_next_unlock_epoch, has_eligible_now) pro dany svet."""
        ltr = self.resolve_world(world)
        now_ep = time.time()
        tel, tel_at = self._get_world_tel_pair(ltr)
        tel_age = (now_ep - tel_at) if tel_at > 0 else 999999.0
        has_known_map = bool(str(tel.get("mapId") or "").strip())
        valid = tel_age < 3.4 or (tel_age < 900.0 and (str(tel.get("activeMap") or "") == "gg" or has_known_map))
        raw_next_unlock = float(tel.get("nextUnlockEpochSec") or 0.0) if valid else 0.0
        targets = tel.get("targets") if tel_age < 3.4 else None
        has_eligible_now = bool(
            isinstance(targets, list)
            and any(isinstance(t, dict) and bool(t.get("eligible")) for t in targets)
        )
        if has_eligible_now:
            return 0.0, raw_next_unlock, True
        if raw_next_unlock > now_ep:
            return (raw_next_unlock - now_ep), raw_next_unlock, False
        if raw_next_unlock > 0.0 and (now_ep - raw_next_unlock) <= 25.0 and valid:
            return 0.05, raw_next_unlock, False
        return 999999.0, 0.0, False

    def _warn_3x_and_wait_5s(
        self, world: str, reason_log: str, abort_on_user_input: bool
    ) -> bool:
        """Pipne 3x, vypise upozorneni do logu a pocka 5 s pred prepnutim do CB / vytazenim okna."""
        ltr = self.resolve_world(world)
        start_m = time.monotonic()
        if reason_log:
            self.log(reason_log)
        self.play_triple_warning_beep()
        deadline = start_m + PRE_SWITCH_WARNING_SEC
        while time.monotonic() < deadline:
            if (
                not self._running
                or not self.auto_toggle
                or self._cb_calib_busy
                or not self.scheduler.is_world_watched(ltr)
            ):
                return False
            if ltr != "H" and self.scheduler.is_world_watched("H"):
                _, h_cmd, h_unl, _ = self.scheduler._read_world_live_state("H", time.time())
                if self.scheduler._is_h_demanding_preemption(h_cmd, h_unl):
                    return False
            if abort_on_user_input and (
                self.ctrl.is_lbutton_pressed() or get_system_idle_seconds() < 3.0
            ):
                with self._lock:
                    self._world_peek_snooze_until[ltr] = time.monotonic() + 120.0
                self.log(
                    f"⏸️ Přepnutí {get_world_spec(ltr)['title']} do mapy CB odloženo (zaznamenána aktivita u PC)"
                )
                return False
            rem = deadline - time.monotonic()
            if rem > 0:
                time.sleep(min(0.12, rem))
        return bool(
            self._running
            and self.auto_toggle
            and not self._cb_calib_busy
            and self.scheduler.is_world_watched(ltr)
        )

    def _check_prefight_1min_warnings_and_wake(
        self, chosen_hwnd: int, chosen_cmd: str
    ) -> None:
        """1 minutu (+ 5 s predstih) pred bojem 3x pipne i v otevrene mape CB a pri minimalizaci po 5 s vytahne okno."""
        if not self.auto_toggle:
            return
        exec_w = self.scheduler.exec_world or self.active_world
        for w in self.scheduler.ordered_watched():
            tel, _ = self._get_world_tel_pair(w)
            if str(tel.get("activeMap") or "") != "gg":
                continue
            unlock_in, raw_next_unlock, _ = self._get_world_unlock_timing(w)
            if not (12.0 < unlock_in <= PRE_FIGHT_WARN_LEAD_SEC and raw_next_unlock > 0.0):
                continue
            with self._lock:
                prev_ep = float(self._warned_prefight_epoch.get(w, 0.0))
                if abs(raw_next_unlock - prev_ep) <= 8.0:
                    continue
                self._warned_prefight_epoch[w] = raw_next_unlock

            spec = get_world_spec(w)
            can_wake_now = bool(
                w == exec_w
                and chosen_hwnd
                and chosen_cmd.startswith("WAIT:")
                and self.config.get("auto_wake_browser", True)
                and not self.ctrl.is_foe_foreground(chosen_hwnd)
            )
            if can_wake_now:
                msg = f"🔔 Boj na {spec['title']} za ~1 min — za 5 s aktivuji okno mapy CB..."
                if self._warn_3x_and_wait_5s(w, msg, abort_on_user_input=False):
                    cur_h = self.ctrl.find_foe_window(w)[0] or chosen_hwnd
                    if cur_h:
                        self._ensure_foe_active(cur_h, "Boj v CB za 1 minutu")
            else:
                self.log(f"🔔 Upozornění: Boj na {spec['title']} začíná za ~{int(round(unlock_in))} s!")
                threading.Thread(target=self.play_triple_warning_beep, daemon=True).start()

    def should_auto_enter_cb_now(self, world: str | None = None) -> bool:
        """Rozhodne, zda hlidany svet lezici ve meste (WAIT:MIMO_CB) ma Dispecer automaticky prepnout do mapy CB."""
        if not self.auto_toggle or self._cb_nav_busy or self._cb_calib_busy:
            return False
        if is_cb_off_season_break():
            return False
        ki = getattr(self, "ki", None)
        if ki is not None and getattr(ki, "active", False):
            return False
        cbt = getattr(self, "cb_trial", None)
        if cbt is not None and (getattr(cbt, "_busy", False) or getattr(cbt, "_next_day_busy", False)):
            return False
        wd = getattr(self, "watchdog", None)
        if wd is not None and bool(wd.get_status_dict().get("restarting")):
            return False

        ltr = self.resolve_world(world)
        if not self.scheduler.is_world_watched(ltr):
            return False

        mono = time.monotonic()
        now_ep = time.time()
        with self._lock:
            wtel = self._worlds_telemetry.get(ltr) or {}
            has_known_map = bool(str(wtel.get("mapId") or "").strip())
            raw_next_unlock = float(wtel.get("nextUnlockEpochSec") or 0.0)
            fails = int(self._world_auto_enter_fails.get(ltr, 0))
            last_try = float(self._world_auto_enter_at.get(ltr, 0.0))
            arm_mono, arm_immediate = self._world_armed_at.get(ltr, (0.0, False))
            left_mono = float(self._world_left_cb_at.get(ltr, 0.0))
            city_since = float(self._world_city_since.get(ltr, 0.0))
            snooze_until = float(self._world_peek_snooze_until.get(ltr, 0.0))

        cooldown = 20.0 if fails == 0 else (45.0 if fails == 1 else (90.0 if fails == 2 else 180.0))
        if last_try > 0.0 and (mono - last_try) < cooldown:
            return False
        if snooze_until > 0.0 and mono < snooze_until:
            return False

        has_future_lock = raw_next_unlock > (now_ep + PRE_FIGHT_WARN_LEAD_SEC)

        # 1) Uzivatel prave rucne zapnul F9 u sveta ve meste: vstoupit hned jen pokud mapa CB jeste neni nactena
        #    nebo v ni neni zadny znamy budouci zamek (pokud zamek za > 1 min zname, pockame az na 1 min pred bojem).
        if arm_immediate and fails == 0 and 0.45 <= (mono - arm_mono) <= 14.0 and left_mono <= arm_mono:
            if not has_known_map or not has_future_lock:
                return True

        # Pro automaticke kontroly vyzadujeme klid mysi a klavesnice >= 20 s
        if self.ctrl.is_lbutton_pressed() or get_system_idle_seconds() < CITY_IDLE_USER_MIN_SEC:
            return False

        # 2) Pokud zalozka od otevreni prohlizece jeste vubec nenacetla mapu CB (mapId == ""), nacist ji pri necinnosti
        if not has_known_map:
            return True

        # 3) Pravidelne nahlednuti do mapy CB jednou za 20 minut pobytu ve meste pri necinnosti
        if city_since <= 0.0 or (mono - city_since) < CITY_IDLE_PEEK_INTERVAL_SEC:
            return False
        if last_try >= city_since and fails == 0 and (mono - last_try) < CITY_IDLE_PEEK_INTERVAL_SEC:
            return False
        return True

    def _auto_enter_cb_from_city_step(
        self, world: str, hwnd: int, urgent: bool, target_hint: str = ""
    ) -> None:
        ltr = self.resolve_world(world)
        spec = get_world_spec(ltr)
        mono = time.monotonic()
        with self._lock:
            wtel = self._worlds_telemetry.get(ltr) or {}
            has_known_map = bool(str(wtel.get("mapId") or "").strip())
            arm_mono, arm_immediate = self._world_armed_at.get(ltr, (0.0, False))
            left_mono = float(self._world_left_cb_at.get(ltr, 0.0))
            fails = int(self._world_auto_enter_fails.get(ltr, 0))

        is_fresh_manual_arm = bool(
            not urgent
            and arm_immediate
            and fails == 0
            and (mono - arm_mono) <= 15.0
            and left_mono <= arm_mono
        )

        if urgent:
            unlock_in, raw_next_unlock, has_eligible_now = self._get_world_unlock_timing(ltr)
            if raw_next_unlock > 0.0:
                with self._lock:
                    self._warned_prefight_epoch[ltr] = raw_next_unlock
            t_lbl = f" ({target_hint})" if target_hint else ""
            if has_eligible_now or unlock_in <= 9.0:
                self.log(f"⚡ Terč v CB{t_lbl} je již otevřený — 3× pípám a ihned přepínám {spec['title']} do mapy CB...")
                self.play_triple_warning_beep()
            else:
                msg = (
                    f"🔔 Boj na {spec['title']}{t_lbl} za ~1 min — za 5 s přepínám z města do mapy CB..."
                )
                if not self._warn_3x_and_wait_5s(ltr, msg, abort_on_user_input=False):
                    return
        elif is_fresh_manual_arm:
            self.log(f"⚔️ {spec['title']} má nově zapnuté F9 mimo mapu CB — otevírám Cechovní bitvy z města...")
        else:
            if has_known_map:
                msg = f"🔔 Pravidelná kontrola CB (20 min ve městě) — za 5 s přepínám {spec['title']} do mapy CB..."
            else:
                msg = f"🔔 Načtení mapy CB při nečinnosti — za 5 s přepínám {spec['title']} z města do mapy CB..."
            if not self._warn_3x_and_wait_5s(ltr, msg, abort_on_user_input=True):
                return

        with self._lock:
            self._world_auto_enter_at[ltr] = time.monotonic()
            arm_m, _ = self._world_armed_at.get(ltr, (0.0, False))
            self._world_armed_at[ltr] = (arm_m, False)

        res = self.enter_cb_from_city(ltr)
        if res in ("entered_cb", "already_in_cb"):
            with self._lock:
                self._world_auto_enter_fails.pop(ltr, None)
                self._world_left_cb_at.pop(ltr, None)
                self._world_city_since.pop(ltr, None)
                self._world_peek_snooze_until.pop(ltr, None)
            time.sleep(0.85)
            cur_h = self.ctrl.find_foe_window(ltr)[0] or hwnd
            if cur_h and self.ctrl.is_foe_foreground(cur_h):
                self._sync_monitor_for_hwnd(cur_h)
                self.invalidate_camera_state()
                self.close_any_center_dialogs(3)
                self.zoom_out_map()
                self.move_camera_to_stop("LT")
        else:
            with self._lock:
                self._world_auto_enter_fails[ltr] = int(self._world_auto_enter_fails.get(ltr, 0)) + 1

    def _ensure_foe_active(self, hwnd: int, reason: str) -> bool:
        if not hwnd:
            return False
        self.ctrl.wake_displays()
        self._sync_monitor_for_hwnd(hwnd)
        if self.ctrl.is_foe_foreground(hwnd):
            return True
        if not self.config.get("auto_wake_browser", True):
            return False
        now = time.monotonic()
        if (now - self.last_wake_attempt_at) >= 1.2:
            self.last_wake_attempt_at = now
            self.ctrl.beep(660, 45)
            w_lbl = get_world_spec(self.scheduler.exec_world or self.active_world)["title"]
            self.log(f"{reason} — aktivuji okno ({w_lbl}) z pozadi")
        ok = self.ctrl.bring_to_foreground(hwnd)
        if ok:
            self.woke_from_background = True
        return ok

    def _autopilot_loop(self) -> None:
        while self._running:
            try:
                if self._cb_nav_busy or self._cb_calib_busy:
                    time.sleep(0.12)
                    continue
                self.sync_wake_lock()
                if self.manual_toggle:
                    fg_w = self.scheduler.detect_foreground_foe_world()
                    hwnd, _, _ = self.ctrl.find_foe_window(fg_w)
                    self._sync_monitor_for_hwnd(hwnd)
                    self.ctrl.ensure_r_down()
                    self._click_local(random.choice((941, 944)), 824, hold_ms=random.randint(10, 20))
                    time.sleep(random.uniform(0.055, 0.085))
                    continue

                hwnd, cmd = self.scheduler.resolve_step_command(in_action_step=False)
                if not cmd:
                    self.last_helper_cmd = ""
                    self.ctrl.release_r()
                    time.sleep(0.14)
                    continue
                if cmd.startswith("CHAT_MANUAL:"):
                    self.ctrl.release_r()
                    man_w = self.active_world
                    c_sig = f"{man_w}:{cmd}"
                    if c_sig != self.last_chat_sig or (time.monotonic() - self.last_chat_attempt_at) >= 3.5:
                        self.last_chat_sig, self.last_chat_attempt_at = c_sig, time.monotonic()
                        self.announce_cb_chat_targets(hwnd, man_w, manual=True)
                    time.sleep(0.15)
                    continue
                if cmd.startswith(("CALIB:", "TEST:")):
                    cal_w = self.active_world
                    if self.is_world_watched(cal_w):
                        self.set_auto_toggle(False, world=cal_w)
                    self.ctrl.release_r()
                    self.invalidate_camera_state()
                    self._execute_calib_or_test(hwnd, cmd)
                    time.sleep(0.12)
                    continue
                if not self.auto_toggle:
                    self.last_helper_cmd = cmd
                    time.sleep(0.14)
                    continue
                self._check_prefight_1min_warnings_and_wake(hwnd, cmd)
                if cmd.startswith("CHAT:"):
                    self.ctrl.release_r()
                    exec_w = self.scheduler.exec_world or self.active_world
                    if self.was_in_fight and hwnd and self.ctrl.is_foe_foreground(hwnd):
                        self.close_after_fight()
                    c_sig = f"{exec_w}:{cmd}"
                    if c_sig != self.last_chat_sig or (time.monotonic() - self.last_chat_attempt_at) >= 6.0:
                        self.last_chat_sig, self.last_chat_attempt_at = c_sig, time.monotonic()
                        self.announce_cb_chat_targets(hwnd, exec_w, manual=False)
                    else:
                        time.sleep(0.12)
                    continue
                if cmd.startswith("ENTER_CB:"):
                    self.ctrl.release_r()
                    self.invalidate_camera_state()
                    exec_w = self.scheduler.exec_world or self.active_world
                    hint = cmd.split(":", 1)[1] if ":" in cmd else ""
                    self._auto_enter_cb_from_city_step(exec_w, hwnd, urgent=True, target_hint=hint)
                    time.sleep(0.18)
                    continue
                if cmd == "WAIT:MIMO_CB":
                    self.ctrl.release_r()
                    self.invalidate_camera_state()
                    exec_w = self.scheduler.exec_world or self.active_world
                    if self.should_auto_enter_cb_now(exec_w):
                        self._auto_enter_cb_from_city_step(exec_w, hwnd, urgent=False)
                    time.sleep(0.15)
                    continue
                if not cmd.startswith("NEXT:"):
                    self.last_handled_next = ""

                if cmd.startswith("FIGHT:"):
                    if not self._ensure_foe_active(hwnd, "Zahajuji boj"):
                        time.sleep(0.08)
                        continue
                    self.was_in_fight = True
                    self.last_open_sig, self.last_build_sig, self.last_signal_sig, self.manual_dialog_latched = "", "", "", False
                    self.reset_prep_state()
                    self.last_auto_action_at = time.monotonic()
                    self.fight_tick_counter += 1
                    if self.fight_tick_counter % 8 == 0 and self.dismiss_modal_popup_if_open(True) > 0:
                        self.close_any_center_dialogs(5)
                        time.sleep(0.08)
                        continue
                    self.ctrl.ensure_r_down()
                    self._click_local(random.randint(FIGHT_X1, FIGHT_X2), random.randint(FIGHT_Y1, FIGHT_Y2), hold_ms=random.randint(11, 21))
                    time.sleep(random.uniform(0.052, 0.080))
                    continue

                self.ctrl.release_r()
                self.fight_tick_counter = 0

                if cmd.startswith("PREP:"):
                    if not self._ensure_foe_active(hwnd, "Priprava kamery na sektor"):
                        time.sleep(0.08)
                        continue
                    self.manual_dialog_latched, self.last_open_sig, self.last_build_sig, self.last_signal_sig = False, "", "", ""
                    if self.was_in_fight:
                        self.close_after_fight()
                    pm = PREP_RE.match(cmd)
                    if pm:
                        pid, p_stop, px, py = int(pm.group(1)), pm.group(2), int(pm.group(3)), int(pm.group(4))
                        p_sig = f"{pid}:{p_stop}:{px}:{py}"
                        if pid == self.blocked_ignore_id and time.monotonic() < self.blocked_ignore_until:
                            time.sleep(0.08)
                            continue
                        if p_sig != self.prepped_sig:
                            self.prepare_camera_for_sector(hwnd, p_sig, p_stop, px, py)
                        else:
                            time.sleep(0.02)
                    else:
                        time.sleep(0.045)
                    continue

                if cmd.startswith("OPEN:"):
                    om = OPEN_RE.match(cmd)
                    if not om:
                        time.sleep(0.08)
                        continue
                    tid, stop_c, tx, ty = int(om.group(1)), om.group(2), int(om.group(3)), int(om.group(4))
                    if tid != self.blocked_ignore_id:
                        self.blocked_ignore_id, self.blocked_ignore_until = -1, 0.0
                    elif time.monotonic() < self.blocked_ignore_until:
                        if hwnd and self.ctrl.is_foe_foreground(hwnd):
                            self._sync_monitor_for_hwnd(hwnd)
                            self.scanner.refresh_snapshot()
                            if self.scanner.is_center_dialog_open():
                                self.close_any_center_dialogs(4)
                        time.sleep(0.09)
                        continue
                    if not self._ensure_foe_active(hwnd, "Oteviram sektor k utoku"):
                        time.sleep(0.08)
                        continue
                    self.manual_dialog_latched, self.last_build_sig, self.last_signal_sig = False, "", ""
                    if self.was_in_fight:
                        self.close_after_fight()
                    sig = f"{tid}:{stop_c}:{tx}:{ty}"
                    if sig != self.last_open_sig or (time.monotonic() - self.last_open_attempt_at) >= 1.8:
                        self.last_open_sig, self.last_open_attempt_at = sig, time.monotonic()
                        self.open_sector_and_start_attack(hwnd, tid, stop_c, tx, ty)
                    else:
                        time.sleep(0.045)
                    continue

                if cmd.startswith("BUILD:"):
                    if not self._ensure_foe_active(hwnd, "Stavba Polniho tabora po bojich"):
                        time.sleep(0.08)
                        continue
                    self.manual_dialog_latched, self.last_open_sig, self.last_signal_sig = False, "", ""
                    if self.was_in_fight:
                        self.close_after_fight()
                    bm = BUILD_RE.match(cmd)
                    if bm:
                        bid, b_stop = int(bm.group(1)), bm.group(2)
                        bx, by, b_need = int(bm.group(3)), int(bm.group(4)), int(bm.group(5))
                        b_sig = f"{bid}:{b_stop}:{bx}:{by}"
                        if bid == self.blocked_build_id and time.monotonic() < self.blocked_build_until:
                            time.sleep(0.09)
                            continue
                        if b_sig != self.last_build_sig or (time.monotonic() - self.last_build_attempt_at) >= 4.5:
                            self.last_build_sig, self.last_build_attempt_at = b_sig, time.monotonic()
                            self.build_camp_in_sector(hwnd, bid, b_stop, bx, by, b_need)
                        else:
                            time.sleep(0.075)
                    else:
                        time.sleep(0.08)
                    continue

                if cmd.startswith("SIGNAL:"):
                    sm = SIGNAL_RE.match(cmd)
                    if not sm:
                        time.sleep(0.08)
                        continue
                    s_mode, sid, s_stop = sm.group(1), int(sm.group(2)), sm.group(3)
                    sx, sy = int(sm.group(4)), int(sm.group(5))
                    reason_map = {
                        "MARK": "Značení 20% sektoru terčem",
                        "UNMARK": "Odznačení neplatného terče",
                        "HOLD_STOP": "Stopka před zavřením (Střed 1–2)",
                        "UNSTOP": "Uvolnění stopky pro zavření (Střed 1–2)",
                    }
                    reason_txt = reason_map.get(s_mode, "Úprava značky sektoru")
                    if not self._ensure_foe_active(hwnd, reason_txt):
                        time.sleep(0.08)
                        continue
                    self.manual_dialog_latched, self.last_open_sig, self.last_build_sig = False, "", ""
                    if self.was_in_fight:
                        self.close_after_fight()
                    s_sig = f"{s_mode}:{sid}:{s_stop}:{sx}:{sy}"
                    if s_sig != self.last_signal_sig or (time.monotonic() - self.last_signal_attempt_at) >= 2.2:
                        self.last_signal_sig, self.last_signal_attempt_at = s_sig, time.monotonic()
                        self.set_province_target_signal(
                            hwnd, sid, s_stop, sx, sy, want_mark=(s_mode == "MARK"), mode=s_mode
                        )
                    else:
                        time.sleep(0.065)
                    continue

                if cmd.startswith("NEXT:"):
                    self.manual_dialog_latched, self.last_open_sig, self.last_build_sig, self.last_signal_sig = False, "", "", ""
                    if hwnd and self.ctrl.is_foe_foreground(hwnd):
                        self._sync_monitor_for_hwnd(hwnd)
                        if self.was_in_fight or cmd != self.last_handled_next:
                            self.last_handled_next = cmd
                            self.close_after_fight()
                        else:
                            self.scanner.refresh_snapshot()
                            if self.scanner.is_center_dialog_open():
                                self.close_any_center_dialogs(4)
                    time.sleep(0.045)
                    continue

                if cmd.startswith("STOP:"):
                    self.manual_dialog_latched = False
                    stop_w = self.scheduler.exec_world or self.active_world
                    if hwnd and self.ctrl.is_foe_foreground(hwnd):
                        self._sync_monitor_for_hwnd(hwnd)
                        if self.was_in_fight:
                            time.sleep(0.32)
                        self.close_after_fight()
                    self.set_auto_toggle(False, world=stop_w)
                    self.log(f"Autopilot STOP ({stop_w}): {cmd[5:]}")
                    continue

                if self.was_in_fight and hwnd and self.ctrl.is_foe_foreground(hwnd):
                    self._sync_monitor_for_hwnd(hwnd)
                    time.sleep(0.24)
                    self.close_after_fight()
                if self.ctrl.is_lbutton_pressed():
                    self.known_camera_stop = ""

                ignore_wait = ("WAIT:MIMO_CB", "WAIT:OSLABENI_NEZNAME", "WAIT:PREEMPT_SYNC", "WAIT:POTVRZENI_SEKTORU")
                if ((cmd.startswith("WAIT:") and cmd not in ignore_wait) or cmd == "IDLE:JEN_OBLEHY") and hwnd:
                    self._sync_monitor_for_hwnd(hwnd)
                    if self._try_click_manual_province_attack(hwnd):
                        continue
                    if (
                        self.woke_from_background
                        and len(self.get_watched_worlds()) <= 1
                        and self.config.get("auto_minimize_after_fight", False)
                        and (time.monotonic() - self.last_auto_action_at) > 4.0
                    ):
                        self.woke_from_background = False
                        self.ctrl.minimize_window(hwnd)
                else:
                    self.manual_dialog_latched = False
                time.sleep(0.065)
            except Exception as exc:
                self.ctrl.release_r()
                self.log(f"Chyba smycky: {exc}")
                time.sleep(0.25)

    def _hotkey_loop(self) -> None:
        if not IS_WIN:
            return
        u32 = ctypes.windll.user32
        reg_f9 = bool(u32.RegisterHotKey(None, HK_ID_F9, MOD_NOREPEAT, VK_F9))
        reg_sf9 = bool(u32.RegisterHotKey(None, HK_ID_SHIFT_F9, MOD_SHIFT | MOD_NOREPEAT, VK_F9))
        reg_f8 = bool(u32.RegisterHotKey(None, HK_ID_F8, MOD_NOREPEAT, VK_F8))
        reg_f7 = bool(u32.RegisterHotKey(None, HK_ID_F7, MOD_NOREPEAT, VK_F7))
        reg_ce = bool(u32.RegisterHotKey(None, HK_ID_CTRL_ESC, MOD_CONTROL | MOD_NOREPEAT, VK_ESCAPE))

        msg = wintypes.MSG()
        prev_ce, prev_f9, prev_f8, prev_f7 = False, False, False, False
        try:
            while self._running:
                while u32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 1):
                    if msg.message == WM_HOTKEY:
                        hk_id = int(msg.wParam)
                        if hk_id == HK_ID_F9:
                            self.set_auto_toggle(None, from_hotkey=True)
                        elif hk_id == HK_ID_SHIFT_F9:
                            self.toggle_manual_clicker()
                        elif hk_id == HK_ID_F8:
                            threading.Thread(target=self.align_map_lt_manual, daemon=True).start()
                        elif hk_id == HK_ID_F7:
                            threading.Thread(target=self.calibrate_cb_building, daemon=True).start()
                        elif hk_id == HK_ID_CTRL_ESC:
                            self.emergency_stop("Ctrl+Esc")

                ctrl_down = bool(u32.GetAsyncKeyState(VK_CONTROL) & 0x8000)
                shift_down = bool(u32.GetAsyncKeyState(VK_SHIFT) & 0x8000)
                esc_down = bool(u32.GetAsyncKeyState(VK_ESCAPE) & 0x8000)
                now_ce = ctrl_down and esc_down
                if now_ce and not prev_ce and not reg_ce:
                    self.emergency_stop("Ctrl+Esc")
                prev_ce = now_ce

                if not reg_f9 or not reg_sf9:
                    f9_down = bool(u32.GetAsyncKeyState(VK_F9) & 0x8000)
                    if f9_down and not prev_f9:
                        self.toggle_manual_clicker() if shift_down else self.set_auto_toggle(None, from_hotkey=True)
                    prev_f9 = f9_down
                if not reg_f8:
                    f8_down = bool(u32.GetAsyncKeyState(VK_F8) & 0x8000)
                    if f8_down and not prev_f8:
                        threading.Thread(target=self.align_map_lt_manual, daemon=True).start()
                    prev_f8 = f8_down
                if not reg_f7:
                    f7_down = bool(u32.GetAsyncKeyState(VK_F7) & 0x8000)
                    if f7_down and not prev_f7:
                        threading.Thread(target=self.calibrate_cb_building, daemon=True).start()
                    prev_f7 = f7_down
                time.sleep(0.035)
        finally:
            for hid, ok in ((HK_ID_F9, reg_f9), (HK_ID_SHIFT_F9, reg_sf9), (HK_ID_F8, reg_f8), (HK_ID_F7, reg_f7), (HK_ID_CTRL_ESC, reg_ce)):
                if ok:
                    u32.UnregisterHotKey(None, hid)
