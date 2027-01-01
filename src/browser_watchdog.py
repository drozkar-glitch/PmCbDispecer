# STAVITEL_WIN_APP: PmCbDispecer
"""Automaticka udrzba a bezpecny restart prohlizece Chrome pri necinnosti s navratem do mapy CB."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import random
import re
import threading
import time
from typing import Any

from src.cb_season_calendar import is_cb_off_season_break
from src.forge_hammer_sync import sync_forge_hammer_modules
from src.win32_input import CB_TITLE_RE, IS_WIN
from src.worlds_meta import extract_world_from_title, get_world_spec

VK_CONTROL, VK_W = 0x11, 0x57
WM_CLOSE, SW_MAXIMIZE, SW_RESTORE = 0x0010, 3, 9
WAIT_SEC_RE = re.compile(r"_(\d+)s$")


class _LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", ctypes.c_uint32), ("dwTime", ctypes.c_uint32)]


class _WIN_RECT(ctypes.Structure):
    _fields_ = [
        ("left", ctypes.c_int32),
        ("top", ctypes.c_int32),
        ("right", ctypes.c_int32),
        ("bottom", ctypes.c_int32),
    ]


def get_system_idle_seconds() -> int:
    """Vrati pocet sekund od posledniho vstupu mysi/klavesnice (odolne proti 49.7d preteceni)."""
    if not IS_WIN:
        return 0
    try:
        lii = _LASTINPUTINFO()
        lii.cbSize = ctypes.sizeof(_LASTINPUTINFO)
        if not ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii)):
            return 0
        now_tick = int(ctypes.windll.kernel32.GetTickCount()) & 0xFFFFFFFF
        elapsed_ms = (now_tick - (int(lii.dwTime) & 0xFFFFFFFF)) & 0xFFFFFFFF
        return max(0, int(elapsed_ms // 1000))
    except Exception:
        return 0


class BrowserWatchdog:
    """Hlida dobu behu F9 autopilota, necinnost uzivatele a provadi cistou recyklaci okna FoE -> CB."""

    MIN_USER_IDLE_SEC = 60
    MIN_UNLOCK_BUFFER_SEC = 180
    FROZEN_TELEMETRY_SEC = 95.0
    JITTER_FACTOR_MIN = 0.88
    JITTER_FACTOR_MAX = 1.15

    @classmethod
    def _roll_target_cycle_sec(cls, iv_min: int) -> float:
        if iv_min <= 0:
            return 0.0
        base_s = float(iv_min * 60)
        factor = random.uniform(cls.JITTER_FACTOR_MIN, cls.JITTER_FACTOR_MAX)
        return float(max(60, int(round(base_s * factor))))

    def __init__(self, engine: Any) -> None:
        self.engine = engine
        self._lock = getattr(engine, "_lock", None) or threading.RLock()
        self._running = True
        self._restarting = False

        raw_int = self.engine.config.get("watchdog_interval_min", 60)
        try:
            init_min = max(0, min(720, int(raw_int)))
        except Exception:
            init_min = 60
        self._interval_min = init_min
        self._target_cycle_sec = self._roll_target_cycle_sec(self._interval_min)
        if self.engine.config.get("watchdog_interval_min") != self._interval_min:
            self.engine.config["watchdog_interval_min"] = self._interval_min
            self.engine.save_config()

        self._active_elapsed_s = 0.0
        self._last_tick_mono = time.monotonic()
        self._prev_auto_toggle = False
        self._had_live_tel_since_auto = False
        self._auto_enabled_at_mono = 0.0

        self._restart_count = 0
        self._last_restart_txt = ""
        self._note = ""
        self._manual_display_off = False
        self._manual_display_off_at = 0.0

        self._thread = threading.Thread(target=self._watchdog_loop, daemon=True)
        self.attach_to_engine()

    def attach_to_engine(self) -> None:
        """Napoji watchdog na AutopilotEngine bez zasahu do jadra klikace."""
        self.engine.watchdog = self
        orig_snapshot = self.engine.get_status_snapshot
        orig_disp_off = self.engine.turn_off_pc_displays
        orig_shutdown = self.engine.shutdown

        def _wrapped_snapshot(requested_world: str | None = None) -> dict[str, Any]:
            snap = orig_snapshot(requested_world=requested_world)
            snap["watchdog"] = self.get_status_dict()
            return snap

        def _wrapped_disp_off() -> bool:
            with self._lock:
                self._manual_display_off = True
                self._manual_display_off_at = time.monotonic()
            return orig_disp_off()

        def _wrapped_shutdown() -> None:
            self.shutdown()
            orig_shutdown()

        self.engine.get_status_snapshot = _wrapped_snapshot
        self.engine.turn_off_pc_displays = _wrapped_disp_off
        self.engine.shutdown = _wrapped_shutdown

    def mark_display_awake_manual(self) -> bool:
        with self._lock:
            self._manual_display_off = False
        ok = bool(self.engine.ctrl.wake_displays())
        self.engine.log("Displej notebooku rozsvicen")
        return ok

    def start(self) -> None:
        if not self._thread.is_alive():
            self._thread.start()

    def shutdown(self) -> None:
        self._running = False

    def set_interval_minutes(self, minutes: int) -> int:
        clean = max(0, min(720, int(minutes)))
        with self._lock:
            self._interval_min = clean
            self._target_cycle_sec = self._roll_target_cycle_sec(clean)
            self._active_elapsed_s = 0.0
            self._note = ""
            self.engine.config["watchdog_interval_min"] = clean
            self.engine.save_config()
        if clean <= 0:
            self.engine.log("Auto-restart prohlizece Chrome vypnut")
        else:
            self.engine.log(f"Auto-restart Chrome nastaven na ~{clean} min s lidskym rozptylem (pri F9 a necinnosti)")
        return clean

    def get_status_dict(self) -> dict[str, Any]:
        idle_s = get_system_idle_seconds()
        with self._lock:
            iv = self._interval_min
            target_s = self._target_cycle_sec if self._target_cycle_sec > 0 else float(iv * 60)
            rem = max(0, int(round(target_s - self._active_elapsed_s))) if iv > 0 else 0
            return {
                "supported": True,
                "intervalMin": iv,
                "remainingSec": rem,
                "restarting": self._restarting,
                "restartCount": self._restart_count,
                "lastRestartTxt": self._last_restart_txt,
                "idleSec": idle_s,
                "note": self._note,
            }

    def trigger_restart_async(self, world: str | None = None, reason: str = "Rucni restart") -> bool:
        with self._lock:
            if self._restarting:
                return False
            self._restarting = True
            self._note = f"{reason} — pripravuji restart Chrome..."
        threading.Thread(
            target=self._perform_browser_recycle, args=(world, reason, True), daemon=True
        ).start()
        return True

    def _seconds_to_next_target_unlock(self, tel: dict[str, Any], cmd: str) -> float | None:
        now_ep = time.time()
        next_ep = float(tel.get("nextUnlockEpochSec") or 0.0)
        if next_ep > now_ep:
            return next_ep - now_ep
        m = WAIT_SEC_RE.search(cmd or "")
        if m:
            try:
                return float(int(m.group(1)))
            except Exception:
                return None
        return None

    def _hwnd_matches_foe(self, hwnd: int, world: str) -> bool:
        if not IS_WIN or not hwnd:
            return False
        u32 = ctypes.windll.user32
        if not u32.IsWindow(wintypes.HWND(hwnd)):
            return False
        title = self.engine.ctrl._get_window_title(hwnd)
        if not title:
            return False
        w_in_title = extract_world_from_title(title)
        if w_in_title:
            return w_in_title == world
        return bool(CB_TITLE_RE.search(title) or ("forge of empires" in title.lower()))

    def _close_foe_tab_or_window(self, hwnd: int, world: str) -> None:
        if not IS_WIN or not hwnd:
            return
        u32 = ctypes.windll.user32
        if not u32.IsWindow(wintypes.HWND(hwnd)):
            return

        sent_ctrl_w = False
        if self.engine.ctrl.bring_to_foreground(hwnd):
            time.sleep(0.12)
            fg = int(u32.GetForegroundWindow() or 0)
            if fg == int(hwnd) and self._hwnd_matches_foe(hwnd, world):
                try:
                    self.engine.ctrl._send_vk(VK_CONTROL, key_up=False)
                    time.sleep(0.025)
                    self.engine.ctrl._send_vk(VK_W, key_up=False)
                    time.sleep(0.025)
                    self.engine.ctrl._send_vk(VK_W, key_up=True)
                finally:
                    time.sleep(0.02)
                    self.engine.ctrl._send_vk(VK_CONTROL, key_up=True)
                sent_ctrl_w = True

        if not sent_ctrl_w:
            u32.PostMessageW(wintypes.HWND(hwnd), WM_CLOSE, 0, 0)

        for _ in range(18):
            if not self._running or not self._hwnd_matches_foe(hwnd, world):
                return
            time.sleep(0.18)

        if self._hwnd_matches_foe(hwnd, world):
            u32.PostMessageW(wintypes.HWND(hwnd), WM_CLOSE, 0, 0)
            for _ in range(12):
                if not self._running or not self._hwnd_matches_foe(hwnd, world):
                    return
                time.sleep(0.2)

    def _restore_window_geometry(
        self,
        hwnd: int,
        mon_rect: tuple[int, int, int, int],
        was_zoomed: bool = True,
        win_rect: tuple[int, int, int, int] | None = None,
    ) -> None:
        """Vzdy presune okno FoE na cilovy monitor a plne ho maximalizuje (1920x1080)."""
        _ = (was_zoomed, win_rect)
        self.engine.ctrl.ensure_maximized(hwnd, mon_rect=mon_rect)

    def _perform_browser_recycle(self, world: str | None, reason: str, is_manual: bool) -> None:
        target_world = self.engine.resolve_world(world)
        spec = get_world_spec(target_world)
        try:
            if world:
                self.engine.select_world(target_world, focus_window=False)

            with self._lock:
                restore_disp_off = self._manual_display_off
                self._note = f"🔄 Zavírám okno {spec['title']} ({reason})..."

            resume_auto = bool(self.engine.auto_toggle) or (not is_manual)
            if self.engine.auto_toggle or self.engine.manual_toggle:
                self.engine.auto_toggle = False
                self.engine.manual_toggle = False
                self.engine.ctrl.release_r()
                self.engine.invalidate_camera_state()
                self.engine.was_in_fight = False
                self.engine.queue_browser_patch({"armed": False}, world=target_world)

            self.engine.ctrl.wake_displays()
            time.sleep(0.25)

            old_hwnd, _, _ = self.engine.ctrl.find_foe_window(target_world)
            mon_rect = self.engine.ctrl.get_monitor_rect(old_hwnd)
            was_zoomed, saved_rect = True, None

            if IS_WIN and old_hwnd:
                u32 = ctypes.windll.user32
                was_zoomed = bool(u32.IsZoomed(wintypes.HWND(old_hwnd)))
                rc = _WIN_RECT()
                if u32.GetWindowRect(wintypes.HWND(old_hwnd), ctypes.byref(rc)):
                    rw, rh = rc.right - rc.left, rc.bottom - rc.top
                    saved_rect = (rc.left, rc.top, rw, rh)
                    if rw >= mon_rect[2] and rh >= mon_rect[3]:
                        was_zoomed = True

            self.engine.log(f"♻️ Restartuji Chrome pro {spec['title']} ({reason})...")
            if old_hwnd:
                self._close_foe_tab_or_window(old_hwnd, target_world)

            with self.engine._lock:
                self.engine.ctrl.world_hwnds.pop(target_world, None)
                self.engine._worlds_telemetry_at[target_world] = 0.0
                if self.engine.active_world == target_world:
                    self.engine.telemetry_at = 0.0
                    self.engine.last_cmd_seen = "IDLE"

            time.sleep(1.3)
            if not self._running:
                return

            existing_hwnds = {w["hwnd"] for w in self.engine.ctrl.list_foe_windows()}
            try:
                sync_forge_hammer_modules(
                    config=self.engine.config,
                    log_fn=self.engine.log,
                    log_if_up_to_date=False,
                    timeout=6.0,
                )
            except Exception:
                pass
            launch_epoch = time.time()
            with self._lock:
                self._note = f"🌐 Spouštím čerstvé okno {spec['title']}..."
            self.engine.ctrl.launch_browser_foe(self.engine.get_world_foe_url(target_world), new_window=True)

            new_hwnd, bridge_ready, maximized_early = 0, False, False
            wait_deadline = time.monotonic() + 38.0
            while time.monotonic() < wait_deadline and self._running:
                time.sleep(0.55)
                for w in self.engine.ctrl.list_foe_windows():
                    if w["world"] == target_world or (w["hwnd"] not in existing_hwnds and w["world"] in ("", target_world)):
                        new_hwnd = int(w["hwnd"])
                        self.engine.ctrl.world_hwnds[target_world] = new_hwnd
                        break
                if not new_hwnd:
                    cand_h, _, _ = self.engine.ctrl.find_foe_window(target_world)
                    if cand_h and cand_h != old_hwnd:
                        new_hwnd = cand_h
                if new_hwnd and not maximized_early:
                    self._restore_window_geometry(new_hwnd, mon_rect)
                    maximized_early = True
                _, tel_at = self.engine._get_world_tel_pair(target_world)
                if tel_at >= launch_epoch:
                    bridge_ready = True
                    if new_hwnd:
                        break

            if not new_hwnd:
                new_hwnd, _, _ = self.engine.ctrl.find_foe_window(target_world)
            if new_hwnd:
                self._restore_window_geometry(new_hwnd, mon_rect)
                self.engine.ctrl.bring_to_foreground(new_hwnd)

            if not bridge_ready:
                extra_wait = time.monotonic() + 10.0
                while time.monotonic() < extra_wait and self._running:
                    time.sleep(0.5)
                    if self.engine._get_world_tel_pair(target_world)[1] >= launch_epoch:
                        bridge_ready = True
                        break

            if not bridge_ready:
                with self._lock:
                    self._active_elapsed_s = 0.0
                    self._target_cycle_sec = self._roll_target_cycle_sec(self._interval_min)
                    self._note = "⚠️ Chrome otevřen, ale most FoE se nepřihlásil (zkontroluj přihlášení)."
                self.engine.log(f"Restart Chrome ({spec['title']}): hra neposlala telemetrii — F9 ponechano vypnute")
                return

            with self._lock:
                self._note = f"⏳ Čekám na dokreslení města ({spec['title']})..."
            time.sleep(9.5)
            if not self._running:
                return

            if is_cb_off_season_break():
                stamp = time.strftime("%H:%M")
                with self._lock:
                    self._restart_count += 1
                    self._last_restart_txt = stamp
                    self._active_elapsed_s = 0.0
                    self._target_cycle_sec = self._roll_target_cycle_sec(self._interval_min)
                    self._note = f"✅ Poslední restart Chrome v {stamp} ({spec['title']} — přestávka CB, město načteno)"
                self.engine.log(f"✅ Restart Chrome ({spec['title']}) hotov — přestávka mezi koly CB, zůstávám ve městě")
                if restore_disp_off and self._running:
                    time.sleep(0.9)
                    with self._lock:
                        self._manual_display_off = True
                        self._manual_display_off_at = time.monotonic()
                    self.engine.ctrl.turn_off_displays()
                return

            entered_cb = self.engine._is_already_in_cb(self.engine._get_current_command()[1], target_world)
            for attempt in range(1, 4):
                if entered_cb or not self._running:
                    break
                with self._lock:
                    self._note = f"⚔️ Vstupuji z města do mapy CB (pokus {attempt}/3)..."
                if self.engine.enter_cb_from_city(target_world) in ("entered_cb", "already_in_cb"):
                    entered_cb = True
                    break
                settle_end = time.monotonic() + 4.8
                while time.monotonic() < settle_end and self._running:
                    time.sleep(0.35)
                    if self.engine._is_already_in_cb(self.engine._get_current_command()[1], target_world):
                        entered_cb = True
                        break

            if entered_cb and self._running:
                time.sleep(1.4)
                with self._lock:
                    self._note = f"🧭 Srovnávám mapu CB ({spec['title']}) na LT..."
                self.engine.align_map_lt_manual(target_world)
                time.sleep(0.35)
                if resume_auto:
                    self.engine.set_auto_toggle(True, from_remote=True, world=target_world)
                stamp = time.strftime("%H:%M")
                with self._lock:
                    self._restart_count += 1
                    self._last_restart_txt = stamp
                    self._active_elapsed_s = 0.0
                    self._target_cycle_sec = self._roll_target_cycle_sec(self._interval_min)
                    self._had_live_tel_since_auto = True
                    self._auto_enabled_at_mono = time.monotonic()
                    self._note = f"✅ Poslední restart Chrome v {stamp} ({spec['title']} zpět v CB)"
                self.engine.log(f"✅ Restart Chrome ({spec['title']}) hotov — mapa CB srovnana na LT")
            else:
                with self._lock:
                    self._active_elapsed_s = 0.0
                    self._target_cycle_sec = self._roll_target_cycle_sec(self._interval_min)
                    self._note = "⚠️ Město načteno, ale vstup do CB se nepotvrdil (zkontroluj F7 bod CB)."
                self.engine.log(f"Restart Chrome ({spec['title']}): nepodarilo se potvrdit mapu CB — F9 pozastaveno")

            if restore_disp_off and self._running:
                time.sleep(0.9)
                with self._lock:
                    self._manual_display_off = True
                    self._manual_display_off_at = time.monotonic()
                self.engine.ctrl.turn_off_displays()
        except Exception as exc:
            with self._lock:
                self._note = f"Chyba při restartu Chrome: {exc}"
            self.engine.log(f"Chyba restartu Chrome: {exc}")
        finally:
            with self._lock:
                self._restarting = False
                self._last_tick_mono = time.monotonic()

    def _watchdog_loop(self) -> None:
        while self._running:
            time.sleep(1.0)
            now_mono = time.monotonic()
            dt = max(0.0, min(5.0, now_mono - self._last_tick_mono))
            self._last_tick_mono = now_mono

            idle_s = get_system_idle_seconds()
            with self._lock:
                if (
                    self._manual_display_off
                    and idle_s < 2
                    and not self._restarting
                    and (now_mono - self._manual_display_off_at) > 5.0
                    and (now_mono - self.engine.last_auto_action_at) > 5.0
                ):
                    self._manual_display_off = False
                if self._restarting:
                    continue
                iv_min = self._interval_min

            auto_on = bool(self.engine.auto_toggle) and not bool(self.engine.manual_toggle)
            if auto_on and not self._prev_auto_toggle:
                with self._lock:
                    self._active_elapsed_s = 0.0
                    self._target_cycle_sec = self._roll_target_cycle_sec(self._interval_min)
                    self._had_live_tel_since_auto = False
                    self._auto_enabled_at_mono = now_mono
                    if not self._note.startswith("✅"):
                        self._note = ""
            self._prev_auto_toggle = auto_on

            if not auto_on or iv_min <= 0:
                continue

            act_w = self.engine.active_world
            tel, tel_at = self.engine._get_world_tel_pair(act_w)
            tel_age = (time.time() - tel_at) if tel_at > 0 else 9999.0
            if tel_age < 5.0:
                self._had_live_tel_since_auto = True

            with self._lock:
                self._active_elapsed_s += dt
                target_s = self._target_cycle_sec if self._target_cycle_sec > 0 else float(iv_min * 60)
                due_periodic = self._active_elapsed_s >= target_s

            due_frozen = (
                self._had_live_tel_since_auto
                and (now_mono - self._auto_enabled_at_mono) >= 45.0
                and tel_age >= self.FROZEN_TELEMETRY_SEC
            )
            if not due_periodic and not due_frozen:
                continue
            if self.engine._cb_nav_busy or self.engine._cb_calib_busy:
                continue

            _, cmd = self.engine._get_current_command()
            busy_cmd = cmd.startswith(("FIGHT:", "OPEN:", "PREP:", "BUILD:", "SIGNAL:", "NEXT:", "CALIB:", "TEST:"))
            if busy_cmd or self.engine.was_in_fight or (now_mono - self.engine.last_auto_action_at) < 12.0:
                with self._lock:
                    self._note = "⏳ Restart Chrome odložen — probíhá boj nebo akce na mapě"
                continue

            if not due_frozen:
                unlock_in = self._seconds_to_next_target_unlock(tel, cmd)
                if unlock_in is not None and 0.0 < unlock_in < self.MIN_UNLOCK_BUFFER_SEC:
                    with self._lock:
                        self._note = f"⏳ Restart Chrome odložen — terč se odemyká za {int(unlock_in)} s"
                    continue

            if idle_s < self.MIN_USER_IDLE_SEC:
                with self._lock:
                    self._note = f"⏳ Čekám na tvou nečinnost u PC ({idle_s}/{self.MIN_USER_IDLE_SEC} s)..."
                continue

            reason = (
                "Výpadek odezvy FoE (>95 s)"
                if (due_frozen and not due_periodic)
                else f"Pravidelná údržba (~{iv_min} min)"
            )
            with self._lock:
                if self._restarting:
                    continue
                self._restarting = True
                self._note = f"♻️ Spouštím automatický restart Chrome ({reason})..."

            self._perform_browser_recycle(act_w, reason, is_manual=False)
