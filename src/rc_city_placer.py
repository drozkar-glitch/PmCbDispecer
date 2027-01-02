# STAVITEL_WIN_APP: PmCbDispecer
"""Poloautomat Rezimu prestavby mesta (Lego navadec) — plynule lidske pokladani drzenych budov a pasu cest pres Win32 mys."""

from __future__ import annotations

import math
import random
import threading
import time
from typing import Any


class RcCityPlacer:
    """Obsluhuje kroky /api/rc_step z prohlizecoveho Lego navadece prestavby (vyhradne na vyzadani v Rezimu prestavby)."""

    def __init__(self, engine: Any) -> None:
        self.engine = engine
        self._step_lock = threading.Lock()
        self._calib_session_id = ""
        self._calib_gx0 = 0
        self._calib_gy0 = 0
        self._calib_dpr = 1.0
        self._calib_at = 0.0

    def _resolve_viewport_origin(self, data: dict[str, Any]) -> tuple[int, int, float]:
        ctrl = self.engine.ctrl
        try:
            dpr = float(data.get("dpr") or 1.0)
        except Exception:
            dpr = 1.0
        dpr = max(0.5, min(4.0, dpr))

        session_id = str(data.get("sessionId") or "").strip()
        recalibrate = bool(data.get("recalibrate", False))
        now = time.monotonic()

        if (
            session_id
            and not recalibrate
            and session_id == self._calib_session_id
            and (now - self._calib_at) < 18.0
        ):
            return (self._calib_gx0, self._calib_gy0, self._calib_dpr)

        mcx = data.get("mouseClientX")
        mcy = data.get("mouseClientY")
        fresh_ms = float(data.get("anchorFreshMs", 99999))
        if mcx is not None and mcy is not None and fresh_ms <= 2500:
            try:
                cur_gx, cur_gy = ctrl.get_cursor_pos()
                gx0 = int(round(cur_gx - float(mcx) * dpr))
                gy0 = int(round(cur_gy - float(mcy) * dpr))
                self._calib_session_id = session_id
                self._calib_gx0 = gx0
                self._calib_gy0 = gy0
                self._calib_dpr = dpr
                self._calib_at = now
                return (gx0, gy0, dpr)
            except Exception:
                pass

        ox = float(data.get("originScreenX") or 0.0)
        oy = float(data.get("originScreenY") or 0.0)
        gx0 = int(round(ox * dpr))
        gy0 = int(round(oy * dpr))
        if session_id:
            self._calib_session_id = session_id
            self._calib_gx0 = gx0
            self._calib_gy0 = gy0
            self._calib_dpr = dpr
            self._calib_at = now
        return (gx0, gy0, dpr)

    def handle_step(self, data: dict[str, Any]) -> dict[str, Any]:
        op = str(data.get("op") or "ping").strip().lower()
        if op == "ping":
            return {"ok": True, "ready": True, "version": "1.4.1"}

        if getattr(self.engine, "was_in_fight", False):
            return {"ok": False, "reason": "cb_fight_active"}

        if not self._step_lock.acquire(blocking=False):
            return {"ok": False, "busy": True, "reason": "busy"}

        try:
            ctrl = self.engine.ctrl
            if ctrl.is_user_abort_pressed():
                return {"ok": False, "reason": "aborted_key"}

            gx0, gy0, dpr = self._resolve_viewport_origin(data)
            try:
                delay_ms = max(0, min(1200, int(data.get("delayMs") or 0)))
            except Exception:
                delay_ms = 0

            if delay_ms > 0:
                end_wait = time.monotonic() + (delay_ms / 1000.0)
                while time.monotonic() < end_wait:
                    if ctrl.is_user_abort_pressed():
                        return {"ok": False, "reason": "aborted_key"}
                    time.sleep(0.025)

            if op == "pan":
                x1 = float(data.get("x1") or 0.0)
                y1 = float(data.get("y1") or 0.0)
                x2 = float(data.get("x2") or 0.0)
                y2 = float(data.get("y2") or 0.0)
                gx1 = gx0 + int(round(x1 * dpr)) + random.randint(-4, 4)
                gy1 = gy0 + int(round(y1 * dpr)) + random.randint(-4, 4)
                gx2 = gx0 + int(round(x2 * dpr)) + random.randint(-3, 3)
                gy2 = gy0 + int(round(y2 * dpr)) + random.randint(-3, 3)
                ok, reason = ctrl.human_drag_mouse(
                    gx1, gy1, gx2, gy2, duration_s=random.uniform(0.18, 0.25)
                )
                if ok:
                    time.sleep(0.060)
                return {"ok": ok, "reason": reason, "op": "pan"}

            if op == "move":
                tx = float(data.get("tx") or 0.0)
                ty = float(data.get("ty") or 0.0)
                fine = bool(data.get("fine", False))
                jitter = 0 if fine else random.randint(2, 4)
                gx = gx0 + int(round(tx * dpr)) + (random.randint(-jitter, jitter) if jitter else 0)
                gy = gy0 + int(round(ty * dpr)) + (random.randint(-jitter, jitter) if jitter else 0)
                cur_x, cur_y = ctrl.get_cursor_pos()
                dist = math.hypot(gx - cur_x, gy - cur_y)
                if fine or dist < 75.0:
                    dur = random.uniform(0.085, 0.135)
                else:
                    dur = random.uniform(0.20, 0.33)
                ok, reason = ctrl.human_move_mouse(gx, gy, duration_s=dur)
                if ok:
                    time.sleep(0.045)
                return {"ok": ok, "reason": reason, "op": "move", "gx": gx, "gy": gy}

            if op == "click":
                if "tx" in data and "ty" in data:
                    tx = float(data.get("tx") or 0.0)
                    ty = float(data.get("ty") or 0.0)
                    gx = gx0 + int(round(tx * dpr))
                    gy = gy0 + int(round(ty * dpr))
                    cur_x, cur_y = ctrl.get_cursor_pos()
                    if math.hypot(gx - cur_x, gy - cur_y) > 2.5:
                        ok, reason = ctrl.human_move_mouse(gx, gy, duration_s=random.uniform(0.06, 0.10))
                        if not ok:
                            return {"ok": False, "reason": reason, "op": "click"}
                time.sleep(random.uniform(0.035, 0.075))
                if ctrl.is_user_abort_pressed():
                    return {"ok": False, "reason": "aborted_key", "op": "click"}
                hold_ms = random.randint(72, 128)
                ctrl.mouse_down()
                time.sleep(hold_ms / 1000.0)
                ctrl.mouse_up()
                time.sleep(0.040)
                return {"ok": True, "reason": "ok", "op": "click", "holdMs": hold_ms}

            return {"ok": False, "reason": "unknown_op"}
        finally:
            self._step_lock.release()
