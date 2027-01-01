# STAVITEL_WIN_APP: PmCbDispecer
"""Pixelova detekce okna 'Vyber si zkousku bitvy' (1-50), zmena na dalsi den pres T, kontrola Chrome a obnova cache."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import random
import time
from typing import Any, Callable

from src.autopilot_actions import SAFE_MAP_X, SAFE_MAP_Y
from src.forge_hammer_sync import sync_forge_hammer_modules
from src.win32_input import IS_WIN
from src.worlds_meta import get_world_spec

WM_CLOSE, WM_NULL = 0x0010, 0x0000
SMTO_ABORTIFHUNG = 0x0002
VK_CONTROL, VK_F5, VK_T = 0x11, 0x74, 0x54

PAG_FIRST_X, PAG_PREV_X, PAG_NEXT_X, PAG_LAST_X = 866, 892, 1028, 1054
CARDS3_BTN_XS = (712, 960, 1210)
CARDS2_BTN_XS = (836, 1084)
TRIAL_CLOSE_FALLBACK_X = 1345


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


def _is_cream_box(r: int, g: int, b: int) -> bool:
    return r >= 234 and g >= 216 and b >= 184 and (r - b) >= 18


def _is_cancel_red_x(r: int, g: int, b: int) -> bool:
    return r >= 115 and g <= 58 and b <= 58 and (r - g) >= 65 and (r - b) >= 65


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
    """Posle Ctrl+F5 do aktivniho maximalizovaneho okna FoE (vycisti cache prohlizece bez ztraty prihlaseni)."""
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


def send_key_t_in_cb_map(engine: Any, hwnd: int) -> bool:
    """Stiskne klavesu T v aktivnim okne mapy CB pro otevreni okna 'Vyber si zkousku bitvy'."""
    if not IS_WIN or not hwnd or not engine.ctrl.bring_to_foreground(hwnd):
        return False
    time.sleep(0.12)
    if not engine.ctrl.is_foe_foreground(hwnd):
        return False
    engine._move_local(SAFE_MAP_X, SAFE_MAP_Y)
    time.sleep(0.04)
    engine.ctrl._send_vk(VK_T, key_up=False)
    time.sleep(0.035)
    engine.ctrl._send_vk(VK_T, key_up=True)
    return True


def restart_and_clean_world_browser(starter: Any, world: str, reason: str) -> int:
    """Ciste zavre okno ciloveho sveta, otevre cerstvy maximalizovany Chrome na spravnem svete a provede Ctrl+F5."""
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
    wd = getattr(engine, "watchdog", None)

    if IS_WIN and old_hwnd:
        if wd is not None and hasattr(wd, "_close_foe_tab_or_window"):
            wd._close_foe_tab_or_window(old_hwnd, world)
        else:
            ctypes.windll.user32.PostMessageW(wintypes.HWND(old_hwnd), WM_CLOSE, 0, 0)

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
    try:
        sync_forge_hammer_modules(
            config=engine.config,
            log_fn=engine.log,
            log_if_up_to_date=False,
            timeout=6.0,
        )
    except Exception:
        pass
    launch_epoch = time.time()
    engine.ctrl.launch_browser_foe(engine.get_world_foe_url(world), new_window=True)

    new_hwnd, maximized_early = 0, False
    deadline = time.monotonic() + 34.0
    while time.monotonic() < deadline and starter._is_active_run():
        time.sleep(0.5)
        for w in engine.ctrl.list_foe_windows():
            if w["world"] == world or (w["hwnd"] not in existing_hwnds and w["world"] in ("", world)):
                new_hwnd = int(w["hwnd"])
                engine.ctrl.world_hwnds[world] = new_hwnd
                break
        if new_hwnd and not maximized_early:
            engine.ctrl.ensure_maximized(new_hwnd, mon_rect=mon_rect)
            maximized_early = True
        if new_hwnd and engine._get_world_tel_pair(world)[1] >= launch_epoch:
            break

    if not new_hwnd:
        new_hwnd, _, _ = engine.ctrl.find_foe_window(world)
    if new_hwnd:
        engine.ctrl.ensure_maximized(new_hwnd, mon_rect=mon_rect)
        engine.ctrl.bring_to_foreground(new_hwnd)

    if new_hwnd and starter._is_active_run():
        time.sleep(3.2)
        engine.ctrl.ensure_maximized(new_hwnd, mon_rect=mon_rect)
        send_hard_cache_reload(engine, new_hwnd)
        starter._set_phase_note("BROWSER_RESTART", f"⏳ Čekám na čisté dokreslení města ({spec['title']}) po obnově cache...")
        wait_render = time.monotonic() + 11.5
        while time.monotonic() < wait_render and starter._is_active_run():
            time.sleep(0.4)
        engine.ctrl.ensure_maximized(new_hwnd, mon_rect=mon_rect)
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


def _find_trial_header_close_xy(scanner: Any, hdr_y: int) -> tuple[int, int]:
    """Najde pravy horni modry zaviraci krizek [X] (X~1345) na vinove liste okna zkousek (mimo [?] na X~1319)."""
    bxs: list[int] = []
    bys: list[int] = []
    y0 = max(230, hdr_y - 9)
    y1 = min(460, hdr_y + 10)
    for by in range(y0, y1, 2):
        for bx in range(1332, 1362):
            r, _, b = scanner.get_rgb(bx, by)
            if b >= r + 10 and b >= 78:
                bxs.append(bx)
                bys.append(by)
    if len(bxs) >= 6:
        return int(round(sum(bxs) / len(bxs))), int(round(sum(bys) / len(bys)))
    return TRIAL_CLOSE_FALLBACK_X, hdr_y


def _classify_trial_card_slot(scanner: Any, cx: int, btn_y: int) -> tuple[str, tuple[int, int] | None]:
    """Rozlisi stav karty zkousky: SELECTABLE ('Vybrat'), SCHEDULED ('Aktivuje se o pulnoci [X]'), ACTIVE ('Aktivni')."""
    if any(
        _is_orange(*scanner.get_rgb(cx - 58, btn_y + dy)) and _is_orange(*scanner.get_rgb(cx + 58, btn_y + dy))
        for dy in (-8, -3, 0, 3, 8)
    ):
        return "SELECTABLE", None

    cream_pts = 0
    for dy in (-8, -4, 0, 4, 8):
        for dx in (-80, -60, -35, 30, 48):
            if _is_cream_box(*scanner.get_rgb(cx + dx, btn_y + dy)):
                cream_pts += 1

    if cream_pts >= 12:
        rxs: list[int] = []
        rys: list[int] = []
        for dy in range(-14, 13, 2):
            for dx in range(60, 93, 2):
                if _is_cancel_red_x(*scanner.get_rgb(cx + dx, btn_y + dy)):
                    rxs.append(cx + dx)
                    rys.append(btn_y + dy)
        if len(rxs) >= 16:
            return "SCHEDULED", (int(round(sum(rxs) / len(rxs))), int(round(sum(rys) / len(rys))))
        return "ACTIVE", None

    return "NONE", None


def classify_cb_trial_screen(scanner: Any) -> tuple[str, dict[str, Any]]:
    """Rozlisi TRIAL_CONFIRM ('Zacit/Zmenit zkousku?'), TRIAL_SELECT_3 (str. 1-16), TRIAL_SELECT_2 (str. 17) a NONE."""
    conf_ys = [
        sy
        for sy in range(656, 706, 3)
        if sum(_is_orange(*scanner.get_rgb(x, sy)) for x in (770, 835, 910)) >= 2
        and sum(_is_green(*scanner.get_rgb(x, sy)) for x in (1010, 1080, 1150)) >= 2
        and sum(_is_parchment(*scanner.get_rgb(x, sy - 75)) for x in (800, 960, 1120)) >= 2
    ]
    if len(conf_ys) >= 2:
        cy_mid = int(round(sum(conf_ys) / len(conf_ys)))
        return "TRIAL_CONFIRM", {"confirmX": 1080, "cancelX": 840, "confirmY": cy_mid}

    hdr_ys = [
        hy
        for hy in range(286, 356, 3)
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
    close_x, close_y = _find_trial_header_close_xy(scanner, hy_mid)

    def _pag_enabled(px_c: int) -> bool:
        pts = 0
        for dy in (-6, -2, 0, 2, 6):
            for dx in (-6, -2, 2, 6):
                r, _, b = scanner.get_rgb(px_c + dx, pag_y + dy)
                if b >= r + 6 and b >= 85:
                    pts += 1
        return pts >= 8

    def _upper_gap_parchment(gx: int) -> bool:
        return sum(_is_parchment(*scanner.get_rgb(gx, hy_mid + dy)) for dy in range(110, 231, 12)) >= 8

    base_info: dict[str, Any] = {
        "hdrY": hy_mid,
        "btnY": btn_y,
        "pagY": pag_y,
        "closeX": close_x,
        "closeY": close_y,
        "onFirstPage": not _pag_enabled(PAG_FIRST_X),
        "onLastPage": not _pag_enabled(PAG_LAST_X),
    }

    slots3 = [_classify_trial_card_slot(scanner, cx, btn_y) for cx in CARDS3_BTN_XS]
    if all(s[0] != "NONE" for s in slots3) and _upper_gap_parchment(836) and _upper_gap_parchment(1084):
        info3 = dict(base_info)
        info3["slotStates"] = [s[0] for s in slots3]
        info3["slotCancels"] = [s[1] for s in slots3]
        return "TRIAL_SELECT_3", info3

    slots2 = [_classify_trial_card_slot(scanner, cx, btn_y) for cx in CARDS2_BTN_XS]
    if (
        all(s[0] != "NONE" for s in slots2)
        and _upper_gap_parchment(712)
        and _upper_gap_parchment(960)
        and _upper_gap_parchment(1210)
    ):
        info2 = dict(base_info)
        info2["slotStates"] = [s[0] for s in slots2]
        info2["slotCancels"] = [s[1] for s in slots2]
        return "TRIAL_SELECT_2", info2

    return "NONE", {}


def close_cb_trial_window(engine: Any, max_attempts: int = 4) -> bool:
    """Zavre otevrene okno 'Vyber si zkousku bitvy' (nebo dialog Zmenit uroven) pravym hornim krizkem [X] bez Esc."""
    sc = engine.scanner
    for _ in range(max(1, max_attempts)):
        sc.refresh_snapshot()
        st, info = classify_cb_trial_screen(sc)
        if st == "NONE":
            return True
        if st == "TRIAL_CONFIRM":
            cx = int(info.get("cancelX") or 840) + random.randint(-14, 14)
            cy = int(info.get("confirmY") or 680) + random.randint(-3, 3)
            engine._click_local(cx, cy, hold_ms=22)
        else:
            cx = int(info.get("closeX") or TRIAL_CLOSE_FALLBACK_X) + random.randint(-2, 2)
            cy = int(info.get("closeY") or int(info.get("hdrY") or 321)) + random.randint(-2, 2)
            engine._click_local(cx, cy, hold_ms=22)
        time.sleep(0.04)
        engine._move_local(SAFE_MAP_X, SAFE_MAP_Y)
        time.sleep(0.28)
    sc.refresh_snapshot()
    return classify_cb_trial_screen(sc)[0] == "NONE"


def _is_fh_window_header_rgb(r: int, g: int, b: int) -> bool:
    """Rozpozna tmave vinove/hnede zahlavi HTML okna Forge Hammeru (.window-head, R~70-138, G~10-66, B~0-32)."""
    return 70 <= r <= 138 and 10 <= g <= 66 and 0 <= b <= 32 and (r - g) >= 40 and (r - b) >= 62


def _is_fh_window_dark_body_rgb(r: int, g: int, b: int) -> bool:
    """Rozpozna tmave hnede/sede pruhy tabulky HTML okna Forge Hammeru (#GuildPlayers apod., R~16-74, G~10-64, B~0-58)."""
    return 14 <= r <= 74 and 8 <= g <= 64 and 0 <= b <= 58 and r >= (g - 2) and g >= (b - 2)


def _close_fh_box_covering_cb_pixel_fallback(engine: Any, cb_x: int, cb_y: int) -> bool:
    """Zalozni GDI zavreni HTML okna Forge Hammeru (napr. Prehled hracu), pokud zakryva bod budovy CB a most mel zpozdeni."""
    if not IS_WIN:
        return False
    u32, gdi = ctypes.windll.user32, ctypes.windll.gdi32
    hdc = u32.GetDC(None)
    if not hdc:
        return False
    mx, my = int(getattr(engine.scanner, "mon_x", 0)), int(getattr(engine.scanner, "mon_y", 0))
    click_xy: tuple[int, int] | None = None
    try:
        # Overime, zda je primo v okoli budovy CB tmave HTML telo okna Forge Hammeru
        dark_hits = 0
        for dx in (-45, 0, 45, 95):
            for dy in (-20, 20):
                px = max(20, min(1895, cb_x + dx))
                py = max(60, min(1020, cb_y + dy))
                c = int(gdi.GetPixel(ctypes.c_void_p(hdc), mx + px, my + py))
                if c >= 0 and _is_fh_window_dark_body_rgb((c & 0xFF), ((c >> 8) & 0xFF), ((c >> 16) & 0xFF)):
                    dark_hits += 1
        if dark_hits >= 5:
            # Hledame nad cb_y vodorovnou vinovou listu .window-head a jeji pravy okraj s krizkem [x]
            for hy in range(28, min(cb_y - 12, 320), 3):
                hdr_xs: list[int] = []
                for hx in range(max(960, cb_x - 220), 1902, 8):
                    c = int(gdi.GetPixel(ctypes.c_void_p(hdc), mx + hx, my + hy))
                    if c >= 0 and _is_fh_window_header_rgb((c & 0xFF), ((c >> 8) & 0xFF), ((c >> 16) & 0xFF)):
                        hdr_xs.append(hx)
                if len(hdr_xs) >= 36 and (hdr_xs[-1] - hdr_xs[0]) >= 340 and hdr_xs[0] <= cb_x:
                    probe_xs = (hdr_xs[2], hdr_xs[len(hdr_xs) // 2], hdr_xs[-3])
                    band_ys: list[int] = []
                    for py_b in range(max(20, hy - 6), min(cb_y - 6, hy + 28)):
                        for px_b in probe_xs:
                            cb_p = int(gdi.GetPixel(ctypes.c_void_p(hdc), mx + px_b, my + py_b))
                            if cb_p >= 0 and _is_fh_window_header_rgb(
                                (cb_p & 0xFF), ((cb_p >> 8) & 0xFF), ((cb_p >> 16) & 0xFF)
                            ):
                                band_ys.append(py_b)
                                break
                    top_y = band_ys[0] if band_ys else hy
                    bot_y = band_ys[-1] if band_ys else (hy + 18)
                    mid_y = (top_y + bot_y) // 2
                    edge_probe_y = min(bot_y, top_y + 2)
                    right_edge = hdr_xs[0]
                    for fine_x in range(hdr_xs[0], 1912, 2):
                        cf = int(gdi.GetPixel(ctypes.c_void_p(hdc), mx + fine_x, my + edge_probe_y))
                        if cf >= 0 and _is_fh_window_header_rgb((cf & 0xFF), ((cf >> 8) & 0xFF), ((cf >> 16) & 0xFF)):
                            right_edge = fine_x
                        elif (fine_x - right_edge) > 32:
                            break
                    if cb_x <= (right_edge + 24):
                        click_xy = (max(1050, right_edge - 9), mid_y)
                        break
    finally:
        u32.ReleaseDC(None, ctypes.c_void_p(hdc))

    if click_xy is not None:
        engine._click_local(click_xy[0], click_xy[1], hold_ms=20)
        time.sleep(0.04)
        engine._move_local(SAFE_MAP_X, SAFE_MAP_Y)
        time.sleep(0.22)
        return True
    return False


def close_forge_hammer_html_boxes(
    engine: Any,
    world: str | None = None,
    suppress_sec: int = 8,
    wait_bridge_s: float = 0.46,
) -> None:
    """Pozada PmCbStit o okamzite zavreni a kratke (jen po dobu kliku na CB) zablokovani HTML oken Forge Hammeru + pixel fallback."""
    target_w = engine.resolve_world(world) if hasattr(engine, "resolve_world") else (world or getattr(engine, "active_world", "H"))
    stamp_ms = int(time.time() * 1000)
    if hasattr(engine, "queue_browser_patch"):
        engine.queue_browser_patch(
            {"closeFhStamp": stamp_ms, "suppressFhBoxesSec": max(2, int(suppress_sec))},
            world=target_w,
        )

    if wait_bridge_s > 0:
        deadline = time.monotonic() + wait_bridge_s
        while time.monotonic() < deadline:
            time.sleep(0.11)
            if hasattr(engine, "_get_world_tel_pair"):
                tel, tel_at = engine._get_world_tel_pair(target_w)
                if (time.time() - tel_at) < 0.42 and int(tel.get("openHammerBoxes") or 0) == 0:
                    break

    cb_x, cb_y = engine.get_world_cb_entry(target_w) if hasattr(engine, "get_world_cb_entry") else (1353, 342)
    tel_now, tel_at_now = engine._get_world_tel_pair(target_w) if hasattr(engine, "_get_world_tel_pair") else ({}, 0.0)
    bridge_fresh = (time.time() - tel_at_now) < 2.5 and "openHammerBoxes" in tel_now
    if not bridge_fresh or int(tel_now.get("openHammerBoxes") or 0) > 0:
        _close_fh_box_covering_cb_pixel_fallback(engine, cb_x, cb_y)


def close_offseason_cb_popup(engine: Any, world: str | None = None) -> None:
    """Zavre pripadne odpoctove/info okno CB (kdyz nove kolo po 8:00 jeste nezacalo) i HTML okno Prehled hracu z Forge Hammeru."""
    target_w = engine.resolve_world(world) if hasattr(engine, "resolve_world") else (world or getattr(engine, "active_world", "H"))
    if hasattr(engine, "queue_browser_patch"):
        engine.queue_browser_patch(
            {"closeFhStamp": int(time.time() * 1000), "suppressFhBoxesSec": 10},
            world=target_w,
        )
    sc = engine.scanner
    sc.refresh_snapshot()
    if classify_cb_trial_screen(sc)[0] != "NONE":
        return
    promo_x, promo_y = sc.find_promo_offer_close_btn()
    if promo_x > 0 and promo_y > 0:
        engine._click_local(promo_x + random.randint(-2, 2), promo_y + random.randint(-2, 2), hold_ms=20)
        time.sleep(0.04)
        engine._move_local(SAFE_MAP_X, SAFE_MAP_Y)
        time.sleep(0.26)
        sc.refresh_snapshot()
    if engine.dismiss_modal_popup_if_open(False) == 0:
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
                    break
    # Pokryje i 500ms zpozdeny GlobalRankingTimeout z Forge Hammeru (guildfights.js -> ShowPlayerBox)
    close_forge_hammer_html_boxes(engine, world=target_w, suppress_sec=10, wait_bridge_s=0.58)


def _navigate_trial_pages(
    engine: Any,
    target_page: int,
    is_active_fn: Callable[[], bool],
    force_from_first: bool = False,
) -> tuple[str, dict[str, Any]]:
    """Dojede v okne zkousek na cilovou stranu 1..17 (od zacatku pres |< nebo u vysokych stran pres >|)."""
    sc = engine.scanner
    sc.refresh_snapshot()
    st, info = classify_cb_trial_screen(sc)
    if st not in ("TRIAL_SELECT_3", "TRIAL_SELECT_2"):
        return st, info

    pag_y = int(info.get("pagY") or 778)
    used_back = False

    if not force_from_first and target_page >= 10:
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
                if not is_active_fn():
                    return "NONE", {}
                engine._click_local(PAG_PREV_X + random.randint(-2, 2), pag_y + random.randint(-2, 2), hold_ms=20)
                time.sleep(0.36)
            if target_page < 17:
                engine._move_local(SAFE_MAP_X, SAFE_MAP_Y)
                time.sleep(0.28)

    if not used_back:
        for _ in range(2):
            sc.refresh_snapshot()
            st_cur, info_cur = classify_cb_trial_screen(sc)
            if st_cur not in ("TRIAL_SELECT_3", "TRIAL_SELECT_2") or info_cur.get("onFirstPage"):
                break
            pag_y = int(info_cur.get("pagY") or pag_y)
            engine._click_local(PAG_FIRST_X + random.randint(-2, 2), pag_y + random.randint(-2, 2), hold_ms=22)
            time.sleep(0.04)
            engine._move_local(SAFE_MAP_X, SAFE_MAP_Y)
            time.sleep(0.45)

        for _ in range(target_page - 1):
            if not is_active_fn():
                return "NONE", {}
            engine._click_local(PAG_NEXT_X + random.randint(-2, 2), pag_y + random.randint(-2, 2), hold_ms=20)
            time.sleep(0.36)
        if target_page > 1:
            engine._move_local(SAFE_MAP_X, SAFE_MAP_Y)
            time.sleep(0.28)

    sc.refresh_snapshot()
    return classify_cb_trial_screen(sc)


def navigate_and_confirm_cb_trial(starter: Any, mx: int, my: int, world: str, trial_num: int) -> bool:
    """Nalistuje v okne 'Vyber si zkousku bitvy' zkousku 1..50 pri startu kola CB, klikne Vybrat a Potvrdit."""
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
        starter._set_phase_note(
            "SELECTING_TRIAL", f"🎯 Nalistovávám Zkoušku {trial_num} (strana {target_page}/17) na {spec['title']}..."
        )
        st_page, info_page = _navigate_trial_pages(engine, target_page, starter._is_active_run)
        if st_page not in ("TRIAL_SELECT_3", "TRIAL_SELECT_2"):
            return False

        eff_idx = min(1, slot_idx) if st_page == "TRIAL_SELECT_2" else min(2, slot_idx)
        slot_states = info_page.get("slotStates") or []
        cur_slot_state = slot_states[eff_idx] if eff_idx < len(slot_states) else "SELECTABLE"
        if cur_slot_state in ("ACTIVE", "SCHEDULED"):
            close_cb_trial_window(engine)
            starter._finish_and_handover_to_f9(world, trial_num, already_active=False)
            return True

        btn_y = int(info_page.get("btnY") or 729)
        btn_x = CARDS2_BTN_XS[eff_idx] if st_page == "TRIAL_SELECT_2" else CARDS3_BTN_XS[eff_idx]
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
        close_cb_trial_window(engine, max_attempts=2)
        starter._finish_and_handover_to_f9(world, trial_num, already_active=False)
        return True
    return False


def select_and_confirm_next_day_trial(
    starter: Any,
    world: str,
    trial_num: int,
    is_active_fn: Callable[[], bool],
) -> tuple[bool, str]:
    """V otevrenem okne zkousek (po stisku T v mape CB) nastavi zkousku 1..50 na dalsi den a zavre okno [X]."""
    engine = starter.engine
    sc = engine.scanner
    spec = get_world_spec(world)
    target_page = (trial_num - 1) // 3 + 1
    slot_idx = (trial_num - 1) % 3

    sc.refresh_snapshot()
    st_init, _ = classify_cb_trial_screen(sc)
    if st_init == "TRIAL_CONFIRM":
        close_cb_trial_window(engine, max_attempts=1)
        sc.refresh_snapshot()
        st_init, _ = classify_cb_trial_screen(sc)
    if st_init not in ("TRIAL_SELECT_3", "TRIAL_SELECT_2"):
        return False, f"⚠️ {spec['title']}: Okno výběru zkoušky (T) se nepodařilo rozpoznat."

    starter._set_phase_note(
        "NEXT_DAY_SELECTING",
        f"📅 {spec['title']}: Listuji na Zkoušku {trial_num} na další den (strana {target_page}/17)...",
    )
    expected_st = "TRIAL_SELECT_2" if target_page == 17 else "TRIAL_SELECT_3"
    st_page, info_page = _navigate_trial_pages(engine, target_page, is_active_fn, force_from_first=False)
    if st_page != expected_st and is_active_fn():
        st_page, info_page = _navigate_trial_pages(engine, target_page, is_active_fn, force_from_first=True)
    if st_page != expected_st:
        close_cb_trial_window(engine)
        return False, f"⚠️ {spec['title']}: Nepodařilo se nalistovat stranu {target_page}/17 v okně zkoušek."

    eff_idx = min(1, slot_idx) if st_page == "TRIAL_SELECT_2" else min(2, slot_idx)
    slot_states = info_page.get("slotStates") or []
    slot_cancels = info_page.get("slotCancels") or []
    cur_state = slot_states[eff_idx] if eff_idx < len(slot_states) else "NONE"

    if cur_state == "SCHEDULED":
        close_cb_trial_window(engine)
        return True, f"✅ {spec['title']}: Zkouška {trial_num} na další den už je nastavená (platí od půlnoci)."

    if cur_state == "ACTIVE":
        def _cancel_scheduled_on_current_page(s_states: list[str], s_cancels: list[Any], skip_idx: int = -1) -> bool:
            for i_s, st_s in enumerate(s_states):
                if i_s != skip_idx and st_s == "SCHEDULED" and i_s < len(s_cancels) and s_cancels[i_s]:
                    rx, ry = s_cancels[i_s]
                    engine._click_local(rx, ry, hold_ms=22)
                    time.sleep(0.04)
                    engine._move_local(SAFE_MAP_X, SAFE_MAP_Y)
                    time.sleep(0.35)
                    sc.refresh_snapshot()
                    st_c, info_c = classify_cb_trial_screen(sc)
                    if st_c == "TRIAL_CONFIRM":
                        engine._click_local(
                            int(info_c.get("confirmX") or 1080) + random.randint(-12, 12),
                            int(info_c.get("confirmY") or 680) + random.randint(-2, 2),
                            hold_ms=22,
                        )
                        time.sleep(0.35)
                    return True
            return False

        canceled_other = _cancel_scheduled_on_current_page(slot_states, slot_cancels, skip_idx=eff_idx)
        if not canceled_other:
            prev_nd_map = engine.config.get("cb_next_day_trial_by_world") or {}
            prev_nd = prev_nd_map.get(world)
            if isinstance(prev_nd, int) and 1 <= prev_nd <= 50 and prev_nd != trial_num:
                prev_page = (prev_nd - 1) // 3 + 1
                if prev_page != target_page and is_active_fn():
                    st_p, info_p = _navigate_trial_pages(engine, prev_page, is_active_fn, force_from_first=False)
                    if st_p in ("TRIAL_SELECT_3", "TRIAL_SELECT_2"):
                        canceled_other = _cancel_scheduled_on_current_page(
                            info_p.get("slotStates") or [], info_p.get("slotCancels") or []
                        )
        close_cb_trial_window(engine)
        extra = " (předchozí změna zrušena)" if canceled_other else ""
        return True, f"✅ {spec['title']}: Zkouška {trial_num} je dnes aktivní a zůstává i na další den{extra}."

    if cur_state != "SELECTABLE":
        close_cb_trial_window(engine)
        return False, f"⚠️ {spec['title']}: Tlačítko Vybrat u Zkoušky {trial_num} nebylo nalezeno."

    btn_y = int(info_page.get("btnY") or 729)
    btn_x = CARDS2_BTN_XS[eff_idx] if st_page == "TRIAL_SELECT_2" else CARDS3_BTN_XS[eff_idx]
    starter._set_phase_note(
        "NEXT_DAY_SELECTING", f"📅 {spec['title']}: Klikám na Vybrat u Zkoušky {trial_num} na další den..."
    )
    engine._click_local(btn_x + random.randint(-14, 14), btn_y + random.randint(-3, 3), hold_ms=24)
    time.sleep(0.04)
    engine._move_local(SAFE_MAP_X, SAFE_MAP_Y)

    conf_deadline = time.monotonic() + 3.2
    st_conf, info_conf = "NONE", {}
    while time.monotonic() < conf_deadline and is_active_fn():
        time.sleep(0.22)
        sc.refresh_snapshot()
        st_conf, info_conf = classify_cb_trial_screen(sc)
        if st_conf == "TRIAL_CONFIRM":
            break

    if st_conf != "TRIAL_CONFIRM":
        close_cb_trial_window(engine)
        return False, f"⚠️ {spec['title']}: Nepřišlo potvrzovací okno pro změnu na Zkoušku {trial_num}."

    cx, cy = int(info_conf.get("confirmX") or 1080), int(info_conf.get("confirmY") or 680)
    starter._set_phase_note(
        "NEXT_DAY_CONFIRMING", f"✅ {spec['title']}: Potvrzuji Zkoušku {trial_num} na další den (od půlnoci)..."
    )
    engine._click_local(cx + random.randint(-16, 16), cy + random.randint(-3, 3), hold_ms=24)
    time.sleep(0.04)
    engine._move_local(SAFE_MAP_X, SAFE_MAP_Y)

    # Pockame na zmizeni potvrzovaciho modalniho okna a zavreme okno 'Vyber si zkousku bitvy' krizkem [X].
    back_deadline = time.monotonic() + 2.6
    while time.monotonic() < back_deadline and is_active_fn():
        time.sleep(0.22)
        sc.refresh_snapshot()
        st_after, _ = classify_cb_trial_screen(sc)
        if st_after != "TRIAL_CONFIRM":
            break

    close_cb_trial_window(engine, max_attempts=4)
    return True, f"✅ {spec['title']}: Zkouška na další den nastavena na {trial_num} (platí od půlnoci)."
