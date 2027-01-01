# STAVITEL_WIN_APP: PmCbDispecer
"""Automat pro start CB pred 8:00 a okamzita zmena zkousky (1-50) na dalsi den u zapnuteho sveta pres klavesu T."""

from __future__ import annotations

import threading
import time
from typing import Any

from src.autopilot_actions import SAFE_MAP_X, SAFE_MAP_Y
from src.cb_season_calendar import (
    POLL_WINDOW_END_SEC as CAL_POLL_WINDOW_END_SEC,
    POLL_WINDOW_START_SEC as CAL_POLL_WINDOW_START_SEC,
    PRECHECK_START_SEC as CAL_PRECHECK_START_SEC,
    format_prague_dt_cz,
    get_cb_calendar_state,
)
from src.cb_trial_pixels import (
    clamp_trial_number,
    classify_cb_trial_screen,
    close_cb_trial_window,
    close_forge_hammer_html_boxes,
    close_offseason_cb_popup,
    find_strict_world_hwnd,
    get_hwnd_process_age_sec,
    is_hwnd_hung_or_slow,
    navigate_and_confirm_cb_trial,
    probe_cb_map_zpet_button,
    restart_and_clean_world_browser,
    select_and_confirm_next_day_trial,
    send_key_t_in_cb_map,
)
from src.win32_input import IS_WIN
from src.worlds_meta import get_world_spec, normalize_world_letter

VK_CONTROL, VK_0 = 0x11, 0x30


class CbTrialStarter:
    """Ridi jednorazovy start CB pred 8:00 (vcetne predplanovani v prestavce mezi koly) i zmenu zkousky 1-50 pres T."""

    PRECHECK_START_SEC = CAL_PRECHECK_START_SEC
    POLL_WINDOW_START_SEC = CAL_POLL_WINDOW_START_SEC
    POLL_WINDOW_END_SEC = CAL_POLL_WINDOW_END_SEC
    POLL_FAST_UNTIL_SEC = 8 * 3600 + 12 * 60
    POLL_INTERVAL_FAST_SEC = 12.0
    POLL_INTERVAL_SEC = 20.0
    BURST_RETRY_INTERVAL_SEC = 15.0
    BURST_MAX_ATTEMPTS_DAYTIME = 6

    def __init__(self, engine: Any) -> None:
        self.engine = engine
        self._lock = getattr(engine, "_lock", None) or threading.RLock()
        self._running = True
        self.armed = False
        self._busy = False
        self._next_day_busy = False
        self._next_day_abort = False
        self._planned_for_epoch = 0
        self._active_mode_prepared = False
        self._completed_worlds: set[str] = set()
        self._world_started_mono: dict[str, float] = {}
        self._live_active_by_world: dict[str, int] = {}
        self._live_selected_by_world: dict[str, int] = {}

        if not isinstance(self.engine.config.get("cb_trial_by_world"), dict):
            self.engine.config["cb_trial_by_world"] = {}
        if not isinstance(self.engine.config.get("cb_next_day_trial_by_world"), dict):
            self.engine.config["cb_next_day_trial_by_world"] = {}
        today_init = time.strftime("%Y-%m-%d")
        if self.engine.config.get("cb_next_day_trial_day") != today_init:
            self.engine.config["cb_next_day_trial_day"] = today_init
            self.engine.config["cb_next_day_trial_by_world"] = {}
            self.engine.save_config()
        init_w = normalize_world_letter(str(self.engine.config.get("cb_trial_target_world") or "H"), "H")
        self.target_world = init_w
        raw_sel_w = self.engine.config.get("cb_trial_selected_worlds")
        if not isinstance(raw_sel_w, list) or not raw_sel_w:
            self.engine.config["cb_trial_selected_worlds"] = [init_w]
            self.engine.save_config()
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
        init_cal = get_cb_calendar_state()
        if init_cal["state"] == "OFF_SEASON":
            self._note = (
                f"Připraveno — další kolo CB startuje {init_cal['nextStartLabel']}. "
                f"Vyber svět (výchozí Svět {init_w}), zkoušku 1–50 (aktuálně {tr}) a zapni klidně předem."
            )
        else:
            self._note = (
                f"Připraveno — vyber svět (výchozí Svět {init_w}), zadej zkoušku 1–50 (aktuálně {tr}) "
                "a zapni nebo změň na další den (T)."
            )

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
            with self._lock:
                self._next_day_abort = True
            if self.armed:
                self.disarm(reason=f"Zrušeno ({source})", silent=True)
            orig_stop(source=source)

        def _wrapped_sync_wake_lock() -> None:
            ki_on = bool(getattr(getattr(self.engine, "ki", None), "active", False))
            if self._next_day_busy or ki_on or self.engine.auto_toggle or self.engine.manual_toggle:
                self.engine.ctrl.enable_wake_lock()
            elif self.armed:
                if self.is_planned_quiet_wait():
                    if hasattr(self.engine.ctrl, "enable_system_only_wake_lock"):
                        self.engine.ctrl.enable_system_only_wake_lock()
                    else:
                        self.engine.ctrl.enable_wake_lock()
                else:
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
        self._next_day_abort = True

    def _is_active_run(self) -> bool:
        return bool(self._running and self.armed)

    def is_planned_quiet_wait(self) -> bool:
        """Vrati True, kdyz je start CB predplanovan na startovni ctvrtek a zatim jen tise ceka na Ct 07:55."""
        with self._lock:
            return bool(self.armed and self._phase == "PLANNED_WAIT")

    def _persist_armed_state(self, armed: bool, planned_for_epoch: int = 0) -> None:
        with self.engine._lock:
            changed = (
                bool(self.engine.config.get("cb_trial_armed", False)) != bool(armed)
                or int(self.engine.config.get("cb_trial_planned_for_epoch") or 0) != int(planned_for_epoch)
            )
            self.engine.config["cb_trial_armed"] = bool(armed)
            self.engine.config["cb_trial_planned_for_epoch"] = int(planned_for_epoch) if armed else 0
            if changed:
                self.engine.save_config()

    def _disarm_f9_if_any(self) -> None:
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

    def _prepare_active_cb_start_mode(self, world: str) -> None:
        """Pripravi prostredi (vypne KI/F9, rozsviti displej a vybere svet) tesne pred aktivnim startem CB."""
        ki = getattr(self.engine, "ki", None)
        if ki is not None and getattr(ki, "active", False):
            ki.set_active(False, reason="Přepnuto na Start kola CB & Zkoušku", silent_beep=True)
        self._disarm_f9_if_any()
        self.engine.select_world(world, focus_window=False)
        self.engine.ctrl.wake_displays()
        self.engine.ctrl.enable_wake_lock()
        with self._lock:
            self._active_mode_prepared = True

    def _sort_worlds_prio(self, worlds: Any) -> list[str]:
        if hasattr(self.engine, "sort_worlds_by_priority"):
            return self.engine.sort_worlds_by_priority(worlds)
        uniq = {normalize_world_letter(str(w or ""), "") for w in (worlds or []) if str(w or "").strip()}
        uniq.discard("")
        return sorted(uniq, key=lambda w: (0 if w == "H" else 1, w))

    def get_queued_worlds(self) -> list[str]:
        """Vrati svety vybrane pro start CB serazene podle priority (Svet H vzdy #1)."""
        with self.engine._lock:
            raw = self.engine.config.get("cb_trial_selected_worlds")
        ordered = self._sort_worlds_prio(raw if isinstance(raw, list) else [])
        if not ordered:
            ordered = [normalize_world_letter(self.target_world, "H")]
        return ordered

    def _format_queue_summary(self, worlds: list[str] | None = None) -> str:
        lst = worlds if worlds is not None else self.get_queued_worlds()
        return " → ".join(f"{w}:Zk.{self.get_world_trial(w)}" for w in lst)

    def _refresh_planned_wait_note_locked(self) -> None:
        if not (self.armed and self._phase == "PLANNED_WAIT"):
            return
        cal = get_cb_calendar_state()
        q_worlds = self.get_queued_worlds()
        self.target_world = q_worlds[0]
        q_txt = self._format_queue_summary(q_worlds)
        self._note = (
            f"📅 Naplánováno na {cal['nextStartLabel']} (za {cal['countdownToStartTxt']}) • "
            f"Fronta startu: {q_txt} — do čtvrtka 07:55 v klidu."
        )

    def set_world_in_queue(
        self,
        world: str,
        included: bool | None = None,
        trial: Any = None,
    ) -> dict[str, Any]:
        """Prida nebo odebere svet z fronty pro start CB (funguje i behem aktivniho PLANNED_WAIT)."""
        ltr = normalize_world_letter(world, self.target_world)
        if trial is not None:
            self.save_world_trial(ltr, trial)
        with self._lock:
            cur = set(self.get_queued_worlds())
            want_in = (ltr not in cur) if included is None else bool(included)
            if want_in:
                cur.add(ltr)
                self._completed_worlds.discard(ltr)
            else:
                cur.discard(ltr)

            if not cur:
                if self.armed and self._phase == "PLANNED_WAIT":
                    with self.engine._lock:
                        self.engine.config["cb_trial_selected_worlds"] = [ltr]
                        self.engine.save_config()
                    return self.disarm(reason="Poslední svět odebrán — plánovaný start CB zrušen.")
                # Kdyz je starter vypnuty, ponechame alespon prave vybrany svet
                cur.add("H" if ltr != "H" else ltr)

            ordered = self._sort_worlds_prio(cur)
            self.target_world = ordered[0]
            with self.engine._lock:
                self.engine.config["cb_trial_selected_worlds"] = ordered
                self.engine.config["cb_trial_target_world"] = self.target_world
                self.engine.save_config()

            q_txt = self._format_queue_summary(ordered)
            if self.armed and self._phase == "PLANNED_WAIT":
                self._refresh_planned_wait_note_locked()
                self.engine.log(f"📅 Upravena fronta plánovaného startu CB: {q_txt}")
            elif not self.armed and not self._next_day_busy:
                self._note = f"Fronta pro start CB: {q_txt} (priorita H vždy 1.)."
        return self.get_status_dict()

    def restore_persisted_arm_if_needed(self) -> bool:
        """Po restartu PC / Dispecera potichu obnovi predplanovany start CB, pokud jeho okno jeste neuplynulo."""
        with self.engine._lock:
            persisted = bool(self.engine.config.get("cb_trial_armed", False))
            planned_ep = int(self.engine.config.get("cb_trial_planned_for_epoch") or 0)
            saved_worlds = self.get_queued_worlds()
        if not persisted or self.armed:
            return False

        now = time.time()
        cal = get_cb_calendar_state(now)
        if planned_ep <= 0 and cal["state"] in ("OFF_SEASON", "START_PRECHECK", "START_POLL_WINDOW"):
            planned_ep = int(cal["nextStartEpoch"])

        poll_grace_sec = self.POLL_WINDOW_END_SEC - 8 * 3600
        if planned_ep > 0 and now <= (planned_ep + poll_grace_sec):
            first_w = saved_worlds[0]
            self.arm(first_w, self.get_world_trial(first_w), worlds=saved_worlds, silent=True, source="Obnova po startu PC")
            return True

        self._persist_armed_state(False, 0)
        if planned_ep > 0:
            self.engine.log(
                f"ℹ️ Naplánovaný start CB ({format_prague_dt_cz(planned_ep)}) již uplynul v době vypnutého PC — automat ponechán vypnutý."
            )
        return False

    def _is_next_day_active(self) -> bool:
        return bool(self._running and self._next_day_busy and not self._next_day_abort)

    def _set_phase_note(self, phase: str, note: str) -> None:
        with self._lock:
            self._phase = phase
            self._note = note

    def get_world_trial(self, world: str | None = None) -> int:
        ltr = normalize_world_letter(world, self.target_world)
        with self.engine._lock:
            by_w = self.engine.config.get("cb_trial_by_world") or {}
            return clamp_trial_number(by_w.get(ltr), 50)

    def _ensure_today_next_day_map_locked(self) -> dict[str, int]:
        today = time.strftime("%Y-%m-%d")
        if self.engine.config.get("cb_next_day_trial_day") != today:
            self.engine.config["cb_next_day_trial_day"] = today
            self.engine.config["cb_next_day_trial_by_world"] = {}
            self._live_active_by_world.clear()
            self._live_selected_by_world.clear()
            self.engine.save_config()
        raw = self.engine.config.get("cb_next_day_trial_by_world")
        if not isinstance(raw, dict):
            return {}
        return {str(k): clamp_trial_number(v, 50) for k, v in raw.items() if k}

    def save_world_trial(self, world: str | None = None, trial: Any = None, clear_local_next_day: bool = True) -> tuple[str, int]:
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
                if clear_local_next_day and ltr not in self._live_selected_by_world:
                    nd_map = self._ensure_today_next_day_map_locked()
                    if nd_map.get(ltr) is not None and nd_map.get(ltr) != tr:
                        nd_map.pop(ltr, None)
                        self.engine.config["cb_next_day_trial_by_world"] = nd_map
                self.engine.save_config()
            if not self.armed and not self._next_day_busy:
                spec = get_world_spec(ltr)
                self._note = f"Uloženo: {spec['title']} ({spec['czCode']}) • Zkouška {tr}."
            return ltr, tr

    def _record_next_day_trial_saved(self, world: str, trial: int) -> None:
        ltr = normalize_world_letter(world, self.target_world)
        clean_tr = clamp_trial_number(trial, 50)
        with self._lock:
            act_live = self._live_active_by_world.get(ltr)
            self._live_selected_by_world[ltr] = clean_tr
            with self.engine._lock:
                nd_map = self._ensure_today_next_day_map_locked()
                if act_live is not None and clean_tr == act_live:
                    nd_map.pop(ltr, None)
                else:
                    nd_map[ltr] = clean_tr
                self.engine.config["cb_next_day_trial_by_world"] = nd_map
                self.engine.save_config()

    def sync_from_world_telemetry(self, world: str, payload: dict[str, Any]) -> None:
        """Zive srovna naplanovanou zkousku na dalsi den podle selectedTrial a activeTrial primo ze hry."""
        p_day = str(payload.get("fightsDayKey") or "").strip()
        if p_day and p_day != time.strftime("%Y-%m-%d"):
            return
        act_raw = payload.get("activeTrial")
        sel_raw = payload.get("selectedTrial")
        if not isinstance(act_raw, (int, float)) or not isinstance(sel_raw, (int, float)):
            return
        act_i = int(act_raw)
        sel_i = int(sel_raw)
        if not (1 <= act_i <= 50 and 1 <= sel_i <= 50):
            return

        ltr = normalize_world_letter(world, self.target_world)
        nd_i = sel_i if sel_i != act_i else None

        with self._lock:
            if self._next_day_busy:
                return
            prev_live = self._live_selected_by_world.get(ltr)
            self._live_active_by_world[ltr] = act_i
            self._live_selected_by_world[ltr] = sel_i

            with self.engine._lock:
                nd_map = self._ensure_today_next_day_map_locked()
                by_w = dict(self.engine.config.get("cb_trial_by_world") or {})
                prev_nd = nd_map.get(ltr)
                cfg_dirty = False

                if nd_i is not None:
                    if prev_nd != nd_i:
                        nd_map[ltr] = nd_i
                        cfg_dirty = True
                else:
                    if ltr in nd_map:
                        nd_map.pop(ltr, None)
                        cfg_dirty = True

                if not self.armed and (
                    (prev_live is not None and prev_live != sel_i)
                    or (prev_nd is not None and nd_i is None and by_w.get(ltr) == prev_nd)
                    or (nd_i is not None and by_w.get(ltr) != nd_i)
                ):
                    if by_w.get(ltr) != sel_i:
                        by_w[ltr] = sel_i
                        self.engine.config["cb_trial_by_world"] = by_w
                        cfg_dirty = True
                    spec = get_world_spec(ltr)
                    if nd_i is None and prev_nd is not None:
                        self._note = f"ℹ️ {spec['title']}: Změna zkoušky na další den byla ve hře zrušena — platí Zkouška {act_i}."
                        if self._last_done_txt.startswith(spec["title"]):
                            self._last_done_txt = ""
                    elif nd_i is not None and prev_nd != nd_i:
                        self._note = f"📅 {spec['title']}: Ve hře nastavena Zkouška {nd_i} na další den (dnes běží Zk. {act_i})."

                if cfg_dirty:
                    self.engine.config["cb_next_day_trial_by_world"] = nd_map
                    self.engine.save_config()

    def get_status_dict(self) -> dict[str, Any]:
        cal = get_cb_calendar_state()
        with self._lock:
            queued = self.get_queued_worlds()
            completed = [w for w in queued if w in self._completed_worlds]
            pending = [w for w in queued if w not in self._completed_worlds]
            ltr = (pending[0] if (self.armed and pending) else self.target_world) or "H"
            tr = self.get_world_trial(ltr)
            by_w = {k: clamp_trial_number(v, 50) for k, v in (self.engine.config.get("cb_trial_by_world") or {}).items()}
            for qw in queued:
                by_w.setdefault(qw, self.get_world_trial(qw))
            by_w.setdefault(ltr, tr)
            is_planned_wait = bool(self.armed and self._phase == "PLANNED_WAIT")
            q_sum = self._format_queue_summary(queued)
            with self.engine._lock:
                nd_by_w = self._ensure_today_next_day_map_locked()
            return {
                "supported": True,
                "nextDaySupported": True,
                "multiWorldSupported": True,
                "armed": bool(self.armed),
                "plannedWait": is_planned_wait,
                "busy": bool(self._busy or self._next_day_busy),
                "nextDayBusy": bool(self._next_day_busy),
                "phase": self._phase,
                "targetWorld": ltr,
                "trial": tr,
                "queuedWorlds": queued,
                "completedWorlds": completed,
                "pendingWorlds": pending,
                "queueSummary": q_sum,
                "trialsByWorld": by_w,
                "nextDayTrialsByWorld": nd_by_w,
                "lastDoneTxt": self._last_done_txt,
                "note": self._note,
                "seasonState": str(cal["state"]),
                "nextRoundStartEpoch": int(cal["nextStartEpoch"]),
                "nextRoundStartLabel": str(cal["nextStartLabel"]),
                "nextRoundShortDate": str(cal["nextStartShortDate"]),
                "secondsToPrecheck": int(cal["secondsToPrecheck"]),
                "secondsToStart": int(cal["secondsToStart"]),
            }

    def arm(
        self,
        world: str | None = None,
        trial: Any = None,
        worlds: list[str] | None = None,
        silent: bool = False,
        source: str = "Uživatel",
    ) -> dict[str, Any]:
        if world is not None or trial is not None:
            ltr, _ = self.save_world_trial(world, trial)
        else:
            ltr = normalize_world_letter(self.target_world, "H")

        if isinstance(worlds, list) and worlds:
            ordered_q = self._sort_worlds_prio(worlds)
        else:
            existing_q = self.get_queued_worlds()
            if len(existing_q) > 1:
                ordered_q = self._sort_worlds_prio(list(existing_q) + ([ltr] if world else []))
            elif world:
                ordered_q = self._sort_worlds_prio([ltr] if existing_q == [self.target_world] or ltr in existing_q else (existing_q + [ltr]))
            else:
                ordered_q = existing_q
        if not ordered_q:
            ordered_q = [ltr]

        first_w = ordered_q[0]
        first_tr = self.get_world_trial(first_w)
        first_spec = get_world_spec(first_w)
        with self.engine._lock:
            self.engine.config["cb_trial_selected_worlds"] = ordered_q
            self.engine.config["cb_trial_target_world"] = first_w
            self.engine.save_config()

        q_summary = self._format_queue_summary(ordered_q)
        cal = get_cb_calendar_state()
        cal_state = str(cal["state"])

        if cal_state == "OFF_SEASON":
            # Prestavka mezi koly CB: zustat 100% v klidu az do startovniho ctvrtka 07:55!
            self._disarm_f9_if_any()
            ki = getattr(self.engine, "ki", None)
            if not (ki is not None and getattr(ki, "active", False)):
                self.engine._set_active_world_quiet(first_w)
            planned_ep = int(cal["nextStartEpoch"])
            with self._lock:
                self.target_world = first_w
                self._completed_worlds.clear()
                self._world_started_mono.clear()
                self.armed = True
                self._phase = "PLANNED_WAIT"
                self._planned_for_epoch = planned_ep
                self._active_mode_prepared = False
                self._armed_at_mono = time.monotonic()
                self._burst_attempts_done = 0
                self._burst_exhausted = False
                self._pre8_check_done_day = ""
                self._next_poll_mono = 0.0
                self._note = (
                    f"📅 Naplánováno na {cal['nextStartLabel']} (za {cal['countdownToStartTxt']}) • "
                    f"Fronta startu: {q_summary} — do čtvrtka 07:55 v klidu."
                )
            self._persist_armed_state(True, planned_ep)
            self.engine.sync_wake_lock()
            if not silent:
                self.engine.ctrl.beep(760, 75)
                self.engine.ctrl.beep(1020, 95)
            self.engine.log(
                f"📅 Start CB & Zkouška NAPLÁNOVÁNO [{source}]: {q_summary} "
                f"(čekám v klidu na {cal['nextPrecheckLabel']}, start CB {cal['nextStartLabel']})"
            )
            return self.get_status_dict()

        planned_ep = int(cal["nextStartEpoch"]) if cal_state in ("START_PRECHECK", "START_POLL_WINDOW") else 0
        self._prepare_active_cb_start_mode(first_w)
        with self._lock:
            self.target_world = first_w
            self._completed_worlds.clear()
            self._world_started_mono.clear()
            self.armed = True
            self._phase = "WAITING_8AM" if cal_state == "START_PRECHECK" else "ARMED"
            self._planned_for_epoch = planned_ep
            self._armed_at_mono = time.monotonic()
            self._burst_attempts_done = 0
            self._burst_exhausted = False
            self._pre8_check_done_day = ""
            self._next_poll_mono = 0.0
            self._note = (
                f"🎯 Aktivováno ({q_summary}) — první na řadě {first_spec['title']} (Zkouška {first_tr}), kontroluji Chrome a stav CB..."
            )

        self._persist_armed_state(bool(planned_ep > 0), planned_ep)
        if not silent:
            self.engine.ctrl.beep(760, 75)
            self.engine.ctrl.beep(1020, 95)
        self.engine.log(f"🎯 Start CB & Zkouška ZAPNUTO [{source}]: {q_summary}")
        return self.get_status_dict()

    def disarm(self, reason: str = "", silent: bool = False) -> dict[str, Any]:
        with self._lock:
            was_armed = self.armed
            q_sum = self._format_queue_summary()
            self.armed = False
            self._planned_for_epoch = 0
            self._active_mode_prepared = False
            self._completed_worlds.clear()
            self._world_started_mono.clear()
            if not self._next_day_busy:
                self._phase = "IDLE"
            self._burst_attempts_done = 0
            self._burst_exhausted = False
            if reason:
                self._note = reason
            elif was_armed:
                self._note = f"⏹ Start CB zrušen ({q_sum})."
        self._persist_armed_state(False, 0)
        self.engine.sync_wake_lock()
        if was_armed and not silent:
            self.engine.ctrl.beep(430, 110)
        if was_armed:
            self.engine.log(f"⏹ Start CB & Zkouška VYPNUTO ({q_sum})" + (f" — {reason}" if reason else ""))
        return self.get_status_dict()

    def trigger_next_day_trial_async(self, world: str | None = None, trial: Any = None) -> dict[str, Any]:
        """Spusti na pozadi zmenu zkousky (1-50) na dalsi den u zapnuteho sveta pres klavesu T v mape CB."""
        with self._lock:
            if self._busy or self._next_day_busy:
                return {
                    "ok": False,
                    "error": "Změna zkoušky právě probíhá — počkej prosím na dokončení.",
                    "cbTrial": self.get_status_dict(),
                }
            ltr, tr = self.save_world_trial(world, trial, clear_local_next_day=False)
            spec = get_world_spec(ltr)
            self._next_day_busy = True
            self._next_day_abort = False
            self._phase = "NEXT_DAY_OPENING"
            self._note = f"📅 {spec['title']}: Otevírám okno zkoušek v mapě CB (klávesa T) -> Zkouška {tr} na další den..."

        self.engine.sync_wake_lock()
        threading.Thread(target=self._run_next_day_trial_worker, args=(ltr, tr), daemon=True).start()
        return {"ok": True, "world": ltr, "trial": tr, "cbTrial": self.get_status_dict()}

    def _run_next_day_trial_worker(self, world: str, trial_num: int) -> None:
        spec = get_world_spec(world)
        nav_locked = False
        try:
            wait_free = time.monotonic() + 5.0
            while time.monotonic() < wait_free and self._is_next_day_active():
                wd = getattr(self.engine, "watchdog", None)
                if not self.engine._cb_nav_busy and not self.engine._cb_calib_busy and not bool(
                    wd and wd.get_status_dict().get("restarting")
                ):
                    break
                time.sleep(0.15)

            if not self._is_next_day_active():
                return

            wd = getattr(self.engine, "watchdog", None)
            if self.engine._cb_nav_busy or self.engine._cb_calib_busy or bool(wd and wd.get_status_dict().get("restarting")):
                msg = f"⚠️ {spec['title']}: Dispečer právě provádí jinou navigaci/restart — zkus změnu zkoušky za chvíli."
                self._set_phase_note("IDLE", msg)
                self.engine.log(msg)
                return

            self.engine._cb_nav_busy = True
            nav_locked = True
            self.engine.ctrl.release_r()
            self.engine.ctrl.wake_displays()

            if hasattr(self.engine, "scheduler"):
                self.engine.scheduler.note_manual_world_select(12.0)

            hwnd, _ = find_strict_world_hwnd(self.engine, world)
            if not hwnd:
                hwnd, _ = self.engine.ensure_world_window_ready(world, launch_if_missing=False)
            if not hwnd:
                msg = f"⚠️ {spec['title']} ({spec['czCode']}) není zapnutý — nejprve otevři okno světa."
                self._set_phase_note("IDLE", msg)
                self.engine.ctrl.beep(380, 130)
                self.engine.log(msg)
                return

            mx, my, _, _ = self.engine._sync_monitor_for_hwnd(hwnd)
            self.engine.ctrl.bring_to_foreground(hwnd)
            time.sleep(0.24)
            self._reset_browser_zoom_100(hwnd)

            self.engine.scanner.refresh_snapshot()
            already_open_trial = classify_cb_trial_screen(self.engine.scanner)[0] != "NONE"

            if not already_open_trial:
                in_cb = self.engine._is_already_in_cb("", world, hwnd=hwnd) or probe_cb_map_zpet_button(mx, my)
                if not in_cb:
                    cb_x, cb_y = self.engine.get_world_cb_entry(world)
                    self._set_phase_note(
                        "NEXT_DAY_ENTERING_CB",
                        f"⚔️ {spec['title']}: Vstupuji z města do mapy CB ({cb_x}, {cb_y}) pro změnu zkoušky...",
                    )
                    close_forge_hammer_html_boxes(self.engine, world=world, suppress_sec=8, wait_bridge_s=0.38)
                    self.engine._align_city_to_rt_for_cb(hwnd, world=world)
                    self.engine._click_local(cb_x, cb_y, hold_ms=24)
                    time.sleep(0.04)
                    self.engine._move_local(SAFE_MAP_X, SAFE_MAP_Y)

                    enter_deadline = time.monotonic() + 5.5
                    while time.monotonic() < enter_deadline and self._is_next_day_active():
                        time.sleep(0.25)
                        self.engine.scanner.refresh_snapshot()
                        if classify_cb_trial_screen(self.engine.scanner)[0] != "NONE":
                            already_open_trial = True
                            break
                        if self.engine._is_already_in_cb("", world, hwnd=hwnd) or probe_cb_map_zpet_button(mx, my):
                            in_cb = True
                            break

                    if not in_cb and not already_open_trial:
                        close_offseason_cb_popup(self.engine, world=world)
                        msg = f"⚠️ {spec['title']}: Nepodařilo se otevřít mapu CB (zkontroluj, zda běží kolo CB a F7 bod)."
                        self._set_phase_note("IDLE", msg)
                        self.engine.ctrl.beep(380, 130)
                        self.engine.log(msg)
                        return
                else:
                    # Zavreme pripadna otevrena okna v mape CB (sektor, vysledky bitvy, Provincni budovy) pred stiskem T.
                    self.engine.close_any_center_dialogs(5)
                    time.sleep(0.18)

            if not self._is_next_day_active():
                return

            if not already_open_trial:
                self._set_phase_note(
                    "NEXT_DAY_OPENING",
                    f"📅 {spec['title']}: Otevírám v mapě CB okno zkoušek (klávesa T) -> Zkouška {trial_num}...",
                )
                for attempt in range(2):
                    if not self._is_next_day_active():
                        return
                    send_key_t_in_cb_map(self.engine, hwnd)
                    open_deadline = time.monotonic() + (2.4 if attempt == 0 else 2.8)
                    while time.monotonic() < open_deadline and self._is_next_day_active():
                        time.sleep(0.22)
                        self.engine.scanner.refresh_snapshot()
                        if classify_cb_trial_screen(self.engine.scanner)[0] != "NONE":
                            already_open_trial = True
                            break
                    if already_open_trial:
                        break
                    self.engine.close_any_center_dialogs(3)
                    time.sleep(0.16)

            if not already_open_trial:
                msg = f"⚠️ {spec['title']}: Po stisku klávesy T se okno výběru zkoušky neotevřelo."
                self._set_phase_note("IDLE", msg)
                self.engine.ctrl.beep(380, 130)
                self.engine.log(msg)
                return

            ok, res_msg = select_and_confirm_next_day_trial(self, world, trial_num, self._is_next_day_active)
            stamp = time.strftime("%H:%M")
            with self._lock:
                self._phase = "DONE" if ok else "IDLE"
                self._note = res_msg
                if ok:
                    self._last_done_txt = f"{spec['title']} • Další den Zk. {trial_num} ({stamp})"

            if ok:
                self._record_next_day_trial_saved(world, trial_num)
                self.engine.was_in_fight = False
                self.engine.reset_prep_state()
                self.engine.ctrl.beep(880, 80)
                self.engine.ctrl.beep(1160, 105)
            else:
                self.engine.ctrl.beep(380, 130)
            self.engine.log(res_msg)
        except Exception as exc:
            close_cb_trial_window(self.engine, max_attempts=2)
            err_msg = f"⚠️ Chyba při změně zkoušky na další den ({spec['title']}): {exc}"
            self._set_phase_note("IDLE", err_msg)
            self.engine.log(err_msg)
        finally:
            if hasattr(self.engine, "queue_browser_patch"):
                try:
                    self.engine.queue_browser_patch({"suppressFhBoxesSec": 0}, world=world)
                except Exception:
                    pass
            if nav_locked:
                self.engine._cb_nav_busy = False
            with self._lock:
                self._next_day_busy = False
                if self._next_day_abort and not self.armed:
                    self._phase = "IDLE"
            self.engine.sync_wake_lock()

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

    def _push_stored_profile_to_world(self, world: str) -> None:
        """Nahraje ulozeny bojovy profil sveta (tabory, rezim oblehu, cil, limity, skryti panelu) do PmCbStit pred zapnutim F9."""
        if hasattr(self.engine, "get_world_profile") and hasattr(self.engine, "queue_browser_patch"):
            prof = self.engine.get_world_profile(world)
            prof_keys = getattr(
                self.engine,
                "WORLD_PROFILE_KEYS",
                (
                    "autoBuildCamps",
                    "campBuildMode",
                    "fightUnmarked",
                    "guardCenterRings",
                    "autoMarkTarget20",
                    "ignoreLimits",
                    "maxPenalty",
                    "maxAttrition",
                    "stopMargin",
                    "panelHidden",
                ),
            )
            patch = {k: prof[k] for k in prof_keys if k in prof}
            if patch:
                self.engine.queue_browser_patch(patch, world=world)

    def _higher_priority_started_world_fighting(self, next_world: str) -> tuple[str, str]:
        """Zjisti, zda jiz spusteny svet s vyssi prioritou (zejmena Svet H!) prave bojuje nebo se mu do 22 s otevre terc."""
        sched = getattr(self.engine, "scheduler", None)
        if sched is None:
            return "", ""
        now_mono = time.monotonic()
        now_ep = time.time()
        next_idx = sched.world_priority_index(next_world) if hasattr(sched, "world_priority_index") else (0 if next_world == "H" else 1)
        with self._lock:
            started = [w for w in self.get_queued_worlds() if w in self._completed_worlds]
            started_times = dict(self._world_started_mono)

        for sw in started:
            sw_idx = sched.world_priority_index(sw) if hasattr(sched, "world_priority_index") else (0 if sw == "H" else 1)
            if sw_idx >= next_idx:
                continue
            # Tesne po vstupu do CB na vyssim svete (napr. H) pockame 4.2 s, aby Stit stihl vyhodnotit otevrene sektory u zakladny
            if (now_mono - started_times.get(sw, 0.0)) < 4.2:
                return sw, "načítání terčů u základny"
            if getattr(self.engine, "was_in_fight", False) and getattr(sched, "exec_world", "") == sw:
                return sw, "FIGHT"
            _, sw_cmd, sw_unl, _ = sched._read_world_live_state(sw, now_ep)
            if sw_cmd.startswith(("FIGHT:", "OPEN:", "PREP:", "BUILD:", "ENTER_CB:")):
                return sw, sw_cmd.split(":", 1)[0]
            if 0.0 < sw_unl <= 22.0:
                return sw, f"terč za {int(round(sw_unl))}s"
        return "", ""

    def _finish_and_handover_to_f9(self, world: str, trial_num: int, already_active: bool) -> None:
        spec = get_world_spec(world)
        stamp = time.strftime("%H:%M")
        self._push_stored_profile_to_world(world)

        with self._lock:
            self._completed_worlds.add(world)
            self._world_started_mono[world] = time.monotonic()
            queued = self.get_queued_worlds()
            completed_ordered = [w for w in queued if w in self._completed_worlds]
            pending = [w for w in queued if w not in self._completed_worlds]

            if not pending:
                done_sum = " → ".join(f"{w}:Zk.{self.get_world_trial(w)}" for w in completed_ordered)
                msg = (
                    f"✅ Start CB dokončen ({done_sum} v {stamp}) — všechny světy předány do F9 (priorita {' → '.join(completed_ordered)})!"
                    if len(completed_ordered) > 1
                    else (
                        f"✅ {spec['title']}: Mapa CB už běží ({stamp}) — jednorázový start vypnut, předáno do F9 bojů."
                        if already_active
                        else f"✅ {spec['title']}: Zkouška {trial_num} nastavena v {stamp} — startér vypnut, zapínám F9 boje!"
                    )
                )
                self.armed = False
                self._planned_for_epoch = 0
                self._active_mode_prepared = False
                self._phase = "DONE"
                self._burst_attempts_done = 0
                self._burst_exhausted = False
                self._last_done_txt = f"{done_sum} ({stamp})" if len(completed_ordered) > 1 else f"{spec['title']} • Zkouška {trial_num} ({stamp})"
                self._note = msg
                all_done = True
            else:
                next_w = pending[0]
                self.target_world = next_w
                self._phase = "WAITING_NEXT_WORLD"
                self._burst_attempts_done = 0
                self._burst_exhausted = False
                self._next_poll_mono = time.monotonic() + 3.5
                rem_txt = ", ".join(f"{w} (Zk.{self.get_world_trial(w)})" for w in pending)
                msg = (
                    f"✅ {spec['title']} připraven ({'mapa CB již běžela' if already_active else f'Zkouška {trial_num}'}, {stamp}) "
                    f"a zapnut v F9 — zbývá spustit: {rem_txt}"
                )
                self._note = msg
                all_done = False

        if all_done:
            self._persist_armed_state(False, 0)
        if hasattr(self.engine, "queue_browser_patch"):
            self.engine.queue_browser_patch({"suppressFhBoxesSec": 0}, world=world)

        self.engine.invalidate_camera_state()
        self.engine.ctrl.beep(880, 85)
        self.engine.ctrl.beep(1180, 115)
        self.engine.log(msg)
        time.sleep(1.0)
        if self._running:
            self.engine.align_map_lt_manual(world)
            time.sleep(0.35)
            self._push_stored_profile_to_world(world)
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

        for _ in range(2):
            self.engine.scanner.refresh_snapshot()
            promo_x, promo_y = self.engine.scanner.find_promo_offer_close_btn()
            if promo_x <= 0 or promo_y <= 0:
                break
            self.engine._click_local(promo_x, promo_y, hold_ms=20)
            time.sleep(0.25)

        dismiss_splash = getattr(self.engine, "_dismiss_dimmed_city_splash_if_any", None)
        if callable(dismiss_splash):
            for _ in range(3):
                self.engine.scanner.refresh_snapshot()
                if not dismiss_splash(mx, my):
                    break
                time.sleep(0.22)

        cb_x, cb_y = self.engine.get_world_cb_entry(world)
        self._set_phase_note("OPENING_CB", f"⚔️ {spec['title']}: Srovnávám město na RT a zkouším otevřít CB ({cb_x}, {cb_y})...")
        close_forge_hammer_html_boxes(self.engine, world=world, suppress_sec=9, wait_bridge_s=0.45)
        self.engine._align_city_to_rt_for_cb(hwnd, world=world)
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

        close_offseason_cb_popup(self.engine, world=world)
        return "not_started_yet"

    def _starter_loop(self) -> None:
        while self._running:
            try:
                if not self.armed or self._next_day_busy:
                    time.sleep(0.35)
                    continue
                wd = getattr(self.engine, "watchdog", None)
                if self.engine._cb_nav_busy or self.engine._cb_calib_busy or bool(wd and wd.get_status_dict().get("restarting")):
                    time.sleep(0.45)
                    continue

                with self._lock:
                    queued_worlds = self.get_queued_worlds()
                    pending_worlds = [w for w in queued_worlds if w not in self._completed_worlds]
                    if not pending_worlds:
                        self.armed = False
                        self._phase = "DONE"
                        continue
                    world = pending_worlds[0]
                    self.target_world = world
                    trial_num = self.get_world_trial(world)
                    burst_done = self._burst_attempts_done
                    burst_exhausted = self._burst_exhausted
                    planned_ep = self._planned_for_epoch
                    active_prepared = self._active_mode_prepared
                    any_started = bool(self._completed_worlds)

                spec = get_world_spec(world)
                q_summary = self._format_queue_summary(queued_worlds)
                cal = get_cb_calendar_state()
                cal_state = str(cal["state"])
                today_key = str(cal["todayKey"])
                sec_of_day = int(cal["secOfDay"])
                now_mono = time.monotonic()

                # 1) Prestavka mezi koly CB (Po 08:00 -> startovni Ct 07:54:59): naprosty klid bez klikani a bez sahani na Chrome
                if cal_state == "OFF_SEASON":
                    self._set_phase_note(
                        "PLANNED_WAIT",
                        f"📅 Naplánováno na {cal['nextStartLabel']} (za {cal['countdownToStartTxt']}) • "
                        f"Fronta startu: {q_summary} — do čtvrtka 07:55 v klidu.",
                    )
                    self.engine.sync_wake_lock()
                    time.sleep(1.5)
                    continue

                # 2) Startovni ctvrtek 07:55:00 .. 07:59:39: probudit prostredi a pripravit Chrome (Svet H jako posledni, at zustane v popredi!)
                if cal_state == "START_PRECHECK":
                    if not active_prepared:
                        self.engine.log(
                            f"⏰ Nastalo 07:55 startovního čtvrtka — připravuji světy ({q_summary}) "
                            "na start nového kola CB po 08:00..."
                        )
                        self._prepare_active_cb_start_mode(queued_worlds[0])
                    if self._pre8_check_done_day != today_key:
                        self._busy = True
                        self.engine._cb_nav_busy = True
                        try:
                            for qw in reversed(queued_worlds):
                                if not self._is_active_run():
                                    break
                                q_spec = get_world_spec(qw)
                                self._set_phase_note(
                                    "WAITING_8AM",
                                    f"🌐 Příprava před 8:00: kontroluji/čistím Chrome pro {q_spec['title']} ({q_spec['czCode']})...",
                                )
                                self._push_stored_profile_to_world(qw)
                                self._ensure_healthy_browser(qw, is_pre8_window=True)
                                self._push_stored_profile_to_world(qw)
                                if hasattr(self.engine, "queue_browser_patch"):
                                    self.engine.queue_browser_patch(
                                        {"closeFhStamp": int(time.time() * 1000), "suppressFhBoxesSec": 8},
                                        world=qw,
                                    )
                            with self._lock:
                                self._pre8_check_done_day = today_key
                                self._phase = "WAITING_8AM"
                        finally:
                            self.engine._cb_nav_busy = False
                            self._busy = False
                        continue
                    m_rem, s_rem = divmod(max(0, self.POLL_WINDOW_START_SEC - sec_of_day), 60)
                    self._set_phase_note(
                        "WAITING_8AM",
                        f"✅ Chrome připraven ({q_summary}) — start nového kola CB za {m_rem}m {s_rem:02d}s (1. na řadě {spec['title']})",
                    )
                    self.engine.sync_wake_lock()
                    time.sleep(0.8)
                    continue

                # Pokud uz vyssi prioritni svet (napr. Svet H!) odstartoval a prave bojuje uvodni sektory, nesebrat mu mys!
                if any_started:
                    busy_w, busy_reason = self._higher_priority_started_world_fighting(world)
                    if busy_w:
                        b_spec = get_world_spec(busy_w)
                        rem_list = ", ".join(f"{w}:Zk.{self.get_world_trial(w)}" for w in pending_worlds)
                        self._set_phase_note(
                            "WAITING_H_IDLE",
                            f"⚔️ {b_spec['title']} má prioritu a právě bojuje ({busy_reason}) — "
                            f"jakmile dobojuje otevřené terče, spustím CB na: {rem_list}",
                        )
                        time.sleep(1.0)
                        continue

                # 3) Startovni ctvrtek 08:00:02 .. 08:45:00 (nebo dokonceni dalsich svetu ve fronte po 08:45, pokud H bojoval)
                in_extended_multi_window = bool(any_started and cal["isStartThursday"] and sec_of_day <= (10 * 3600 + 30 * 60))
                if cal_state == "START_POLL_WINDOW" or in_extended_multi_window:
                    if not active_prepared:
                        self._prepare_active_cb_start_mode(world)
                    poll_iv = (
                        self.POLL_INTERVAL_FAST_SEC
                        if (cal["isStartThursday"] and sec_of_day <= self.POLL_FAST_UNTIL_SEC)
                        else self.POLL_INTERVAL_SEC
                    )
                    if now_mono >= self._next_poll_mono:
                        self._busy = True
                        self.engine._cb_nav_busy = True
                        self.engine.ctrl.release_r()
                        try:
                            self._push_stored_profile_to_world(world)
                            res = self._attempt_cb_entry_and_trial(world, trial_num)
                            if self.armed and world not in self._completed_worlds and res in ("not_started_yet", "no_window"):
                                with self._lock:
                                    self._next_poll_mono = time.monotonic() + poll_iv
                                    self._phase = "POLLING_CB"
                                    self._note = (
                                        f"⏳ {spec['title']}: CB v {time.strftime('%H:%M:%S')} ještě nezačaly "
                                        f"(servery otevírají ~08:00–08:06) — další pokus za {int(poll_iv)} s ({q_summary})"
                                    )
                        finally:
                            self.engine._cb_nav_busy = False
                            self._busy = False
                    else:
                        rem_p = max(1, int(round(self._next_poll_mono - now_mono)))
                        self._set_phase_note(
                            "POLLING_CB",
                            f"⏳ {spec['title']}: Čekám na otevření kola CB (další pokus za {rem_p} s) • Fronta: {q_summary}",
                        )
                    time.sleep(0.6)
                    continue

                # 4) Bezici 11denni kolo CB (ACTIVE_ROUND)
                if planned_ep > 0 and not any_started:
                    fail_msg = (
                        f"⚠️ Nové kolo CB se do 08:45 nepodařilo otevřít ({q_summary}) — "
                        "zkontroluj přihlášení ve FoE a F7 bod budovy CB."
                    )
                    self.disarm(reason=fail_msg, silent=True)
                    self.engine.ctrl.beep(380, 140)
                    continue

                if not active_prepared and not any_started:
                    self._prepare_active_cb_start_mode(world)

                max_burst = self.BURST_MAX_ATTEMPTS_DAYTIME
                if not burst_exhausted and burst_done < max_burst:
                    if now_mono >= self._next_poll_mono:
                        attempt_no = burst_done + 1
                        self._busy = True
                        self.engine._cb_nav_busy = True
                        self.engine.ctrl.release_r()
                        try:
                            self._push_stored_profile_to_world(world)
                            res = self._attempt_cb_entry_and_trial(world, trial_num)
                            if self.armed and world not in self._completed_worlds and res in ("not_started_yet", "no_window"):
                                if attempt_no >= max_burst:
                                    # Pokud selhal vedlejsi svet ve fronte, preskocime ho a nechame bezet F9 na uz spustenych!
                                    if len(pending_worlds) > 1 or any_started:
                                        self.engine.log(
                                            f"⚠️ {spec['title']} ({spec['czCode']}): Po {max_burst} pokusech se CB neotevřely — přeskakuji tento svět."
                                        )
                                        with self._lock:
                                            self._completed_worlds.add(world)
                                            self._burst_attempts_done = 0
                                            self._burst_exhausted = False
                                            self._next_poll_mono = 0.0
                                            rem_after = [w for w in queued_worlds if w not in self._completed_worlds]
                                            if not rem_after:
                                                self.armed = False
                                                self._phase = "DONE"
                                                self._note = f"⚠️ Dokončeno s přeskočením {spec['title']} (zkontroluj jeho F7 bod CB)."
                                        if not self.armed:
                                            self._persist_armed_state(False, 0)
                                    else:
                                        fail_msg = (
                                            f"⚠️ {spec['title']} ({spec['czCode']}): Po {max_burst} pokusech se CB neotevřely — "
                                            "zkontroluj přihlášení a F7 bod budovy CB."
                                        )
                                        self.disarm(reason=fail_msg, silent=True)
                                        self.engine.ctrl.beep(380, 140)
                                else:
                                    with self._lock:
                                        self._burst_attempts_done = attempt_no
                                        self._next_poll_mono = time.monotonic() + self.BURST_RETRY_INTERVAL_SEC
                                        self._phase = "RETRYING_ENTRY"
                                        self._note = (
                                            f"⏳ {spec['title']}: Vstup do CB se zatím nepotvrdil (pokus {attempt_no}/{max_burst}) "
                                            f"— další za {int(self.BURST_RETRY_INTERVAL_SEC)} s..."
                                        )
                        finally:
                            self.engine._cb_nav_busy = False
                            self._busy = False
                    else:
                        rem_b = max(1, int(round(self._next_poll_mono - now_mono)))
                        self._set_phase_note(
                            "RETRYING_ENTRY",
                            f"⏳ {spec['title']}: Opakuji pokus o vstup do CB ({burst_done + 1}/{max_burst}) za {rem_b} s -> Zkouška {trial_num}",
                        )
                    time.sleep(0.6)
                    continue

                self.disarm(
                    reason=f"⚠️ {spec['title']} ({spec['czCode']}): Vstup do CB se nezdařil — zkontroluj F7 bod budovy CB.",
                    silent=True,
                )
            except Exception as exc:
                self._busy = False
                self.engine.log(f"Chyba CbTrialStarter: {exc}")
                time.sleep(1.0)
