# STAVITEL_WIN_APP: PmCbDispecer
"""Bleskovy GDI BitBlt skener obrazovky FoE a detekce dialogu / tlacitek v RAM."""

from __future__ import annotations

import ctypes
import io
import sys
import threading
from PIL import Image

IS_WIN = sys.platform == "win32"
SRCCOPY = 0x00CC0020

# Stredovy vyrez pro 1920x1080 (X=520..1399, Y=225..909) — pokryva cele Provincni budovy vcetne spodniho OK i [X]
CAP_X = 520
CAP_Y = 225
CAP_W = 880
CAP_H = 685


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [
        ("biSize", ctypes.c_uint32),
        ("biWidth", ctypes.c_int32),
        ("biHeight", ctypes.c_int32),
        ("biPlanes", ctypes.c_uint16),
        ("biBitCount", ctypes.c_uint16),
        ("biCompression", ctypes.c_uint32),
        ("biSizeImage", ctypes.c_uint32),
        ("biXPelsPerMeter", ctypes.c_int32),
        ("biYPelsPerMeter", ctypes.c_int32),
        ("biClrUsed", ctypes.c_uint32),
        ("biClrImportant", ctypes.c_uint32),
    ]


class ScreenScanner:
    """Drzi predalokovany GDI DIB buffer v RAM (~1.3 ms BitBlt) pro libovolny monitor."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._ready = False
        self._valid = False
        self._mem_dc = 0
        self._dib = 0
        self._old_bmp = 0
        self._bits_ptr = 0
        self._buf_type = ctypes.c_uint32 * (CAP_W * CAP_H)
        self._mon_x = 0
        self._mon_y = 0
        self._test_getter = None

        self.modal_kind = 0
        self.modal_click_x = 0
        self.modal_click_y = 0
        self.postavit_click_x = 1268
        self.postavit_click_y = 691
        self.wave2_retreat_x = 1143
        self.wave2_retreat_y = 820
        self.army_hdr_y = 305
        self.budovy_hdr_y = 335

        if IS_WIN:
            self._user32 = ctypes.windll.user32
            self._gdi32 = ctypes.windll.gdi32
            self._user32.GetDC.argtypes = [ctypes.c_void_p]
            self._user32.GetDC.restype = ctypes.c_void_p
            self._user32.ReleaseDC.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            self._user32.ReleaseDC.restype = ctypes.c_int
            self._gdi32.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
            self._gdi32.CreateCompatibleDC.restype = ctypes.c_void_p
            self._gdi32.DeleteDC.argtypes = [ctypes.c_void_p]
            self._gdi32.DeleteDC.restype = ctypes.c_int
            self._gdi32.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
            self._gdi32.SelectObject.restype = ctypes.c_void_p
            self._gdi32.DeleteObject.argtypes = [ctypes.c_void_p]
            self._gdi32.DeleteObject.restype = ctypes.c_int
            self._gdi32.CreateDIBSection.argtypes = [
                ctypes.c_void_p, ctypes.POINTER(BITMAPINFOHEADER), ctypes.c_uint32,
                ctypes.POINTER(ctypes.c_void_p), ctypes.c_void_p, ctypes.c_uint32,
            ]
            self._gdi32.CreateDIBSection.restype = ctypes.c_void_p
            self._gdi32.BitBlt.argtypes = [
                ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
                ctypes.c_void_p, ctypes.c_int, ctypes.c_int, ctypes.c_uint32,
            ]
            self._gdi32.BitBlt.restype = ctypes.c_int

    def set_monitor_origin(self, mon_x: int, mon_y: int) -> None:
        self._mon_x = int(mon_x)
        self._mon_y = int(mon_y)

    def to_global(self, local_x: int, local_y: int) -> tuple[int, int]:
        return self._mon_x + int(local_x), self._mon_y + int(local_y)

    def _init_buffer_locked(self) -> bool:
        if not IS_WIN:
            return False
        if self._ready and self._mem_dc and self._bits_ptr:
            return True
        self._free_buffer_locked()

        hdc_screen = self._user32.GetDC(None)
        if not hdc_screen:
            return False
        mem_dc = self._gdi32.CreateCompatibleDC(hdc_screen)
        self._user32.ReleaseDC(None, hdc_screen)
        if not mem_dc:
            return False

        bmi = BITMAPINFOHEADER()
        bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.biWidth = CAP_W
        bmi.biHeight = -CAP_H
        bmi.biPlanes = 1
        bmi.biBitCount = 32
        bmi.biCompression = 0

        ppv = ctypes.c_void_p()
        dib = self._gdi32.CreateDIBSection(mem_dc, ctypes.byref(bmi), 0, ctypes.byref(ppv), None, 0)
        if not dib or not ppv.value:
            if dib:
                self._gdi32.DeleteObject(dib)
            self._gdi32.DeleteDC(mem_dc)
            return False

        self._old_bmp = self._gdi32.SelectObject(mem_dc, dib)
        self._mem_dc = mem_dc
        self._dib = dib
        self._bits_ptr = ppv.value
        self._ready = True
        self._valid = False
        return True

    def _free_buffer_locked(self) -> None:
        if IS_WIN and self._mem_dc:
            if self._old_bmp:
                self._gdi32.SelectObject(self._mem_dc, self._old_bmp)
            if self._dib:
                self._gdi32.DeleteObject(self._dib)
            self._gdi32.DeleteDC(self._mem_dc)
        self._mem_dc = 0
        self._dib = 0
        self._old_bmp = 0
        self._bits_ptr = 0
        self._ready = False
        self._valid = False

    def cleanup(self) -> None:
        with self._lock:
            self._free_buffer_locked()

    def refresh_snapshot(self) -> bool:
        if self._test_getter is not None:
            self._valid = True
            return True
        if not IS_WIN:
            return False
        with self._lock:
            if not self._ready and not self._init_buffer_locked():
                self._valid = False
                return False
            hdc_screen = self._user32.GetDC(None)
            if not hdc_screen:
                self._valid = False
                return False
            ok = self._gdi32.BitBlt(
                self._mem_dc, 0, 0, CAP_W, CAP_H,
                hdc_screen, self._mon_x + CAP_X, self._mon_y + CAP_Y, SRCCOPY,
            )
            self._user32.ReleaseDC(None, hdc_screen)
            self._valid = bool(ok and self._bits_ptr)
            return self._valid

    def get_rgb(self, sx: int, sy: int) -> tuple[int, int, int]:
        if self._test_getter is not None:
            return self._test_getter(sx, sy)
        if not self._valid or not self._bits_ptr:
            return (0, 0, 0)
        if CAP_X <= sx < (CAP_X + CAP_W) and CAP_Y <= sy < (CAP_Y + CAP_H):
            idx = ((sy - CAP_Y) * CAP_W) + (sx - CAP_X)
            val = self._buf_type.from_address(self._bits_ptr)[idx] & 0xFFFFFF
            return ((val >> 16) & 0xFF, (val >> 8) & 0xFF, val & 0xFF)
        return (0, 0, 0)

    def capture_monitor_jpeg(
        self, mon_x: int, mon_y: int, mon_w: int = 1920, mon_h: int = 1080, max_w: int = 960
    ) -> bytes:
        """Zachyti aktualni obrazovku monitoru s FoE jako kompaktni JPEG pro VPN nahled v mobilu."""
        if not IS_WIN:
            return b""
        w = max(320, min(3840, int(mon_w)))
        h = max(240, min(2160, int(mon_h)))
        with self._lock:
            hdc_screen = self._user32.GetDC(None)
            if not hdc_screen:
                return b""
            mem_dc = self._gdi32.CreateCompatibleDC(hdc_screen)
            if not mem_dc:
                self._user32.ReleaseDC(None, hdc_screen)
                return b""
            bmi = BITMAPINFOHEADER()
            bmi.biSize = ctypes.sizeof(BITMAPINFOHEADER)
            bmi.biWidth = w
            bmi.biHeight = -h
            bmi.biPlanes = 1
            bmi.biBitCount = 32
            bmi.biCompression = 0
            ppv = ctypes.c_void_p()
            dib = self._gdi32.CreateDIBSection(mem_dc, ctypes.byref(bmi), 0, ctypes.byref(ppv), None, 0)
            if not dib or not ppv.value:
                if dib:
                    self._gdi32.DeleteObject(dib)
                self._gdi32.DeleteDC(mem_dc)
                self._user32.ReleaseDC(None, hdc_screen)
                return b""
            old_bmp = self._gdi32.SelectObject(mem_dc, dib)
            ok = self._gdi32.BitBlt(mem_dc, 0, 0, w, h, hdc_screen, int(mon_x), int(mon_y), SRCCOPY)
            raw_bytes = ctypes.string_at(ppv.value, w * h * 4) if ok else b""
            self._gdi32.SelectObject(mem_dc, old_bmp)
            self._gdi32.DeleteObject(dib)
            self._gdi32.DeleteDC(mem_dc)
            self._user32.ReleaseDC(None, hdc_screen)

        if not raw_bytes:
            return b""
        im = Image.frombuffer("RGBA", (w, h), raw_bytes, "raw", "BGRA", 0, 1).convert("RGB")
        if w > max_w:
            nh = max(180, int(round(h * (max_w / float(w)))))
            im = im.resize((max_w, nh), Image.Resampling.BILINEAR)
        out = io.BytesIO()
        im.save(out, format="JPEG", quality=68, optimize=True)
        return out.getvalue()

    # --- Overene pixelove detektory oken a tlacitek FoE Cechovnich bitev ---

    def is_parchment(self, sx: int, sy: int) -> bool:
        r, g, b = self.get_rgb(sx, sy)
        return r >= 190 and g >= 165 and b >= 118 and (r - b) >= 22 and (r - g) >= 8

    def is_crimson_header(self, sx: int, sy: int) -> bool:
        r, g, b = self.get_rgb(sx, sy)
        return 58 <= r <= 162 and 14 <= g <= 68 and 6 <= b <= 58 and (r - g) >= 32 and (r - b) >= 38

    def is_cyan_close_btn(self, sx: int, sy: int) -> bool:
        r, g, b = self.get_rgb(sx, sy)
        return 45 <= r <= 205 and 58 <= g <= 245 and 82 <= b <= 255 and (b - r) >= 18 and (b - g) >= 8 and (g - r) >= 5

    def is_grey_action_btn(self, sx: int, sy: int) -> bool:
        r, g, b = self.get_rgb(sx, sy)
        return 72 <= r <= 168 and 70 <= g <= 165 and 65 <= b <= 160 and abs(r - g) <= 14 and abs(r - b) <= 22

    def is_orange_modal_btn(self, sx: int, sy: int) -> bool:
        r, g, b = self.get_rgb(sx, sy)
        return 115 <= r <= 245 and 55 <= g <= 185 and 12 <= b <= 92 and (r - b) >= 85 and (r - g) >= 38 and (g - b) >= 20

    def is_green_modal_btn(self, sx: int, sy: int) -> bool:
        r, g, b = self.get_rgb(sx, sy)
        return 80 <= g <= 245 and r <= 180 and b <= 105 and (g - b) >= 45 and (g - r) >= 20

    def is_red_modal_btn(self, sx: int, sy: int) -> bool:
        r, g, b = self.get_rgb(sx, sy)
        return 100 <= r <= 220 and 15 <= g <= 75 and 8 <= b <= 58 and (r - g) >= 60 and (r - b) >= 68 and (g - b) <= 28

    def is_provincni_budovy_open(self) -> bool:
        """Detekuje okno Provincni budovy a ulozi skutecny svisly stred vinoveho zahlavi."""
        hdr_ys: list[int] = []
        for sy in range(295, 412, 3):
            if self.is_crimson_header(620, sy) and self.is_crimson_header(1280, sy):
                if abs(self.get_rgb(620, sy)[0] - self.get_rgb(1280, sy)[0]) <= 22:
                    hdr_ys.append(sy)
                    continue
            if len(hdr_ys) >= 2 and (sy - hdr_ys[-1]) >= 9:
                break
        if not hdr_ys:
            return False

        mid_hdr_y = int(round(sum(hdr_ys) / len(hdr_ys)))
        # Vyloucime sirsi Centrum zprav / otevrene vlakno (ma vinove zahlavi na X=1335..1355 a [X] na X~1385, zatimco Provincni budovy maji na 1325..1355 [?]/[X])
        if self.is_crimson_header(585, mid_hdr_y) and self.is_crimson_header(1335, mid_hdr_y) and self.is_crimson_header(1355, mid_hdr_y):
            return False

        p_start = max(555, mid_hdr_y + 220)
        p_end = min(755, mid_hdr_y + 395)
        for py in range(p_start, p_end, 5):
            if (
                (self.is_parchment(585, py) or self.is_parchment(612, py))
                and self.is_parchment(960, py)
                and self.is_parchment(1265, py)
            ):
                grn_ok = any(
                    self.is_green_modal_btn(928, gy) and self.is_green_modal_btn(992, gy)
                    for gy in range(735, 865, 4)
                )
                if grn_ok:
                    return False
                self.budovy_hdr_y = mid_hdr_y
                return True
        return False

    def find_provincni_budovy_ok_btn(self) -> tuple[int, int]:
        """Najde spodni stredove oranzove tlacitko 'OK' (X=960, Y~841) okna Provincni budovy."""
        if not self.is_provincni_budovy_open():
            return (0, 0)
        hdr_y = self.budovy_hdr_y or 335
        y_min = max(725, hdr_y + 380)
        y_max = min(CAP_Y + CAP_H - 4, hdr_y + 540)
        ys_hit: list[int] = []
        for sy in range(y_min, y_max, 2):
            if (
                self.is_orange_modal_btn(925, sy)
                and self.is_orange_modal_btn(995, sy)
                and not self.is_orange_modal_btn(835, sy)
                and not self.is_orange_modal_btn(1085, sy)
            ):
                ys_hit.append(sy)
        if len(ys_hit) >= 3:
            return (960, int(round(sum(ys_hit) / len(ys_hit))))
        return (0, 0)

    def find_lower_green_ok_btn(self) -> tuple[int, int]:
        """Detekuje spodni zelene tlacitko 'OK' (napoveda 'Budovy provincii bitvy' i 1kolovy Vysledek bitvy)."""
        if self.is_battle_wave2_open():
            return (0, 0)
        has_hdr = any(
            self.is_crimson_header(760, hy) and self.is_crimson_header(1160, hy)
            for hy in range(268, 415, 4)
        )
        if not has_hdr:
            return (0, 0)
        ys_hit: list[int] = []
        for sy in range(735, 865, 3):
            if (
                self.is_green_modal_btn(925, sy)
                and self.is_green_modal_btn(995, sy)
                and not self.is_green_modal_btn(830, sy)
                and not self.is_green_modal_btn(1090, sy)
                and not self.is_orange_modal_btn(830, sy)
                and not self.is_red_modal_btn(1100, sy)
            ):
                ys_hit.append(sy)
        if len(ys_hit) >= 2:
            return (960, int(round(sum(ys_hit) / len(ys_hit))))
        return (0, 0)

    def is_army_management_open(self) -> bool:
        """Detekuje okno Sprava armady (tmave drevo bez pergamenu, vinova lista + 3 spodni tlacitka / modry krizek)."""
        if self.is_provincni_budovy_open() or self.is_parchment(960, 520) or self.is_parchment(960, 690):
            return False

        hdr_ys: list[int] = []
        for sy in range(262, 365, 3):
            if self.is_crimson_header(655, sy) and self.is_crimson_header(765, sy):
                if abs(self.get_rgb(655, sy)[0] - self.get_rgb(765, sy)[0]) <= 22:
                    if hdr_ys or not self.is_crimson_header(700, sy - 28):
                        hdr_ys.append(sy)
                        continue
            if len(hdr_ys) >= 2 and (sy - hdr_ys[-1]) >= 9:
                break
        if not hdr_ys:
            return False

        hdr_y = int(round(sum(hdr_ys) / len(hdr_ys)))
        self.army_hdr_y = hdr_y

        btn_rows = 0
        for sy in range(796, 845, 4):
            left_ok = (
                (self.is_orange_modal_btn(755, sy) and self.is_orange_modal_btn(850, sy))
                or (self.is_green_modal_btn(755, sy) and self.is_green_modal_btn(850, sy))
                or (self.is_grey_action_btn(755, sy) and self.is_grey_action_btn(850, sy))
            )
            right_ok = (
                (self.is_orange_modal_btn(1080, sy) and self.is_orange_modal_btn(1195, sy))
                or (self.is_grey_action_btn(1080, sy) and self.is_grey_action_btn(1195, sy))
            )
            mid_ok = (
                self.is_orange_modal_btn(908, sy)
                or self.is_orange_modal_btn(1035, sy)
                or self.is_grey_action_btn(908, sy)
                or self.is_grey_action_btn(1035, sy)
            )
            if left_ok and right_ok and mid_ok:
                btn_rows += 1
                if btn_rows >= 2:
                    return True

        cyan_xs = [sx for sx in range(1255, 1364, 3) if self.is_cyan_close_btn(sx, hdr_y)]
        if 3 <= len(cyan_xs) <= 18 and not self.is_cyan_close_btn(cyan_xs[0], hdr_y - 26):
            return True
        return False

    def find_top_right_close_btn(self) -> tuple[int, int]:
        """Vrati presne (x, y) praveho zaviraciho krizku [X] (X~1344) — vynecha sousedni otaznik [?] vlevo."""
        is_bud = self.is_provincni_budovy_open()
        is_arm = False if is_bud else self.is_army_management_open()
        if not is_bud and not is_arm:
            return (0, 0)

        base_y = self.budovy_hdr_y if is_bud else self.army_hdr_y
        x_min, x_max = (1295, 1360) if is_bud else (1255, 1358)
        y_min = max(255, base_y - 9)
        y_max = min(425, base_y + 10)

        col_ys: dict[int, list[int]] = {}
        for sx in range(x_min, x_max):
            ys_col = [sy for sy in range(y_min, y_max, 2) if self.is_cyan_close_btn(sx, sy)]
            if len(ys_col) >= 2:
                col_ys[sx] = ys_col

        if col_ys:
            clusters: list[list[int]] = []
            for sx in sorted(col_ys.keys()):
                if not clusters or (sx - clusters[-1][-1]) >= 4:
                    clusters.append([sx])
                else:
                    clusters[-1].append(sx)

            right_cluster = clusters[-1]
            pts_x: list[int] = []
            pts_y: list[int] = []
            for sx in right_cluster:
                for sy in col_ys[sx]:
                    pts_x.append(sx)
                    pts_y.append(sy)
            if len(pts_x) >= 6:
                cx = int(round(sum(pts_x) / len(pts_x)))
                cy = int(round(sum(pts_y) / len(pts_y)))
                if (not is_bud or 1336 <= cx <= 1351) and abs(cy - base_y) <= 10:
                    return (cx, cy)

        return (1344, base_y) if is_bud else (1292, base_y)

    def count_occupied_camp_slots(self) -> int:
        hdr_y = self.budovy_hdr_y or 335
        y_top = max(295, hdr_y + 25)
        y_bot = min(458, hdr_y + 74)
        count = 0
        last_hit_x = -999
        for sx in range(680, 1335, 3):
            if (sx - last_hit_x) >= 180:
                col_hits = 0
                for sy in range(y_top, y_bot, 3):
                    r, g, b = self.get_rgb(sx, sy)
                    if r >= 120 and g <= 58 and b <= 58 and (r - g) >= 70 and (r - b) >= 70:
                        col_hits += 1
                if col_hits >= 2:
                    count += 1
                    last_hit_x = sx
        return count

    def list_budovy_postavit_buttons(self) -> list[tuple[int, int]]:
        """Vrati serazeny seznam [(cy, stav), ...] vsech viditelnych tlacitek 'Postavit' (1 = oranzove, -1 = sede)."""
        if not self.is_provincni_budovy_open():
            return []
        hdr_y = self.budovy_hdr_y or 335
        y_start = max(515, hdr_y + 180)
        y_end = min(CAP_Y + CAP_H - 6, hdr_y + 515)

        row_kinds: list[tuple[int, int]] = []
        for sy in range(y_start, y_end, 2):
            ora_hits = 0
            gry_hits = 0
            for sx in (1232, 1268, 1308):
                r, g, b = self.get_rgb(sx, sy)
                if 122 <= r <= 235 and 62 <= g <= 175 and 8 <= b <= 86 and (r - b) >= 68 and (r - g) >= 28:
                    ora_hits += 1
                elif 84 <= r <= 175 and 80 <= g <= 170 and 70 <= b <= 160 and abs(r - g) <= 14 and 2 <= (r - b) <= 28:
                    gry_hits += 1
            if ora_hits >= 2:
                row_kinds.append((sy, 1))
            elif gry_hits >= 2:
                row_kinds.append((sy, -1))

        clusters: list[list[tuple[int, int]]] = []
        for sy, kind in row_kinds:
            if not clusters or (sy - clusters[-1][-1][0]) > 24:
                clusters.append([(sy, kind)])
            else:
                clusters[-1].append((sy, kind))

        out: list[tuple[int, int]] = []
        for cl in clusters:
            if len(cl) >= 4:
                cy = int(round(sum(item[0] for item in cl) / len(cl)))
                o_cnt = sum(1 for item in cl if item[1] == 1)
                g_cnt = sum(1 for item in cl if item[1] == -1)
                out.append((cy, 1 if o_cnt >= max(2, g_cnt) else -1))
        return out

    def find_polni_tabor_postavit(self) -> int:
        """Najde 2. tlacitko 'Postavit' shora (Polni tabor -40 %, X~1268, Y~691)."""
        valid_btns = self.list_budovy_postavit_buttons()
        if not valid_btns:
            return 0
        hdr_y = self.budovy_hdr_y or 335

        if len(valid_btns) >= 2 and 70 <= (valid_btns[1][0] - valid_btns[0][0]) <= 138:
            cy, st = valid_btns[1]
            self.postavit_click_x, self.postavit_click_y = 1268, cy
            return st

        for cy, st in valid_btns:
            rel_y = cy - hdr_y
            if 315 <= rel_y <= 418:
                self.postavit_click_x, self.postavit_click_y = 1268, cy
                return st

        return 0

    def get_budovy_scrollbar_metrics(self) -> dict[str, int | float] | None:
        """Vrati presnou geometrii posuvniku okna Provincni budovy a pomer polohy jezdce ratio in [0.0, 1.0]."""
        hdr_y = self.budovy_hdr_y or 335
        y0 = hdr_y + 165
        y1 = min(CAP_Y + CAP_H - 5, hdr_y + 505)
        valid_cols: list[dict[str, int | float]] = []
        for sx in range(1334, 1372):
            navy_ys: list[int] = []
            runs: list[list[int]] = []
            for sy in range(y0, y1):
                r, g, b = self.get_rgb(sx, sy)
                if r <= 80 and g <= 90 and b >= 50 and (b - r) >= 18:
                    navy_ys.append(sy)
                elif (r + g + b) >= 300 and b >= r - 6 and abs(r - g) <= 30:
                    if runs and (sy - runs[-1][1]) <= 4:
                        runs[-1][1] = sy
                    else:
                        runs.append([sy, sy])
            if len(navy_ys) < 150:
                continue
            thumbs = [rn for rn in runs if 18 <= (rn[1] - rn[0]) <= 70]
            if len(thumbs) != 1:
                continue
            track_top, track_bot = navy_ys[0], navy_ys[-1]
            th_top, th_bot = thumbs[0][0], thumbs[0][1]
            th_h = max(18, th_bot - th_top)
            inner_top = track_top + 13
            max_th_top = max(inner_top + 1, track_bot - 18 - th_h)
            travel = max(1, max_th_top - inner_top)
            ratio = max(0.0, min(1.0, (th_top - inner_top) / float(travel)))
            valid_cols.append(
                {
                    "sx": sx,
                    "trackTop": track_top,
                    "trackBot": track_bot,
                    "thumbTop": th_top,
                    "thumbBot": th_bot,
                    "thumbMid": int(round((th_top + th_bot) / 2.0)),
                    "thumbH": th_h,
                    "innerTop": inner_top,
                    "maxThumbTop": max_th_top,
                    "travel": travel,
                    "gap": th_top - track_top,
                    "ratio": ratio,
                }
            )
        if not valid_cols:
            return None
        mid = dict(valid_cols[len(valid_cols) // 2])
        mid["sx"] = int(round((int(valid_cols[0]["sx"]) + int(valid_cols[-1]["sx"])) / 2.0))
        return mid

    def budovy_list_scroll_state(self) -> int:
        """Poloha jezdce posuvniku seznamu Provincnich budov: 1 = nahore, -1 = posunuto dolu, 0 = posuvnik nenalezen."""
        sb = self.get_budovy_scrollbar_metrics()
        if sb is None:
            return 0
        return 1 if int(sb["gap"]) <= 26 else -1

    def has_wide_modal_parchment(self, sy: int) -> bool:
        if self.is_parchment(600, sy - 35):
            return False
        py85 = sy - 85
        if self.is_parchment(785, py85) and self.is_parchment(960, py85) and self.is_parchment(1135, py85):
            return True
        py38, py82 = sy - 38, sy - 82
        return (
            self.is_parchment(795, py38)
            and self.is_parchment(960, py38)
            and self.is_parchment(1125, py38)
            and (self.is_parchment(1045, py82) or self.is_parchment(1120, py82))
        )

    def find_modal_popup(self) -> int:
        """Rozpozna 1=Chyba OK (960), 2=Stopka Zrusit (853), 3=Vzdat se (1075) mimo bily text."""
        self.modal_kind, self.modal_click_x, self.modal_click_y = 0, 0, 0
        if self.is_provincni_budovy_open() or self.is_parchment(960, 350) or self.is_parchment(960, 780):
            return 0

        k1_sum, k1_cnt = 0, 0
        k2_sum, k2_cnt = 0, 0
        k3_sum, k3_cnt = 0, 0
        for sy in range(610, 734, 3):
            if not self.has_wide_modal_parchment(sy):
                continue
            left_ora = self.is_orange_modal_btn(780, sy) and self.is_orange_modal_btn(925, sy)
            if left_ora:
                if self.is_green_modal_btn(995, sy) and self.is_green_modal_btn(1150, sy):
                    k2_sum += sy
                    k2_cnt += 1
                    continue
                if self.is_red_modal_btn(995, sy) and self.is_red_modal_btn(1150, sy):
                    k3_sum += sy
                    k3_cnt += 1
                    continue
            if not left_ora and not self.is_orange_modal_btn(780, sy) and self.is_orange_modal_btn(898, sy) and self.is_orange_modal_btn(1022, sy):
                if abs(self.get_rgb(898, sy)[0] - self.get_rgb(1022, sy)[0]) <= 22:
                    k1_sum += sy
                    k1_cnt += 1

        if k2_cnt >= 2:
            self.modal_kind, self.modal_click_x, self.modal_click_y = 2, 853, int(round(k2_sum / k2_cnt))
            return 2
        if k3_cnt >= 2:
            self.modal_kind, self.modal_click_x, self.modal_click_y = 3, 1075, int(round(k3_sum / k3_cnt))
            return 3
        if k1_cnt >= 2:
            self.modal_kind, self.modal_click_x, self.modal_click_y = 1, 960, int(round(k1_sum / k1_cnt))
            return 1
        return 0

    def is_battle_result_ok_open(self) -> bool:
        hits = 0
        for sx in (900, 935, 985, 1020):
            r, g, b = self.get_rgb(sx, 824)
            if g >= 145 and r <= 160 and b <= 75 and (g - b) >= 80 and (g - r) >= 25:
                hits += 1
        return hits >= 3

    def is_battle_wave2_open(self) -> bool:
        """Detekuje mezikolove okno 'Vysledek bitvy' pred 2. vlnou (Zelene | Oranzove | Cervene Ustoupit)."""
        hdr_ok = any(
            self.is_crimson_header(745, hy) and self.is_crimson_header(1175, hy)
            for hy in range(274, 309, 4)
        )
        if not hdr_ok:
            return False
        row_hits, y_sum = 0, 0
        for sy in range(810, 833, 3):
            g_ok = sum(self.is_green_modal_btn(sx, sy) for sx in (708, 736, 825, 848)) >= 2
            o_ok = sum(self.is_orange_modal_btn(sx, sy) for sx in (888, 916, 1008, 1032)) >= 2
            r_ok = sum(self.is_red_modal_btn(sx, sy) for sx in (1072, 1098, 1188, 1214)) >= 2
            if g_ok and o_ok and r_ok:
                row_hits += 1
                y_sum += sy
        if row_hits >= 2:
            self.wave2_retreat_x = 1143
            self.wave2_retreat_y = int(round(y_sum / row_hits))
            return True
        return False

    def is_province_parchment_open(self) -> bool:
        if self.is_provincni_budovy_open() or self.is_army_management_open() or self.is_parchment(600, 625):
            return False
        if (
            self.find_modal_popup() > 0
            or self.is_battle_result_ok_open()
            or self.is_battle_wave2_open()
            or self.find_lower_green_ok_btn()[0] > 0
        ):
            return False
        upper_hits, lower_hits = 0, 0
        for sx in (840, 900, 960, 1020, 1080):
            if self.is_parchment(sx, 510) or self.is_parchment(sx, 570):
                upper_hits += 1
            if self.is_parchment(sx, 690) or self.is_parchment(sx, 720):
                lower_hits += 1
        return upper_hits >= 3 and lower_hits >= 3

    def find_province_signal_checkboxes(self) -> dict[str, tuple[int, int] | bool | int] | None:
        """Najde dvojici zaskrtavacich ctverecku [terc 🎯] a [stopka 🖐️] v horni liste okna Provincie a jejich stav."""
        if (
            self.is_provincni_budovy_open()
            or self.is_army_management_open()
            or self.find_modal_popup() > 0
            or self.is_battle_result_ok_open()
            or self.is_battle_wave2_open()
            or self.find_lower_green_ok_btn()[0] > 0
        ):
            return None

        hdr_ys: list[int] = []
        for sy in range(226, 480, 2):
            r1, g1, b1 = self.get_rgb(835, sy)
            r2, g2, b2 = self.get_rgb(1085, sy)
            r_out, g_out, _ = self.get_rgb(680, sy)
            c1 = 48 <= r1 <= 168 and 10 <= g1 <= 70 and (r1 - g1) >= 28 and (r1 - b1) >= 32
            c2 = 48 <= r2 <= 168 and 10 <= g2 <= 70 and (r2 - g2) >= 28 and (r2 - b2) >= 32
            c_out = 58 <= r_out <= 168 and (r_out - g_out) >= 30
            if c1 and c2 and not c_out:
                hdr_ys.append(sy)
            elif len(hdr_ys) >= 3 and (sy - hdr_ys[-1]) >= 8:
                break

        if hdr_ys:
            hdr_y = int(round(sum(hdr_ys) / len(hdr_ys)))
            y_min = max(228, hdr_y + 88)
            y_max = min(595, hdr_y + 150)
        elif self.is_province_parchment_open():
            hdr_y = 0
            y_min, y_max = 228, 470
        else:
            return None

        def _is_cb_bg(r: int, g: int, b: int) -> bool:
            return (
                88 <= r <= 248
                and 90 <= g <= 252
                and 94 <= b <= 255
                and b >= (r - 5)
                and abs(r - g) <= 20
                and (b - r) <= 36
            )

        cands: list[tuple[int, int, float, int]] = []
        for y0 in range(y_min, y_max):
            for x0 in range(930, 1135):
                if not (
                    _is_cb_bg(*self.get_rgb(x0 + 2, y0 + 1))
                    and _is_cb_bg(*self.get_rgb(x0 + 12, y0 + 1))
                    and _is_cb_bg(*self.get_rgb(x0 + 2, y0 + 15))
                    and _is_cb_bg(*self.get_rgb(x0 + 12, y0 + 15))
                ):
                    continue
                bg_rs: list[int] = []
                ok_rows = True
                for ry in (y0, y0 + 1, y0 + 15, y0 + 16):
                    hits = 0
                    for rx in range(x0 + 2, x0 + 13, 2):
                        pr, pg, pb = self.get_rgb(rx, ry)
                        if _is_cb_bg(pr, pg, pb):
                            hits += 1
                            bg_rs.append(pr)
                    if hits < 5:
                        ok_rows = False
                        break
                if not ok_rows or not bg_rs:
                    continue
                bg_r = sum(bg_rs) / float(len(bg_rs))
                border_thr = min(92.0, bg_r - 55.0)
                bot_dark = sum(
                    1
                    for rx in range(x0 + 2, x0 + 13)
                    if min(self.get_rgb(rx, y0 + 17)[0], self.get_rgb(rx, y0 + 18)[0]) <= border_thr
                )
                if bot_dark < 8:
                    continue
                rgt_dark = sum(
                    1
                    for ry in range(y0 + 2, y0 + 15)
                    if min(self.get_rgb(x0 + 15, ry)[0], self.get_rgb(x0 + 16, ry)[0]) <= border_thr
                )
                if rgt_dark < 8:
                    continue
                mark_thr = min(102.0, bg_r - 52.0)
                dark_in = 0
                for ry in range(y0 + 3, y0 + 14):
                    for rx in range(x0 + 2, x0 + 13):
                        if self.get_rgb(rx, ry)[0] <= mark_thr:
                            dark_in += 1
                cands.append((x0, y0, bg_r, dark_in))

        if not cands:
            return None

        clusters: list[tuple[int, int, list[tuple[int, int, float, int]]]] = []
        for x0, y0, bg_r, dark_in in cands:
            merged = False
            for cx0, cy0, pts in clusters:
                if abs(x0 - cx0) <= 6 and abs(y0 - cy0) <= 6:
                    pts.append((x0, y0, bg_r, dark_in))
                    merged = True
                    break
            if not merged:
                clusters.append((x0, y0, [(x0, y0, bg_r, dark_in)]))

        norm_boxes: list[tuple[int, int, int]] = []
        for _, _, pts in clusters:
            ax = int(round(sum(p[0] for p in pts) / len(pts)))
            ay = int(round(sum(p[1] for p in pts) / len(pts)))
            ad = int(round(sum(p[3] for p in pts) / len(pts)))
            norm_boxes.append((ax, ay, ad))
        norm_boxes.sort(key=lambda t: t[0])

        for i in range(len(norm_boxes)):
            for j in range(i + 1, len(norm_boxes)):
                lx, ly, ld = norm_boxes[i]
                rx, ry, rd = norm_boxes[j]
                if abs(ry - ly) <= 3 and 56 <= (rx - lx) <= 74 and 930 <= lx <= 1068:
                    return {
                        "hdrY": hdr_y,
                        "targetXY": (lx + 7, ly + 8),
                        "targetChecked": ld >= 10,
                        "ignoreXY": (rx + 7, ry + 8),
                        "ignoreChecked": rd >= 10,
                    }
        return None

    def find_own_budova_btn_y(self) -> int:
        """Plati pro cerveny (Utok) i modry (Branit) vlastni sektor: stred je sedy a Budova vpravo oranzova."""
        if not self.is_province_parchment_open():
            return 0
        sum_y, cnt = 0, 0
        for sy in range(720, 863, 4):
            mr1, _, mb1 = self.get_rgb(932, sy)
            mr2, _, mb2 = self.get_rgb(988, sy)
            if not (65 <= mr1 <= 138 and abs(mr1 - mb1) <= 18 and 65 <= mr2 <= 138 and abs(mr2 - mb2) <= 18):
                continue
            r1, g1, b1 = self.get_rgb(1028, sy)
            r2, g2, b2 = self.get_rgb(1090, sy)
            ok1 = 120 <= r1 <= 220 and 50 <= g1 <= 150 and b1 <= 55 and (r1 - b1) >= 85 and (r1 - g1) >= 35
            ok2 = 120 <= r2 <= 220 and 50 <= g2 <= 150 and b2 <= 55 and (r2 - b2) >= 85 and (r2 - g2) >= 35
            if ok1 and ok2:
                sum_y += sy
                cnt += 1
        return (int(round(sum_y / cnt)) - 12) if cnt >= 2 else 0

    def is_middle_attack_btn_enabled(self) -> bool:
        hits = 0
        for sy in range(792, 849, 4):
            r1, g1, b1 = self.get_rgb(932, sy)
            r2, g2, b2 = self.get_rgb(988, sy)
            ok1 = 120 <= r1 <= 230 and 50 <= g1 <= 155 and b1 <= 62 and (r1 - b1) >= 85 and (r1 - g1) >= 35
            ok2 = 120 <= r2 <= 230 and 50 <= g2 <= 155 and b2 <= 62 and (r2 - b2) >= 85 and (r2 - g2) >= 35
            if ok1 and ok2:
                hits += 1
                if hits >= 2:
                    return True
        return False

    def find_promo_offer_close_btn(self) -> tuple[int, int]:
        """Najde zaviraci krizek [X] (napr. 1224, 317) vyskakovaci Specialni nabidky FoE ve meste i v CB (nikdy neklika DO OBCHODU)."""
        if (
            self.is_provincni_budovy_open()
            or self.is_army_management_open()
            or self.is_battle_result_ok_open()
            or self.is_battle_wave2_open()
            or self.find_modal_popup() > 0
            or self.find_lower_green_ok_btn()[0] > 0
        ):
            return (0, 0)
        # Vyloucime pergamenova okna (Provincie, Vyber si zkousku bitvy apod.)
        parch_hits = sum(
            self.is_parchment(sx, sy)
            for sy in (470, 560, 650)
            for sx in (820, 960, 1100)
        )
        if parch_hits >= 3:
            return (0, 0)

        # Overime pritomnost tmave fialoveho/modreho/vinoveho tela promo praporu ve stredu obrazovky
        banner_body_hits = 0
        for sy in range(435, 675, 30):
            for sx in (760, 840, 1080, 1160):
                r, g, b = self.get_rgb(sx, sy)
                is_purple_body = 24 <= r <= 86 and 14 <= g <= 58 and 44 <= b <= 116 and (b - g) >= 16 and b >= (r + 4)
                is_crimson_body = 60 <= r <= 158 and 14 <= g <= 58 and 24 <= b <= 76 and (r - g) >= 34
                if is_purple_body or is_crimson_body:
                    banner_body_hits += 1
        if banner_body_hits < 12:
            return (0, 0)

        # Hledame kompaktni modrosedy ctverec krizku [X] (sirka/vyska ~12..28 px) v pravem hornim rohu praporu
        cyan_cols: dict[int, list[int]] = {}
        for sx in range(1140, 1380, 2):
            ys = [sy for sy in range(245, 395, 2) if self.is_cyan_close_btn(sx, sy)]
            if len(ys) >= 3:
                cyan_cols[sx] = ys
        if not cyan_cols:
            return (0, 0)

        clusters: list[list[int]] = []
        for sx in sorted(cyan_cols.keys()):
            if not clusters or (sx - clusters[-1][-1]) > 4:
                clusters.append([sx])
            else:
                clusters[-1].append(sx)

        for cl in reversed(clusters):
            all_x: list[int] = []
            all_y: list[int] = []
            for sx in cl:
                ys = cyan_cols[sx]
                y_runs: list[list[int]] = []
                for yv in ys:
                    if not y_runs or (yv - y_runs[-1][-1]) > 4:
                        y_runs.append([yv])
                    else:
                        y_runs[-1].append(yv)
                best_run = max(y_runs, key=len)
                if len(best_run) >= 3:
                    for yv in best_run:
                        all_x.append(sx)
                        all_y.append(yv)
            if len(all_x) < 12:
                continue
            w_box = max(all_x) - min(all_x)
            h_box = max(all_y) - min(all_y)
            if not (8 <= w_box <= 32 and 8 <= h_box <= 32):
                continue
            cx = int(round(sum(all_x) / len(all_x)))
            cy = int(round(sum(all_y) / len(all_y)))
            glyph_hits = 0
            for gy in range(cy - 6, cy + 7):
                for gx in range(cx - 6, cx + 7):
                    gr, gg, gb = self.get_rgb(gx, gy)
                    if gr >= 148 and gg >= 158 and gb >= 178 and (gb - gr) >= 10:
                        glyph_hits += 1
            if glyph_hits >= 4:
                return (cx, cy)
        return (0, 0)

    def find_message_center_dialog(self) -> dict[str, object] | None:
        """Rozpozna otevrene Centrum zprav (prehled vlaken i otevrene vlakno) a vrati souradnice ukotvene na [X]."""
        if (
            self.is_provincni_budovy_open()
            or self.is_army_management_open()
            or self.is_battle_result_ok_open()
            or self.is_battle_wave2_open()
        ):
            return None

        # Siroka tmave vinova hlavicka Centra zprav (~855 px pres X=585..1360, Y~325..395; Provincni budovy maji na X=1325..1355 tlacitka [?]/[X])
        hdr_ys: list[int] = []
        for sy in range(320, 402, 2):
            if not (self.is_crimson_header(585, sy) and self.is_crimson_header(1335, sy) and self.is_crimson_header(1355, sy)):
                continue
            maroon_hits = 0
            for sx in range(568, 1346, 48):
                r, g, b = self.get_rgb(sx, sy)
                if 58 <= r <= 152 and 14 <= g <= 62 and b <= 48 and (r - g) >= 34 and (r - b) >= 38:
                    maroon_hits += 1
            if maroon_hits >= 13:
                hdr_ys.append(sy)
        if len(hdr_ys) < 3:
            return None
        hdr_y = int(round(sum(hdr_ys) / len(hdr_ys)))

        # Modrosedy zaviraci krizek [X] vpravo nahore (okolo X=1387, Y=354)
        bx_list: list[int] = []
        by_list: list[int] = []
        for sy in range(max(230, hdr_y - 16), min(895, hdr_y + 18)):
            for sx in range(1366, 1399):
                r, g, b = self.get_rgb(sx, sy)
                if (b - r) >= 14 and b >= 68 and g >= 52:
                    bx_list.append(sx)
                    by_list.append(sy)
        if len(bx_list) >= 6:
            close_x = int(round(sum(bx_list) / len(bx_list)))
            close_y = int(round(sum(by_list) / len(by_list)))
        else:
            close_x, close_y = 1387, hdr_y

        # Rozliseni otevreneho vlakna ('Napis zpravu' + 'Poslat') vs prehledu Centra zprav
        in_y = min(900, close_y + 458)
        input_box_hits = 0
        for sx in range(max(555, close_x - 730), min(1390, close_x - 250), 60):
            r, g, b = self.get_rgb(sx, in_y)
            if 150 <= r <= 228 and 135 <= g <= 215 and 135 <= b <= 220 and abs(g - b) <= 20 and (r - b) <= 28:
                input_box_hits += 1

        if input_box_hits >= 6:
            send_x = min(1390, close_x - 69)
            send_y = min(902, close_y + 462)
            send_warm = 0
            for dx in (-26, 0, 24):
                sr, sg, sb = self.get_rgb(max(530, min(1395, send_x + dx)), max(230, send_y - 4))
                if sr >= 115 and (sr - sb) >= 34 and sr > sg:
                    send_warm += 1
            return {
                "mode": "thread",
                "hdrY": hdr_y,
                "closeXY": (close_x, close_y),
                "backXY": (max(545, close_x - 824), close_y),
                "inputXY": (max(580, close_x - 500), in_y),
                "sendXY": (send_x, send_y),
                "sendEnabled": send_warm >= 2,
            }

        # Overime pergamenove radky prehledu Centra zprav
        parch_rows = 0
        for py in (close_y + 155, close_y + 245, close_y + 335):
            if 235 <= py <= 895:
                for px in (close_x - 560, close_x - 390, close_x - 210):
                    pr, pg, pb = self.get_rgb(max(530, px), py)
                    if pr >= 175 and pg >= 148 and pb >= 105 and (pr - pb) >= 32:
                        parch_rows += 1
        if parch_rows < 5:
            return None

        cech_check_x = max(555, close_x - 814)
        cech_check_y = min(895, close_y + 63)
        cr, cg, cb = self.get_rgb(cech_check_x, cech_check_y)
        cech_active = cr >= 165 and cg >= 140 and (cr - cb) >= 32

        pag_y = min(898, close_y + 452)
        first_x = max(540, close_x - 451)
        next_x = max(540, close_x - 294)

        def _is_blue_pag_btn(cx_btn: int, cy_btn: int) -> bool:
            blue_pts = 0
            for dy in (-4, 0, 4):
                for dx in (-5, 0, 5):
                    br, bg, bb = self.get_rgb(cx_btn + dx, cy_btn + dy)
                    if bb >= 82 and (bb - br) >= 14 and bg >= 65:
                        blue_pts += 1
            return blue_pts >= 2

        rows = [(max(620, close_x - 414), min(895, close_y + 105 + idx * 68)) for idx in range(5)]

        def _is_thread_bubble_row(ry_c: int) -> bool:
            top_cream = 0
            for dx_b in (-692, -682, -672):
                tr, tg, tb = self.get_rgb(max(525, close_x + dx_b), max(230, ry_c - 12))
                if tr >= 190 and tg >= 172 and tb >= 140 and 10 <= (tr - tb) <= 72:
                    top_cream += 1
            er, eg, eb = self.get_rgb(max(525, close_x - 702), ry_c)
            edge_brown = 80 <= er <= 165 and 54 <= eg <= 126 and 28 <= eb <= 90 and (er - eb) >= 28
            wr, wg, wb = self.get_rgb(max(525, close_x - 692), ry_c)
            wall_cream = wr >= 195 and wg >= 180 and wb >= 150 and 10 <= (wr - wb) <= 72
            return top_cream >= 2 and edge_brown and wall_cream

        bubble_rows = [_is_thread_bubble_row(ry) for (_, ry) in rows]
        if bubble_rows[0]:
            first_thread_row = 0
        elif not bubble_rows[0] and bubble_rows[1]:
            first_thread_row = 1
        else:
            first_thread_row = -1

        return {
            "mode": "overview",
            "hdrY": hdr_y,
            "closeXY": (close_x, close_y),
            "cechTabXY": (max(560, close_x - 785), min(895, close_y + 72)),
            "socialTabXY": (max(560, close_x - 785), min(895, close_y + 148)),
            "cechTabActive": cech_active,
            "rowXYs": rows,
            "bubbleRows": bubble_rows,
            "firstThreadRow": first_thread_row,
            "firstPageXY": (first_x, pag_y),
            "firstPageActive": _is_blue_pag_btn(first_x, pag_y),
            "nextPageXY": (next_x, pag_y),
            "nextPageActive": _is_blue_pag_btn(next_x, pag_y),
        }

    def is_center_dialog_open(self) -> bool:
        """Detekuje Provincie, Spravu armady, Provincni budovy, Centrum zprav, Vysledek bitvy, Specialni nabidky i hlasky."""
        if (
            self.is_provincni_budovy_open()
            or self.is_army_management_open()
            or self.find_modal_popup() > 0
            or self.is_battle_result_ok_open()
            or self.is_battle_wave2_open()
            or self.find_lower_green_ok_btn()[0] > 0
            or self.find_promo_offer_close_btn()[0] > 0
            or self.find_message_center_dialog() is not None
        ):
            return True
        hits = 0
        for sy in (410, 520, 660, 720):
            for sx in (830, 895, 960, 1025, 1090):
                if self.is_parchment(sx, sy):
                    hits += 1
                    if hits >= 4:
                        return True
        return False
