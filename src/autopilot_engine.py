# STAVITEL_WIN_APP: PmCbDispecer
"""Hlavni autopilot engine, telemetrie, vstup/kalibrace CB (F7) a zkratky F9/F8/F7/Ctrl+Esc."""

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
from src.win32_input import IS_WIN, Win32Controller
from src.win32_pixels import ScreenScanner

MOD_CONTROL, MOD_SHIFT, MOD_NOREPEAT, WM_HOTKEY = 0x0002, 0x0004, 0x4000, 0x0312
VK_ESCAPE, VK_SPACE, VK_CONTROL, VK_SHIFT = 0x1B, 0x20, 0x11, 0x10
VK_F7, VK_F8, VK_F9 = 0x76, 0x77, 0x78
HK_ID_F9, HK_ID_SHIFT_F9, HK_ID_F8, HK_ID_CTRL_ESC, HK_ID_F7 = 101, 102, 103, 104, 105

OPEN_RE = re.compile(r"^OPEN:(\d+):([A-Z0-9_]+):(-?\d+):(-?\d+)$")
PREP_RE = re.compile(r"^PREP:(\d+):([A-Z0-9_]+):(-?\d+):(-?\d+)$")
BUILD_RE = re.compile(r"^BUILD:(\d+):([A-Z0-9_]+):(-?\d+):(-?\d+):(\d+)$")


class _CURSOR_PT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_int32), ("y", ctypes.c_int32)]


def get_config_path() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    cfg_dir = os.path.join(base, "PmCbDispecer")
    os.makedirs(cfg_dir, exist_ok=True)
    return os.path.join(cfg_dir, "config.json")


class AutopilotEngine(AutopilotActionsMixin):
    """Spojuje Win32 klikac bez Esc, telemetrii z 05-local-bridge.js, probouzeni Chrome a vstup do CB."""

    def __init__(self) -> None:
        self.ctrl = Win32Controller()
        self.scanner = ScreenScanner()
        self._lock = threading.RLock()
        self._running = True
        self.config = self._load_config()

        self.auto_toggle = False
        self.manual_toggle = False
        self.was_in_fight = False
        self.manual_dialog_latched = False
        self._cb_nav_busy = False
        self._cb_calib_busy = False
        self.last_helper_cmd = ""
        self.last_open_sig, self.last_open_attempt_at = "", 0.0
        self.last_build_sig, self.last_build_attempt_at = "", 0.0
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
        self.engine_note = "Pripraveno — cekam na F9 nebo pokyn z mobilu"
        self.last_cmd_seen = "IDLE"

        self.telemetry: dict[str, Any] = {}
        self.telemetry_at = 0.0
        self._pending_browser_patch: dict[str, Any] = {}
        self._logs: list[str] = []

        self._worker_thread = threading.Thread(target=self._autopilot_loop, daemon=True)
        self._hotkey_thread = threading.Thread(target=self._hotkey_loop, daemon=True)

    def _load_config(self) -> dict[str, Any]:
        defaults = {
            "port": 17580,
            "default_foe_url": "https://cz8.forgeofempires.com/game/index",
            "auto_wake_browser": True,
            "auto_minimize_after_fight": False,
            "theme_mode": "auto",
            "cb_entry_x": DEFAULT_CB_ENTRY_X,
            "cb_entry_y": DEFAULT_CB_ENTRY_Y,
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

    def start(self) -> None:
        self._worker_thread.start()
        self._hotkey_thread.start()
        self.log("Server i klavesove zkratky aktivni (F9 / Shift+F9 / F8 / F7 / Ctrl+Esc)")

    def shutdown(self) -> None:
        self._running = False
        self.auto_toggle = False
        self.manual_toggle = False
        self.ctrl.release_r()
        self.ctrl.disable_wake_lock()
        self.scanner.cleanup()

    def ingest_telemetry(self, payload: dict[str, Any]) -> dict[str, Any]:
        with self._lock:
            self.telemetry = payload
            self.telemetry_at = time.time()
            world_url = str(payload.get("worldUrl") or "").strip()
            if world_url.startswith("http") and self.config.get("default_foe_url") != world_url:
                self.config["default_foe_url"] = world_url
                self.save_config()
            patch = dict(self._pending_browser_patch)
            self._pending_browser_patch.clear()
            patch["pcAutoToggle"] = self.auto_toggle
            return {"ok": True, "patch": patch}

    def queue_browser_patch(self, patch: dict[str, Any]) -> None:
        with self._lock:
            self._pending_browser_patch.update(patch)

    def get_status_snapshot(self) -> dict[str, Any]:
        hwnd, title, title_cmd = self.ctrl.find_foe_window()
        mon_x, mon_y, mon_w, mon_h = self.ctrl.get_monitor_rect(hwnd)
        with self._lock:
            tel = dict(self.telemetry)
            tel_age = (time.time() - self.telemetry_at) if self.telemetry_at > 0 else 9999.0
            bridge_online = tel_age < 4.5
            cmd = (str(tel.get("cmd") or "") if bridge_online else "") or title_cmd or self.last_cmd_seen or "IDLE"
            in_cb = (str(tel.get("activeMap") or "") == "gg") if bridge_online else bool(cmd not in ("WAIT:MIMO_CB", "IDLE"))
            return {
                "autoToggle": self.auto_toggle,
                "manualToggle": self.manual_toggle,
                "bridgeOnline": bridge_online,
                "inCbMap": in_cb,
                "telemetryAgeSec": round(tel_age, 1),
                "foeWindowFound": bool(hwnd),
                "foeForeground": self.ctrl.is_foe_foreground(hwnd) if hwnd else False,
                "monitor": {"x": mon_x, "y": mon_y, "w": mon_w, "h": mon_h},
                "cmd": cmd,
                "windowTitle": title,
                "engineNote": self.engine_note,
                "logs": list(self._logs[-18:]),
                "config": dict(self.config),
                "telemetry": tel,
            }

    def capture_preview_jpeg(self) -> bytes:
        hwnd, _, _ = self.ctrl.find_foe_window()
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

    def set_auto_toggle(self, enabled: bool | None = None, from_remote: bool = False) -> bool:
        self.manual_toggle = False
        self.auto_toggle = (not self.auto_toggle) if enabled is None else bool(enabled)
        if not self.auto_toggle:
            self.ctrl.release_r()
            self.reset_prep_state()
            self.was_in_fight, self.manual_dialog_latched, self.woke_from_background = False, False, False
            self.sync_wake_lock()
            if from_remote:
                self.queue_browser_patch({"armed": False})
            self.ctrl.beep(420, 110)
            self.log("CB Autopilot VYPNUT (F9) — spanek PC povolen")
            return False

        self.ctrl.enable_wake_lock()
        self.invalidate_camera_state()
        self.last_open_sig, self.last_open_attempt_at = "", 0.0
        self.last_build_sig, self.last_build_attempt_at = "", 0.0
        self.last_handled_next = ""
        self.blocked_ignore_id, self.blocked_ignore_until = -1, 0.0
        self.blocked_build_id, self.blocked_build_until = -1, 0.0
        self.fight_tick_counter = 0
        self.manual_dialog_latched, self.was_in_fight = False, False
        self.queue_browser_patch({"armed": True})
        self.ctrl.beep(740, 80)
        self.ctrl.beep(980, 100)
        self.log("CB Autopilot ZAPNUT (F9) — hlidam mapu i na pozadi")
        return True

    def toggle_manual_clicker(self) -> bool:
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
        self.auto_toggle, self.manual_toggle = False, False
        self.was_in_fight, self.manual_dialog_latched, self.woke_from_background = False, False, False
        self.invalidate_camera_state()
        self.ctrl.release_r()
        self.ctrl.disable_wake_lock()
        self.queue_browser_patch({"armed": False})
        self.ctrl.beep(350, 150)
        self.log(f"NOUZOVE ZASTAVENI ({source}) — klavesa R uvolnena")

    def align_map_lt_manual(self) -> None:
        hwnd, _, _ = self.ctrl.find_foe_window()
        if hwnd:
            self._sync_monitor_for_hwnd(hwnd)
            self.ctrl.bring_to_foreground(hwnd)
        self.ctrl.release_r()
        self.invalidate_camera_state()
        self.close_any_center_dialogs(5)
        self.zoom_out_map()
        self.move_camera_to_stop("LT")
        self.ctrl.beep(760, 70)
        self.log("Mapa srovnana na horni-levy doraz LT (F8)")

    def wake_or_launch_foe(self) -> str:
        hwnd, _, _ = self.ctrl.find_foe_window()
        if hwnd:
            self._sync_monitor_for_hwnd(hwnd)
            self.ctrl.bring_to_foreground(hwnd)
            self.log("Okno prohlizece s FoE vytazeno do popredi")
            return "woken"
        url = str(self.config.get("default_foe_url") or "https://cz8.forgeofempires.com/game/index")
        self.ctrl.launch_browser_foe(url)
        self.log(f"Spoustim Chrome na {url}")
        return "launched"

    def calibrate_cb_building(self) -> None:
        """Jednorazova kalibrace pozice budovy CB ve meste (F7 -> najet mysi -> Mezernik)."""
        if self._cb_calib_busy:
            return
        self._cb_calib_busy = True
        try:
            if self.auto_toggle:
                self.set_auto_toggle(False)
            hwnd, _, _ = self.ctrl.find_foe_window()
            if not hwnd:
                self.log("Kalibrace CB (F7): Nejprve otevri FoE ve meste")
                self.ctrl.beep(360, 140)
                return
            mx, my, _, _ = self._sync_monitor_for_hwnd(hwnd)
            self.ctrl.bring_to_foreground(hwnd)
            time.sleep(0.22)
            if self._is_already_in_cb(self._get_current_command()[1]):
                self.log("Kalibrace CB (F7): Prepni hru do mesta (mimo CB) a stiskni F7 znovu")
                self.ctrl.beep(380, 140)
                return
            self._align_city_to_rt_for_cb(hwnd)
            self._move_local(
                int(self.config.get("cb_entry_x") or DEFAULT_CB_ENTRY_X),
                int(self.config.get("cb_entry_y") or DEFAULT_CB_ENTRY_Y),
            )
            self.ctrl.beep(780, 80)
            self.log("Kalibrace CB (F7): Najed mysi na budovu Cechovnich bitev a stiskni MEZERNIK")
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
                    self.config["cb_entry_x"], self.config["cb_entry_y"] = lx, ly
                    self.save_config()
                    self.ctrl.beep(880, 80)
                    self.ctrl.beep(1160, 110)
                    self.log(f"Pozice budovy CB ulozena: X={lx}, Y={ly}")
                    return
                time.sleep(0.03)
            self.log("Kalibrace budovy CB vyprsela (25 s bez stisku Mezerniku)")
        finally:
            self._cb_calib_busy = False

    def _get_current_command(self) -> tuple[int, str]:
        hwnd, _, title_cmd = self.ctrl.find_foe_window()
        with self._lock:
            bridge_fresh = (time.time() - self.telemetry_at) < 3.2
            tel_cmd = str(self.telemetry.get("cmd") or "") if bridge_fresh else ""
            next_unlock = float(self.telemetry.get("nextUnlockEpochSec") or 0.0) if bridge_fresh else 0.0
        cmd = tel_cmd or title_cmd
        if cmd:
            self.last_cmd_seen = cmd
        if (
            self.auto_toggle
            and hwnd
            and self.config.get("auto_wake_browser", True)
            and next_unlock > 0
            and 0.0 < (next_unlock - time.time()) <= 7.2
            and not self.ctrl.is_foe_foreground(hwnd)
        ):
            self._ensure_foe_active(hwnd, "Blizi se odemceni terce")
        return hwnd, cmd

    def _ensure_foe_active(self, hwnd: int, reason: str) -> bool:
        if not hwnd:
            return False
        self._sync_monitor_for_hwnd(hwnd)
        if self.ctrl.is_foe_foreground(hwnd):
            return True
        if not self.config.get("auto_wake_browser", True):
            return False
        now = time.monotonic()
        if (now - self.last_wake_attempt_at) >= 1.2:
            self.last_wake_attempt_at = now
            self.ctrl.beep(660, 45)
            self.log(f"{reason} — aktivuji okno FoE z pozadi")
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
                    hwnd, _, _ = self.ctrl.find_foe_window()
                    self._sync_monitor_for_hwnd(hwnd)
                    self.ctrl.ensure_r_down()
                    self._click_local(random.choice((941, 944)), 824, hold_ms=random.randint(10, 20))
                    time.sleep(random.uniform(0.055, 0.085))
                    continue

                hwnd, cmd = self._get_current_command()
                if not cmd:
                    self.last_helper_cmd = ""
                    self.ctrl.release_r()
                    time.sleep(0.14)
                    continue
                if cmd.startswith(("CALIB:", "TEST:")):
                    if self.auto_toggle:
                        self.auto_toggle = False
                        self.ctrl.release_r()
                        self.invalidate_camera_state()
                        self.sync_wake_lock()
                    self._execute_calib_or_test(hwnd, cmd)
                    time.sleep(0.12)
                    continue
                if not self.auto_toggle:
                    self.last_helper_cmd = cmd
                    time.sleep(0.14)
                    continue
                if cmd == "WAIT:MIMO_CB":
                    self.ctrl.release_r()
                    self.invalidate_camera_state()
                    time.sleep(0.15)
                    continue
                if not cmd.startswith("NEXT:"):
                    self.last_handled_next = ""

                if cmd.startswith("FIGHT:"):
                    if not self._ensure_foe_active(hwnd, "Zahajuji boj"):
                        time.sleep(0.08)
                        continue
                    self.was_in_fight = True
                    self.last_open_sig, self.last_build_sig, self.manual_dialog_latched = "", "", False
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
                    self.manual_dialog_latched, self.last_open_sig, self.last_build_sig = False, "", ""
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
                    if not self._ensure_foe_active(hwnd, "Oteviram sektor k utoku"):
                        time.sleep(0.08)
                        continue
                    self.manual_dialog_latched, self.last_build_sig = False, ""
                    if self.was_in_fight:
                        self.close_after_fight()
                    om = OPEN_RE.match(cmd)
                    if om:
                        tid, stop_c, tx, ty = int(om.group(1)), om.group(2), int(om.group(3)), int(om.group(4))
                        sig = f"{tid}:{stop_c}:{tx}:{ty}"
                        if tid != self.blocked_ignore_id:
                            self.blocked_ignore_id, self.blocked_ignore_until = -1, 0.0
                        elif time.monotonic() < self.blocked_ignore_until:
                            self.scanner.refresh_snapshot()
                            if self.scanner.is_center_dialog_open():
                                self.close_any_center_dialogs(4)
                            time.sleep(0.09)
                            continue
                        if sig != self.last_open_sig or (time.monotonic() - self.last_open_attempt_at) >= 1.8:
                            self.last_open_sig, self.last_open_attempt_at = sig, time.monotonic()
                            self.open_sector_and_start_attack(hwnd, tid, stop_c, tx, ty)
                        else:
                            time.sleep(0.045)
                    else:
                        time.sleep(0.08)
                    continue

                if cmd.startswith("BUILD:"):
                    if not self._ensure_foe_active(hwnd, "Stavba Polniho tabora"):
                        time.sleep(0.08)
                        continue
                    self.manual_dialog_latched, self.last_open_sig = False, ""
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

                if cmd.startswith("NEXT:"):
                    self.manual_dialog_latched, self.last_open_sig, self.last_build_sig = False, "", ""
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
                    if hwnd and self.ctrl.is_foe_foreground(hwnd):
                        self._sync_monitor_for_hwnd(hwnd)
                        self.close_after_fight()
                    self.auto_toggle = False
                    self.sync_wake_lock()
                    self.ctrl.beep(520, 130)
                    self.ctrl.beep(390, 160)
                    self.ctrl.beep(290, 220)
                    self.log(f"Autopilot STOP: {cmd[5:]}")
                    continue

                if self.was_in_fight and hwnd and self.ctrl.is_foe_foreground(hwnd):
                    self._sync_monitor_for_hwnd(hwnd)
                    self.close_after_fight()
                if self.ctrl.is_lbutton_pressed():
                    self.known_camera_stop = ""

                if cmd.startswith("WAIT:") and cmd not in ("WAIT:MIMO_CB", "WAIT:OSLABENI_NEZNAME") and hwnd:
                    self._sync_monitor_for_hwnd(hwnd)
                    if self._try_click_manual_province_attack(hwnd):
                        continue
                    if self.woke_from_background and self.config.get("auto_minimize_after_fight", False) and (time.monotonic() - self.last_auto_action_at) > 4.0:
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
                            self.set_auto_toggle(None)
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
                        self.toggle_manual_clicker() if shift_down else self.set_auto_toggle(None)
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
