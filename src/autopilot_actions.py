# STAVITEL_WIN_APP: PmCbDispecer
"""Klikaci, kamerove, mestske (vstup do CB) a stavitelske rutiny pro FoE (100% BEZ klavesy Esc)."""

from __future__ import annotations

import ctypes
import os
import random
import re
import time

from src.win32_input import CB_TITLE_RE, IS_WIN
from src.worlds_meta import extract_world_from_title

FIGHT_X1, FIGHT_X2 = 941, 946
FIGHT_Y1, FIGHT_Y2 = 823, 826
ATTACK_BTN_X1, ATTACK_BTN_X2 = 955, 975
ATTACK_BTN_Y1, ATTACK_BTN_Y2 = 825, 834
SAFE_MAP_X, SAFE_MAP_Y = 435, 560
DEFAULT_CB_ENTRY_X, DEFAULT_CB_ENTRY_Y = 1353, 342

TEST_RE = re.compile(r"^TEST:(\d+):([A-Z0-9_]+):(-?\d+):(-?\d+)$")
MID_STOP_RE = re.compile(r"^(LM|RM)_(\d+)$")
CAMP_MAX_SLOTS = 2
CAMP_MAX_SLOTS_VP = 3


class AutopilotActionsMixin:
    """Obsahuje akce kamery, zavirani oken tlacitkem OK / krizkem [X] / klikem do mapy, vstup do CB, utok i stavbu taboru."""

    def _sync_monitor_for_hwnd(self, hwnd: int) -> tuple[int, int, int, int]:
        mx, my, mw, mh = self.ctrl.get_monitor_rect(hwnd)
        self.scanner.set_monitor_origin(mx, my)
        return mx, my, mw, mh

    def _resolve_target_xy(self, tx: int, ty: int, hwnd: int) -> tuple[int, int]:
        mx, my, mw, mh = self._sync_monitor_for_hwnd(hwnd)
        if mx <= tx < (mx + mw) and my <= ty < (my + mh):
            return tx, ty
        if 0 <= tx < mw and 0 <= ty < mh:
            return mx + tx, my + ty
        return max(mx + 12, min(mx + mw - 12, tx)), max(my + 12, min(my + mh - 12, ty))

    def _click_local(self, lx: int, ly: int, hold_ms: int = 16) -> None:
        gx, gy = self.scanner.to_global(lx, ly)
        self.ctrl.click_at(gx, gy, hold_ms=hold_ms)

    def _move_local(self, lx: int, ly: int) -> None:
        gx, gy = self.scanner.to_global(lx, ly)
        self.ctrl.move_mouse(gx, gy)

    def _is_already_in_cb(self, cmd: str, world: str | None = None, hwnd: int = 0) -> bool:
        """Overi, zda je ZADANY svet v mape CB — nepouzije titulek okna jineho sveta."""
        target_w = self.resolve_world(world)
        tel, tel_at = self._get_world_tel_pair(target_w)
        if (time.time() - tel_at) < 4.8:
            return str(tel.get("activeMap") or "") == "gg"

        check_h = hwnd or self.ctrl.find_foe_window(target_w)[0]
        if not check_h:
            return False
        title = self.ctrl._get_window_title(check_h)
        w_in_title = extract_world_from_title(title)
        if w_in_title and w_in_title != target_w:
            return False
        if not w_in_title:
            now = time.time()
            other_live = any((w != target_w and (now - ts) < 15.0) for w, ts in self.ctrl.telemetry_seen_at.items())
            if other_live:
                return False
        m_cb = CB_TITLE_RE.search(title)
        t_cmd = m_cb.group(1) if m_cb else (cmd if not world else "")
        return bool(t_cmd and t_cmd not in ("WAIT:MIMO_CB", "IDLE"))

    def _dismiss_dimmed_city_splash_if_any(self, mx: int, my: int) -> bool:
        """Zavre pripadny ztmaveny uvitaci banner ve meste (napr. start mistrovstvi/udalosti) klikem mimo nej."""
        if not IS_WIN or self.scanner.is_center_dialog_open():
            return False
        u32, gdi = ctypes.windll.user32, ctypes.windll.gdi32
        hdc = u32.GetDC(None)
        if not hdc:
            return False
        dim_icons = 0
        try:
            for lx in (30, 72, 114, 156, 198):
                c = int(gdi.GetPixel(ctypes.c_void_p(hdc), int(mx + lx), int(my + 885)))
                if c >= 0:
                    r, g, b = (c & 0xFF), ((c >> 8) & 0xFF), ((c >> 16) & 0xFF)
                    if 36 <= r <= 108 and 22 <= g <= 74 and 8 <= b <= 42 and (r - b) >= 14 and r > g > b:
                        dim_icons += 1
        finally:
            u32.ReleaseDC(None, ctypes.c_void_p(hdc))
        if dim_icons >= 4:
            self._click_local(SAFE_MAP_X, SAFE_MAP_Y, hold_ms=18)
            time.sleep(0.26)
            return True
        return False

    def _align_city_to_rt_for_cb(self, hwnd: int, world: str | None = None) -> None:
        """Maximalizuje okno, uklidi HTML boxy Forge Hammeru i bannery, oddali mesto a 4 tahy mimo pravou zonu srovna roh RT."""
        self.ctrl.release_r()
        target_w = self.resolve_world(world) if hasattr(self, "resolve_world") else (world or getattr(self, "active_world", "H"))
        if hasattr(self, "queue_browser_patch"):
            self.queue_browser_patch(
                {"closeFhStamp": int(time.time() * 1000), "suppressFhBoxesSec": 7},
                world=target_w,
            )
        if hwnd:
            self.ctrl.ensure_maximized(hwnd)
        mx, my, _, _ = self._sync_monitor_for_hwnd(hwnd)
        for _ in range(2):
            self.scanner.refresh_snapshot()
            px_off, py_off = self.scanner.find_promo_offer_close_btn()
            if px_off <= 0 or py_off <= 0:
                break
            self._click_local(px_off + random.randint(-2, 2), py_off + random.randint(-2, 2), hold_ms=20)
            time.sleep(0.24)
            self._move_local(SAFE_MAP_X, SAFE_MAP_Y)
            time.sleep(0.05)
        self.scanner.refresh_snapshot()
        self.dismiss_modal_popup_if_open(False)
        ok_bx, ok_by = self.scanner.find_provincni_budovy_ok_btn()
        if ok_bx > 0 and ok_by > 0:
            self._click_local(ok_bx, ok_by, hold_ms=16)
            time.sleep(0.18)
        else:
            cx, cy = self.scanner.find_top_right_close_btn()
            if cx > 0 and cy > 0:
                self._click_local(cx, cy, hold_ms=16)
                time.sleep(0.18)
        for _ in range(3):
            self.scanner.refresh_snapshot()
            if not self._dismiss_dimmed_city_splash_if_any(mx, my):
                break
        self._move_local(SAFE_MAP_X, SAFE_MAP_Y)
        time.sleep(0.03)
        self.ctrl.wheel_down(12)
        time.sleep(0.12)
        # Tazeni mimo pravou tretinu obrazovky (X <= 1060), kam Forge Hammer i Chrome staví okna a notifikace
        for _ in range(4):
            self._drag_canvas(1060, 230, 250, 840, steps=6, hold_end_s=0.105)
        time.sleep(0.18)

    def enter_cb_from_city(self, world: str | None = None) -> str:
        """Najde/prepne/spusti okno ZVOLENEHO sveta (ne cizi svet), z mesta srovna RT a klikne na budovu CB."""
        if getattr(self, "_cb_nav_busy", False):
            return "busy"
        self._cb_nav_busy = True
        try:
            target_world = self.resolve_world(world)
            if world:
                self.select_world(target_world, focus_window=False)
            self.ctrl.wake_displays()

            hwnd, _ = self.ensure_world_window_ready(
                target_world, launch_if_missing=True, wait_city_load=True
            )
            if not hwnd:
                self.log(f"Okno pro Svet {target_world} se zatim nenacetlo — zkus Vstoupit do CB za chvili znovu")
                return "launched_waiting"

            self._sync_monitor_for_hwnd(hwnd)
            self.ctrl.bring_to_foreground(hwnd)
            time.sleep(0.24)
            self.ctrl.reset_browser_zoom_100(hwnd)

            if self._is_already_in_cb("", target_world, hwnd=hwnd):
                self.log(f"Mapa Cechovnich bitev (Svet {target_world}) uz je otevrena")
                return "already_in_cb"

            cb_x, cb_y = self.get_world_cb_entry(target_world)
            self.log(f"Srovnavam mesto (Svet {target_world}) na RT a oteviram Cechovni bitvy ({cb_x}, {cb_y})...")
            try:
                from src.cb_trial_pixels import close_forge_hammer_html_boxes

                close_forge_hammer_html_boxes(self, world=target_world, suppress_sec=7, wait_bridge_s=0.40)
            except Exception:
                pass
            self._align_city_to_rt_for_cb(hwnd, world=target_world)
            self._click_local(cb_x, cb_y, hold_ms=24)

            wait_until = time.monotonic() + 5.2
            while time.monotonic() < wait_until and self._running:
                time.sleep(0.24)
                if self._is_already_in_cb("", target_world, hwnd=hwnd):
                    self.invalidate_camera_state()
                    self.ctrl.beep(880, 90)
                    self.log(f"Vstup do Cechovnich bitev (Svet {target_world}) uspesny — mapa CB aktivni")
                    return "entered_cb"
            self.log(f"Kliknuto na budovu CB ({cb_x}, {cb_y}) na Svete {target_world} — pripadne zkalibruj pres F7")
            return "clicked_cb"
        finally:
            if hasattr(self, "queue_browser_patch"):
                try:
                    self.queue_browser_patch({"suppressFhBoxesSec": 0}, world=self.resolve_world(world))
                except Exception:
                    pass
            self._cb_nav_busy = False

    def dismiss_modal_popup_if_open(self, take_snapshot: bool = False) -> int:
        if take_snapshot:
            self.scanner.refresh_snapshot()
        kind = self.scanner.find_modal_popup()
        if kind <= 0:
            return 0
        self.ctrl.release_r()
        self.reset_prep_state()
        self._click_local(
            self.scanner.modal_click_x + random.randint(-16, 16),
            self.scanner.modal_click_y + random.randint(-2, 2),
            hold_ms=random.randint(14, 22),
        )
        time.sleep(0.26 if kind == 3 else 0.135)
        return kind

    def _retreat_from_wave2_result(self) -> bool:
        """Klikne v mezikolovem okne 'Vysledek bitvy' na cervene Ustoupit a potvrdi Vzdat se."""
        self.ctrl.release_r()
        self.reset_prep_state()
        rx = int(self.scanner.wave2_retreat_x or 1143) + random.randint(-18, 18)
        ry = int(self.scanner.wave2_retreat_y or 820) + random.randint(-3, 3)
        self.log("Zaviram mezikolove okno 2. vlny (Ustoupit -> Vzdat se)...")
        self._click_local(rx, ry, hold_ms=20)

        wait_end = time.monotonic() + 1.15
        wave2_gone_at = 0.0
        time.sleep(0.14)
        while time.monotonic() < wait_end:
            self.scanner.refresh_snapshot()
            kind = self.scanner.find_modal_popup()
            if kind > 0:
                confirm_x = 1075 if kind in (2, 3) else int(self.scanner.modal_click_x or 960)
                confirm_y = int(self.scanner.modal_click_y or 675)
                self._click_local(
                    confirm_x + random.randint(-16, 16),
                    confirm_y + random.randint(-2, 2),
                    hold_ms=random.randint(16, 22),
                )
                time.sleep(0.28)
                return True
            if not self.scanner.is_battle_wave2_open():
                if wave2_gone_at <= 0.0:
                    wave2_gone_at = time.monotonic()
                elif (time.monotonic() - wave2_gone_at) >= 0.36:
                    return True
            time.sleep(0.045)
        return False

    def close_any_center_dialogs(self, max_attempts: int = 8) -> None:
        self.ctrl.release_r()
        close_btn_tries = 0
        budovy_ok_tries = 0
        for _ in range(max(1, max_attempts)):
            cmd = self._get_current_command()[1]
            if cmd == "WAIT:MIMO_CB":
                return
            self.scanner.refresh_snapshot()
            if not cmd and not self.scanner.is_center_dialog_open():
                return
            if self.dismiss_modal_popup_if_open(False) > 0:
                continue
            promo_x, promo_y = self.scanner.find_promo_offer_close_btn()
            if promo_x > 0 and promo_y > 0:
                self._click_local(promo_x + random.randint(-2, 2), promo_y + random.randint(-2, 2), hold_ms=20)
                time.sleep(0.22)
                self._move_local(SAFE_MAP_X, SAFE_MAP_Y)
                time.sleep(0.04)
                continue
            mc_dlg = self.scanner.find_message_center_dialog()
            if mc_dlg is not None:
                mcx, mcy = mc_dlg["closeXY"]  # type: ignore[misc]
                self._click_local(int(mcx) + random.randint(-2, 2), int(mcy) + random.randint(-2, 2), hold_ms=20)
                time.sleep(0.22)
                self._move_local(SAFE_MAP_X, SAFE_MAP_Y)
                time.sleep(0.04)
                continue
            if self.scanner.is_battle_result_ok_open():
                self._click_local(random.randint(935, 985), random.randint(821, 827), hold_ms=16)
                time.sleep(0.145)
                continue
            gx_ok, gy_ok = self.scanner.find_lower_green_ok_btn()
            if gx_ok > 0 and gy_ok > 0:
                self._click_local(gx_ok + random.randint(-18, 18), gy_ok + random.randint(-3, 3), hold_ms=18)
                time.sleep(0.16)
                self._move_local(SAFE_MAP_X, SAFE_MAP_Y)
                time.sleep(0.03)
                continue
            if self.scanner.is_battle_wave2_open():
                self._retreat_from_wave2_result()
                continue
            ok_bx, ok_by = self.scanner.find_provincni_budovy_ok_btn()
            if ok_bx > 0 and ok_by > 0 and budovy_ok_tries < 3:
                budovy_ok_tries += 1
                self._click_local(ok_bx + random.randint(-22, 22), ok_by + random.randint(-3, 3), hold_ms=18)
                time.sleep(0.18)
                self._move_local(SAFE_MAP_X, SAFE_MAP_Y)
                time.sleep(0.03)
                continue
            close_x, close_y = self.scanner.find_top_right_close_btn()
            if close_x > 0 and close_y > 0:
                close_btn_tries += 1
                if close_btn_tries in (3, 6):
                    self._click_local(
                        SAFE_MAP_X + random.randint(-8, 8),
                        SAFE_MAP_Y + random.randint(-12, 12),
                        hold_ms=18,
                    )
                    time.sleep(0.16)
                    continue
                if self.scanner.is_provincni_budovy_open():
                    fx = 1344 if close_btn_tries % 2 == 0 else max(1338, min(1350, close_x))
                    fy = int(self.scanner.budovy_hdr_y or close_y)
                    self._click_local(fx + random.randint(-2, 2), fy + random.randint(-2, 2), hold_ms=20)
                else:
                    self._click_local(close_x + random.randint(-3, 3), close_y + random.randint(-2, 2), hold_ms=18)
                time.sleep(0.175)
                self._move_local(SAFE_MAP_X, SAFE_MAP_Y)
                time.sleep(0.03)
                continue
            if not self.scanner.is_center_dialog_open():
                return
            self._click_local(SAFE_MAP_X + random.randint(-8, 8), SAFE_MAP_Y + random.randint(-12, 12), hold_ms=16)
            time.sleep(0.14)

    def close_after_fight(self) -> None:
        self.ctrl.release_r()
        self.reset_prep_state()
        self.last_auto_action_at = time.monotonic()
        if not self.was_in_fight:
            self.close_any_center_dialogs(6)
            return
        self.was_in_fight = False
        time.sleep(0.14)
        self.close_any_center_dialogs(7)
        time.sleep(0.14)
        self.scanner.refresh_snapshot()
        if self.scanner.is_center_dialog_open():
            self.close_any_center_dialogs(5)
        self.last_auto_action_at = time.monotonic()

    def zoom_out_map(self) -> None:
        self._move_local(SAFE_MAP_X, SAFE_MAP_Y)
        time.sleep(0.018)
        self.ctrl.wheel_down(8)
        time.sleep(0.045)
        self.map_zoomed_out, self.last_zoom_out_at = True, time.monotonic()

    def ensure_zoomed_out(self, force: bool = False) -> None:
        if force or not self.map_zoomed_out or (time.monotonic() - self.last_zoom_out_at) >= 60.0:
            self.zoom_out_map()

    def _drag_canvas(self, x1: int, y1: int, x2: int, y2: int, steps: int, hold_end_s: float) -> None:
        gx1, gy1 = self.scanner.to_global(x1, y1)
        gx2, gy2 = self.scanner.to_global(x2, y2)
        self.ctrl.move_mouse(gx1, gy1)
        time.sleep(0.015)
        self.ctrl.mouse_down()
        time.sleep(0.02)
        for i in range(1, steps + 1):
            t = i / float(steps)
            self.ctrl.move_mouse(int(round(gx1 + (gx2 - gx1) * t)), int(round(gy1 + (gy2 - gy1) * t)))
            time.sleep(0.009)
        time.sleep(hold_end_s)
        self.ctrl.mouse_up()
        time.sleep(0.022)

    def move_camera_to_stop(self, stop_code: str) -> None:
        mid_shift, base_stop = 0, stop_code
        m = MID_STOP_RE.match(stop_code)
        if m:
            base_stop = "LT" if m.group(1) == "LM" else "RT"
            mid_shift = min(560, int(m.group(2)))
        coords = {"LT": (435, 220, 1420, 860), "RT": (1460, 220, 435, 860), "LB": (435, 860, 1420, 220), "RB": (1460, 860, 435, 220)}
        if base_stop in coords:
            x1, y1, x2, y2 = coords[base_stop]
            self._drag_canvas(x1, y1, x2, y2, steps=5, hold_end_s=0.035)
            self._drag_canvas(x1, y1, x2, y2, steps=6, hold_end_s=0.105)
        if mid_shift > 0:
            self._drag_canvas(SAFE_MAP_X, 835, SAFE_MAP_X, 835 - mid_shift, steps=6, hold_end_s=0.105)
        time.sleep(0.025)
        self.known_camera_stop, self.known_camera_at = stop_code, time.monotonic()

    def _click_attack_button_once(self) -> None:
        self._click_local(random.randint(ATTACK_BTN_X1, ATTACK_BTN_X2), random.randint(ATTACK_BTN_Y1, ATTACK_BTN_Y2), hold_ms=random.randint(13, 21))

    def _click_sector_and_wait_dialog(self, gx: int, gy: int, timeout_s: float = 0.60) -> bool:
        self.scanner.refresh_snapshot()
        if self.scanner.is_center_dialog_open():
            self.close_any_center_dialogs(5)
        self.ctrl.click_at(gx + random.randint(-2, 2), gy + random.randint(-2, 2), hold_ms=random.randint(14, 22))
        deadline = time.monotonic() + timeout_s
        time.sleep(0.065)
        while time.monotonic() < deadline:
            self.scanner.refresh_snapshot()
            if self.dismiss_modal_popup_if_open(False) > 0:
                return False
            if self.scanner.is_center_dialog_open():
                return True
            time.sleep(0.02)
        return False

    def prepare_camera_for_sector(self, hwnd: int, sig: str, stop_code: str, tx: int, ty: int) -> None:
        self.ctrl.release_r()
        self.last_auto_action_at = time.monotonic()
        gx, gy = self._resolve_target_xy(tx, ty, hwnd)
        self.scanner.refresh_snapshot()
        if self.scanner.is_center_dialog_open():
            self.close_any_center_dialogs(6)
        now = time.monotonic()
        same_stop = self.known_camera_stop == stop_code and self.map_zoomed_out and (now - self.known_camera_at) < 35.0
        if not same_stop and (self.prepped_stop != stop_code or (now - self.prepped_at) >= 12.0):
            self.ensure_zoomed_out()
            self.move_camera_to_stop(stop_code)
        self.ctrl.move_mouse(gx, gy)
        self.prepped_stop, self.prepped_sig, self.prepped_at = stop_code, sig, time.monotonic()
        self.known_camera_stop, self.known_camera_at, self.last_auto_action_at = stop_code, self.prepped_at, self.prepped_at

    def _diag_dir(self) -> str:
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
        path = os.path.join(base, "PmCbDispecer", "diag")
        os.makedirs(path, exist_ok=True)
        return path

    def _save_diag_screenshot(self, hwnd: int, tag: str) -> str:
        """Ulozi JPEG obrazovky FoE do %LOCALAPPDATA%\\PmCbDispecer\\diag (max 40 nejnovejsich souboru)."""
        try:
            mx, my, mw, mh = self.ctrl.get_monitor_rect(hwnd)
            data = self.scanner.capture_monitor_jpeg(mx, my, mw, mh, max_w=1920)
            if not data:
                return ""
            d = self._diag_dir()
            safe_tag = re.sub(r"[^A-Za-z0-9_-]+", "_", tag)[:40]
            path = os.path.join(d, f"{time.strftime('%Y%m%d_%H%M%S')}_{safe_tag}.jpg")
            with open(path, "wb") as f:
                f.write(data)
            files = sorted(fn for fn in os.listdir(d) if fn.lower().endswith(".jpg"))
            for old in files[:-40]:
                try:
                    os.remove(os.path.join(d, old))
                except OSError:
                    pass
            return path
        except Exception:
            return ""

    def _sector_label(self, target_id: int) -> str:
        """Zkratka sektoru z telemetrie Stitu (napr. A4H), jinak ID."""
        tel, _ = self._get_world_tel_pair(self.scheduler.exec_world or None)
        try:
            for t in tel.get("targets") or []:
                if int(t.get("id", -1)) == int(target_id):
                    return f"{t.get('short') or target_id} (ID {target_id})"
            if int(tel.get("campPid", -1)) == int(target_id) and tel.get("campShort"):
                return f"{tel.get('campShort')} (ID {target_id})"
        except (TypeError, ValueError, AttributeError):
            pass
        return f"ID {target_id}"

    def _handle_stopka(self, hwnd: int, target_id: int, when: str) -> None:
        """Stopka na sektoru: screenshot, log se sektorem, Zrusit a pokyn Stitu, at sektor 10 min preskoci."""
        label = self._sector_label(target_id)
        shot = self._save_diag_screenshot(hwnd, f"stopka_{target_id}")
        self.dismiss_modal_popup_if_open(False)
        self.blocked_ignore_id, self.blocked_ignore_until = target_id, time.monotonic() + 45.0
        self.queue_browser_patch({"skipProvinceId": int(target_id), "skipSec": 600}, world=self.scheduler.exec_world or None)
        shot_note = f" • snimek: {os.path.basename(shot)}" if shot else ""
        self.log(f"Stopka na sektoru {label} ({when}) — odkliknuto Zrusit, Stit ho 10 min preskoci{shot_note}")
        self.close_any_center_dialogs(5)

    def open_sector_and_start_attack(self, hwnd: int, target_id: int, stop_code: str, tx: int, ty: int) -> bool:
        self.ctrl.release_r()
        self.last_auto_action_at = time.monotonic()
        gx, gy = self._resolve_target_xy(tx, ty, hwnd)
        self.scanner.refresh_snapshot()
        if self.scanner.find_modal_popup() == 2:
            self._handle_stopka(hwnd, target_id, "pred otevrenim")
            return False
        first_pop = self.dismiss_modal_popup_if_open(False)
        if first_pop == 2:
            self.blocked_ignore_id, self.blocked_ignore_until = target_id, time.monotonic() + 45.0
            self.close_any_center_dialogs(5)
            return False
        if first_pop == 3:
            self.close_any_center_dialogs(6)
        now = time.monotonic()
        self.scanner.refresh_snapshot()
        was_prepped = self.prepped_stop == stop_code and (now - self.prepped_at) < 14.0 and not self.scanner.is_center_dialog_open()
        self.reset_prep_state()
        if not was_prepped and self.scanner.is_center_dialog_open():
            self.close_any_center_dialogs(6)
        can_reuse = was_prepped or (self.known_camera_stop == stop_code and self.map_zoomed_out and (now - self.known_camera_at) < 45.0)
        if not can_reuse:
            self.ensure_zoomed_out()
            self.move_camera_to_stop(stop_code)

        cur_before_click = self._get_current_command()[1]
        if cur_before_click and not cur_before_click.startswith(f"OPEN:{target_id}:"):
            return False

        opened = self._click_sector_and_wait_dialog(gx, gy, 0.46 if can_reuse else 0.64)
        if not opened and can_reuse and self.auto_toggle:
            cur_retry = self._get_current_command()[1]
            if cur_retry and not cur_retry.startswith(f"OPEN:{target_id}:"):
                return False
            self.invalidate_camera_state()
            self.close_any_center_dialogs(5)
            self.ensure_zoomed_out(True)
            self.move_camera_to_stop(stop_code)
            opened = self._click_sector_and_wait_dialog(gx, gy, 0.64)
        if not opened:
            self.invalidate_camera_state()
            return False
        self.known_camera_stop, self.known_camera_at = stop_code, time.monotonic()
        time.sleep(0.035)
        self._click_attack_button_once()
        attack_clicked_at, extra_clicks, deadline, tick = time.monotonic(), 0, time.monotonic() + 1.45, 0
        while time.monotonic() < deadline and self.auto_toggle:
            cur_cmd = self._get_current_command()[1]
            if cur_cmd.startswith(("FIGHT:", "STOP:")):
                self.last_auto_action_at = time.monotonic()
                return True
            if cur_cmd and not cur_cmd.startswith(f"OPEN:{target_id}:"):
                self.close_any_center_dialogs(5)
                self.last_auto_action_at = time.monotonic()
                return False
            tick += 1
            if tick % 2 == 0:
                self.scanner.refresh_snapshot()
                if self.scanner.find_modal_popup() == 2:
                    self._handle_stopka(hwnd, target_id, "po kliku na Utok")
                    return False
                pk = self.dismiss_modal_popup_if_open(False)
                if pk == 2:
                    self.log("Stopka na sektoru — odkliknuto Zrusit")
                    self.blocked_ignore_id, self.blocked_ignore_until = target_id, time.monotonic() + 45.0
                    self.close_any_center_dialogs(5)
                    return False
                if pk in (1, 3):
                    self.close_any_center_dialogs(5)
                    self.last_open_attempt_at = time.monotonic() - 1.45
                    return False
                if extra_clicks < 5 and (time.monotonic() - attack_clicked_at) >= 0.21 and self.scanner.is_province_parchment_open():
                    self._click_attack_button_once()
                    attack_clicked_at, extra_clicks = time.monotonic(), extra_clicks + 1
            time.sleep(0.024)
        self.close_any_center_dialogs(5)
        self.last_auto_action_at = time.monotonic()
        return False

    def _should_abort_open_camp_build(self) -> bool:
        """Prerusi rozestaveny druhy tabor pri vypnuti F9, bojove akci nebo chybe stavby (nikoliv na NEXT:OBLEH_* behem stitu)."""
        if not self.auto_toggle:
            return True
        cur_cmd = self._get_current_command()[1]
        if cur_cmd == "WAIT:MIMO_CB":
            return True
        return cur_cmd.startswith((
            "FIGHT:",
            "OPEN:",
            "PREP:",
            "SIGNAL:",
            "CALIB:",
            "TEST:",
            "STOP:",
            "NEXT:CHYBA_STAVBY",
        ))

    def _get_exec_camp_build_mode(self) -> str:
        """Vrati zvoleny rezim stavby oblehu ('classic' | 'vp' | 'goods') pro prave vykonavany svet."""
        exec_w = self.scheduler.exec_world or getattr(self, "active_world", "H")
        tel, tel_at = self._get_world_tel_pair(exec_w)
        raw_mode = ""
        if (time.time() - tel_at) < 4.8 and tel.get("campBuildMode"):
            raw_mode = str(tel.get("campBuildMode") or "")
        elif hasattr(self, "get_world_profile"):
            raw_mode = str(self.get_world_profile(exec_w).get("campBuildMode") or "")
        clean = raw_mode.strip().lower()
        if clean in ("vp", "points", "body"):
            return "vp"
        if clean in ("goods", "surky", "treasury"):
            return "goods"
        return "classic"

    def _get_exec_camp_slot_cap(self, mode: str | None = None) -> int:
        m = (mode or self._get_exec_camp_build_mode()).strip().lower()
        return CAMP_MAX_SLOTS_VP if m == "vp" else CAMP_MAX_SLOTS

    def _latest_camp_plan(self, target_id: int) -> dict | None:
        """Precte aktualni vypocitany plan oblehu (campPlan) z telemetrie Stitu pro dany sektor."""
        tel, tel_at = self._get_world_tel_pair(self.scheduler.exec_world or None)
        if (time.time() - tel_at) > 3.5:
            return None
        cp = tel.get("campPlan")
        if not isinstance(cp, dict):
            return None
        try:
            if int(cp.get("pid", -1)) != int(target_id):
                return None
        except (TypeError, ValueError):
            return None
        return cp

    def _wait_live_camp_plan(self, target_id: int, timeout_s: float = 1.25) -> dict | None:
        """Pocka po otevreni Provincnich budov na cerstvy campPlan (vcetne kontroly pokladny >= 80 000)."""
        deadline = time.monotonic() + max(0.15, timeout_s)
        last_cp: dict | None = None
        while time.monotonic() < deadline:
            if self._should_abort_open_camp_build():
                return last_cp
            cp = self._latest_camp_plan(target_id)
            if cp is not None:
                last_cp = cp
                if bool(cp.get("ready")):
                    return cp
            time.sleep(0.055)
        return last_cp

    def _live_camp_slots(self, target_id: int) -> tuple[int, int, str] | None:
        """(used, want, zdroj) z cerstve telemetrie Stitu pro dany sektor, jinak None. Zdroj: 'server' nebo 'odhad'."""
        tel, tel_at = self._get_world_tel_pair(self.scheduler.exec_world or None)
        if (time.time() - tel_at) > 2.5:
            return None
        try:
            if int(tel.get("campPid", -1)) != int(target_id):
                return None
            used = int(tel.get("campUsed") or 0)
            want = int(tel.get("campWant") or 0)
        except (TypeError, ValueError):
            return None
        src = str(tel.get("campUsedSrc") or "odhad")
        return (used, want, src) if want > 0 else None

    def _camp_click_block_reason(
        self,
        target_id: int,
        built_now: int,
        max_clicks: int,
        occ_start: int,
        occ_now: int,
        js_used_start: int | None,
        slot_cap: int = CAMP_MAX_SLOTS,
    ) -> str:
        """Vrati duvod, proc dalsi klik na Postavit NEPOVOLIT ('' = klik povolen)."""
        if built_now >= max_clicks:
            return f"splnen pocet kliku ({built_now}/{max_clicks})"
        if occ_now >= slot_cap:
            return f"obrazovka hlasi plno (occ={occ_now}/{slot_cap})"
        if (occ_start + built_now) >= slot_cap:
            return f"obrazovka na zacatku {occ_start} + postaveno {built_now} >= {slot_cap}"
        live = self._live_camp_slots(target_id)
        if live is not None and live[2] == "server":
            used_now, want, _ = live
            base = max(occ_start, js_used_start or 0)
            if max(used_now, base + built_now) >= min(slot_cap, want):
                return f"server hlasi {used_now}/{want}"
        return ""

    def _camp_click_allowed(
        self,
        target_id: int,
        built_now: int,
        max_clicks: int,
        occ_start: int,
        occ_now: int,
        js_used_start: int | None,
        slot_cap: int = CAMP_MAX_SLOTS,
    ) -> bool:
        """Povoli dalsi klik na Postavit jen pokud ZADNY zdroj (server, pixely, vlastni pocitadlo) nehlasi plno."""
        return not self._camp_click_block_reason(
            target_id, built_now, max_clicks, occ_start, occ_now, js_used_start, slot_cap=slot_cap
        )

    def _ensure_budovy_list_at_top(self) -> bool:
        """Overi, ze seznam Provincnich budov je nahore (2. Postavit = Polni tabor); jinak ho kolecek posune nahoru."""
        for attempt in range(3):
            if self._should_abort_open_camp_build():
                return False
            self.scanner.refresh_snapshot()
            if not self.scanner.is_provincni_budovy_open():
                time.sleep(0.08)
                continue
            if self.scanner.budovy_list_scroll_state() >= 0:
                return True
            if attempt >= 2:
                return False
            hdr_y = int(self.scanner.budovy_hdr_y or 335)
            self._move_local(900 + random.randint(-20, 20), hdr_y + 320 + random.randint(-10, 10))
            time.sleep(0.04)
            self.ctrl.wheel_up(16)
            time.sleep(0.05)
            self._move_local(SAFE_MAP_X, SAFE_MAP_Y)
            time.sleep(0.24)
        return False

    KNOWN_BUDOVA_ROW_BY_NAME: dict[str, int] = {
        "základní polní tábor": 1,
        "polní tábor": 2,
        "rozvinutý polní tábor": 3,
        "základní cechovní kasárna": 4,
        "cechovní kasárna": 5,
        "pokročilá cechovní kasárna": 6,
        "strážní věž": 7,
        "návnady": 8,
        "pasti": 9,
        "základní polní základna": 10,
        "polní základna": 11,
        "pokročilá polní základna": 12,
    }

    def _ensure_budovy_list_at_bottom(self) -> bool:
        """Posune seznam Provincnich budov na dolni doraz (posledni 3 budovy 10..12 = Polni zakladny)."""
        for attempt in range(3):
            if self._should_abort_open_camp_build():
                return False
            self.scanner.refresh_snapshot()
            if not self.scanner.is_provincni_budovy_open():
                time.sleep(0.08)
                continue
            sb = self.scanner.get_budovy_scrollbar_metrics()
            if sb is not None and float(sb["ratio"]) >= 0.94:
                return True
            if attempt >= 2:
                return False
            if attempt == 0 and sb is not None:
                sx = int(sb["sx"])
                want_y = min(int(sb["trackBot"]) - 8, int(sb["maxThumbTop"]) + int(sb["thumbH"]) // 2 + 10)
                self._drag_canvas(sx, int(sb["thumbMid"]), sx, want_y, steps=8, hold_end_s=0.06)
            else:
                hdr_y = int(self.scanner.budovy_hdr_y or 335)
                self._move_local(900 + random.randint(-20, 20), hdr_y + 320 + random.randint(-10, 10))
                time.sleep(0.09)
                self.ctrl.wheel_down(24)
            time.sleep(0.05)
            self._move_local(SAFE_MAP_X, SAFE_MAP_Y)
            time.sleep(0.24)
        return False

    def _scroll_and_find_budova_row_btn(self, target_row: int, total_rows: int = 12) -> tuple[int, int, int]:
        """Nalistuje v Provincnich budovach radek target_row (1..total_rows) a vrati (stav, click_x, click_y)."""
        tot = max(3, int(total_rows or 12))
        row = max(1, min(tot, int(target_row or 2)))

        # 1) Horni 3 radky (1..3: Zakladni / Polni / Rozvinuty polni tabor) — horni doraz
        if row <= 3:
            if not self._ensure_budovy_list_at_top():
                return (0, 0, 0)
            self.scanner.refresh_snapshot()
            if not self.scanner.is_provincni_budovy_open():
                return (0, 0, 0)
            if row == 2:
                st2 = self.scanner.find_polni_tabor_postavit()
                return (st2, self.scanner.postavit_click_x, self.scanner.postavit_click_y) if st2 != 0 else (0, 0, 0)
            btns = self.scanner.list_budovy_postavit_buttons()
            if len(btns) >= row and (len(btns) < 2 or 70 <= (btns[1][0] - btns[0][0]) <= 138):
                cy, st = btns[row - 1]
                self.scanner.postavit_click_x, self.scanner.postavit_click_y = 1268, cy
                return (st, 1268, cy)
            return (0, 0, 0)

        # 2) Spodni 3 radky (10..12: Zakladni / Polni / Pokrocila polni zakladna) — dolni doraz
        if row >= tot - 2:
            if not self._ensure_budovy_list_at_bottom():
                return (0, 0, 0)
            self.scanner.refresh_snapshot()
            if not self.scanner.is_provincni_budovy_open():
                return (0, 0, 0)
            btns = self.scanner.list_budovy_postavit_buttons()
            if len(btns) >= 3:
                bot3 = btns[-3:]
                if 70 <= (bot3[1][0] - bot3[0][0]) <= 138 and 70 <= (bot3[2][0] - bot3[1][0]) <= 138:
                    idx = row - (tot - 2)
                    cy, st = bot3[idx]
                    self.scanner.postavit_click_x, self.scanner.postavit_click_y = 1268, cy
                    return (st, 1268, cy)
            return (0, 0, 0)

        # 3) Stredni radky (4..6: Cechovni kasarna v rezimu 'goods') — presne pretazeni jezdce posuvniku
        max_steps = max(1, tot - 3)
        want_top = max(1, min(tot - 2, row - 1))
        for attempt in range(3):
            if self._should_abort_open_camp_build():
                return (0, 0, 0)
            self.scanner.refresh_snapshot()
            if not self.scanner.is_provincni_budovy_open():
                time.sleep(0.06)
                continue
            sb = self.scanner.get_budovy_scrollbar_metrics()
            if sb is None:
                return (0, 0, 0)
            pos_f = float(sb["ratio"]) * max_steps
            cur_top = 1 + int(round(pos_f))
            frac_err = abs(pos_f - round(pos_f))
            btns = self.scanner.list_budovy_postavit_buttons()
            if (
                frac_err <= 0.24
                and cur_top <= row <= (cur_top + 2)
                and len(btns) == 3
                and 70 <= (btns[1][0] - btns[0][0]) <= 138
                and 70 <= (btns[2][0] - btns[1][0]) <= 138
            ):
                cy, st = btns[row - cur_top]
                self.scanner.postavit_click_x, self.scanner.postavit_click_y = 1268, cy
                return (st, 1268, cy)
            if attempt >= 2:
                break
            sx = int(sb["sx"])
            want_ratio = (want_top - 1) / float(max_steps)
            want_thumb_top = float(sb["innerTop"]) + want_ratio * float(sb["travel"])
            want_y = int(round(want_thumb_top + float(sb["thumbH"]) / 2.0))
            self._drag_canvas(sx, int(sb["thumbMid"]), sx, want_y, steps=8, hold_end_s=0.06)
            self._move_local(SAFE_MAP_X, SAFE_MAP_Y)
            time.sleep(0.20)
        return (0, 0, 0)

    def build_camp_in_sector(
        self, hwnd: int, target_id: int, stop_code: str, tx: int, ty: int, need_clicks: int = 1
    ) -> bool:
        """Otevre Provincni budovy, zkontroluje pokladnu >= 80 000 a postavi oblehy podle zvoleneho rezimu (classic / vp / goods)."""
        camp_mode = self._get_exec_camp_build_mode()
        slot_cap = self._get_exec_camp_slot_cap(camp_mode)
        max_clicks = max(0, min(slot_cap, int(need_clicks or 0)))
        if max_clicks <= 0:
            return False
        live0 = self._live_camp_slots(target_id)
        js_used_start = live0[0] if (live0 and live0[2] == "server") else None
        js_note = f"{live0[0]}/{live0[1]} ({live0[2]})" if live0 else "bez telemetrie"
        self.ctrl.release_r()
        self.reset_prep_state()
        self.last_auto_action_at = time.monotonic()
        gx, gy = self._resolve_target_xy(tx, ty, hwnd)
        self.scanner.refresh_snapshot()
        if self.scanner.is_center_dialog_open():
            self.close_any_center_dialogs(6)
        if not self.auto_toggle or not self._get_current_command()[1].startswith("BUILD:"):
            return False
        now = time.monotonic()
        can_reuse = self.known_camera_stop == stop_code and self.map_zoomed_out and (now - self.known_camera_at) < 45.0
        if not can_reuse:
            self.ensure_zoomed_out()
            self.move_camera_to_stop(stop_code)
        if not self.auto_toggle or not self._get_current_command()[1].startswith("BUILD:"):
            return False
        opened = self._click_sector_and_wait_dialog(gx, gy, 0.48 if can_reuse else 0.66)
        if not opened and can_reuse and self.auto_toggle and self._get_current_command()[1].startswith("BUILD:"):
            self.invalidate_camera_state()
            self.close_any_center_dialogs(6)
            self.ensure_zoomed_out(True)
            self.move_camera_to_stop(stop_code)
            opened = self._click_sector_and_wait_dialog(gx, gy, 0.66)
        if not opened:
            self.invalidate_camera_state()
            self.blocked_build_id, self.blocked_build_until = target_id, time.monotonic() + 45.0
            self.log(f"Tabor {self._sector_label(target_id)}: sektor se po kliku neotevrel — zkusim za 45 s")
            return False
        self.known_camera_stop, self.known_camera_at = stop_code, time.monotonic()
        time.sleep(0.075)
        self.scanner.refresh_snapshot()
        if self._should_abort_open_camp_build():
            self.close_any_center_dialogs(6)
            return False
        bud_y = self.scanner.find_own_budova_btn_y()
        if bud_y <= 0:
            shot = self._save_diag_screenshot(hwnd, f"budova_{target_id}")
            self.close_any_center_dialogs(6)
            self.blocked_build_id, self.blocked_build_until = target_id, time.monotonic() + 180.0
            self.log(
                f"Tabor {self._sector_label(target_id)}: tlacitko Budova nenalezeno — zkusim za 180 s"
                + (f" • snimek: {os.path.basename(shot)}" if shot else "")
            )
            return False
        self._click_local(random.randint(1042, 1078), bud_y + random.randint(-4, 4), hold_ms=18)
        self._move_local(SAFE_MAP_X, SAFE_MAP_Y)
        bld_opened, wait_deadline = False, time.monotonic() + 1.15
        time.sleep(0.085)
        while time.monotonic() < wait_deadline and self.auto_toggle:
            if self._should_abort_open_camp_build():
                self.close_any_center_dialogs(6)
                return False
            self.scanner.refresh_snapshot()
            if self.dismiss_modal_popup_if_open(False) > 0:
                self.close_any_center_dialogs(6)
                self.blocked_build_id, self.blocked_build_until = target_id, time.monotonic() + 180.0
                self.log(f"Tabor {self._sector_label(target_id)}: modalni okno misto Provincnich budov — zkusim za 180 s")
                return False
            if self.scanner.is_provincni_budovy_open():
                bld_opened = True
                break
            time.sleep(0.028)
        if not bld_opened:
            shot = self._save_diag_screenshot(hwnd, f"budovy_{target_id}") if self.auto_toggle else ""
            self.close_any_center_dialogs(6)
            self.blocked_build_id, self.blocked_build_until = target_id, time.monotonic() + 90.0
            self.log(
                f"Tabor {self._sector_label(target_id)}: okno Provincni budovy se neotevrelo — zkusim za 90 s"
                + (f" • snimek: {os.path.basename(shot)}" if shot else "")
            )
            return False

        # Po otevreni Provincnich budov pockame na plan ze Stitu (kontrola pokladny >= 80 000 + vyber budov)
        camp_plan = self._wait_live_camp_plan(target_id, timeout_s=1.25)
        if (camp_plan is None or not bool(camp_plan.get("ready"))) and not self._should_abort_open_camp_build():
            camp_plan = self._wait_live_camp_plan(target_id, timeout_s=0.45)

        if self._should_abort_open_camp_build():
            self.close_any_center_dialogs(6)
            return False

        if camp_plan is None or not bool(camp_plan.get("ready")):
            self.log(
                f"Tabor {self._sector_label(target_id)} [{camp_mode}]: stav cechovni pokladny zatim nedorazil ze Stitu "
                "— bez overeni >= 80 000 surek nestavim (zkusim za 15 s)"
            )
            self.last_build_sig = ""
            self.blocked_build_id, self.blocked_build_until = target_id, time.monotonic() + 15.0
            self.close_any_center_dialogs(6)
            return False

        camp_mode = str(camp_plan.get("mode") or camp_mode).strip().lower() or camp_mode
        slot_cap = self._get_exec_camp_slot_cap(camp_mode)
        total_rows = max(3, int(camp_plan.get("totalRows") or 12))
        planned_rows = [int(r) for r in (camp_plan.get("rows") or []) if int(r) >= 1]
        planned_names = [str(n) for n in (camp_plan.get("rowNames") or []) if n]
        if total_rows == 12 and planned_rows:
            fixed_rows: list[int] = []
            for idx_r, orig_r in enumerate(planned_rows):
                bname_lc = planned_names[idx_r].strip().lower() if idx_r < len(planned_names) else ""
                mapped_r = self.KNOWN_BUDOVA_ROW_BY_NAME.get(bname_lc)
                if mapped_r is not None:
                    fixed_rows.append(mapped_r)
                elif camp_mode == "classic":
                    fixed_rows.append(2)
                else:
                    fixed_rows.append(orig_r)
            planned_rows = fixed_rows
        plan_reason = str(camp_plan.get("reason") or "").strip()

        if bool(camp_plan.get("blockedTreasury")) or not planned_rows:
            self.log(
                f"Tabor {self._sector_label(target_id)} [{camp_mode}]: "
                f"{plan_reason or 'Pokladna < 80 000 surek / zadny vhodny obleh'} — zaviram bez stavby"
            )
            self.blocked_build_id, self.blocked_build_until = target_id, time.monotonic() + 240.0
            self.close_any_center_dialogs(8)
            self.last_auto_action_at = time.monotonic()
            return False

        max_clicks = max(1, min(slot_cap, len(planned_rows)))

        built_now = 0
        clicks_sent = 0
        done_or_blocked = False
        interrupted_by_fight = False
        occ_start = 0
        occ_last = 0
        occ_first_seen: int | None = None
        end_reason = ""
        max_attempts = max_clicks + 1

        for attempt in range(max_attempts):
            if built_now >= max_clicks:
                break
            if self._should_abort_open_camp_build():
                interrupted_by_fight = True
                end_reason = f"preruseno povelem {self._get_current_command()[1][:24]}"
                break

            if built_now > 0:
                fresh_plan = self._latest_camp_plan(target_id)
                if (
                    fresh_plan is not None
                    and bool(fresh_plan.get("ready"))
                    and bool(fresh_plan.get("blockedTreasury"))
                    and not (fresh_plan.get("rows") or [])
                ):
                    done_or_blocked = True
                    end_reason = str(fresh_plan.get("reason") or "pokladna po stavbe klesla pod 80 000")
                    break

            cur_idx = min(built_now, len(planned_rows) - 1)
            target_row = planned_rows[cur_idx]
            target_bname = planned_names[cur_idx] if cur_idx < len(planned_names) else f"radek {target_row}"

            time.sleep(0.08)
            btn_state = 0
            occ_slots = 0
            saw_open = False
            grey_streak = 0
            base_wait_s = 2.45 if target_row > 3 else (1.15 if attempt == 0 else 1.55)
            ready_deadline = time.monotonic() + base_wait_s

            while time.monotonic() < ready_deadline:
                if self._should_abort_open_camp_build():
                    interrupted_by_fight = True
                    end_reason = f"preruseno povelem {self._get_current_command()[1][:24]}"
                    break
                self.scanner.refresh_snapshot()
                if self.dismiss_modal_popup_if_open(False) > 0:
                    done_or_blocked = True
                    btn_state = -2
                    end_reason = "modalni okno hry"
                    break
                if not self.scanner.is_provincni_budovy_open():
                    time.sleep(0.055)
                    continue
                saw_open = True
                occ_slots = self.scanner.count_occupied_camp_slots()
                occ_last = occ_slots
                if occ_first_seen is None:
                    occ_first_seen = occ_slots
                    occ_start = occ_slots
                if occ_slots >= slot_cap:
                    done_or_blocked = True
                    btn_state = -2
                    end_reason = f"obrazovka hlasi plno (occ={occ_slots}/{slot_cap})"
                    break
                btn_state, _, _ = self._scroll_and_find_budova_row_btn(target_row, total_rows)
                if btn_state == 1:
                    break
                if btn_state == -1:
                    grey_streak += 1
                    if (attempt == 0 and grey_streak >= 2) or grey_streak >= 6:
                        done_or_blocked = True
                        end_reason = f"tlacitko Postavit ({target_bname}) je sede"
                        break
                else:
                    grey_streak = 0
                time.sleep(0.055)

            if interrupted_by_fight or done_or_blocked or not saw_open or btn_state != 1:
                if not end_reason:
                    end_reason = (
                        "okno Provincni budovy nevideno"
                        if not saw_open
                        else f"tlacitko Postavit ({target_bname}, radek {target_row}) nenalezeno (stav {btn_state})"
                    )
                break

            if attempt == 0:
                occ_start = occ_slots
            live_now = self._live_camp_slots(target_id)
            srv_before: int | None = None
            if live_now is not None and live_now[2] == "server":
                srv_before = live_now[0]
                js_note = f"{live_now[0]}/{live_now[1]} ({live_now[2]})"
                if attempt == 0 or js_used_start is None:
                    js_used_start = max(0, live_now[0] - built_now)
                    max_clicks = min(max_clicks, max(0, min(slot_cap, live_now[1]) - js_used_start))
            block_reason = self._camp_click_block_reason(
                target_id, built_now, max_clicks, occ_start, occ_slots, js_used_start, slot_cap=slot_cap
            )
            if block_reason:
                done_or_blocked = True
                end_reason = block_reason
                break

            self._click_local(
                self.scanner.postavit_click_x + random.randint(-16, 16),
                self.scanner.postavit_click_y + random.randint(-3, 3),
                hold_ms=22,
            )
            clicks_sent += 1
            self.last_auto_action_at = time.monotonic()
            time.sleep(0.03)
            self._move_local(SAFE_MAP_X, SAFE_MAP_Y)

            wait_shield_end = time.monotonic() + 0.34
            while time.monotonic() < wait_shield_end:
                if self._should_abort_open_camp_build():
                    interrupted_by_fight = True
                    end_reason = f"preruseno povelem {self._get_current_command()[1][:24]} (behem stitu)"
                    break
                time.sleep(0.055)
            if interrupted_by_fight:
                break

            confirm_deadline = time.monotonic() + 1.85
            confirmed_this_click = False
            while time.monotonic() < confirm_deadline:
                if self._should_abort_open_camp_build():
                    interrupted_by_fight = True
                    end_reason = f"preruseno povelem {self._get_current_command()[1][:24]} (po kliku)"
                    break
                self.scanner.refresh_snapshot()
                if self.dismiss_modal_popup_if_open(False) > 0:
                    done_or_blocked = True
                    end_reason = "modalni okno hry po kliku"
                    break
                if not self.scanner.is_provincni_budovy_open():
                    time.sleep(0.055)
                    continue
                new_occ = self.scanner.count_occupied_camp_slots()
                occ_last = new_occ
                if new_occ > occ_slots:
                    built_now += max(1, new_occ - occ_slots)
                    confirmed_this_click = True
                    self.last_auto_action_at = time.monotonic()
                    if new_occ >= slot_cap:
                        done_or_blocked = True
                        end_reason = f"po kliku obrazovka hlasi plno (occ={new_occ}/{slot_cap})"
                    break
                live_after = self._live_camp_slots(target_id)
                if live_after is not None and live_after[2] == "server":
                    if live_after[0] >= min(slot_cap, live_after[1]):
                        base_u = js_used_start if js_used_start is not None else occ_start
                        built_now = max(built_now + 1, live_after[0] - base_u)
                        confirmed_this_click = True
                        done_or_blocked = True
                        self.last_auto_action_at = time.monotonic()
                        end_reason = f"po kliku server hlasi {live_after[0]}/{live_after[1]}"
                        break
                    if srv_before is not None and live_after[0] > srv_before:
                        built_now += live_after[0] - srv_before
                        confirmed_this_click = True
                        self.last_auto_action_at = time.monotonic()
                        break
                time.sleep(0.055)

            if done_or_blocked or interrupted_by_fight or built_now >= max_clicks:
                break

            if confirmed_this_click and built_now < max_clicks:
                settle_end = time.monotonic() + 0.45
                while time.monotonic() < settle_end:
                    if self._should_abort_open_camp_build():
                        interrupted_by_fight = True
                        end_reason = f"preruseno povelem {self._get_current_command()[1][:24]} (mezi tabory)"
                        break
                    time.sleep(0.055)
                if interrupted_by_fight:
                    break

        live_end = self._live_camp_slots(target_id)
        if live_end is not None:
            js_note = f"{live_end[0]}/{live_end[1]} ({live_end[2]})"
        shot_incomplete = ""
        if not end_reason:
            if built_now >= max_clicks:
                end_reason = f"splnen pocet kliku ({built_now}/{max_clicks})"
            else:
                shot_incomplete = self._save_diag_screenshot(hwnd, f"tabor_nepotvrzen_{target_id}")
                end_reason = f"nepotvrzeno po {clicks_sent} klicich (occ={occ_last})" + (
                    f" • snimek: {os.path.basename(shot_incomplete)}" if shot_incomplete else ""
                )
        plan_lbl = " + ".join(planned_names) if planned_names else ",".join(str(r) for r in planned_rows)
        self.log(
            f"Tabor {self._sector_label(target_id)} [{camp_mode}: {plan_lbl}]: need={need_clicks}, "
            f"occ_start={occ_start}, Stit={js_note}, kliku={clicks_sent}, postaveno={built_now} — {end_reason}"
        )

        if not interrupted_by_fight and (done_or_blocked or built_now >= max_clicks):
            self.blocked_build_id, self.blocked_build_until = target_id, time.monotonic() + 210.0
        elif not interrupted_by_fight and (built_now > 0 or clicks_sent > 0):
            self.last_build_sig = ""
            self.blocked_build_id, self.blocked_build_until = target_id, time.monotonic() + 2.5
        elif not interrupted_by_fight:
            self.blocked_build_id, self.blocked_build_until = target_id, time.monotonic() + 25.0

        time.sleep(0.10)
        self.close_any_center_dialogs(8)
        self.last_auto_action_at = time.monotonic()
        return built_now > 0

    def _close_province_signal_dialog(self) -> None:
        """Bezpecne zavre otevrene okno Provincie klikem do volne mapy (bez Esc)."""
        for _ in range(4):
            self.scanner.refresh_snapshot()
            if self.dismiss_modal_popup_if_open(False) > 0:
                continue
            has_cb = self.scanner.find_province_signal_checkboxes() is not None
            if not has_cb and not self.scanner.is_center_dialog_open():
                return
            self._click_local(
                SAFE_MAP_X + random.randint(-8, 8),
                SAFE_MAP_Y + random.randint(-12, 12),
                hold_ms=16,
            )
            time.sleep(0.14)
        self.close_any_center_dialogs(4)

    def _ack_signal_task(self, world: str | None, target_id: int, mode_str: str, status: str) -> None:
        if hasattr(self, "queue_browser_patch"):
            self.queue_browser_patch(
                {"ackSignalTask": {"pid": int(target_id), "mode": mode_str, "status": status}},
                world=world,
            )

    def set_province_target_signal(
        self,
        hwnd: int,
        target_id: int,
        stop_code: str,
        tx: int,
        ty: int,
        want_mark: bool = True,
        mode: str = "",
    ) -> bool:
        """Otevre okno Provincie a s zivou pixelovou kontrolou nastavi/zrusi terc 🎯 (MARK/UNMARK) nebo ochrannou stopku 🖐️ (HOLD_STOP/UNSTOP)."""
        self.ctrl.release_r()
        self.last_auto_action_at = time.monotonic()
        exec_w = self.scheduler.exec_world or getattr(self, "active_world", "H")
        mode_str = (mode or ("MARK" if want_mark else "UNMARK")).strip().upper()
        is_stop_box_op = mode_str in ("HOLD_STOP", "UNSTOP")
        want_checked = mode_str in ("MARK", "HOLD_STOP")
        expected_prefix = f"SIGNAL:{mode_str}:{target_id}:"
        gx, gy = self._resolve_target_xy(tx, ty, hwnd)
        label = self._sector_label(target_id)

        self.scanner.refresh_snapshot()
        if self.scanner.find_modal_popup() == 2:
            if mode_str == "UNSTOP":
                self.dismiss_modal_popup_if_open(False)
                self._close_province_signal_dialog()
            else:
                self._handle_stopka(hwnd, target_id, "pred znacenim")
                self._ack_signal_task(exec_w, target_id, mode_str, "blocked_ignore")
                return False
        if self.dismiss_modal_popup_if_open(False) > 0 or self.scanner.is_center_dialog_open():
            self._close_province_signal_dialog()

        now = time.monotonic()
        can_reuse = (
            self.known_camera_stop == stop_code
            and self.map_zoomed_out
            and (now - self.known_camera_at) < 40.0
        )
        self.reset_prep_state()
        if not can_reuse:
            self.ensure_zoomed_out()
            self.move_camera_to_stop(stop_code)

        cur_before = self._get_current_command()[1]
        if cur_before and not cur_before.startswith(expected_prefix):
            return False

        def _open_for_signal(wait_s: float) -> tuple[bool, str]:
            self.ctrl.click_at(
                gx + random.randint(-2, 2),
                gy + random.randint(-2, 2),
                hold_ms=random.randint(15, 22),
            )
            deadline_open = time.monotonic() + wait_s
            time.sleep(0.075)
            while time.monotonic() < deadline_open:
                self.scanner.refresh_snapshot()
                pop_kind = self.scanner.find_modal_popup()
                if pop_kind == 2:
                    self._handle_stopka(hwnd, target_id, "pri otevreni pro znaceni")
                    return False, "blocked_ignore"
                if pop_kind > 0:
                    self.dismiss_modal_popup_if_open(False)
                    self._close_province_signal_dialog()
                    return False, "dialog_failed"
                if (
                    self.scanner.find_province_signal_checkboxes() is not None
                    or self.scanner.is_province_parchment_open()
                ):
                    return True, "ok"
                time.sleep(0.025)
            return False, "timeout"

        opened, open_err = _open_for_signal(0.55 if can_reuse else 0.72)
        if not opened and open_err == "blocked_ignore":
            self._ack_signal_task(exec_w, target_id, mode_str, "blocked_ignore")
            return False
        if not opened and can_reuse and self.auto_toggle:
            cur_retry = self._get_current_command()[1]
            if cur_retry and not cur_retry.startswith(expected_prefix):
                return False
            self.invalidate_camera_state()
            self._close_province_signal_dialog()
            self.ensure_zoomed_out(True)
            self.move_camera_to_stop(stop_code)
            opened, open_err = _open_for_signal(0.75)
            if not opened and open_err == "blocked_ignore":
                self._ack_signal_task(exec_w, target_id, mode_str, "blocked_ignore")
                return False

        if not opened:
            self.invalidate_camera_state()
            self._close_province_signal_dialog()
            self._ack_signal_task(exec_w, target_id, mode_str, "dialog_failed")
            return False

        self.known_camera_stop, self.known_camera_at = stop_code, time.monotonic()

        cb_info = None
        probe_deadline = time.monotonic() + 0.36
        while time.monotonic() < probe_deadline:
            self.scanner.refresh_snapshot()
            if self.scanner.find_modal_popup() == 2:
                self._handle_stopka(hwnd, target_id, "v okne Provincie")
                self._ack_signal_task(exec_w, target_id, mode_str, "blocked_ignore")
                return False
            cb_info = self.scanner.find_province_signal_checkboxes()
            if cb_info is not None:
                break
            time.sleep(0.035)

        strikes_map = getattr(self, "_no_signal_perm_strikes", None)
        if not isinstance(strikes_map, dict):
            strikes_map = {}
            self._no_signal_perm_strikes = strikes_map

        if cb_info is None:
            is_foreign_prov = (
                self.scanner.is_province_parchment_open()
                and self.scanner.find_own_budova_btn_y() == 0
            )
            self._close_province_signal_dialog()
            if is_foreign_prov:
                strikes = int(strikes_map.get(exec_w, 0)) + 1
                strikes_map[exec_w] = strikes
                if strikes >= 2:
                    strikes_map[exec_w] = 0
                    if hasattr(self, "update_world_profile") and hasattr(self, "get_world_profile"):
                        if self.get_world_profile(exec_w).get("autoMarkTarget20"):
                            self.update_world_profile(exec_w, {"autoMarkTarget20": False})
                    self._ack_signal_task(exec_w, target_id, mode_str, "no_permission")
                    self.log(
                        f"⚠️ Značení CB ({exec_w}): V okně Provincie nejsou políčka velitele CB — automatické značky přeskočeny"
                    )
                    return False
            self._ack_signal_task(exec_w, target_id, mode_str, "dialog_failed")
            return False

        strikes_map[exec_w] = 0

        cur_target_checked = bool(cb_info["targetChecked"])
        cur_ignore_checked = bool(cb_info["ignoreChecked"])

        if is_stop_box_op:
            if want_checked and cur_ignore_checked:
                self._close_province_signal_dialog()
                self._ack_signal_task(exec_w, target_id, mode_str, "already_set")
                return True
            if (not want_checked) and (not cur_ignore_checked):
                if self.blocked_ignore_id == target_id:
                    self.blocked_ignore_id, self.blocked_ignore_until = -1, 0.0
                self._close_province_signal_dialog()
                self._ack_signal_task(exec_w, target_id, mode_str, "already_cleared")
                return True

            cur_just_before_stop = self._get_current_command()[1]
            if cur_just_before_stop and not cur_just_before_stop.startswith(expected_prefix):
                self._close_province_signal_dialog()
                return False

            ix_box, iy_box = cb_info["ignoreXY"]  # type: ignore[misc]
            self._click_local(
                int(ix_box) + random.randint(-1, 1),
                int(iy_box) + random.randint(-1, 1),
                hold_ms=random.randint(15, 23),
            )
            self.last_auto_action_at = time.monotonic()
            time.sleep(0.03)
            self._move_local(SAFE_MAP_X, SAFE_MAP_Y)

            stop_confirmed = False
            verify_stop_deadline = time.monotonic() + 0.52
            time.sleep(0.09)
            while time.monotonic() < verify_stop_deadline:
                self.scanner.refresh_snapshot()
                after_stop_cb = self.scanner.find_province_signal_checkboxes()
                if after_stop_cb is not None and bool(after_stop_cb["ignoreChecked"]) == want_checked:
                    stop_confirmed = True
                    break
                time.sleep(0.035)

            self._close_province_signal_dialog()
            self.last_auto_action_at = time.monotonic()
            if stop_confirmed:
                if not want_checked and self.blocked_ignore_id == target_id:
                    self.blocked_ignore_id, self.blocked_ignore_until = -1, 0.0
                self._ack_signal_task(exec_w, target_id, mode_str, "clicked")
                if want_checked:
                    self.log(f"🛡️🖐️ Sektor {label} držen před zavřením (Střed 1–2) — nastavena ochranná stopka")
                else:
                    self.log(f"⚔️ Uvolněna stopka ze sektoru {label} (Střed 1–2) — připraveno k zavření")
                return True

            self._ack_signal_task(exec_w, target_id, mode_str, "dialog_failed")
            return False

        if cur_ignore_checked:
            self._close_province_signal_dialog()
            self._ack_signal_task(exec_w, target_id, mode_str, "blocked_ignore")
            self.log(f"🖐️ Sektor {label} má stopku jiného velitele — na značku nesahám")
            return False

        if want_checked and cur_target_checked:
            self._close_province_signal_dialog()
            self._ack_signal_task(exec_w, target_id, mode_str, "already_set")
            self.log(f"🎯 Sektor {label} už terč má (označil jiný velitel) — ponechávám beze změny")
            return True

        if (not want_checked) and (not cur_target_checked):
            self._close_province_signal_dialog()
            self._ack_signal_task(exec_w, target_id, mode_str, "already_cleared")
            return True

        cur_just_before_click = self._get_current_command()[1]
        if cur_just_before_click and not cur_just_before_click.startswith(expected_prefix):
            self._close_province_signal_dialog()
            return False

        tx_box, ty_box = cb_info["targetXY"]  # type: ignore[misc]
        self._click_local(
            int(tx_box) + random.randint(-1, 1),
            int(ty_box) + random.randint(-1, 1),
            hold_ms=random.randint(15, 23),
        )
        self.last_auto_action_at = time.monotonic()
        time.sleep(0.03)
        self._move_local(SAFE_MAP_X, SAFE_MAP_Y)

        confirmed = False
        aborted_ignore = False
        verify_deadline = time.monotonic() + 0.52
        time.sleep(0.09)
        while time.monotonic() < verify_deadline:
            self.scanner.refresh_snapshot()
            after_cb = self.scanner.find_province_signal_checkboxes()
            if after_cb is not None:
                if bool(after_cb["ignoreChecked"]):
                    aborted_ignore = True
                    break
                if bool(after_cb["targetChecked"]) == want_checked:
                    confirmed = True
                    break
            time.sleep(0.035)

        self._close_province_signal_dialog()
        self.last_auto_action_at = time.monotonic()

        if aborted_ignore:
            self._ack_signal_task(exec_w, target_id, mode_str, "blocked_ignore")
            self.log(f"🖐️ Sektor {label}: během značení naskočila stopka — respektuji stopku")
            return False

        if confirmed:
            self._ack_signal_task(exec_w, target_id, mode_str, "clicked")
            if want_checked:
                self.log(f"🎯 Označen 20% sektor {label} terčem")
            else:
                self.log(f"🧹 Odznačen terč ze sektoru {label} (ztracen přístup nebo postih > 20 %)")
            return True

        self._ack_signal_task(exec_w, target_id, mode_str, "dialog_failed")
        return False

    def _ack_chat_task(
        self,
        world: str,
        status: str,
        pids: list[int] | None = None,
        locks: list[int] | None = None,
    ) -> None:
        if hasattr(self, "queue_browser_patch"):
            self.queue_browser_patch(
                {
                    "hideFhForChatSec": 0,
                    "ackChatTask": {
                        "status": str(status),
                        "pids": [int(x) for x in (pids or [])],
                        "locks": [int(x) for x in (locks or [])],
                        "at": int(time.time() * 1000),
                    },
                },
                world=world,
            )

    def _read_live_chat_announce(self, world: str) -> dict:
        tel, tel_at = self._get_world_tel_pair(world)
        if (time.time() - tel_at) > 4.5:
            return {}
        ca = tel.get("chatAnnounce")
        return dict(ca) if isinstance(ca, dict) else {}

    def _should_abort_chat_announce(self) -> bool:
        if not self._running or not self.auto_toggle:
            return True
        cur_cmd = self._get_current_command()[1]
        if cur_cmd.startswith(("FIGHT:", "OPEN:", "PREP:", "BUILD:", "SIGNAL:", "STOP:")):
            return True
        return False

    def _close_message_center_cleanly(self) -> None:
        for _ in range(3):
            self.scanner.refresh_snapshot()
            mc = self.scanner.find_message_center_dialog()
            if mc is None:
                return
            cx, cy = mc["closeXY"]  # type: ignore[misc]
            self._click_local(int(cx) + random.randint(-2, 2), int(cy) + random.randint(-2, 2), hold_ms=19)
            time.sleep(0.22)
            self._move_local(SAFE_MAP_X, SAFE_MAP_Y)
            time.sleep(0.05)

    @staticmethod
    def _resolve_cb_visual_row(mc: dict, ca_now: dict) -> int:
        teaser_idx = int(ca_now.get("cbTeaserIndex", -1))
        if teaser_idx >= 0:
            first_row = int(mc.get("firstThreadRow", -1))
            if first_row < 0:
                first_row = 1 if bool(ca_now.get("hasSeparateClanTeaser")) else 0
            vis = first_row + teaser_idx
            return vis if 0 <= vis <= 4 else -1
        fallback_row = int(ca_now.get("cbRowIndex", -1))
        return fallback_row if 0 <= fallback_row <= 4 else -1

    def announce_cb_chat_targets(self, hwnd: int, world: str) -> bool:
        """Otevre Centrum zprav (C), najde vlakno Cechovni bitvy, overi ho a vlozi casy 🎯 20% sektoru (🏹 ... 🏹)."""
        from src.worlds_meta import get_world_spec

        ltr = self.resolve_world(world)
        spec = get_world_spec(ltr)
        chat_init = self._read_live_chat_announce(ltr)
        if not chat_init or not bool(chat_init.get("wantSend")):
            return False

        init_pids = [int(x) for x in (chat_init.get("pids") or []) if isinstance(x, (int, float))]
        init_locks = [int(x) for x in (chat_init.get("locks") or []) if isinstance(x, (int, float))]

        if not hwnd:
            hwnd = self.ctrl.find_foe_window(ltr)[0]
        if not hwnd:
            self._ack_chat_task(ltr, "no_window", init_pids, init_locks)
            return False

        self.ctrl.release_r()
        self.ctrl.wake_displays()
        self._sync_monitor_for_hwnd(hwnd)
        if not self._ensure_foe_active(hwnd, "Zápis časů CB do vlákna Cechovní bitvy"):
            return False

        if hasattr(self, "queue_browser_patch"):
            self.queue_browser_patch({"hideFhForChatSec": 12}, world=ltr)
        try:
            time.sleep(0.20)

            # Zavreme pripadnou vyskakovaci nabidku nebo okno Provincie pred stiskem C
            self.scanner.refresh_snapshot()
            promo_x, promo_y = self.scanner.find_promo_offer_close_btn()
            if promo_x > 0 and promo_y > 0:
                self._click_local(promo_x, promo_y, hold_ms=19)
                time.sleep(0.24)
                self.scanner.refresh_snapshot()

            mc = self.scanner.find_message_center_dialog()
            if mc is None and self._is_already_in_cb("", ltr, hwnd=hwnd) and self.scanner.is_center_dialog_open():
                self.close_any_center_dialogs(4)
                time.sleep(0.12)
                self.scanner.refresh_snapshot()
                mc = self.scanner.find_message_center_dialog()

            # 1) Otevreni Centra zprav klavesou C
            pre_ov_stamp = int(chat_init.get("overviewStamp") or 0)
            if mc is None:
                for attempt in range(2):
                    if self._should_abort_chat_announce():
                        return False
                    if attempt == 1 and self._is_already_in_cb("", ltr, hwnd=hwnd):
                        self._click_local(SAFE_MAP_X, SAFE_MAP_Y, hold_ms=16)
                        time.sleep(0.10)
                    else:
                        self._move_local(SAFE_MAP_X, SAFE_MAP_Y)
                        time.sleep(0.03)
                    self.ctrl.tap_c()
                    self.last_auto_action_at = time.monotonic()
                    wait_open = time.monotonic() + 1.45
                    time.sleep(0.20)
                    while time.monotonic() < wait_open:
                        self.scanner.refresh_snapshot()
                        mc = self.scanner.find_message_center_dialog()
                        if mc is not None:
                            break
                        time.sleep(0.055)
                    if mc is not None:
                        break

            if mc is None:
                self._ack_chat_task(ltr, "open_failed", init_pids, init_locks)
                self.log(f"⚠️ Centrum zpráv (C) se na {spec['title']} nepodařilo otevřít")
                return False

            # 2) Pokud stisk C otevrel naposledy ctene jine vlakno, vratime se tlacitkem [☰] vlevo nahore do prehledu
            if mc.get("mode") == "thread":
                w_thr_chk = time.monotonic() + 0.45
                is_cb_open = False
                while time.monotonic() < w_thr_chk:
                    if bool(self._read_live_chat_announce(ltr).get("isCbThreadOpen")):
                        is_cb_open = True
                        break
                    time.sleep(0.05)
                if not is_cb_open:
                    pre_ov_stamp = int(self._read_live_chat_announce(ltr).get("overviewStamp") or pre_ov_stamp)
                    bx, by = mc["backXY"]  # type: ignore[misc]
                    self._click_local(int(bx) + random.randint(-2, 2), int(by) + random.randint(-2, 2), hold_ms=19)
                    self.last_auto_action_at = time.monotonic()
                    w_back = time.monotonic() + 1.35
                    time.sleep(0.20)
                    while time.monotonic() < w_back:
                        self.scanner.refresh_snapshot()
                        mc = self.scanner.find_message_center_dialog()
                        if mc is not None and mc.get("mode") == "overview":
                            break
                        time.sleep(0.055)
                    if mc is None or mc.get("mode") != "overview":
                        self._close_message_center_cleanly()
                        self._ack_chat_task(ltr, "overview_lost", init_pids, init_locks)
                        self.log(f"⚠️ Nepodařilo se přepnout z otevřeného vlákna do přehledu Centra zpráv ({spec['title']})")
                        return False

            # 3) V prehledu Centra zprav zajistit cerstva data zalozky Cech a rozkliknout presny radek 'Cechovni bitvy'
            if mc.get("mode") == "overview":
                wait_ov_tel = time.monotonic() + 0.70
                while time.monotonic() < wait_ov_tel:
                    ca_now = self._read_live_chat_announce(ltr)
                    if int(ca_now.get("overviewStamp") or 0) > pre_ov_stamp and str(ca_now.get("activeCategory") or "") == "guild":
                        break
                    time.sleep(0.05)

                self.scanner.refresh_snapshot()
                mc = self.scanner.find_message_center_dialog()
                ca_now = self._read_live_chat_announce(ltr)
                if mc is None or mc.get("mode") != "overview":
                    self._close_message_center_cleanly()
                    self._ack_chat_task(ltr, "overview_lost", init_pids, init_locks)
                    self.log(f"⚠️ Přehled Centra zpráv ({spec['title']}) se během čtení zavřel")
                    return False

                has_fresh_guild_ov = (
                    int(ca_now.get("overviewStamp") or 0) > pre_ov_stamp
                    and str(ca_now.get("activeCategory") or "") == "guild"
                )
                if not bool(mc.get("cechTabActive")) or not has_fresh_guild_ov:
                    prev_st = int(ca_now.get("overviewStamp") or 0)
                    if bool(mc.get("cechTabActive")) and not has_fresh_guild_ov:
                        # FoE vykreslilo prehled z pameti klienta bez sitoveho paketu -> kratky klik Spolecenske -> Cech vynuti cerstvy seznam
                        sx_t, sy_t = mc["socialTabXY"]  # type: ignore[misc]
                        self._click_local(int(sx_t) + random.randint(-4, 4), int(sy_t) + random.randint(-4, 4), hold_ms=18)
                        time.sleep(0.28)
                        self.scanner.refresh_snapshot()
                        mc = self.scanner.find_message_center_dialog() or mc
                        prev_st = int(self._read_live_chat_announce(ltr).get("overviewStamp") or prev_st)

                    tx_c, ty_c = mc["cechTabXY"]  # type: ignore[misc]
                    self._click_local(int(tx_c) + random.randint(-4, 4), int(ty_c) + random.randint(-4, 4), hold_ms=19)
                    self.last_auto_action_at = time.monotonic()
                    w_cech = time.monotonic() + 1.15
                    time.sleep(0.16)
                    while time.monotonic() < w_cech:
                        ca_now = self._read_live_chat_announce(ltr)
                        if int(ca_now.get("overviewStamp") or 0) > prev_st and str(ca_now.get("activeCategory") or "") == "guild":
                            break
                        time.sleep(0.05)
                    self.scanner.refresh_snapshot()
                    mc = self.scanner.find_message_center_dialog()
                    if mc is None or mc.get("mode") != "overview":
                        self._close_message_center_cleanly()
                        self._ack_chat_task(ltr, "overview_lost", init_pids, init_locks)
                        self.log(f"⚠️ Přehled Centra zpráv ({spec['title']}) zmizel po přepnutí záložky Cech")
                        return False

                visual_row = self._resolve_cb_visual_row(mc, ca_now)
                if visual_row < 0 and bool(mc.get("firstPageActive")):
                    prev_st = int(ca_now.get("overviewStamp") or 0)
                    fx_p, fy_p = mc["firstPageXY"]  # type: ignore[misc]
                    self._click_local(int(fx_p), int(fy_p), hold_ms=18)
                    w_fp = time.monotonic() + 1.05
                    time.sleep(0.16)
                    while time.monotonic() < w_fp:
                        ca_now = self._read_live_chat_announce(ltr)
                        if int(ca_now.get("overviewStamp") or 0) > prev_st:
                            break
                        time.sleep(0.05)
                    self.scanner.refresh_snapshot()
                    mc = self.scanner.find_message_center_dialog() or mc
                    visual_row = self._resolve_cb_visual_row(mc, ca_now)

                for _page in range(4):
                    if 0 <= visual_row <= 4:
                        break
                    if self._should_abort_chat_announce():
                        self._close_message_center_cleanly()
                        return False
                    self.scanner.refresh_snapshot()
                    mc = self.scanner.find_message_center_dialog()
                    if mc is None or mc.get("mode") != "overview" or not bool(mc.get("nextPageActive")):
                        break
                    prev_st = int(ca_now.get("overviewStamp") or 0)
                    nx_p, ny_p = mc["nextPageXY"]  # type: ignore[misc]
                    self._click_local(int(nx_p) + random.randint(-2, 2), int(ny_p) + random.randint(-2, 2), hold_ms=18)
                    self.last_auto_action_at = time.monotonic()
                    w_np = time.monotonic() + 1.10
                    time.sleep(0.18)
                    while time.monotonic() < w_np:
                        ca_now = self._read_live_chat_announce(ltr)
                        if int(ca_now.get("overviewStamp") or 0) > prev_st:
                            break
                        time.sleep(0.05)
                    self.scanner.refresh_snapshot()
                    mc = self.scanner.find_message_center_dialog() or mc
                    visual_row = self._resolve_cb_visual_row(mc, ca_now)

                if not (0 <= visual_row <= 4):
                    self._close_message_center_cleanly()
                    self._ack_chat_task(ltr, "thread_not_found", init_pids, init_locks)
                    self.log(f"⚠️ Vlákno „Cechovní bitvy“ nebylo v Centru zpráv ({spec['title']}) nalezeno")
                    return False

                thread_verified = False
                for open_try in range(2):
                    self.scanner.refresh_snapshot()
                    mc = self.scanner.find_message_center_dialog()
                    if mc is None or mc.get("mode") != "overview":
                        break
                    if open_try == 1:
                        ca_now = self._read_live_chat_announce(ltr)
                        visual_row = self._resolve_cb_visual_row(mc, ca_now)
                        if not (0 <= visual_row <= 4):
                            break

                    pre_conv_stamp = int(ca_now.get("openConvStamp") or 0)
                    row_x, row_y = mc["rowXYs"][visual_row]  # type: ignore[index]
                    self._click_local(int(row_x) + random.randint(-18, 18), int(row_y) + random.randint(-4, 4), hold_ms=20)
                    self.last_auto_action_at = time.monotonic()

                    got_other_thread = False
                    w_conv = time.monotonic() + 1.75
                    time.sleep(0.20)
                    while time.monotonic() < w_conv:
                        self.scanner.refresh_snapshot()
                        mc = self.scanner.find_message_center_dialog()
                        ca_now = self._read_live_chat_announce(ltr)
                        if mc is not None and mc.get("mode") == "thread" and int(ca_now.get("openConvStamp") or 0) > pre_conv_stamp:
                            if bool(ca_now.get("isCbThreadOpen")):
                                thread_verified = True
                            else:
                                got_other_thread = True
                            break
                        time.sleep(0.055)

                    if thread_verified:
                        break
                    if open_try == 0 and got_other_thread and mc is not None and mc.get("mode") == "thread":
                        # Soubezna nova zprava posunula radky o 1 -> vratit [☰] do prehledu a kliknout podle cerstve pozice
                        prev_st2 = int(ca_now.get("overviewStamp") or 0)
                        bx2, by2 = mc["backXY"]  # type: ignore[misc]
                        self._click_local(int(bx2), int(by2), hold_ms=19)
                        w_b2 = time.monotonic() + 1.15
                        time.sleep(0.18)
                        while time.monotonic() < w_b2:
                            self.scanner.refresh_snapshot()
                            mc_b = self.scanner.find_message_center_dialog()
                            ca_b = self._read_live_chat_announce(ltr)
                            if mc_b is not None and mc_b.get("mode") == "overview" and int(ca_b.get("overviewStamp") or 0) > prev_st2:
                                break
                            time.sleep(0.05)

                if not thread_verified:
                    self._close_message_center_cleanly()
                    self._ack_chat_task(ltr, "wrong_thread", init_pids, init_locks)
                    self.log(f"⚠️ Otevřené vlákno nepotvrdilo název „Cechovní bitvy“ ({spec['title']}) — zápis zrušen")
                    return False

            # 4) Kontrola cerstvych zprav od spoluhracu (duplicity) + vlozeni textu a klik na Poslat
            time.sleep(0.08)
            ca_open = self._read_live_chat_announce(ltr)
            if not bool(ca_open.get("isCbThreadOpen")):
                self._close_message_center_cleanly()
                self._ack_chat_task(ltr, "wrong_thread", init_pids, init_locks)
                self.log(f"⚠️ Vlákno Cechovní bitvy ({spec['title']}) nebylo potvrzeno — zápis zrušen")
                return False

            final_text = str(ca_open.get("text") or "").strip()
            final_pids = [int(x) for x in (ca_open.get("pids") or init_pids) if isinstance(x, (int, float))]
            final_locks = [int(x) for x in (ca_open.get("locks") or init_locks) if isinstance(x, (int, float))]
            if not final_text or bool(ca_open.get("alreadyInThread")):
                self._close_message_center_cleanly()
                self._ack_chat_task(ltr, "already_announced", init_pids, init_locks)
                self.log(f"📢 Časy 🎯 20% bojů ({spec['title']}) už jsou ve vláknu Cechovní bitvy vypsané — neduplikuji")
                return True

            if self._should_abort_chat_announce():
                self._close_message_center_cleanly()
                return False

            self.scanner.refresh_snapshot()
            mc_thr = self.scanner.find_message_center_dialog()
            if mc_thr is None or mc_thr.get("mode") != "thread":
                self._close_message_center_cleanly()
                self._ack_chat_task(ltr, "thread_closed", init_pids, init_locks)
                self.log(f"⚠️ Okno vlákna Cechovní bitvy ({spec['title']}) se před vložením zavřelo")
                return False

            saved_clipboard = self.ctrl.get_clipboard_text()
            clip_ok = self.ctrl.set_clipboard_text(final_text)

            sent_ok = False
            try:
                pre_sent_stamp = int(ca_open.get("lastSentStamp") or 0)
                in_x, in_y = mc_thr["inputXY"]  # type: ignore[misc]
                self._click_local(int(in_x) + random.randint(-20, 20), int(in_y) + random.randint(-3, 3), hold_ms=19)
                time.sleep(0.11)
                if clip_ok:
                    self.ctrl.clear_and_paste_ctrl_v()
                else:
                    self.ctrl.type_unicode_multiline(final_text)
                self.last_auto_action_at = time.monotonic()

                send_ready = False
                w_paste = time.monotonic() + 0.65
                time.sleep(0.12)
                while time.monotonic() < w_paste:
                    self.scanner.refresh_snapshot()
                    mc_thr = self.scanner.find_message_center_dialog()
                    if mc_thr is not None and mc_thr.get("mode") == "thread" and bool(mc_thr.get("sendEnabled")):
                        send_ready = True
                        break
                    time.sleep(0.045)

                ca_chk = self._read_live_chat_announce(ltr)
                if send_ready and mc_thr is not None and bool(ca_chk.get("isCbThreadOpen")) and not self._should_abort_chat_announce():
                    sx_btn, sy_btn = mc_thr["sendXY"]  # type: ignore[misc]
                    self._click_local(int(sx_btn) + random.randint(-8, 8), int(sy_btn) + random.randint(-2, 2), hold_ms=21)
                    self.last_auto_action_at = time.monotonic()
                    w_sent = time.monotonic() + 1.15
                    time.sleep(0.16)
                    while time.monotonic() < w_sent:
                        ca_after = self._read_live_chat_announce(ltr)
                        if int(ca_after.get("lastSentStamp") or 0) > pre_sent_stamp:
                            sent_ok = True
                            break
                        self.scanner.refresh_snapshot()
                        mc_after = self.scanner.find_message_center_dialog()
                        if mc_after is not None and mc_after.get("mode") == "thread" and not bool(mc_after.get("sendEnabled")):
                            sent_ok = True
                            break
                        time.sleep(0.05)
            finally:
                if saved_clipboard is not None:
                    self.ctrl.set_clipboard_text(saved_clipboard)

            self._close_message_center_cleanly()
            self.last_auto_action_at = time.monotonic()

            if sent_ok:
                self._ack_chat_task(ltr, "sent", final_pids, final_locks)
                one_line = " | ".join(ln.strip() for ln in final_text.splitlines() if ln.strip())
                self.log(f"📢 Zapsáno do Cechovní bitvy ({spec['title']}): {one_line}")
                return True

            self._ack_chat_task(ltr, "send_failed", init_pids, init_locks)
            self.log(f"⚠️ Nepodařilo se potvrdit odeslání zprávy do Cechovní bitvy ({spec['title']})")
            return False
        finally:
            if hasattr(self, "queue_browser_patch"):
                self.queue_browser_patch({"hideFhForChatSec": 0}, world=ltr)

    def _try_click_manual_province_attack(self, hwnd: int) -> bool:
        if not self.ctrl.is_foe_foreground(hwnd):
            return False
        self.scanner.refresh_snapshot()
        if self.dismiss_modal_popup_if_open(False) > 0:
            self.close_any_center_dialogs(6)
            self.manual_dialog_latched = False
            return False
        if (time.monotonic() - self.last_auto_action_at) < 1.9:
            if self.scanner.is_center_dialog_open():
                self.close_any_center_dialogs(6)
            self.manual_dialog_latched = False
            return False
        if (
            self.scanner.is_provincni_budovy_open()
            or self.scanner.is_army_management_open()
            or not self.scanner.is_province_parchment_open()
        ):
            if (
                self.scanner.is_battle_result_ok_open()
                or self.scanner.is_battle_wave2_open()
                or self.scanner.find_lower_green_ok_btn()[0] > 0
                or (
                    self.scanner.is_provincni_budovy_open()
                    and not self.ctrl.is_lbutton_pressed()
                    and (time.monotonic() - self.last_manual_click_at) > 2.2
                )
                or (
                    self.scanner.is_army_management_open()
                    and (time.monotonic() - self.last_manual_click_at) > 1.8
                )
            ):
                self.close_any_center_dialogs(8)
            self.manual_dialog_latched = False
            return False
        if not self.scanner.is_middle_attack_btn_enabled() or self.manual_dialog_latched or (time.monotonic() - self.last_manual_click_at) < 1.4:
            return False
        self.ctrl.release_r()
        t_wait = time.monotonic() + 0.5
        while self.ctrl.is_lbutton_pressed() and time.monotonic() < t_wait:
            time.sleep(0.02)
        time.sleep(0.15)
        self.scanner.refresh_snapshot()
        if not self.auto_toggle or not self.scanner.is_province_parchment_open() or not self.scanner.is_middle_attack_btn_enabled():
            return False
        self.manual_dialog_latched, self.last_manual_click_at = True, time.monotonic()
        self.invalidate_camera_state()
        self._click_attack_button_once()
        deadline, tick = time.monotonic() + 1.45, 0
        while time.monotonic() < deadline and self.auto_toggle:
            if self._get_current_command()[1].startswith(("FIGHT:", "NEXT:", "STOP:")):
                self.manual_dialog_latched = False
                return True
            tick += 1
            if tick % 2 == 0 and self.dismiss_modal_popup_if_open(True) > 0:
                self.close_any_center_dialogs(5)
                return False
            time.sleep(0.026)
        self.close_any_center_dialogs(5)
        return False

    def _execute_calib_or_test(self, hwnd: int, cmd: str) -> None:
        if cmd == self.last_helper_cmd:
            return
        self.last_helper_cmd = cmd
        self.ctrl.release_r()
        self.invalidate_camera_state()
        if hwnd:
            self._sync_monitor_for_hwnd(hwnd)
            self.ctrl.bring_to_foreground(hwnd)
        calib_stops = {"CALIB:1:LT": "LT", "CALIB:3:RT": "RT", "CALIB:4:RB": "RB", "CALIB:3:RB": "RB", "CALIB:6:LB": "LB"}
        if cmd in calib_stops:
            self.close_any_center_dialogs(6)
            if cmd == "CALIB:1:LT":
                self.zoom_out_map()
            self.move_camera_to_stop(calib_stops[cmd])
            self.ctrl.beep(780, 70)
            self.log(f"Kalibrace {cmd} — najed na sektor a stiskni Mezernik")
            return
        if cmd in ("CALIB:2:ESC", "CALIB:5:ESC", "CALIB:DONE"):
            self.scanner.refresh_snapshot()
            if self.scanner.is_center_dialog_open():
                self.close_any_center_dialogs(5)
            if cmd == "CALIB:DONE":
                self.ctrl.beep(880, 80)
                self.ctrl.beep(1120, 110)
                self.log("6bodova kalibrace ulozena — muzes zapnout F9")
            return
        tm = TEST_RE.match(cmd)
        if tm:
            stop_code, tx, ty = tm.group(2), int(tm.group(3)), int(tm.group(4))
            gx, gy = self._resolve_target_xy(tx, ty, hwnd)
            self.close_any_center_dialogs(6)
            self.zoom_out_map()
            self.move_camera_to_stop(stop_code)
            self.ctrl.move_mouse(gx, gy)
            self.ctrl.beep(700, 60)
            self.log(f"Test pozice ({stop_code}) -> {tx}, {ty}")
