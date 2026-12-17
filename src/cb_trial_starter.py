# STAVITEL_WIN_APP: PmCbDispecer
"""Jednorazovy automat pro start CB (kontrola/restart Chrome pred 8:00, cekani na 8:00-8:05+, zkouska 1-50 a F9)."""

from __future__ import annotations

import threading
import time
from typing import Any

from src.autopilot_actions import SAFE_MAP_X, SAFE_MAP_Y
from src.cb_trial_pixels import (
    clamp_trial_number,
    classify_cb_trial_screen,
    close_offseason_cb_popup,
    find_strict_world_hwnd,
    get_hwnd_process_age_sec,
    is_hwnd_hung_or_slow,
    navigate_and_confirm_cb_trial,
    probe_cb_map_zpet_button,
    restart_and_clean_world_browser,
)
from src.win32_input import IS_WIN
from src.worlds_meta import get_world_spec, normalize_world_letter

VK_CONTROL, VK_0 = 0x11, 0x30


class CbTrialStarter:
    """Ridi jednorazove zapnuti startu CB pro zvoleny svet A-H (vychozi H) a nastaveni zkousky 1-50."""

    PRECHECK_START_SEC = 7 * 3600 + 55 * 60
    POLL_WINDOW_START_SEC = 7 * 3600 + 59 * 60 + 40
    POLL_WINDOW_END_SEC = 8 * 3600 + 40 * 60
    POLL_INTERVAL_SEC = 20.0
    BURST_RETRY_INTERVAL_SEC = 15.0
    BURST_MAX_ATTEMPTS_DAYTIME = 6
    BURST_MAX_ATTEMPTS_PRE8 = 2

    def __init__(self, engine: Any) -> None:
        self.engine = engine
        self._lock = threading.RLock()
        self._running = True
        self.armed = False
        self._busy = False

        if not isinstance(self.engine.config.get("cb_trial_by_world"), dict):
            self.engine.config["cb_trial_by_world"] = {}
        init_w = normalize_world_letter(str(self.engine.config.get("cb_trial_target_world") or "H"), "H")
        self.target_world = init_w
        if self.engine.config.get("cb_trial_target_world") != init_w:
            self.engine.config["cb_trial_target_world"] = init_w
            self.engine.save_config()

        self._phase = "IDLE"
        self._armed_at_mono = 0.0
        self._burst_attempts_done = 0
        self._burst_exhausted = False
        self._pre8_check_done_day = ""
        self._next_poll_mono = 0.0
        self._last_done_txt = ""
        tr = self.get_world_trial(init_w)
        self._note = f"Připraveno — vyber svět (výchozí Svět {init_w}), zadej zkoušku 1–50 (aktuálně {tr}) a zapni."

        self._thread = threading.Thread(target=self._starter_loop, daemon=True)
        self.attach_to_engine()

    def attach_to_engine(self) -> None:
        self.engine.cb_trial = self
        orig_snap = self.engine.get_status_snapshot
        orig_stop = self.engine.emergency_stop
        orig_wake_lock = self.engine.sync_wake_lock
        orig_shut = self.engine.shutdown

        def _wrapped_snapshot(requested_world: str | None = None) -> dict[str, Any]:
            snap = orig_snap(requested_world=requested_world)
            snap["cbTrial"] = self.get_status_dict()
            return snap

        def _wrapped_stop(source: str = "Ctrl+Esc") -> None:
            if self.armed:
                self.disarm(reason=f"Zrušeno ({source})", silent=True)
            orig_stop(source=source)

        def _wrapped_sync_wake_lock() -> None:
            ki_on = bool(getattr(getattr(self.engine, "ki", None), "active", False))
            if self.armed or ki_on or self.engine.auto_toggle or self.engine.manual_toggle:
                self.engine.ctrl.enable_wake_lock()
            else:
                orig_wake_lock()

        def _wrapped_shutdown() -> None:
            self.shutdown()
            orig_shut()

        self.engine.get_status_snapshot = _wrapped_snapshot
        self.engine.emergency_stop = _wrapped_stop
        self.engine.sync_wake_lock = _wrapped_sync_wake_lock
        self.engine.shutdown = _wrapped_shutdown

    def start(self) -> None:
        if not self._thread.is_alive():
            self._thread.start()

    def shutdown(self) -> None:
        self._running = False
        self.armed = False

    def _is_active_run(self) -> bool:
        return bool(self._running and self.armed)

    def _set_phase_note(self, phase: str, note: str) -> None:
        with self._lock:
            self._phase = phase
            self._note = note

    def get_world_trial(self, world: str | None = None) -> int:
        ltr = normalize_world_letter(world, self.target_world)
        with self.engine._lock:
            by_w = self.engine.config.get("cb_trial_by_world") or {}
            return clamp_trial_number(by_w.get(ltr), 50)

    def save_world_trial(self, world: str | None = None, trial: Any = None) -> tuple[str, int]:
        with self._lock:
            ltr = normalize_world_letter(world, self.target_world) if world else self.target_world
            cur_def = self.get_world_trial(ltr)
            tr = clamp_trial_number(trial, cur_def) if trial is not None else cur_def
            self.target_world = ltr
            with self.engine._lock:
                by_w = dict(self.engine.config.get("cb_trial_by_world") or {})
                by_w[ltr] = tr
                self.engine.config["cb_trial_by_world"] = by_w
                self.engine.config["cb_trial_target_world"] = ltr
                self.engine.save_config()
            if not self.armed:
                spec = get_world_spec(ltr)
                self._note = f"Uloženo: {spec['title']} ({spec['czCode']}) • Zkouška {tr} — klikni na Zapnout pro aktivaci."
            return ltr, tr

    def get_status_dict(self) -> dict[str, Any]:
        with self._lock:
            ltr = self.target_world
            tr = self.get_world_trial(ltr)
            by_w = {k: clamp_trial_number(v, 50) for k, v in (self.engine.config.get("cb_trial_by_world") or {}).items()}
            by_w.setdefault(ltr, tr)
            return {
                "supported": True,
                "armed": bool(self.armed),
                "busy": bool(self._busy),
                "phase": self._phase,
                "targetWorld": ltr,
                "trial": tr,
                "trialsByWorld": by_w,
                "lastDoneTxt": self._last_done_txt,
                "note": self._note,
            }

    def arm(self, world: str | None = None, trial: Any = None) -> dict[str, Any]:
        ltr, tr = self.save_world_trial(world, trial)
        spec = get_world_spec(ltr)
        ki = getattr(self.engine, "ki", None)
        if ki is not None and getattr(ki, "active", False):
            ki.set_active(False, reason="Přepnuto na Start kola CB & Zkoušku")
        if self.engine.auto_toggle or self.engine.manual_toggle:
            self.engine.auto_toggle = False
            self.engine.manual_toggle = False
            self.engine.ctrl.release_r()
            self.engine.queue_browser_patch({"armed": False}, world=self.engine.active_world)

        self.engine.select_world(ltr, focus_window=False)
        self.engine.ctrl.wake_displays()
        self.engine.ctrl.enable_wake_lock()
        with self._lock:
            self.armed = True
            self._phase = "ARMED"
            self._armed_at_mono = time.monotonic()
            self._burst_attempts_done = 0
            self._burst_exhausted = False
            self._pre8_check_done_day = ""
            self._next_poll_mono = 0.0
            self._note = f"🎯 Aktivováno pro {spec['title']} ({spec['czCode']}) • Zkouška {tr} — kontroluji Chrome a stav CB..."

        self.engine.ctrl.beep(760, 75)
        self.engine.ctrl.beep(1020, 95)
        self.engine.log(f"🎯 Start CB & Zkouška ZAPNUTO: {spec['title']} ({spec['czCode']}) -> Zkouška {tr}")
        return self.get_status_dict()

    def disarm(self, reason: str = "", silent: bool = False) -> dict[str, Any]:
        with self._lock:
            was_armed = self.armed
            ltr = self.target_world
            tr = self.get_world_trial(ltr)
            self.armed = False
            self._phase = "IDLE"
            self._burst_attempts_done = 0
            self._burst_exhausted = False
            if reason:
                self._note = reason
            elif was_armed:
                self._note = f"⏹ Nastavení zkoušky zrušeno (Svět {ltr} • Zkouška {tr})."
        self.engine.sync_wake_lock()
        if was_armed and not silent:
            self.engine.ctrl.beep(430, 110)
        if was_armed:
            self.engine.log(f"⏹ Start CB & Zkouška VYPNUTO (Svět {ltr})" + (f" — {reason}" if reason else ""))
        return self.get_status_dict()

    def _reset_browser_zoom_100(self, hwnd: int) -> None:
        """Srovna lupu stranky v Chrome na 100 % (Ctrl+0), aby se neposouvala pozice budovy CB."""
        if not IS_WIN or not hwnd or not self.engine.ctrl.is_foe_foreground(hwnd):
            return
        try:
            self.engine.ctrl._send_vk(VK_CONTROL, key_up=False)
            time.sleep(0.02)
            self.engine.ctrl._send_vk(VK_0, key_up=False)
            time.sleep(0.02)
            self.engine.ctrl._send_vk(VK_0, key_up=True)
        finally:
            time.sleep(0.02)
            self.engine.ctrl._send_vk(VK_CONTROL, key_up=True)
        time.sleep(0.08)

    def _ensure_healthy_browser(self, world: str, is_pre8_window: bool) -> int:
        spec = get_world_spec(world)
        if self.engine.active_world != world:
            self.engine.select_world(world, focus_window=True)
        self.engine.ctrl.wake_displays()
        hwnd, verified_world = find_strict_world_hwnd(self.engine, world)
        if not hwnd:
            return restart_and_clean_world_browser(self, world, "okno světa nebylo otevřené")
        if is_hwnd_hung_or_slow(hwnd):
            return restart_and_clean_world_browser(self, world, "okno Chrome neodpovídá / je zpomalené")

        self.engine._sync_monitor_for_hwnd(hwnd)
        self.engine.ctrl.bring_to_foreground(hwnd)
        time.sleep(0.35)
        _, t_at1 = self.engine._get_world_tel_pair(world)
        age1 = (time.time() - t_at1) if t_at1 > 0 else 9999.0

        if is_pre8_window:
            proc_age = get_hwnd_process_age_sec(hwnd)
            waited_long = (time.monotonic() - self._armed_at_mono) >= 1200.0 or proc_age >= 1800.0
            if not verified_world:
                return restart_and_clean_world_browser(self, world, f"ověření čistého okna pro {spec['title']} před 8:00")
            if waited_long:
                return restart_and_clean_world_browser(self, world, "preventivní vyčištění cache před startem CB v 8:00")
            time.sleep(2.3)
            _, t_at2 = self.engine._get_world_tel_pair(world)
            age2 = (time.time() - t_at2) if t_at2 > 0 else 9999.0
            if age2 > 5.0 or (t_at1 > 0 and t_at2 <= t_at1 and age1 > 2.8):
                return restart_and_clean_world_browser(self, world, "zjištěno zpoždění odezvy prohlížeče před 8:00")
            self.engine.log(f"✅ Kontrola před 8:00 ({spec['title']}): prohlížeč i svět reagují svižně bez zpoždění")
            return hwnd

        if not verified_world and age1 > 8.0:
            time.sleep(2.0)
            if (time.time() - self.engine._get_world_tel_pair(world)[1]) > 8.0:
                return restart_and_clean_world_browser(self, world, f"přepnutí prohlížeče na {spec['title']}")
        return hwnd

    def _finish_and_handover_to_f9(self, world: str, trial_num: int, already_active: bool) -> None:
        spec = get_world_spec(world)
        stamp = time.strftime("%H:%M")
        msg = (
            f"✅ {spec['title']}: Mapa CB už běží ({stamp}) — jednorázový start vypnut, předáno do F9 bojů."
            if already_active
            else f"✅ {spec['title']}: Zkouška {trial_num} nastavena v {stamp} — startér vypnut, zapínám F9 boje!"
        )
        with self._lock:
            self.armed = False
            self._phase = "DONE"
            self._burst_attempts_done = 0
            self._burst_exhausted = False
            self._last_done_txt = f"{spec['title']} • Zkouška {trial_num} ({stamp})"
            self._note = msg

        self.engine.invalidate_camera_state()
        self.engine.ctrl.beep(880, 85)
        self.engine.ctrl.beep(1180, 115)
        self.engine.log(msg)
        time.sleep(1.1)
        if self._running:
            self.engine.align_map_lt_manual(world)
            time.sleep(0.35)
            self.engine.set_auto_toggle(True, from_remote=True, world=world)

    def _attempt_cb_entry_and_trial(self, world: str, trial_num: int) -> str:
        spec = get_world_spec(world)
        hwnd = self._ensure_healthy_browser(world, is_pre8_window=False)
        if not hwnd or not self.armed:
            return "no_window"

        mx, my, _, _ = self.engine._sync_monitor_for_hwnd(hwnd)
        self.engine.ctrl.bring_to_foreground(hwnd)
        time.sleep(0.22)
        self._reset_browser_zoom_100(hwnd)

        self.engine.scanner.refresh_snapshot()
        if classify_cb_trial_screen(self.engine.scanner)[0] != "NONE":
            if navigate_and_confirm_cb_trial(self, mx, my, world, trial_num):
                return "done"

        if self.engine._is_already_in_cb(self.engine._get_current_command()[1], world) or probe_cb_map_zpet_button(mx, my):
            self._finish_and_handover_to_f9(world, trial_num, already_active=True)
            return "already_in_cb"

        dismiss_splash = getattr(self.engine, "_dismiss_dimmed_city_splash_if_any", None)
        if callable(dismiss_splash):
            for _ in range(3):
                self.engine.scanner.refresh_snapshot()
                if not dismiss_splash(mx, my):
                    break
                time.sleep(0.22)

        cb_x, cb_y = self.engine.get_world_cb_entry(world)
        self._set_phase_note("OPENING_CB", f"⚔️ {spec['title']}: Srovnávám město na RT a zkouším otevřít CB ({cb_x}, {cb_y})...")
        self.engine._align_city_to_rt_for_cb(hwnd)
        self.engine._click_local(cb_x, cb_y, hold_ms=24)
        time.sleep(0.04)
        self.engine._move_local(SAFE_MAP_X, SAFE_MAP_Y)

        wait_until = time.monotonic() + 5.2
        while time.monotonic() < wait_until and self._is_active_run():
            time.sleep(0.26)
            self.engine.scanner.refresh_snapshot()
            if classify_cb_trial_screen(self.engine.scanner)[0] != "NONE":
                if navigate_and_confirm_cb_trial(self, mx, my, world, trial_num):
                    return "done"
                break
            if self.engine._is_already_in_cb(self.engine._get_current_command()[1], world) or probe_cb_map_zpet_button(mx, my):
                self._finish_and_handover_to_f9(world, trial_num, already_active=True)
                return "already_in_cb"

        close_offseason_cb_popup(self.engine)
        return "not_started_yet"

    def _starter_loop(self) -> None:
        while self._running:
            try:
                if not self.armed:
                    time.sleep(0.35)
                    continue
                wd = getattr(self.engine, "watchdog", None)
                if self.engine._cb_nav_busy or self.engine._cb_calib_busy or bool(wd and wd.get_status_dict().get("restarting")):
                    time.sleep(0.45)
                    continue

                with self._lock:
                    world = self.target_world
                    trial_num = self.get_world_trial(world)
                    burst_done = self._burst_attempts_done
                    burst_exhausted = self._burst_exhausted

                spec = get_world_spec(world)
                lt = time.localtime()
                today_key = f"{lt.tm_year}-{lt.tm_mon:02d}-{lt.tm_mday:02d}"
                sec_of_day = lt.tm_hour * 3600 + lt.tm_min * 60 + lt.tm_sec
                now_mono = time.monotonic()

                if self.PRECHECK_START_SEC <= sec_of_day < self.POLL_WINDOW_START_SEC:
                    if self._pre8_check_done_day != today_key:
                        self._busy = True
                        try:
                            self._ensure_healthy_browser(world, is_pre8_window=True)
                            with self._lock:
                                self._pre8_check_done_day = today_key
                                self._phase = "WAITING_8AM"
                        finally:
                            self._busy = False
                        continue
                    m_rem, s_rem = divmod(max(0, self.POLL_WINDOW_START_SEC - sec_of_day), 60)
                    self._set_phase_note("WAITING_8AM", f"✅ {spec['title']} připraven (cache čistá) — start CB za {m_rem}m {s_rem:02d}s -> Zkouška {trial_num}")
                    time.sleep(0.8)
                    continue

                if self.POLL_WINDOW_START_SEC <= sec_of_day <= self.POLL_WINDOW_END_SEC:
                    if now_mono >= self._next_poll_mono:
                        self._busy = True
                        try:
                            res = self._attempt_cb_entry_and_trial(world, trial_num)
                            if self.armed and res in ("not_started_yet", "no_window"):
                                with self._lock:
                                    self._next_poll_mono = time.monotonic() + self.POLL_INTERVAL_SEC
                                    self._phase = "POLLING_CB"
                                    self._note = f"⏳ {spec['title']}: CB v {time.strftime('%H:%M:%S')} ještě nezačaly — další pokus za {int(self.POLL_INTERVAL_SEC)} s..."
                        finally:
                            self._busy = False
                    else:
                        rem_p = max(1, int(round(self._next_poll_mono - now_mono)))
                        self._set_phase_note("POLLING_CB", f"⏳ {spec['title']}: Čekám na otevření nového kola CB (další pokus za {rem_p} s) -> Zkouška {trial_num}")
                    time.sleep(0.6)
                    continue

                max_burst = self.BURST_MAX_ATTEMPTS_PRE8 if sec_of_day < self.PRECHECK_START_SEC else self.BURST_MAX_ATTEMPTS_DAYTIME
                if not burst_exhausted and burst_done < max_burst:
                    if now_mono >= self._next_poll_mono:
                        attempt_no = burst_done + 1
                        self._busy = True
                        try:
                            res = self._attempt_cb_entry_and_trial(world, trial_num)
                            if self.armed and res in ("not_started_yet", "no_window"):
                                with self._lock:
                                    self._burst_attempts_done = attempt_no
                                    if attempt_no >= max_burst:
                                        self._burst_exhausted = True
                                        if max_burst >= self.BURST_MAX_ATTEMPTS_DAYTIME:
                                            self.engine.log(f"⚠️ {spec['title']}: Po {max_burst} pokusech se CB neotevřely — zkontroluj F7 bod budovy CB.")
                                    else:
                                        self._next_poll_mono = time.monotonic() + self.BURST_RETRY_INTERVAL_SEC
                                        self._phase = "RETRYING_ENTRY"
                                        self._note = f"⏳ {spec['title']}: Vstup do CB se zatím nepotvrdil (pokus {attempt_no}/{max_burst}) — další za {int(self.BURST_RETRY_INTERVAL_SEC)} s..."
                        finally:
                            self._busy = False
                    else:
                        rem_b = max(1, int(round(self._next_poll_mono - now_mono)))
                        self._set_phase_note("RETRYING_ENTRY", f"⏳ {spec['title']}: Opakuji pokus o vstup do CB ({burst_done + 1}/{max_burst}) za {rem_b} s -> Zkouška {trial_num}")
                    time.sleep(0.6)
                    continue

                if sec_of_day > self.POLL_WINDOW_END_SEC:
                    self._set_phase_note("STANDBY_FOR_0755", f"⚠️ {spec['title']} ({spec['czCode']}): CB se po {max_burst} pokusech neotevřely (zkontroluj F7 bod CB, nebo čekám na 07:55 -> Zkouška {trial_num}).")
                else:
                    self._set_phase_note("STANDBY_FOR_0755", f"🕒 Čekám na 07:55 (kontrola/restart Chrome) a start CB po 08:00 • {spec['title']} ({spec['czCode']}) -> Zkouška {trial_num}")
                time.sleep(1.2)
            except Exception as exc:
                self._busy = False
                self.engine.log(f"Chyba CbTrialStarter: {exc}")
                time.sleep(1.0)
