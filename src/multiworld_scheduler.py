# STAVITEL_WIN_APP: PmCbDispecer
"""Vice-svetovy prioritni planovac CB (soubezne hlidani vybranych svetu s prioritou Sveta H)."""

from __future__ import annotations

from collections.abc import Iterable
import time
from typing import Any

from src.browser_watchdog import get_system_idle_seconds
from src.worlds_meta import get_world_spec, normalize_world_letter

DEFAULT_WORLD_PRIORITY: tuple[str, ...] = ("H", "A", "B", "C", "D", "E", "F", "G")

H_PREEMPT_UNLOCK_LEAD_SEC = 8.0
SECONDARY_WAKE_LEAD_SEC = 7.2
CITY_PRE_FIGHT_ENTER_LEAD_SEC = 65.0
H_CITY_PREEMPT_ACTIVE_FIGHT_LEAD_SEC = 22.0
PREEMPT_FIGHT_COOLDOWN_SEC = 9.8
TAB_SWITCH_COOLDOWN_SEC = 3.0


class MultiWorldScheduler:
    """Spravuje seznam hlidanych svetu (F9 / panel CB) a prepinani oken s nejvyssi prioritou Sveta H."""

    def __init__(self, engine: Any) -> None:
        self.engine = engine
        self.watched_worlds: set[str] = set()
        self.exec_world: str = ""
        self._handover_from_world: str = ""
        self.user_arm_seq: dict[str, int] = {}
        self.last_tab_id: dict[str, str] = {}
        self.preempted_until: dict[str, float] = {}
        self.last_tab_switch_at: dict[str, float] = {}
        self.manual_focus_until: float = 0.0
        self.idle_since: float = 0.0

    def get_priority_order(self) -> list[str]:
        """Vrati kompletni poradi priorit svetu A-H, kde Svet H je VZDY pevne na 1. miste."""
        with self.engine._lock:
            raw = self.engine.config.get("world_priority_order")
            out: list[str] = ["H"]
            if isinstance(raw, list):
                for item in raw:
                    ltr = normalize_world_letter(str(item or ""), "")
                    if ltr and ltr in DEFAULT_WORLD_PRIORITY and ltr not in out:
                        out.append(ltr)
            for fallback_w in DEFAULT_WORLD_PRIORITY:
                if fallback_w not in out:
                    out.append(fallback_w)
            return out

    def set_priority_order(self, order: Iterable[str]) -> list[str]:
        clean: list[str] = ["H"]
        for item in order:
            ltr = normalize_world_letter(str(item or ""), "")
            if ltr and ltr in DEFAULT_WORLD_PRIORITY and ltr not in clean:
                clean.append(ltr)
        for fallback_w in DEFAULT_WORLD_PRIORITY:
            if fallback_w not in clean:
                clean.append(fallback_w)
        with self.engine._lock:
            self.engine.config["world_priority_order"] = clean
            self.engine.save_config()
        self.engine.log(f"🥇 Uloženo pořadí priorit světů: {' → '.join(clean)}")
        return clean

    def move_world_priority(self, world: str, direction: str) -> list[str]:
        """Posune vedlejsi svet A-G o 1 pozici nahoru ('up') nebo dolu ('down'). Svet H je zamceny na #1."""
        ltr = normalize_world_letter(world, "H")
        order = self.get_priority_order()
        if ltr == "H" or ltr not in order:
            return order
        idx = order.index(ltr)
        d_clean = str(direction or "").strip().lower()
        if d_clean in ("up", "left", "prev", "-1") and idx > 1:
            order[idx - 1], order[idx] = order[idx], order[idx - 1]
            return self.set_priority_order(order)
        if d_clean in ("down", "right", "next", "+1", "1") and idx < len(order) - 1:
            order[idx + 1], order[idx] = order[idx], order[idx + 1]
            return self.set_priority_order(order)
        return order

    def world_priority_index(self, world: str) -> int:
        ltr = normalize_world_letter(world, "H")
        if ltr == "H":
            return 0
        order = self.get_priority_order()
        return order.index(ltr) if ltr in order else 99

    def sort_worlds(self, worlds: Iterable[str]) -> list[str]:
        order = self.get_priority_order()
        rank_map = {w: idx for idx, w in enumerate(order)}
        unique = {normalize_world_letter(w, "") for w in worlds if str(w or "").strip()}
        unique.discard("")
        return sorted(unique, key=lambda w: (rank_map.get(w, 99), w))

    def ordered_watched(self) -> list[str]:
        with self.engine._lock:
            return self.sort_worlds(self.watched_worlds)

    def is_world_watched(self, world: str | None = None) -> bool:
        ltr = normalize_world_letter(world, self.engine.active_world) if world else self.engine.active_world
        with self.engine._lock:
            return ltr in self.watched_worlds

    def format_badge_text(self) -> str:
        lst = self.ordered_watched()
        if not lst:
            return "⏸ F9: VYPNUTO"
        if len(lst) == 1:
            return f"🟢 F9: Svět {lst[0]}"
        return f"🟢 F9: {', '.join(lst)}"

    def note_manual_world_select(self, seconds: float = 14.0) -> None:
        self.manual_focus_until = time.monotonic() + max(1.0, float(seconds))

    def detect_foreground_foe_world(self) -> str:
        for item in self.engine.ctrl.list_foe_windows():
            if item.get("foreground") and item.get("world"):
                return normalize_world_letter(str(item["world"]), self.engine.active_world)
        return self.engine.active_world

    def on_telemetry(self, w_ltr: str, payload: dict[str, Any]) -> dict[str, Any]:
        """Zpracuje zmenu tlacitka 'Zapnout hlidace (pro F9)' v prohlizeci a obnovi armed:true po reloadu zalozky."""
        seq = int(payload.get("userArmSeq") or 0)
        p_armed = bool(payload.get("armed"))
        in_cmd = str(payload.get("cmd") or "").strip()
        in_tab_id = str(payload.get("tabId") or "").strip()
        is_stop_cmd = in_cmd.startswith("STOP:")
        extra_patch: dict[str, Any] = {}

        with self.engine._lock:
            prev_seq = self.user_arm_seq.get(w_ltr)
            prev_tab = self.last_tab_id.get(w_ltr, "")
            is_new_tab = bool(in_tab_id and prev_tab and in_tab_id != prev_tab)
            if in_tab_id:
                self.last_tab_id[w_ltr] = in_tab_id

            if prev_seq is None:
                self.user_arm_seq[w_ltr] = seq
                ki_on = bool(getattr(getattr(self.engine, "ki", None), "active", False))
                cbt_on = bool(getattr(getattr(self.engine, "cb_trial", None), "armed", False))
                if w_ltr in self.watched_worlds and not p_armed and not is_stop_cmd:
                    extra_patch["armed"] = True
                elif p_armed and not is_stop_cmd and w_ltr not in self.watched_worlds and not ki_on and not cbt_on:
                    self._arm_world_internal(
                        w_ltr,
                        notify_browser=False,
                        source="Obnova z prohlížeče",
                        beep=False,
                        wake_display=False,
                    )
            elif is_new_tab:
                self.user_arm_seq[w_ltr] = seq
                if w_ltr in self.watched_worlds and not p_armed and not is_stop_cmd:
                    extra_patch["armed"] = True
            elif seq > prev_seq:
                self.user_arm_seq[w_ltr] = seq
                if p_armed:
                    self._arm_world_internal(w_ltr, notify_browser=False, source="Panel CB")
                else:
                    self._disarm_world_internal(w_ltr, notify_browser=False, source="Panel CB")
            else:
                self.user_arm_seq[w_ltr] = seq
                if w_ltr in self.watched_worlds and not p_armed and not is_stop_cmd:
                    extra_patch["armed"] = True

            extra_patch["pcAutoToggle"] = bool(w_ltr in self.watched_worlds)
        return extra_patch

    def toggle_world(
        self,
        enabled: bool | None = None,
        world: str | None = None,
        from_remote: bool = False,
        from_hotkey: bool = False,
    ) -> bool:
        if world:
            target_w = normalize_world_letter(world, self.engine.active_world)
        elif from_hotkey:
            target_w = self.detect_foreground_foe_world()
        else:
            target_w = self.engine.active_world

        self.engine._set_active_world_quiet(target_w)
        with self.engine._lock:
            currently_on = target_w in self.watched_worlds
            want_on = (not currently_on) if enabled is None else bool(enabled)

        src = "F9" if from_hotkey else ("Mobil/GUI" if from_remote else "PC")
        if want_on:
            self._arm_world_internal(target_w, notify_browser=True, source=src, beep=True)
            return True
        self._disarm_world_internal(target_w, notify_browser=True, source=src, beep=True)
        return False

    def disarm_all(self, notify_browser: bool = True) -> None:
        with self.engine._lock:
            prev_all = set(self.watched_worlds) | {self.engine.active_world}
            self.watched_worlds.clear()
            self.preempted_until.clear()
            self.exec_world = ""
            self._handover_from_world = ""
            self.idle_since = 0.0
            self.engine.auto_toggle = False
        if notify_browser:
            for w in prev_all:
                if w:
                    self.engine.queue_browser_patch({"armed": False}, world=w)

    def _arm_world_internal(
        self,
        world: str,
        notify_browser: bool = True,
        source: str = "F9",
        beep: bool = True,
        wake_display: bool = True,
    ) -> None:
        ltr = normalize_world_letter(world, self.engine.active_world)
        w_title = get_world_spec(ltr)["title"]
        freshly_selected_exec = False
        with self.engine._lock:
            self.watched_worlds.add(ltr)
            self.preempted_until.pop(ltr, None)
            if self._handover_from_world == ltr:
                self._handover_from_world = ""
            self.engine.manual_toggle = False
            self.engine.auto_toggle = True
            if not self.exec_world:
                self.exec_world = ltr
                freshly_selected_exec = True
            ordered = self.ordered_watched()

        if wake_display:
            self.engine.ctrl.wake_displays()
        self.engine.ctrl.enable_wake_lock()
        is_user_arm = not str(source or "").startswith("Obnova")
        if hasattr(self.engine, "note_world_armed"):
            self.engine.note_world_armed(ltr, immediate_user=is_user_arm)
        if freshly_selected_exec:
            self.engine.was_in_fight = False
            self.engine.invalidate_camera_state()
            self.engine.last_open_sig, self.engine.last_open_attempt_at = "", 0.0
            self.engine.last_build_sig, self.engine.last_build_attempt_at = "", 0.0
            self.engine.last_signal_sig, self.engine.last_signal_attempt_at = "", 0.0
            self.engine.last_handled_next = ""
            self.engine.blocked_ignore_id, self.engine.blocked_ignore_until = -1, 0.0
            self.engine.blocked_build_id, self.engine.blocked_build_until = -1, 0.0
            self.engine.fight_tick_counter = 0
            self.engine.manual_dialog_latched = False
        if notify_browser:
            self.engine.queue_browser_patch({"armed": True}, world=ltr)
        if beep:
            self.engine.ctrl.beep(740, 75)
            self.engine.ctrl.beep(980, 95)
        joined = ", ".join(ordered)
        prio_note = " (Svět H má prioritu)" if ("H" in ordered and len(ordered) > 1) else ""
        self.engine.log(f"CB Hlídač ZAPNUT pro {w_title} [{source}] — hlídané světy: {joined}{prio_note}")

    def _disarm_world_internal(
        self, world: str, notify_browser: bool = True, source: str = "F9", beep: bool = True
    ) -> None:
        ltr = normalize_world_letter(world, self.engine.active_world)
        w_title = get_world_spec(ltr)["title"]
        was_exec = False
        with self.engine._lock:
            self.watched_worlds.discard(ltr)
            self.preempted_until.pop(ltr, None)
            if self.exec_world == ltr or self.engine.active_world == ltr:
                self._handover_from_world = ltr
            if self.exec_world == ltr:
                was_exec = True
                self.exec_world = ""
            self.manual_focus_until = 0.0
            self.idle_since = 0.0
            ordered = self.ordered_watched()
            self.engine.auto_toggle = bool(ordered)
            if not ordered:
                self._handover_from_world = ""

        if was_exec:
            self.engine.ctrl.release_r()
            self.engine.reset_prep_state()
            self.engine.was_in_fight = False
            self.engine.manual_dialog_latched = False
        if notify_browser:
            self.engine.queue_browser_patch({"armed": False}, world=ltr)
        self.engine.sync_wake_lock()
        if beep:
            self.engine.ctrl.beep(420, 105)
        if ordered:
            self.engine._set_active_world_quiet(ordered[0])
            self.engine.log(f"{w_title} odebrán z hlídání [{source}] — dále hlídám: {', '.join(ordered)}")
        else:
            self.engine.woke_from_background = False
            self.engine.log(f"CB Autopilot VYPNUT ({w_title} [{source}]) — žádný hlídaný svět, spánek PC povolen")

    def _read_world_live_state(self, world: str, now_epoch: float) -> tuple[int, str, float, bool]:
        hwnd, _, title_cmd = self.engine.ctrl.find_foe_window(world)
        tel, tel_at = self.engine._get_world_tel_pair(world)
        tel_age = (now_epoch - tel_at) if tel_at > 0 else 999999.0
        bridge_fresh = tel_age < 3.4
        tel_cmd = str(tel.get("cmd") or "") if bridge_fresh else ""

        # Podrzet znamy cas odemceni sektoru i u minimalizovaneho/zakryteho okna Chrome nebo pri docasnem pobytu ve meste
        has_known_map = bool(str(tel.get("mapId") or "").strip())
        keep_known_unlock = bool(
            hwnd
            and tel_age < 900.0
            and (str(tel.get("activeMap") or "") == "gg" or has_known_map)
            and not title_cmd.startswith("STOP:")
        )
        raw_next_unlock = float(tel.get("nextUnlockEpochSec") or 0.0) if (bridge_fresh or keep_known_unlock) else 0.0
        if raw_next_unlock > now_epoch:
            unlock_in = raw_next_unlock - now_epoch
        elif raw_next_unlock > 0.0 and (now_epoch - raw_next_unlock) <= 25.0 and (not bridge_fresh or str(tel.get("activeMap") or "") != "gg"):
            # Sektor se prave odemkl, zatimco byl Chrome na pozadi uspany nebo ve meste -> okamzite vzbudit okno!
            unlock_in = 0.05
        else:
            unlock_in = 999999.0

        cmd = tel_cmd or (title_cmd if hwnd else "")
        targets = tel.get("targets") if bridge_fresh else None
        has_eligible_now = bool(
            isinstance(targets, list)
            and any(isinstance(t, dict) and bool(t.get("eligible")) for t in targets)
        )
        if cmd == "WAIT:MIMO_CB" and (has_eligible_now or 0.0 < unlock_in <= CITY_PRE_FIGHT_ENTER_LEAD_SEC):
            cmd = "ENTER_CB:TERC"
        if bridge_fresh and (not cmd or cmd == "IDLE" or cmd.startswith("WAIT:")):
            ca = tel.get("chatAnnounce")
            if isinstance(ca, dict) and bool(ca.get("wantSend")):
                t_id = str(ca.get("taskId") or "auto")
                if bool(ca.get("manual")):
                    cmd = f"CHAT_MANUAL:{t_id}"
                elif (
                    unlock_in > 40.0
                    and not self.engine.ctrl.is_lbutton_pressed()
                    and get_system_idle_seconds() >= 8.0
                ):
                    cmd = f"CHAT:{t_id}"
        if has_eligible_now and cmd.startswith(("FIGHT:", "OPEN:", "ENTER_CB:")):
            unlock_in = 0.0
        return hwnd, cmd, unlock_in, (bridge_fresh or keep_known_unlock)

    @staticmethod
    def _is_h_demanding_preemption(h_cmd: str, h_unlock_in: float) -> bool:
        if h_cmd.startswith(("FIGHT:", "OPEN:", "PREP:")):
            return True
        if h_cmd.startswith("ENTER_CB:"):
            return h_unlock_in <= H_CITY_PREEMPT_ACTIVE_FIGHT_LEAD_SEC
        return 0.0 < h_unlock_in <= H_PREEMPT_UNLOCK_LEAD_SEC

    def _has_active_work(self, world: str, cmd: str) -> bool:
        if cmd.startswith(("FIGHT:", "OPEN:", "PREP:", "ENTER_CB:", "BUILD:", "SIGNAL:", "CHAT:", "CHAT_MANUAL:")):
            return True
        if cmd == "WAIT:MIMO_CB" and hasattr(self.engine, "should_auto_enter_cb_now") and self.engine.should_auto_enter_cb_now(world):
            return True
        if world == self.exec_world and (cmd.startswith("NEXT:") or self.engine.was_in_fight):
            return True
        return False

    def _work_rank(self, world: str, cmd: str, unlock_in: float) -> tuple[int, int, int, float, str]:
        if cmd.startswith("FIGHT:"):
            tier = 0
        elif cmd.startswith("OPEN:") or (cmd.startswith("ENTER_CB:") and unlock_in <= H_CITY_PREEMPT_ACTIVE_FIGHT_LEAD_SEC):
            tier = 1
        elif cmd.startswith("PREP:"):
            tier = 2
        elif world == self.exec_world and (cmd.startswith("NEXT:") or self.engine.was_in_fight):
            tier = 3
        elif cmd.startswith(("BUILD:", "SIGNAL:")):
            tier = 4
        elif cmd.startswith(("CHAT:", "CHAT_MANUAL:")):
            tier = 5
        elif cmd.startswith("ENTER_CB:") or (0.0 < unlock_in <= SECONDARY_WAKE_LEAD_SEC):
            tier = 6
        elif cmd == "WAIT:MIMO_CB" and hasattr(self.engine, "should_auto_enter_cb_now") and self.engine.should_auto_enter_cb_now(world):
            tier = 7
        else:
            tier = 9
        sticky = 0 if world == self.exec_world else 1
        prio_idx = self.world_priority_index(world)
        return (tier, sticky, prio_idx, unlock_in, world)

    def _perform_handover(
        self,
        prev_w: str,
        next_w: str,
        states: dict[str, tuple[int, str, float, bool]],
    ) -> None:
        self.engine.ctrl.release_r()
        mono = time.monotonic()
        with self.engine._lock:
            prev_still_watched = bool(prev_w and prev_w in self.watched_worlds)

        if prev_w and prev_w != next_w:
            prev_hwnd = states.get(prev_w, (0, "", 999999.0, False))[0] or self.engine.ctrl.find_foe_window(prev_w)[0]
            prev_cmd = states.get(prev_w, (0, "", 999999.0, False))[1]
            if self.engine.was_in_fight:
                if prev_hwnd and self.engine.ctrl.is_foe_foreground(prev_hwnd):
                    self.engine._sync_monitor_for_hwnd(prev_hwnd)
                    time.sleep(0.16)
                    self.engine.close_after_fight()
                self.engine.was_in_fight = False
                if prev_still_watched and prev_cmd.startswith("FIGHT:"):
                    self.preempted_until[prev_w] = mono + PREEMPT_FIGHT_COOLDOWN_SEC

            self.engine.manual_dialog_latched = False
            self.engine.last_open_sig, self.engine.last_open_attempt_at = "", 0.0
            self.engine.last_build_sig, self.engine.last_build_attempt_at = "", 0.0
            self.engine.last_signal_sig, self.engine.last_signal_attempt_at = "", 0.0
            self.engine.last_handled_next = ""
            self.engine.fight_tick_counter = 0
            self.engine.invalidate_camera_state()

            next_spec = get_world_spec(next_w)
            prev_spec = get_world_spec(prev_w)
            next_st = states.get(next_w, (0, "", 999999.0, False))
            if not prev_still_watched:
                self.engine.log(f"🛡️ {prev_spec['title']} ukončen — přepínám okno zpět na {next_spec['title']}")
            elif next_w == "H" and (self._has_active_work("H", next_st[1]) or 0.0 < next_st[2] <= H_PREEMPT_UNLOCK_LEAD_SEC):
                self.engine.log(f"⚡ Priorita Svět H — přerušuji {prev_spec['title']} a přepínám na Svět H")
            elif next_w == "H":
                self.engine.log(f"🛡️ {prev_spec['title']} je v klidu — vracím dohled na prioritní Svět H")
            elif prev_w == "H":
                self.engine.log(f"🔄 Svět H čeká na zámky — přepínám ve volném čase na {next_spec['title']}")
            else:
                self.engine.log(f"🔄 Přepínám aktivní hlídání na {next_spec['title']}")

        self.exec_world = next_w
        self.engine._set_active_world_quiet(next_w)

        prev_disarmed = bool(prev_w and prev_w != next_w and not prev_still_watched)
        idle_return_to_h = bool(
            next_w == "H"
            and prev_w
            and prev_w != "H"
            and mono >= self.manual_focus_until
        )
        next_focus_cmd = states.get(next_w, (0, "", 999999.0, False))[1]
        if (
            (prev_disarmed or idle_return_to_h)
            and not next_focus_cmd.startswith("ENTER_CB:")
            and next_focus_cmd != "WAIT:MIMO_CB"
            and self.engine.config.get("auto_wake_browser", True)
        ):
            n_hwnd, _, _, n_fresh = states.get(next_w, (0, "", 999999.0, False))
            if not n_hwnd:
                n_hwnd = self.engine.ctrl.find_foe_window(next_w)[0]
            if not n_hwnd and n_fresh and (mono - self.last_tab_switch_at.get(next_w, 0.0)) >= TAB_SWITCH_COOLDOWN_SEC:
                self.last_tab_switch_at[next_w] = mono
                n_hwnd, _ = self.engine.ensure_world_window_ready(next_w, launch_if_missing=False)
            if n_hwnd and not self.engine.ctrl.is_foe_foreground(n_hwnd):
                reason_txt = (
                    "Návrat na prioritní Svět H"
                    if next_w == "H"
                    else f"Přepnutí na hlídaný {get_world_spec(next_w)['title']}"
                )
                self.engine._ensure_foe_active(n_hwnd, reason_txt)

    def resolve_step_command(self, in_action_step: bool = False) -> tuple[int, str]:
        """Vrati (hwnd, cmd) pro aktualni krok klikace vcetne vice-svetove priority H > ostatni svety."""
        now_epoch = time.time()
        mono = time.monotonic()

        cal_w, cal_hwnd, cal_cmd = self.engine._find_calib_or_test_on_other_world()
        if cal_cmd:
            if in_action_step and self.exec_world and cal_w and cal_w != self.exec_world:
                cur_h = self.engine.ctrl.find_foe_window(self.exec_world)[0]
                return cur_h, "PREP:PREEMPT_CALIB"
            if cal_w and cal_w != self.engine.active_world:
                self.engine.last_helper_cmd = ""
                self.engine._set_active_world_quiet(cal_w)
            self.engine.last_cmd_seen = cal_cmd
            return cal_hwnd, cal_cmd

        watched = self.ordered_watched()
        if not self.engine.auto_toggle or not watched:
            act_w = self.engine.active_world
            hwnd, cmd, _, _ = self._read_world_live_state(act_w, now_epoch)
            if cmd:
                self.engine.last_cmd_seen = cmd
            return hwnd, cmd

        if in_action_step:
            cur_w = self.exec_world if self.exec_world in watched else watched[0]
            cur_hwnd, cur_cmd, _, _ = self._read_world_live_state(cur_w, now_epoch)
            if "H" in watched and cur_w != "H":
                _, h_cmd, h_unl, _ = self._read_world_live_state("H", now_epoch)
                if self._is_h_demanding_preemption(h_cmd, h_unl):
                    return cur_hwnd, "PREP:PREEMPT_H"
            return cur_hwnd, cur_cmd

        states: dict[str, tuple[int, str, float, bool]] = {
            w: self._read_world_live_state(w, now_epoch) for w in watched
        }

        for w in list(watched):
            wh, wcmd, _, _ = states[w]
            if wcmd.startswith("STOP:"):
                if (w == self.exec_world or len(watched) == 1) and wh and self.engine.ctrl.is_foe_foreground(wh):
                    self.engine._sync_monitor_for_hwnd(wh)
                    if self.engine.was_in_fight:
                        time.sleep(0.28)
                    self.engine.close_after_fight()
                if w == self.exec_world:
                    self.engine.was_in_fight = False
                    self.engine.manual_dialog_latched = False
                self._disarm_world_internal(w, notify_browser=True, source=f"STOP:{wcmd[5:]}", beep=False)
                self.engine.ctrl.beep(520, 120)
                self.engine.ctrl.beep(390, 150)
                self.engine.ctrl.beep(290, 200)
                states.pop(w, None)

        watched = [w for w in self.ordered_watched() if w in states]
        if not watched:
            self.engine.auto_toggle = False
            self.engine.sync_wake_lock()
            return 0, "IDLE"

        for w in watched:
            wh, wcmd, wunl, wfresh = states[w]
            exp = self.preempted_until.get(w, 0.0)
            if exp > 0.0:
                if mono < exp and wcmd.startswith("FIGHT:"):
                    states[w] = (wh, "WAIT:PREEMPT_SYNC", wunl, wfresh)
                else:
                    self.preempted_until.pop(w, None)

        if "H" in states:
            _, h_cmd, h_unl, _ = states["H"]
            h_urgent = self._is_h_demanding_preemption(h_cmd, h_unl) or (
                self.exec_world == "H" and (h_cmd.startswith(("NEXT:", "BUILD:")) or self.engine.was_in_fight)
            )
            h_needs_city_entry = bool(
                h_cmd.startswith("ENTER_CB:")
                or (
                    h_cmd == "WAIT:MIMO_CB"
                    and hasattr(self.engine, "should_auto_enter_cb_now")
                    and self.engine.should_auto_enter_cb_now("H")
                )
            )
            sec_worlds = [w for w in watched if w != "H"]
            sec_active = [w for w in sec_worlds if self._has_active_work(w, states[w][1])]
            sec_urgent_combat = any(
                states[w][1].startswith(("FIGHT:", "OPEN:", "PREP:"))
                or (states[w][1].startswith("ENTER_CB:") and states[w][2] <= H_CITY_PREEMPT_ACTIVE_FIGHT_LEAD_SEC)
                for w in sec_worlds
            )

            if h_urgent or (h_needs_city_entry and not sec_urgent_combat):
                chosen_w = "H"
                self.idle_since = 0.0
            elif h_cmd.startswith("BUILD:") and not sec_active:
                chosen_w = "H"
                self.idle_since = 0.0
            elif sec_active:
                sec_active.sort(key=lambda w: self._work_rank(w, states[w][1], states[w][2]))
                chosen_w = sec_active[0]
                self.idle_since = 0.0
            else:
                sec_imm = [w for w in sec_worlds if 0.0 < states[w][2] <= SECONDARY_WAKE_LEAD_SEC]
                if sec_imm and h_unl > 16.0:
                    sec_imm.sort(key=lambda w: (self.world_priority_index(w), states[w][2]))
                    chosen_w = sec_imm[0]
                    self.idle_since = 0.0
                elif self.exec_world in sec_worlds and mono < self.manual_focus_until:
                    chosen_w = self.exec_world
                elif self.exec_world in sec_worlds:
                    if self.idle_since <= 0.0:
                        self.idle_since = mono
                    chosen_w = "H" if (mono - self.idle_since) >= 1.5 else self.exec_world
                else:
                    chosen_w = "H"
                    self.idle_since = 0.0
        else:
            ranked = sorted(watched, key=lambda w: self._work_rank(w, states[w][1], states[w][2]))
            best = ranked[0]
            if self._has_active_work(best, states[best][1]) or (0.0 < states[best][2] <= SECONDARY_WAKE_LEAD_SEC):
                chosen_w = best
            elif self.engine.active_world in states and mono < self.manual_focus_until:
                chosen_w = self.engine.active_world
            elif self.exec_world in states:
                chosen_w = self.exec_world
            else:
                chosen_w = best

        if chosen_w != self.exec_world:
            prev_w = self.exec_world or self._handover_from_world
            self._handover_from_world = ""
            self._perform_handover(prev_w, chosen_w, states)
        else:
            if self._handover_from_world:
                prev_from = self._handover_from_world
                self._handover_from_world = ""
                if prev_from != chosen_w:
                    self._perform_handover(prev_from, chosen_w, states)
            if self.engine.active_world != chosen_w and mono >= self.manual_focus_until:
                self.engine._set_active_world_quiet(chosen_w)

        c_hwnd, c_cmd, c_unl, c_fresh = states[chosen_w]
        needs_win = (
            c_cmd.startswith(("FIGHT:", "OPEN:", "PREP:", "BUILD:", "SIGNAL:", "CHAT:", "CHAT_MANUAL:"))
            or (0.0 < c_unl <= SECONDARY_WAKE_LEAD_SEC)
        )
        if not c_hwnd and c_fresh and needs_win:
            if (mono - self.last_tab_switch_at.get(chosen_w, 0.0)) >= TAB_SWITCH_COOLDOWN_SEC:
                self.last_tab_switch_at[chosen_w] = mono
                c_hwnd, _ = self.engine.ensure_world_window_ready(chosen_w, launch_if_missing=False)
                if c_hwnd:
                    _, title_cmd = self.engine.ctrl.find_foe_window(chosen_w)[1:]
                    c_cmd = c_cmd or title_cmd

        if c_cmd:
            self.engine.last_cmd_seen = c_cmd

        wake_lead = H_PREEMPT_UNLOCK_LEAD_SEC if chosen_w == "H" else SECONDARY_WAKE_LEAD_SEC
        if (
            c_hwnd
            and self.engine.config.get("auto_wake_browser", True)
            and 0.0 < c_unl <= wake_lead
            and not self.engine.ctrl.is_foe_foreground(c_hwnd)
        ):
            self.engine._ensure_foe_active(c_hwnd, f"Blíží se odemčení terče ({get_world_spec(chosen_w)['title']})")

        return c_hwnd, c_cmd
