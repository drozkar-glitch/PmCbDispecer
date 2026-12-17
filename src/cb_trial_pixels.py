# STAVITEL_WIN_APP: PmCbDispecer
"""Pixelova detekce okna 'Vyber si zkousku bitvy' (1-50), kontrola odezvy Chrome a obnova cache pred 8:00."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import random
import time
from typing import Any

from src.autopilot_actions import SAFE_MAP_X, SAFE_MAP_Y
from src.win32_input import IS_WIN
from src.worlds_meta import get_world_spec

WM_CLOSE, WM_NULL = 0x0010, 0x0000
SMTO_ABORTIFHUNG, SW_MAXIMIZE = 0x0002, 3
VK_CONTROL, VK_F5 = 0x11, 0x74

PAG_FIRST_X, PAG_PREV_X, PAG_NEXT_X, PAG_LAST_X = 866, 892, 1028, 1054
CARDS3_BTN_XS = (712, 960, 1210)
CARDS2_BTN_XS = (836, 1084)


class _WRECT(ctypes.Structure):
    _fields_ = [("left", ctypes.c_int32), ("top", ctypes.c_int32), ("right", ctypes.c_int32), ("bottom", ctypes.c_int32)]


class _FILETIME(ctypes.Structure):
    _fields_ = [("dwLowDateTime", ctypes.c_uint32), ("dwHighDateTime", ctypes.c_uint32)]


def get_hwnd_process_age_sec(hwnd: int) -> float:
    """Vrati skutecnou dobu behu procesu okna Chrome v sekundach (0.0 pri chybe)."""
    if not IS_WIN or not hwnd:
        return 0.0
    try:
        pid = wintypes.DWORD(0)
        ctypes.windll.user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
        if not pid.value:
            return 0.0
        hproc = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid.value)
        if not hproc:
            return 0.0
        try:
            ct, et, kt, ut = _FILETIME(), _FILETIME(), _FILETIME(), _FILETIME()
            if not ctypes.windll.kernel32.GetProcessTimes(
                ctypes.c_void_p(hproc), ctypes.byref(ct), ctypes.byref(et), ctypes.byref(kt), ctypes.byref(ut)
            ):
                return 0.0
            now_ft = _FILETIME()
            ctypes.windll.kernel32.GetSystemTimeAsFileTime(ctypes.byref(now_ft))
            t_create = (int(ct.dwHighDateTime) << 32) | int(ct.dwLowDateTime)
            t_now = (int(now_ft.dwHighDateTime) << 32) | int(now_ft.dwLowDateTime)
            return max(0.0, (t_now - t_create) / 10_000_000.0)
        finally:
            ctypes.windll.kernel32.CloseHandle(ctypes.c_void_p(hproc))
    except Exception:
        return 0.0


def clamp_trial_number(val: Any, fallback: int = 50) -> int:
    try:
        return max(1, min(50, int(val)))
    except Exception:
        return fallback


def _is_crimson(r: int, g: int, b: int) -> bool:
    return 55 <= r <= 168 and 12 <= g <= 70 and 5 <= b <= 60 and (r - g) >= 30 and (r - b) >= 35


def _is_orange(r: int, g: int, b: int) -> bool:
    return 115 <= r <= 248 and 50 <= g <= 190 and 4 <= b <= 95 and (r - b) >= 68 and (r - g) >= 26


def _is_green(r: int, g: int, b: int) -> bool:
    return 80 <= g <= 245 and r <= 185 and b <= 115 and (g - b) >= 42 and (g - r) >= 16


def _is_parchment(r: int, g: int, b: int) -> bool:
    return r >= 175 and g >= 148 and b >= 98 and (r - b) >= 22 and r >= g >= b


def is_hwnd_hung_or_slow(hwnd: int) -> bool:
    if not IS_WIN or not hwnd:
        return True
    u32 = ctypes.windll.user32
    if not u32.IsWindow(wintypes.HWND(hwnd)):
        return True
    try:
        if bool(u32.IsHungAppWindow(wintypes.HWND(hwnd))):
            return True
        res = wintypes.DWORD(0)
        return u32.SendMessageTimeoutW(wintypes.HWND(hwnd), WM_NULL, 0, 0, SMTO_ABORTIFHUNG, 1200, ctypes.byref(res)) == 0
    except Exception:
        return False


def find_strict_world_hwnd(engine: Any, world: str) -> tuple[int, bool]:
    wins = engine.ctrl.list_foe_windows()
    for item in wins:
        if item.get("world") == world:
            return int(item["hwnd"]), True
    tel, tel_at = engine._get_world_tel_pair(world)
    if (time.time() - tel_at) < 5.5 and str(tel.get("worldLetter") or "") == world:
        hwnd, _, _ = engine.ctrl.find_foe_window(world)
        if hwnd:
            return int(hwnd), True
    untagged = [item for item in wins if not item.get("world")]
    if len(untagged) == 1 and len(wins) == 1:
        return int(untagged[0]["hwnd"]), False
    return 0, False


def send_hard_cache_reload(engine: Any, hwnd: int) -> None:
    """Posle Ctrl+F5 do aktivniho okna FoE (vycisti cache prohlizece bez ztraty prihlaseni)."""
    if not IS_WIN or not hwnd or not engine.ctrl.bring_to_foreground(hwnd):
        return
    time.sleep(0.16)
    if not engine.ctrl.is_foe_foreground(hwnd):
        return
    try:
        engine.ctrl._send_vk(VK_CONTROL, key_up=False)
        time.sleep(0.03)
        engine.ctrl._send_vk(VK_F5, key_up=False)
        time.sleep(0.03)
        engine.ctrl._send_vk(VK_F5, key_up=True)
    finally:
        time.sleep(0.02)
        engine.ctrl._send_vk(VK_CONTROL, key_up=True)


def restart_and_clean_world_browser(starter: Any, world: str, reason: str) -> int:
    """Ciste zavre okno ciloveho sveta, otevre cerstvy Chrome na spravnem svete a provede Ctrl+F5 obnovu cache."""
    engine = starter.engine
    spec = get_world_spec(world)
    starter._set_phase_note("BROWSER_RESTART", f"♻️ Restartuji a čistím cache Chrome pro {spec['title']} ({reason})...")
    engine.log(f"♻️ Start CB: Restart a vyčištění cache Chrome pro {spec['title']} ({reason})...")
    engine.select_world(world, focus_window=False)
    engine.ctrl.wake_displays()
    time.sleep(0.25)

    old_hwnd, _ = find_strict_world_hwnd(engine, world)
    if not old_hwnd:
        old_hwnd, _, _ = engine.ctrl.find_foe_window(world)
    mon_rect = engine.ctrl.get_monitor_rect(old_hwnd)
    was_zoomed, saved_rect = True, None
    wd = getattr(engine, "watchdog", None)

    if IS_WIN and old_hwnd:
        u32 = ctypes.windll.user32
        was_zoomed = bool(u32.IsZoomed(wintypes.HWND(old_hwnd)))
        rc = _WRECT()
        if u32.GetWindowRect(wintypes.HWND(old_hwnd), ctypes.byref(rc)):
            rw, rh = rc.right - rc.left, rc.bottom - rc.top
            saved_rect = (rc.left, rc.top, rw, rh)
            if rw >= mon_rect[2] and rh >= mon_rect[3]:
                was_zoomed = True
        if wd is not None and hasattr(wd, "_close_foe_tab_or_window"):
            wd._close_foe_tab_or_window(old_hwnd, world)
        else:
            u32.PostMessageW(wintypes.HWND(old_hwnd), WM_CLOSE, 0, 0)

    with engine._lock:
        engine.ctrl.world_hwnds.pop(world, None)
        engine._worlds_telemetry_at[world] = 0.0
        if engine.active_world == world:
            engine.telemetry_at = 0.0
            engine.last_cmd_seen = "IDLE"

    time.sleep(1.2)
    if not starter._is_active_run():
        return 0

    existing_hwnds = {w["hwnd"] for w in engine.ctrl.list_foe_windows()}
    launch_epoch = time.time()
    engine.ctrl.launch_browser_foe(engine.get_world_foe_url(world), new_window=True)

    new_hwnd = 0
    deadline = time.monotonic() + 34.0
    while time.monotonic() < deadline and starter._is_active_run():
        time.sleep(0.5)
        for w in engine.ctrl.list_foe_windows():
            if w["world"] == world or (w["hwnd"] not in existing_hwnds and w["world"] in ("", world)):
                new_hwnd = int(w["hwnd"])
                engine.ctrl.world_hwnds[world] = new_hwnd
                break
        if new_hwnd and engine._get_world_tel_pair(world)[1] >= launch_epoch:
            break

    if not new_hwnd:
        new_hwnd, _, _ = engine.ctrl.find_foe_window(world)
    if new_hwnd and wd is not None and hasattr(wd, "_restore_window_geometry"):
        wd._restore_window_geometry(new_hwnd, mon_rect, was_zoomed, saved_rect)
    elif IS_WIN and new_hwnd:
        ctypes.windll.user32.ShowWindow(wintypes.HWND(new_hwnd), SW_MAXIMIZE)

    if new_hwnd and starter._is_active_run():
        time.sleep(3.2)
        send_hard_cache_reload(engine, new_hwnd)
        starter._set_phase_note("BROWSER_RESTART", f"⏳ Čekám na čisté dokreslení města ({spec['title']}) po obnově cache...")
        wait_render = time.monotonic() + 11.5
        while time.monotonic() < wait_render and starter._is_active_run():
            time.sleep(0.4)
    return new_hwnd


def probe_cb_map_zpet_button(mx: int, my: int) -> bool:
    """Overi siroke oranzove tlacitko 'Zpet do mesta' vlevo dole v mape CB pres GDI."""
    if not IS_WIN:
        return False
    u32, gdi = ctypes.windll.user32, ctypes.windll.gdi32
    hdc = u32.GetDC(None)
    if not hdc:
        return False
    try:
        hits = 0
        for lx in (20, 50, 80, 110, 140, 175):
            c = int(gdi.GetPixel(ctypes.c_void_p(hdc), int(mx + lx), int(my + 960)))
            if c >= 0:
                r, g, b = (c & 0xFF), ((c >> 8) & 0xFF), ((c >> 16) & 0xFF)
                if r >= 145 and 75 <= g <= 185 and b <= 54 and (r - b) >= 132:
                    hits += 1
        return hits >= 5
    finally:
        u32.ReleaseDC(None, ctypes.c_void_p(hdc))


def classify_cb_trial_screen(scanner: Any) -> tuple[str, dict[str, Any]]:
    """Rozlisi TRIAL_CONFIRM ('Zacit zkousku N?'), TRIAL_SELECT_3 (str. 1-16), TRIAL_SELECT_2 (str. 17) a NONE."""
    conf_ys = [
        sy
        for sy in range(656, 706, 3)
        if sum(_is_orange(*scanner.get_rgb(x, sy)) for x in (770, 835, 910)) >= 2
        and sum(_is_green(*scanner.get_rgb(x, sy)) for x in (1010, 1080, 1150)) >= 2
        and sum(_is_parchment(*scanner.get_rgb(x, sy - 75)) for x in (800, 960, 1120)) >= 2
    ]
    if len(conf_ys) >= 2:
        return "TRIAL_CONFIRM", {"confirmX": 1080, "confirmY": int(round(sum(conf_ys) / len(conf_ys)))}

    hdr_ys = [
        hy
        for hy in range(296, 346, 3)
        if _is_crimson(*scanner.get_rgb(615, hy))
        and _is_crimson(*scanner.get_rgb(800, hy))
        and _is_crimson(*scanner.get_rgb(1120, hy))
        and _is_crimson(*scanner.get_rgb(1245, hy))
    ]
    if not hdr_ys:
        return "NONE", {}

    hy_mid = int(round(sum(hdr_ys) / len(hdr_ys)))
    top_ok = sum(_is_parchment(*scanner.get_rgb(x, hy_mid + 52)) for x in (615, 780, 960, 1140, 1305)) >= 4
    bot_ok = sum(_is_parchment(*scanner.get_rgb(x, hy_mid + 456)) for x in (615, 780, 1140, 1305)) >= 3
    if not (top_ok and bot_ok):
        return "NONE", {}

    btn_y, pag_y = hy_mid + 407, hy_mid + 456

    def _btn_at(cx: int) -> bool:
        return any(
            _is_orange(*scanner.get_rgb(cx - 58, btn_y + dy)) and _is_orange(*scanner.get_rgb(cx + 58, btn_y + dy))
            for dy in (-8, -3, 0, 3, 8)
        )

    def _pag_enabled(px_c: int) -> bool:
        pts = 0
        for dy in (-6, -2, 0, 2, 6):
            for dx in (-6, -2, 2, 6):
                r, _, b = scanner.get_rgb(px_c + dx, pag_y + dy)
                if b >= r + 6 and b >= 85:
                    pts += 1
        return pts >= 4

    info = {
        "hdrY": hy_mid,
        "btnY": btn_y,
        "pagY": pag_y,
        "onFirstPage": not _pag_enabled(PAG_FIRST_X),
        "onLastPage": not _pag_enabled(PAG_LAST_X),
    }
    if _btn_at(712) and _btn_at(960) and _btn_at(1210):
        return "TRIAL_SELECT_3", info
    if _btn_at(836) and _btn_at(1084) and _is_parchment(*scanner.get_rgb(960, btn_y)):
        return "TRIAL_SELECT_2", info
    return "NONE", {}


def close_offseason_cb_popup(engine: Any) -> None:
    """Zavre pripadne odpoctove/info okno CB (kdyz nove kolo v 8:00 jeste nezacalo) krizkem [X] nebo OK."""
    sc = engine.scanner
    sc.refresh_snapshot()
    if classify_cb_trial_screen(sc)[0] != "NONE" or engine.dismiss_modal_popup_if_open(False) > 0:
        return
    for hy in range(255, 455, 4):
        if _is_crimson(*sc.get_rgb(760, hy)) and _is_crimson(*sc.get_rgb(1080, hy)):
            bxs, bys = [], []
            for by in range(max(235, hy - 10), min(475, hy + 18), 2):
                for bx in range(1140, 1368, 3):
                    r, _, b = sc.get_rgb(bx, by)
                    if b >= r + 10 and b >= 78:
                        bxs.append(bx)
                        bys.append(by)
            if len(bxs) >= 5:
                engine._click_local(int(round(sum(bxs) / len(bxs))), int(round(sum(bys) / len(bys))), hold_ms=20)
                time.sleep(0.04)
                engine._move_local(SAFE_MAP_X, SAFE_MAP_Y)
                time.sleep(0.28)
                return


def navigate_and_confirm_cb_trial(starter: Any, mx: int, my: int, world: str, trial_num: int) -> bool:
    """Nalistuje v okne 'Vyber si zkousku bitvy' zkousku 1..50, klikne Vybrat a v dialogu Potvrdit."""
    engine = starter.engine
    sc = engine.scanner
    spec = get_world_spec(world)
    target_page = (trial_num - 1) // 3 + 1
    slot_idx = (trial_num - 1) % 3

    sc.refresh_snapshot()
    st, info = classify_cb_trial_screen(sc)
    if st == "NONE":
        return False

    if st in ("TRIAL_SELECT_3", "TRIAL_SELECT_2"):
        pag_y = int(info.get("pagY") or 778)
        starter._set_phase_note(
            "SELECTING_TRIAL", f"🎯 Nalistovávám Zkoušku {trial_num} (strana {target_page}/17) na {spec['title']}..."
        )
        used_back = False
        if target_page >= 10:
            if not info.get("onLastPage"):
                engine._click_local(PAG_LAST_X + random.randint(-2, 2), pag_y + random.randint(-2, 2), hold_ms=22)
                time.sleep(0.04)
                engine._move_local(SAFE_MAP_X, SAFE_MAP_Y)
                time.sleep(0.45)
            sc.refresh_snapshot()
            st_last, info_last = classify_cb_trial_screen(sc)
            if st_last == "TRIAL_SELECT_2":
                used_back = True
                pag_y = int(info_last.get("pagY") or pag_y)
                for _ in range(17 - target_page):
                    if not starter._is_active_run():
                        return False
                    engine._click_local(PAG_PREV_X + random.randint(-2, 2), pag_y + random.randint(-2, 2), hold_ms=20)
                    time.sleep(0.36)
                engine._move_local(SAFE_MAP_X, SAFE_MAP_Y)
                time.sleep(0.28)

        if not used_back:
            sc.refresh_snapshot()
            _, info_cur = classify_cb_trial_screen(sc)
            if not info_cur.get("onFirstPage"):
                engine._click_local(PAG_FIRST_X + random.randint(-2, 2), pag_y + random.randint(-2, 2), hold_ms=22)
                time.sleep(0.04)
                engine._move_local(SAFE_MAP_X, SAFE_MAP_Y)
                time.sleep(0.45)
            for _ in range(target_page - 1):
                if not starter._is_active_run():
                    return False
                engine._click_local(PAG_NEXT_X + random.randint(-2, 2), pag_y + random.randint(-2, 2), hold_ms=20)
                time.sleep(0.36)
            if target_page > 1:
                engine._move_local(SAFE_MAP_X, SAFE_MAP_Y)
                time.sleep(0.28)

        sc.refresh_snapshot()
        st_page, info_page = classify_cb_trial_screen(sc)
        if st_page not in ("TRIAL_SELECT_3", "TRIAL_SELECT_2"):
            return False

        btn_y = int(info_page.get("btnY") or 729)
        btn_x = CARDS2_BTN_XS[min(1, slot_idx)] if st_page == "TRIAL_SELECT_2" else CARDS3_BTN_XS[min(2, slot_idx)]
        starter._set_phase_note("SELECTING_TRIAL", f"🎯 Klikám na Vybrat u Zkoušky {trial_num} ({spec['title']})...")
        engine._click_local(btn_x + random.randint(-14, 14), btn_y + random.randint(-3, 3), hold_ms=24)
        time.sleep(0.04)
        engine._move_local(SAFE_MAP_X, SAFE_MAP_Y)

        conf_deadline = time.monotonic() + 3.2
        st_conf, info_conf = "NONE", {}
        while time.monotonic() < conf_deadline and starter._is_active_run():
            time.sleep(0.24)
            sc.refresh_snapshot()
            st_conf, info_conf = classify_cb_trial_screen(sc)
            if st_conf == "TRIAL_CONFIRM":
                break
        st, info = st_conf, info_conf

    if st == "TRIAL_CONFIRM":
        cx, cy = int(info.get("confirmX") or 1080), int(info.get("confirmY") or 680)
        starter._set_phase_note("CONFIRMING_TRIAL", f"✅ Potvrzuji Začít zkoušku {trial_num} ({spec['title']})...")
        engine._click_local(cx + random.randint(-16, 16), cy + random.randint(-3, 3), hold_ms=24)
        time.sleep(0.04)
        engine._move_local(SAFE_MAP_X, SAFE_MAP_Y)

        map_deadline = time.monotonic() + 6.5
        while time.monotonic() < map_deadline and starter._is_active_run():
            time.sleep(0.30)
            if engine._is_already_in_cb(engine._get_current_command()[1], world) or probe_cb_map_zpet_button(mx, my):
                break
        starter._finish_and_handover_to_f9(world, trial_num, already_active=False)
        return True
    return False
