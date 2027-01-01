# STAVITEL_WIN_APP: PmCbDispecer
"""Moderni Windows 11 Fluent PyQt6 okno, prepinac svetu A-H, CB, KI, udrzba Chrome a System Tray."""

from __future__ import annotations

import ctypes
import sys
import threading
import time
import webbrowser
from typing import Any

from PyQt6.QtCore import Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QAction, QClipboard, QFont, QGuiApplication, QIcon
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QComboBox, QFrame, QGridLayout, QHBoxLayout, QInputDialog,
    QLabel, QLineEdit, QMainWindow, QMenu, QMessageBox, QPlainTextEdit, QPushButton,
    QScrollArea, QSpinBox, QSystemTrayIcon, QVBoxLayout, QWidget,
)

from src.app_updater import (
    check_latest_release,
    download_update_installer,
    get_current_version_info,
    launch_silent_update_and_relaunch,
    sync_windows_autostart,
)
from src.forge_hammer_sync import sync_forge_hammer_modules
from src.worlds_meta import FOE_WORLDS, get_world_spec

IS_WIN = sys.platform == "win32"
WATCHDOG_INTERVALS: tuple[tuple[int, str], ...] = (
    (0, "Vyp"),
    (45, "45m"),
    (60, "60m"),
    (90, "90m"),
    (120, "120m"),
)


def _fmt_wd_countdown(sec: int) -> str:
    if sec <= 0:
        return "čeká na klid"
    mins, rem_s = divmod(int(sec), 60)
    return f"{mins}m {rem_s:02d}s" if mins >= 1 else f"{rem_s}s"


def detect_windows_dark_mode() -> bool:
    try:
        hints = QGuiApplication.styleHints()
        if hints is not None and hasattr(hints, "colorScheme"):
            scheme = hints.colorScheme()
            if scheme == Qt.ColorScheme.Dark:
                return True
            if scheme == Qt.ColorScheme.Light:
                return False
    except Exception:
        pass
    if IS_WIN:
        try:
            import winreg
            with winreg.OpenKey(
                winreg.HKEY_CURRENT_USER,
                r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize",
            ) as key:
                val, _ = winreg.QueryValueEx(key, "AppsUseLightTheme")
                return int(val) == 0
        except Exception:
            pass
    return True


def apply_dwm_titlebar_theme(hwnd: int, is_dark: bool) -> None:
    if not IS_WIN or not hwnd:
        return
    try:
        val = ctypes.c_int(1 if is_dark else 0)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(
            ctypes.c_void_p(int(hwnd)), 20, ctypes.byref(val), ctypes.sizeof(val)
        )
    except Exception:
        pass


def build_stylesheet(dark: bool) -> str:
    if dark:
        bg, card, brd, txt, sub, inp, acc, hov = (
            "#0b1120", "#151f32", "#293548", "#f8fafc", "#94a3b8", "#0f172a", "#38bdf8", "#1e293b"
        )
    else:
        bg, card, brd, txt, sub, inp, acc, hov = (
            "#f1f5f9", "#ffffff", "#cbd5e1", "#0f172a", "#475569", "#f8fafc", "#0284c7", "#e2e8f0"
        )
    return f"""
    QMainWindow, QWidget#rootWidget, QWidget#scrollContent {{ background-color: {bg}; color: {txt}; font-family: "Segoe UI"; font-size: 13px; }}
    QScrollArea#mainScroll {{ background-color: {bg}; border: none; }}
    QScrollBar:vertical {{ background: {bg}; width: 10px; margin: 2px; border-radius: 5px; }}
    QScrollBar::handle:vertical {{ background: {brd}; min-height: 28px; border-radius: 4px; }}
    QScrollBar::handle:vertical:hover {{ background: {acc}; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0px; }}
    QFrame.card {{ background-color: {card}; border: 1px solid {brd}; border-radius: 12px; }}
    QFrame.subCard {{ background-color: {inp}; border: 1px solid {brd}; border-radius: 10px; }}
    QLabel {{ color: {txt}; background: transparent; }}
    QLabel.sub {{ color: {sub}; font-size: 12px; }}
    QLabel.title {{ font-size: 17px; font-weight: 700; }}
    QLabel.secTitle {{ font-size: 13px; font-weight: 700; }}
    QLabel.badge {{ background-color: {inp}; border: 1px solid {brd}; border-radius: 10px; padding: 4px 10px; font-weight: 700; font-size: 12px; }}
    QPushButton.badgeBtn {{ background-color: {inp}; border: 1px solid {brd}; border-radius: 10px; min-height: 16px; padding: 4px 10px; font-weight: 700; font-size: 12px; }}
    QPushButton.badgeBtn:hover {{ background-color: {hov}; border-color: {acc}; }}
    QPushButton.badgeBtn[activeMode="true"] {{ border: 1.5px solid {acc}; color: {acc}; }}
    QPushButton {{ background-color: {inp}; color: {txt}; border: 1px solid {brd}; border-radius: 9px; min-height: 20px; padding: 6px 11px; font-weight: 600; }}
    QPushButton:hover {{ background-color: {hov}; border-color: {acc}; }}
    QPushButton:disabled {{ color: {sub}; }}
    QPushButton#btnPrimary {{ background-color: #059669; color: #ffffff; border-color: #059669; font-size: 14px; font-weight: 700; min-height: 22px; padding: 8px 14px; }}
    QPushButton#btnPrimary[armed="true"] {{ background-color: #d97706; border-color: #d97706; }}
    QPushButton#btnKi {{ background-color: #0d9488; color: #ffffff; border-color: #0d9488; font-weight: 700; }}
    QPushButton#btnKi[armed="true"] {{ background-color: #d97706; border-color: #d97706; }}
    QPushButton#btnCbTrial {{ background-color: #059669; color: #ffffff; border-color: #059669; font-weight: 700; padding: 6px 13px; }}
    QPushButton#btnCbTrial[armed="true"] {{ background-color: #d97706; border-color: #d97706; }}
    QPushButton#btnDanger {{ background-color: #dc2626; color: #ffffff; border-color: #dc2626; font-size: 14px; font-weight: 700; min-height: 22px; padding: 8px 14px; }}
    QPushButton#btnEnterCb {{ background-color: #0284c7; color: #ffffff; border-color: #0284c7; font-weight: 700; }}
    QPushButton#btnUpdate[hasUpdate="true"] {{ background-color: #059669; color: #ffffff; border-color: #34d399; font-weight: 700; padding: 6px 13px; }}
    QPushButton#btnUpdate[hasUpdate="true"]:hover {{ background-color: #047857; border-color: #6ee7b7; }}
    QPushButton.wdChip {{ min-height: 18px; padding: 5px 8px; font-size: 12px; font-weight: 700; }}
    QPushButton[f9Armed="true"] {{ border: 1.5px solid #10b981; }}
    QPushButton[activeMode="true"] {{ border: 2px solid {acc}; color: {acc}; }}
    QLineEdit, QSpinBox, QComboBox {{ background-color: {inp}; color: {txt}; border: 1px solid {brd}; border-radius: 8px; min-height: 20px; padding: 4px 8px; }}
    QPlainTextEdit {{ background-color: {inp}; color: {txt}; border: 1px solid {brd}; border-radius: 8px; padding: 5px 8px; }}
    QCheckBox {{ color: {txt}; spacing: 8px; font-weight: 600; }}
    """


class DispecerMainWindow(QMainWindow):
    """Hlavni okno PM CB Dispecera s podporou svetu A-H, CB, KI, udrzby Chrome a System Tray."""

    _sig_update_checked = pyqtSignal(dict, bool)
    _sig_update_progress = pyqtSignal(int, int)
    _sig_update_downloaded = pyqtSignal(dict)

    def __init__(self, engine: Any, server: Any, app_icon: QIcon) -> None:
        super().__init__()
        self.engine = engine
        self.server = server
        self.app_icon = app_icon
        self._force_quit = False
        self._last_log_sig = ""
        self._updating_combo = False
        self._updating_cbt_ui = False
        self._last_server_cbt_sig: tuple[str, int] | None = None
        self._ver_info = get_current_version_info()
        self._app_version = str(self._ver_info.get("full_version") or "1.0")
        self._pending_update: dict[str, Any] | None = None
        self._update_busy = False
        self._last_upd_check_mono = 0.0
        self._last_profile_world_sig = ""
        self._last_ally_ui_sig = ""
        self._ally_btns: list[QPushButton] = []
        self._show_cb_round_stats = False
        self._show_allies_panel = False

        self._sig_update_checked.connect(self._on_update_checked)
        self._sig_update_progress.connect(self._on_update_progress)
        self._sig_update_downloaded.connect(self._on_update_downloaded)

        self.setWindowTitle(f"PM CB Dispečer v{self._app_version} — FoE Autopilot (CB + KI) & VPN Server")
        self.setWindowIcon(app_icon)
        self.setMinimumSize(680, 720)
        self.resize(760, 960)

        self._build_ui()
        self._setup_tray()
        self.apply_theme(str(self.engine.config.get("theme_mode") or "auto"))

        try:
            hints = QGuiApplication.styleHints()
            if hints is not None and hasattr(hints, "colorSchemeChanged"):
                hints.colorSchemeChanged.connect(self._on_system_theme_changed)
        except Exception:
            pass

        self._timer = QTimer(self)
        self._timer.timeout.connect(self.refresh_ui)
        self._timer.start(450)

        self._upd_periodic_timer = QTimer(self)
        self._upd_periodic_timer.timeout.connect(lambda: self._start_update_check(manual=False))
        self._upd_periodic_timer.start(3 * 60 * 1000)

        self._fh_sync_timer = QTimer(self)
        self._fh_sync_timer.timeout.connect(self._sync_hammer_modules_silent)
        self._fh_sync_timer.start(10 * 60 * 1000)

        QTimer.singleShot(2000, self._sync_hammer_modules_silent)
        QTimer.singleShot(3500, lambda: self._start_update_check(manual=False))

        self.refresh_ui()

    def _make_card(self) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setProperty("class", "card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 10, 14, 10)
        lay.setSpacing(6)
        return card, lay

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("rootWidget")
        self.setCentralWidget(root)
        outer = QVBoxLayout(root)
        outer.setContentsMargins(12, 8, 12, 8)
        outer.setSpacing(6)

        scroll = QScrollArea()
        scroll.setObjectName("mainScroll")
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)

        content = QWidget()
        content.setObjectName("scrollContent")
        main = QVBoxLayout(content)
        main.setContentsMargins(2, 2, 4, 2)
        main.setSpacing(7)
        scroll.setWidget(content)
        outer.addWidget(scroll, 1)

        hdr_card, hdr_lay = self._make_card()
        hdr_row = QHBoxLayout()
        self.lbl_title = QLabel("🛡️ PM CB Dispečer")
        self.lbl_title.setProperty("class", "title")
        hdr_row.addWidget(self.lbl_title, 1)

        self.theme_btns: dict[str, QPushButton] = {}
        for mode, label in (("auto", "Auto"), ("light", "Den"), ("dark", "Noc")):
            b = QPushButton(label)
            b.setFixedWidth(56)
            b.clicked.connect(lambda _chk=False, m=mode: self.apply_theme(m))
            hdr_row.addWidget(b)
            self.theme_btns[mode] = b
        hdr_lay.addLayout(hdr_row)

        world_row = QHBoxLayout()
        self.world_btns: dict[str, QPushButton] = {}
        for spec in FOE_WORLDS:
            if not spec["primary"]:
                continue
            ltr = spec["letter"]
            wb = QPushButton(f"⚪ {spec['title']} ({spec['czCode']})")
            wb.clicked.connect(lambda _chk=False, w=ltr: self.engine.select_world(w, focus_window=True))
            world_row.addWidget(wb, 1)
            self.world_btns[ltr] = wb

        self.cmb_extra_world = QComboBox()
        self.cmb_extra_world.addItem("Další C-G...", "")
        for spec in FOE_WORLDS:
            if not spec["primary"]:
                self.cmb_extra_world.addItem(f"{spec['title']} ({spec['czCode']})", spec["letter"])
        self.cmb_extra_world.currentIndexChanged.connect(self._on_extra_world_picked)
        world_row.addWidget(self.cmb_extra_world)

        self.btn_new_win = QPushButton("🪟 Nové okno")
        self.btn_new_win.clicked.connect(
            lambda: self.engine.open_world_window(self.engine.active_world, new_window=True)
        )
        world_row.addWidget(self.btn_new_win)
        hdr_lay.addLayout(world_row)

        badge_row = QHBoxLayout()
        self.b_f9 = QLabel("⏸ F9: VYPNUTO")
        self.b_cbt = QLabel("🎯 Start CB: H (50)")
        self.b_ki = QLabel("⚡ KI: VYP")
        self.b_bridge = QLabel("Prohlížeč: čekám")
        self.b_att = QLabel("Oslabení: ?")
        for b in (self.b_f9, self.b_cbt, self.b_ki, self.b_bridge, self.b_att):
            b.setProperty("class", "badge")
            badge_row.addWidget(b)
        self.b_fights = QPushButton("CB dnes: 0 ▾")
        self.b_fights.setProperty("class", "badgeBtn")
        self.b_fights.setCursor(Qt.CursorShape.PointingHandCursor)
        self.b_fights.setToolTip("Kliknutím rozbalíš / skryješ statistiku bojů a oblehů za celé kolo CB")
        self.b_fights.clicked.connect(self._toggle_cb_round_stats)
        badge_row.addWidget(self.b_fights)
        self.b_cbt.setVisible(False)
        badge_row.addStretch(1)
        hdr_lay.addLayout(badge_row)

        self.frm_cb_stats = QFrame()
        self.frm_cb_stats.setProperty("class", "subCard")
        cb_st_lay = QVBoxLayout(self.frm_cb_stats)
        cb_st_lay.setContentsMargins(10, 8, 10, 8)
        cb_st_lay.setSpacing(4)
        self.lbl_cb_stats_hdr = QLabel("📊 Statistika kola CB")
        self.lbl_cb_stats_hdr.setProperty("class", "secTitle")
        cb_st_lay.addWidget(self.lbl_cb_stats_hdr)
        self.lbl_cb_stats_days = QLabel("")
        self.lbl_cb_stats_days.setProperty("class", "sub")
        self.lbl_cb_stats_days.setWordWrap(True)
        cb_st_lay.addWidget(self.lbl_cb_stats_days)
        self.frm_cb_stats.setVisible(False)
        hdr_lay.addWidget(self.frm_cb_stats)

        self.lbl_status = QLabel("Připraveno — čekám na otevření Cechovních bitev nebo Kvantových invazí.")
        self.lbl_status.setWordWrap(True)
        f_bold = QFont("Segoe UI", 10)
        f_bold.setBold(True)
        self.lbl_status.setFont(f_bold)
        hdr_lay.addWidget(self.lbl_status)

        self.lbl_sub = QLabel("Zkratky: F9 CB • F6 KI Automat • F8 Doraz LT • F7 CB bod • Shift+F7 KI bod • Ctrl+Esc STOP")
        self.lbl_sub.setProperty("class", "sub")
        hdr_lay.addWidget(self.lbl_sub)
        main.addWidget(hdr_card)

        act_card, act_lay = self._make_card()
        r1 = QHBoxLayout()
        self.btn_f9 = QPushButton("▶ Zapnout F9 Autopilota")
        self.btn_f9.setObjectName("btnPrimary")
        self.btn_f9.clicked.connect(lambda: self.engine.set_auto_toggle(None, from_remote=True, world=self.engine.active_world))
        self.btn_stop = QPushButton("🛑 Nouzový STOP (Ctrl+Esc)")
        self.btn_stop.setObjectName("btnDanger")
        self.btn_stop.clicked.connect(lambda: self.engine.emergency_stop("Tlačítko PC"))
        r1.addWidget(self.btn_f9, 1)
        r1.addWidget(self.btn_stop, 1)
        act_lay.addLayout(r1)

        r_cb = QHBoxLayout()
        self.btn_enter_cb = QPushButton("⚔️ Vstoupit do CB z města")
        self.btn_enter_cb.setObjectName("btnEnterCb")
        self.btn_enter_cb.clicked.connect(
            lambda: threading.Thread(target=self.engine.enter_cb_from_city, daemon=True).start()
        )
        self.btn_calib_cb = QPushButton("🎯 Kalibrace CB (F7)")
        self.btn_calib_cb.clicked.connect(
            lambda: threading.Thread(target=self.engine.calibrate_cb_building, daemon=True).start()
        )
        r_cb.addWidget(self.btn_enter_cb, 1)
        r_cb.addWidget(self.btn_calib_cb, 1)
        act_lay.addLayout(r_cb)

        r_ki = QHBoxLayout()
        self.btn_ki_auto = QPushButton("⚡ Zapnout KI Automat (F6)")
        self.btn_ki_auto.setObjectName("btnKi")
        self.btn_ki_auto.clicked.connect(self._toggle_ki_auto)
        self.btn_enter_ki = QPushButton("🌀 Vstoupit do KI")
        self.btn_enter_ki.clicked.connect(self._enter_ki_async)
        self.btn_calib_ki = QPushButton("🎯 KI bod (Shift+F7)")
        self.btn_calib_ki.clicked.connect(self._calibrate_ki_async)
        r_ki.addWidget(self.btn_ki_auto, 2)
        r_ki.addWidget(self.btn_enter_ki, 2)
        r_ki.addWidget(self.btn_calib_ki, 1)
        act_lay.addLayout(r_ki)

        r2 = QHBoxLayout()
        self.btn_wake = QPushButton("🌐 Probudit / Spustit aktivní svět")
        self.btn_wake.clicked.connect(lambda: self.engine.wake_or_launch_foe())
        self.btn_lt = QPushButton("🧭 Srovnat mapu CB na LT (F8)")
        self.btn_lt.clicked.connect(
            lambda: threading.Thread(target=self.engine.align_map_lt_manual, daemon=True).start()
        )
        r2.addWidget(self.btn_wake, 1)
        r2.addWidget(self.btn_lt, 1)
        act_lay.addLayout(r2)

        r3 = QHBoxLayout()
        self.btn_mode = QPushButton("🎯 Cíl: JEN TERČE")
        self.btn_mode.clicked.connect(self._toggle_browser_mode)
        self.btn_unl = QPushButton("♾️ Bez limitů: VYP")
        self.btn_unl.setToolTip(
            "Režim ♾️ Bez limitů (pro nízkou zkoušku):\n"
            "• Ignoruje % postih sektoru i limit oslabení.\n"
            "• Pokud jsou otevřené 2+ sektory a na jednom z nich aktivně jede cizí soupeř, sám na něj skočí\n"
            "  (prioritu mají vždy Stopky / Nezavírat a Terče 🎯)."
        )
        self.btn_unl.clicked.connect(self._toggle_browser_unl)
        self.btn_guard_center = QPushButton("🛡️ Střed 1–2: NEHLÍDAT")
        self.btn_guard_center.setToolTip(
            "Hlídání užšího středu (oblasti 1 a 2 na Sopce i Vodopádu):\n"
            "• HLÍDAT: pokud je celé okolí sektoru v oblasti 1–2 už naše, nezavře ho (zastaví 5 bojů před koncem)\n"
            "  a doklepne ho v okamžiku, kdy soupeř zabere sousední sektor.\n"
            "• NEHLÍDAT: zavírá všechny sektory normálně do konce."
        )
        self.btn_guard_center.clicked.connect(self._toggle_browser_guard_center)
        self.btn_mark20 = QPushButton("🎯 Značit 20%: VYP")
        self.btn_mark20.setToolTip(
            "Automatické značení a odznačování 20% sektorů (volitelné pro každý svět zvlášť):\n"
            "• ZAP: jakmile aplikace zjistí sousední cizí sektor s postihem pouze 20 % (ne 60 %, ne 100 %),\n"
            "  otevře Provincie, zkontroluje živý stav a zaklikne terč 🎯.\n"
            "• Nikdy nepřepíše stopku 🖐️ ani současný klik jiného velitele.\n"
            "• Pokud nás soupeř odřízne (ztratíme přístup) nebo se postih zvedne nad 20 %, terč sám odznačí."
        )
        self.btn_mark20.clicked.connect(self._toggle_browser_mark20)
        for b in (self.btn_mode, self.btn_unl, self.btn_guard_center, self.btn_mark20):
            r3.addWidget(b, 1)
        act_lay.addLayout(r3)

        r3b = QHBoxLayout()
        self.btn_camps = QPushButton("🏰 Oblehy: VYP")
        self.btn_camps.clicked.connect(self._toggle_browser_camps)
        self.btn_camp_mode = QPushButton("🏰 Režim: 2× Polní tábor")
        self.btn_camp_mode.setToolTip(
            "Režim stavby oblehů (u všech režimů stop při pokladně < 80 000 surek a konec 12 h před koncem CB):\n"
            "• 🏰 Klasika: až 2× Polní tábor (-40 %, +30 % bodů)\n"
            "• 🏆 Max. body/h: až 3 oblehy s nejvyšším hodinovým ziskem VB (včetně základu provincie a HQ cechu)\n"
            "• 📦 Šetřit surky: max 2 oblehy z nejbohatších surovin v pokladně"
        )
        self.btn_camp_mode.clicked.connect(self._cycle_browser_camp_mode)
        self.btn_allies_toggle = QPushButton("🤝 Spojenci CB ▾")
        self.btn_allies_toggle.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_allies_toggle.setToolTip(
            "Kliknutím rozbalíš / schováš výběr přátelských cechů pro aktuální kolo CB\n"
            "(okolní sektory kolem jejich domečku autopilot nezavře; skončí automaticky s kolem CB)."
        )
        self.btn_allies_toggle.clicked.connect(self._toggle_allies_panel)
        self.btn_chat_cb = QPushButton("📢 Chat CB (5m): VYP")
        self.btn_chat_cb.setToolTip(
            "Automatické hlášení nadcházejících bojů do vlákna „Cechovní bitvy“ (Centrum zpráv — klávesa C):\n"
            "• ZAP: 5 minut před prvním bojem otevře Cechovní bitvy a vypíše časy zamčených 🎯 20% sektorů\n"
            "  (⚔️ červená armáda / 🛡️ modrá armáda, s tvým podpisem 🏹 před prvním a za posledním).\n"
            "• Zkontroluje poslední zprávy ve vláknu, takže nikdy nezopakuje časy vypsané spoluhráčem."
        )
        self.btn_chat_cb.clicked.connect(self._toggle_browser_chat_cb)
        self.btn_chat_now = QPushButton("📢 Teď")
        self.btn_chat_now.setToolTip("Hned otevřít Centrum zpráv (C) → Cechovní bitvy a vypsat aktuální zamčené 🎯 20% sektory")
        self.btn_chat_now.clicked.connect(self._trigger_chat_cb_now)
        r3b.addWidget(self.btn_camps, 1)
        r3b.addWidget(self.btn_camp_mode, 1)
        r3b.addWidget(self.btn_chat_cb, 1)
        r3b.addWidget(self.btn_chat_now)
        r3b.addWidget(self.btn_allies_toggle, 1)
        act_lay.addLayout(r3b)

        self.frm_allies_panel = QFrame()
        self.frm_allies_panel.setProperty("class", "subCard")
        ally_panel_lay = QVBoxLayout(self.frm_allies_panel)
        ally_panel_lay.setContentsMargins(10, 8, 10, 8)
        ally_panel_lay.setSpacing(6)

        ally_hdr_row = QHBoxLayout()
        lbl_ally_t = QLabel("🤝 Přátelské cechy v tomto CB (nezavírat okolí domečku):")
        lbl_ally_t.setProperty("class", "secTitle")
        ally_hdr_row.addWidget(lbl_ally_t, 1)
        self.lbl_ally_hint = QLabel("načte se po otevření mapy CB • skončí s kolem CB")
        self.lbl_ally_hint.setProperty("class", "sub")
        ally_hdr_row.addWidget(self.lbl_ally_hint)
        ally_panel_lay.addLayout(ally_hdr_row)

        self.ally_btns_wrap = QWidget()
        self.ally_btns_grid = QGridLayout(self.ally_btns_wrap)
        self.ally_btns_grid.setContentsMargins(0, 0, 0, 0)
        self.ally_btns_grid.setSpacing(6)
        self.ally_btns_wrap.setVisible(False)
        ally_panel_lay.addWidget(self.ally_btns_wrap)

        self.frm_allies_panel.setVisible(False)
        act_lay.addWidget(self.frm_allies_panel)

        r4 = QHBoxLayout()
        self.lbl_prio_info = QLabel("🥇 Priorita: #1 Svět H")
        self.lbl_prio_info.setProperty("class", "sub")
        r4.addWidget(self.lbl_prio_info, 1)
        self.btn_prio_up = QPushButton("▲ Vyšší priorita")
        self.btn_prio_up.setToolTip("Posune vybraný vedlejší svět v pořadí bojů i startu CB dopředu (Svět H je vždy #1)")
        self.btn_prio_up.clicked.connect(lambda: self._move_active_world_priority("up"))
        r4.addWidget(self.btn_prio_up)
        self.btn_prio_down = QPushButton("▼ Nižší")
        self.btn_prio_down.setToolTip("Posune vybraný vedlejší svět v pořadí bojů i startu CB dozadu")
        self.btn_prio_down.clicked.connect(lambda: self._move_active_world_priority("down"))
        r4.addWidget(self.btn_prio_down)
        self.btn_panel_vis = QPushButton("👁️ Panel ve hře: SKRYTÝ")
        self.btn_panel_vis.setToolTip("Zobrazí nebo úplně skryje plovoucí panel PM CB Štít uvnitř hry (ve hře i klávesou Alt+S)")
        self.btn_panel_vis.clicked.connect(self._toggle_browser_panel_hidden)
        r4.addWidget(self.btn_panel_vis)
        act_lay.addLayout(r4)
        main.addWidget(act_card)

        cbt_card, cbt_lay = self._make_card()
        cbt_top = QHBoxLayout()
        lbl_cbt_t = QLabel("🎯 Start kola CB & Zkouška (1–50 • více světů, priorita H)")
        lbl_cbt_t.setProperty("class", "secTitle")
        cbt_top.addWidget(lbl_cbt_t, 1)
        self.lbl_cbt_badge = QLabel("⏸ VYPNUTO")
        self.lbl_cbt_badge.setProperty("class", "badge")
        cbt_top.addWidget(self.lbl_cbt_badge)
        cbt_lay.addLayout(cbt_top)

        cbt_q_row = QHBoxLayout()
        cbt_q_row.setSpacing(5)
        cbt_q_row.addWidget(QLabel("Fronta startu:"))
        self.cbt_queue_btns: dict[str, QPushButton] = {}
        for spec in sorted(FOE_WORLDS, key=lambda w: (0 if w["letter"] == "H" else 1, w["letter"])):
            qltr = spec["letter"]
            qb = QPushButton(f"{qltr}:50")
            qb.setProperty("class", "wdChip")
            qb.setToolTip(f"Kliknutím přidáš/odebereš {spec['title']} ({spec['czCode']}) do fronty startu CB")
            qb.clicked.connect(lambda _chk=False, w=qltr: self._toggle_cbt_queue_world(w))
            cbt_q_row.addWidget(qb, 1)
            self.cbt_queue_btns[qltr] = qb
        cbt_lay.addLayout(cbt_q_row)

        cbt_row = QHBoxLayout()
        cbt_row.addWidget(QLabel("Svět:"))
        self.cmb_cbt_world = QComboBox()
        for spec in sorted(FOE_WORLDS, key=lambda w: (0 if w["letter"] == "H" else 1, w["letter"])):
            self.cmb_cbt_world.addItem(f"{spec['title']} ({spec['czCode']})", spec["letter"])
        self.cmb_cbt_world.currentIndexChanged.connect(self._on_cbt_world_changed)
        cbt_row.addWidget(self.cmb_cbt_world)

        cbt_row.addWidget(QLabel("Zkouška:"))
        self.sp_cbt_trial = QSpinBox()
        self.sp_cbt_trial.setRange(1, 50)
        self.sp_cbt_trial.setValue(50)
        self.sp_cbt_trial.setFixedWidth(68)
        cbt_row.addWidget(self.sp_cbt_trial)

        self.btn_cbt_save = QPushButton("💾 Uložit")
        self.btn_cbt_save.clicked.connect(self._save_cb_trial)
        cbt_row.addWidget(self.btn_cbt_save)

        self.btn_cbt_next_day = QPushButton("📅 Další den (T)")
        self.btn_cbt_next_day.setToolTip("Otevře u zapnutého světa v mapě CB okno zkoušek přes klávesu T a nastaví zkoušku na další den (od půlnoci)")
        self.btn_cbt_next_day.clicked.connect(self._change_next_day_trial)
        cbt_row.addWidget(self.btn_cbt_next_day)

        self.btn_cbt_arm = QPushButton("🎯 Zapnout start CB")
        self.btn_cbt_arm.setObjectName("btnCbTrial")
        self.btn_cbt_arm.clicked.connect(self._toggle_cb_trial)
        cbt_row.addWidget(self.btn_cbt_arm, 1)
        cbt_lay.addLayout(cbt_row)

        self.lbl_cbt_note = QLabel(
            "Před 8:00 zkontroluje/restartuje Chrome (vyčistí cache), počká na start CB (i po 8:05), nastaví zkoušku a předá do F9."
        )
        self.lbl_cbt_note.setProperty("class", "sub")
        self.lbl_cbt_note.setWordWrap(True)
        cbt_lay.addWidget(self.lbl_cbt_note)
        main.addWidget(cbt_card)

        cfg_card, cfg_lay = self._make_card()
        lbl_vpn_t = QLabel("📱 Mobilní dispečink (Wi-Fi / MikroTik VPN), Obrazovka & Údržba Chrome")
        lbl_vpn_t.setProperty("class", "secTitle")
        cfg_lay.addWidget(lbl_vpn_t)

        vpn_row = QHBoxLayout()
        urls = self.server.get_lan_urls()
        self.vpn_url_str = urls[0] if urls else f"http://127.0.0.1:{self.server.port}"
        self.ed_vpn = QLineEdit("  |  ".join(urls))
        self.ed_vpn.setReadOnly(True)
        btn_copy = QPushButton("📋 Kopírovat IP")
        btn_copy.clicked.connect(self._copy_vpn_url)
        btn_open_web = QPushButton("🌍 Web")
        btn_open_web.clicked.connect(lambda: webbrowser.open(f"http://127.0.0.1:{self.server.port}"))
        btn_disp_off = QPushButton("🌙 Zhasnout displej")
        btn_disp_off.clicked.connect(lambda: self.engine.turn_off_pc_displays())
        vpn_row.addWidget(self.ed_vpn, 1)
        vpn_row.addWidget(btn_copy)
        vpn_row.addWidget(btn_open_web)
        vpn_row.addWidget(btn_disp_off)
        cfg_lay.addLayout(vpn_row)

        wd_row = QHBoxLayout()
        wd_row.setSpacing(6)
        wd_row.addWidget(QLabel("♻️ Auto-restart:"))
        self.wd_btns: dict[int, QPushButton] = {}
        for mins, lbl in WATCHDOG_INTERVALS:
            wb = QPushButton(lbl)
            wb.setProperty("class", "wdChip")
            wb.setFixedWidth(50)
            wb.clicked.connect(lambda _chk=False, m=mins: self._set_watchdog_interval(m))
            wd_row.addWidget(wb)
            self.wd_btns[mins] = wb

        self.btn_restart_foe = QPushButton("🔄 Restart FoE hned")
        self.btn_restart_foe.clicked.connect(self._confirm_restart_browser)
        wd_row.addWidget(self.btn_restart_foe, 1)
        cfg_lay.addLayout(wd_row)

        self.lbl_wd_status = QLabel("♻️ Auto-restart Chrome: každých 60 min (při zapnutém F9 a 60 s klidu u PC)")
        self.lbl_wd_status.setProperty("class", "sub")
        self.lbl_wd_status.setWordWrap(True)
        cfg_lay.addWidget(self.lbl_wd_status)

        self.chk_wake = QCheckBox("Automaticky vytáhnout okno Chrome z pozadí před bojem / odemčením terče")
        self.chk_wake.setChecked(bool(self.engine.config.get("auto_wake_browser", True)))
        self.chk_wake.toggled.connect(self._save_local_opts)
        cfg_lay.addWidget(self.chk_wake)

        self.chk_min_after = QCheckBox("Po skončení boje a přechodu do čekání okno Chrome opět minimalizovat")
        self.chk_min_after.setChecked(bool(self.engine.config.get("auto_minimize_after_fight", False)))
        self.chk_min_after.toggled.connect(self._save_local_opts)
        cfg_lay.addWidget(self.chk_min_after)

        self.chk_autostart = QCheckBox("Spouštět automaticky po restartu Windows 11 (schované v liště u hodin)")
        self.chk_autostart.setChecked(bool(self.engine.config.get("autostart_windows", True)))
        self.chk_autostart.toggled.connect(self._save_local_opts)
        cfg_lay.addWidget(self.chk_autostart)

        lim_row = QHBoxLayout()
        lim_row.addWidget(QLabel("Postih %:"))
        self.sp_pen = QSpinBox()
        self.sp_pen.setRange(0, 100)
        self.sp_pen.setSingleStep(5)
        self.sp_pen.setValue(20)
        lim_row.addWidget(self.sp_pen)
        lim_row.addWidget(QLabel("Stop osl.:"))
        self.sp_att = QSpinBox()
        self.sp_att.setRange(1, 5000)
        self.sp_att.setSingleStep(5)
        self.sp_att.setValue(110)
        lim_row.addWidget(self.sp_att)
        self.btn_push_lim = QPushButton("💾 Uložit profil & limity světa")
        self.btn_push_lim.clicked.connect(self._push_limits_to_browser)
        lim_row.addWidget(self.btn_push_lim)
        lim_row.addStretch(1)
        cfg_lay.addLayout(lim_row)
        main.addWidget(cfg_card)

        log_card, log_lay = self._make_card()
        lbl_log = QLabel("📜 Deník událostí serveru a klikáče")
        lbl_log.setProperty("class", "secTitle")
        log_lay.addWidget(lbl_log)
        self.txt_log = QPlainTextEdit()
        self.txt_log.setReadOnly(True)
        self.txt_log.setMaximumBlockCount(100)
        self.txt_log.setMinimumHeight(86)
        log_lay.addWidget(self.txt_log, 1)
        main.addWidget(log_card, 1)

        foot = QHBoxLayout()
        self._copy_full_txt = (
            f"© 2026 Created by Pavel Mareš  •  v{self._app_version}  •  Zavření křížkem schová do lišty"
        )
        self._copy_short_txt = f"© 2026 Created by Pavel Mareš  •  v{self._app_version}"
        self.lbl_copy = QLabel(self._copy_full_txt)
        self.lbl_copy.setProperty("class", "sub")
        foot.addWidget(self.lbl_copy, 1)
        self.btn_update = QPushButton("🔄 Aktualizovat")
        self.btn_update.setObjectName("btnUpdate")
        self.btn_update.setToolTip(
            "Zkontroluje novou verzi PM CB Dispečera na GitHubu a nainstaluje ji na 1 klik bez varování prohlížeče"
        )
        self.btn_update.clicked.connect(self._on_btn_update_clicked)
        foot.addWidget(self.btn_update)
        btn_quit = QPushButton("✖ Ukončit program")
        btn_quit.clicked.connect(self.quit_completely)
        foot.addWidget(btn_quit)
        outer.addLayout(foot)

    def _setup_tray(self) -> None:
        self.tray = QSystemTrayIcon(self.app_icon, self)
        self.tray.setToolTip("PM CB Dispečer — FoE Autopilot (CB + KI)")
        menu = QMenu()
        act_f9 = QAction("▶ Zapnout / Pozastavit CB (F9)", self)
        act_f9.triggered.connect(lambda: self.engine.set_auto_toggle(None, from_remote=True, world=self.engine.active_world))
        menu.addAction(act_f9)
        act_enter = QAction("⚔️ Vstoupit do CB z města", self)
        act_enter.triggered.connect(
            lambda: threading.Thread(target=self.engine.enter_cb_from_city, daemon=True).start()
        )
        menu.addAction(act_enter)
        act_cbt = QAction("🎯 Zapnout / Zrušit Start kola CB & Zkoušku", self)
        act_cbt.triggered.connect(self._toggle_cb_trial)
        menu.addAction(act_cbt)
        act_ki = QAction("⚡ Zapnout / Pozastavit KI Automat (F6)", self)
        act_ki.triggered.connect(self._toggle_ki_auto)
        menu.addAction(act_ki)
        act_enter_ki = QAction("🌀 Vstoupit do KI z města", self)
        act_enter_ki.triggered.connect(self._enter_ki_async)
        menu.addAction(act_enter_ki)
        act_restart = QAction("🔄 Restartovat FoE v Chrome (→ CB)", self)
        act_restart.triggered.connect(self._trigger_tray_browser_restart)
        menu.addAction(act_restart)
        act_stop = QAction("🛑 Nouzový STOP", self)
        act_stop.triggered.connect(lambda: self.engine.emergency_stop("Tray menu"))
        menu.addAction(act_stop)
        act_disp = QAction("🌙 Zhasnout displej notebooku", self)
        act_disp.triggered.connect(lambda: self.engine.turn_off_pc_displays())
        menu.addAction(act_disp)
        menu.addSeparator()
        self.act_tray_update = QAction(f"🔄 Zkontrolovat aktualizaci (v{self._app_version})", self)
        self.act_tray_update.triggered.connect(self._on_tray_update_clicked)
        menu.addAction(self.act_tray_update)
        act_show = QAction("🪟 Otevřít okno dispečera", self)
        act_show.triggered.connect(self.restore_from_tray)
        menu.addAction(act_show)
        act_quit = QAction("✖ Ukončit PM CB Dispečer", self)
        act_quit.triggered.connect(self.quit_completely)
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _selected_cbt_world(self) -> str:
        idx = self.cmb_cbt_world.currentIndex()
        ltr = str(self.cmb_cbt_world.itemData(idx) or "H").strip()
        return ltr or "H"

    def _on_cbt_world_changed(self, idx: int) -> None:
        if self._updating_cbt_ui or idx < 0:
            return
        ltr = str(self.cmb_cbt_world.itemData(idx) or "H").strip() or "H"
        cbt = getattr(self.engine, "cb_trial", None)
        if cbt is not None:
            self._updating_cbt_ui = True
            self.sp_cbt_trial.setValue(int(cbt.get_world_trial(ltr)))
            self._updating_cbt_ui = False

    def _save_cb_trial(self) -> None:
        cbt = getattr(self.engine, "cb_trial", None)
        if cbt is None:
            return
        ltr = self._selected_cbt_world()
        tr = int(self.sp_cbt_trial.value())
        saved_w, saved_tr = cbt.save_world_trial(ltr, tr)
        self._last_server_cbt_sig = (saved_w, saved_tr)
        spec = get_world_spec(saved_w)
        self.engine.log(f"💾 Uložena Zkouška {saved_tr} pro {spec['title']} ({spec['czCode']})")
        self.refresh_ui()

    def _toggle_cbt_queue_world(self, world: str) -> None:
        cbt = getattr(self.engine, "cb_trial", None)
        if cbt is None:
            return
        idx_cbt = self.cmb_cbt_world.findData(world)
        if idx_cbt >= 0 and self.cmb_cbt_world.currentIndex() != idx_cbt:
            self._updating_cbt_ui = True
            self.cmb_cbt_world.setCurrentIndex(idx_cbt)
            self.sp_cbt_trial.setValue(int(cbt.get_world_trial(world)))
            self._updating_cbt_ui = False
        cbt.set_world_in_queue(world)
        self.refresh_ui()

    def _toggle_cb_trial(self) -> None:
        cbt = getattr(self.engine, "cb_trial", None)
        if cbt is None:
            return
        if cbt.armed:
            cbt.disarm(reason="Zrušeno uživatelem z PC")
        else:
            ltr = self._selected_cbt_world()
            tr = int(self.sp_cbt_trial.value())
            cbt.save_world_trial(ltr, tr)
            queued = cbt.get_queued_worlds()
            if ltr not in queued:
                queued.append(ltr)
            st = cbt.arm(ltr, tr, worlds=queued)
            self._last_server_cbt_sig = (str(st.get("targetWorld") or ltr), int(st.get("trial") or tr))
        self.refresh_ui()

    def _change_next_day_trial(self) -> None:
        cbt = getattr(self.engine, "cb_trial", None)
        if cbt is None:
            return
        ltr = self._selected_cbt_world()
        tr = int(self.sp_cbt_trial.value())
        res = cbt.trigger_next_day_trial_async(ltr, tr)
        if res.get("ok"):
            self._last_server_cbt_sig = (ltr, tr)
        self.refresh_ui()

    def _toggle_ki_auto(self) -> None:
        ki = getattr(self.engine, "ki", None)
        if ki is not None:
            ki.set_active(None, world=self.engine.active_world)
            self.refresh_ui()

    def _enter_ki_async(self) -> None:
        ki = getattr(self.engine, "ki", None)
        if ki is not None:
            threading.Thread(target=ki.enter_ki_from_city, args=(self.engine.active_world,), daemon=True).start()

    def _calibrate_ki_async(self) -> None:
        ki = getattr(self.engine, "ki", None)
        if ki is not None:
            threading.Thread(target=ki.calibrate_ki_portal, args=(self.engine.active_world,), daemon=True).start()

    def _on_extra_world_picked(self, idx: int) -> None:
        if self._updating_combo or idx <= 0:
            return
        ltr = str(self.cmb_extra_world.itemData(idx) or "").strip()
        if ltr:
            self.engine.select_world(ltr, focus_window=True)

    def _set_watchdog_interval(self, minutes: int) -> None:
        wd = getattr(self.engine, "watchdog", None)
        if wd is not None:
            wd.set_interval_minutes(minutes)
        else:
            self.engine.config["watchdog_interval_min"] = int(minutes)
            self.engine.save_config()
        self.refresh_ui()

    def _confirm_restart_browser(self) -> None:
        wd = getattr(self.engine, "watchdog", None)
        if wd is None or wd.get_status_dict().get("restarting"):
            return
        act_spec = get_world_spec(self.engine.active_world)
        ans = QMessageBox.question(
            self,
            "Restartovat okno FoE v Chrome",
            f"Čistě zavřít a znovu otevřít {act_spec['title']} ({act_spec['czCode']}) v Chrome\n"
            "s automatickým návratem z města do mapy Cechovních bitev?",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
        )
        if ans == QMessageBox.StandardButton.Yes:
            wd.trigger_restart_async(world=self.engine.active_world, reason="Ruční restart z PC")
            self.refresh_ui()

    def _trigger_tray_browser_restart(self) -> None:
        wd = getattr(self.engine, "watchdog", None)
        if wd is not None and not wd.get_status_dict().get("restarting"):
            wd.trigger_restart_async(world=self.engine.active_world, reason="Ruční restart z lišty (Tray)")

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.restore_from_tray()

    def restore_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()
        if not self._update_busy and (time.monotonic() - self._last_upd_check_mono) >= 45.0:
            self._start_update_check(manual=False)

    def _toggle_cb_round_stats(self) -> None:
        self._show_cb_round_stats = not self._show_cb_round_stats
        self.frm_cb_stats.setVisible(self._show_cb_round_stats)
        if (self.b_fights.property("activeMode") == "true") != self._show_cb_round_stats:
            self.b_fights.setProperty("activeMode", "true" if self._show_cb_round_stats else "false")
            self.b_fights.style().unpolish(self.b_fights)
            self.b_fights.style().polish(self.b_fights)
        self.refresh_ui()

    def _toggle_allies_panel(self) -> None:
        self._show_allies_panel = not self._show_allies_panel
        self.frm_allies_panel.setVisible(self._show_allies_panel)
        self.refresh_ui()

    def _on_system_theme_changed(self) -> None:
        if str(self.engine.config.get("theme_mode") or "auto") == "auto":
            self.apply_theme("auto")

    def apply_theme(self, mode: str) -> None:
        self.engine.config["theme_mode"] = mode
        self.engine.save_config()
        is_dark = True if mode == "dark" else (False if mode == "light" else detect_windows_dark_mode())
        self.setStyleSheet(build_stylesheet(is_dark))
        for m, b in self.theme_btns.items():
            b.setProperty("activeMode", "true" if m == mode else "false")
            b.style().unpolish(b)
            b.style().polish(b)
        apply_dwm_titlebar_theme(int(self.winId()), is_dark)

    def _copy_vpn_url(self) -> None:
        cb: QClipboard | None = QApplication.clipboard()
        if cb is not None:
            cb.setText(self.vpn_url_str)
        self.engine.log(f"Zkopirovana IP adresa pro mobil: {self.vpn_url_str}")

    def _save_local_opts(self) -> None:
        self.engine.config["auto_wake_browser"] = self.chk_wake.isChecked()
        self.engine.config["auto_minimize_after_fight"] = self.chk_min_after.isChecked()
        want_auto = self.chk_autostart.isChecked()
        prev_auto = bool(self.engine.config.get("autostart_windows", True))
        self.engine.config["autostart_windows"] = want_auto
        self.engine.save_config()
        if want_auto != prev_auto:
            sync_windows_autostart(want_auto)
            self.engine.log(
                "Spouštění po restartu Windows 11 ZAPNUTO (v liště u hodin)"
                if want_auto
                else "Spouštění po restartu Windows 11 VYPNUTO"
            )

    def _toggle_browser_mode(self) -> None:
        cur = self.engine.get_world_profile(self.engine.active_world).get("fightUnmarked", True)
        if (time.time() - self.engine._get_world_tel_pair(self.engine.active_world)[1]) < 4.8:
            cur = bool(self.engine.telemetry.get("fightUnmarked", cur))
        saved = self.engine.update_world_profile(self.engine.active_world, {"fightUnmarked": not bool(cur)})
        self.engine.log(
            f"🎯 Profil {get_world_spec(self.engine.active_world)['title']}: Cíl = "
            + ("VŠECHNY OTEVŘENÉ" if saved["fightUnmarked"] else "JEN TERČE")
        )
        self.refresh_ui()

    def _toggle_world_ally_from_ui(self, world: str, guild_id: int) -> None:
        self.engine.toggle_world_ally_guild(world, guild_id)
        self.refresh_ui()

    def _toggle_browser_guard_center(self) -> None:
        cur = self.engine.get_world_profile(self.engine.active_world).get("guardCenterRings", False)
        if (time.time() - self.engine._get_world_tel_pair(self.engine.active_world)[1]) < 4.8:
            cur = bool(self.engine.telemetry.get("guardCenterRings", cur))
        saved = self.engine.update_world_profile(self.engine.active_world, {"guardCenterRings": not bool(cur)})
        self.engine.log(
            f"🛡️ Profil {get_world_spec(self.engine.active_world)['title']}: Střed 1–2 = "
            + ("HLÍDAT (nezavře při našem okolí, doklepne po útoku soupeře vedle)" if saved["guardCenterRings"] else "NEHLÍDAT")
        )
        self.refresh_ui()

    def _toggle_browser_mark20(self) -> None:
        cur = self.engine.get_world_profile(self.engine.active_world).get("autoMarkTarget20", False)
        if (time.time() - self.engine._get_world_tel_pair(self.engine.active_world)[1]) < 4.8:
            cur = bool(self.engine.telemetry.get("autoMarkTarget20", cur))
        saved = self.engine.update_world_profile(self.engine.active_world, {"autoMarkTarget20": not bool(cur)})
        self.engine.log(
            f"🎯 Profil {get_world_spec(self.engine.active_world)['title']}: Značit 20% sektory = "
            + ("ZAP (jen 20 %, respektuje stopky + samo odznačí při odříznutí / zvýšení postihu)" if saved["autoMarkTarget20"] else "VYP")
        )
        self.refresh_ui()

    def _toggle_browser_chat_cb(self) -> None:
        cur = self.engine.get_world_profile(self.engine.active_world).get("autoAnnounceCbChat", False)
        if (time.time() - self.engine._get_world_tel_pair(self.engine.active_world)[1]) < 4.8:
            cur = bool(self.engine.telemetry.get("autoAnnounceCbChat", cur))
        saved = self.engine.update_world_profile(self.engine.active_world, {"autoAnnounceCbChat": not bool(cur)})
        self.engine.log(
            f"📢 Profil {get_world_spec(self.engine.active_world)['title']}: Hlásit 🎯 20% časy do Cechovní bitvy = "
            + ("ZAP (5 min před prvním bojem • ⚔️/🛡️ • 🏹)" if saved["autoAnnounceCbChat"] else "VYP")
        )
        self.refresh_ui()

    def _trigger_chat_cb_now(self) -> None:
        self.engine.trigger_manual_cb_chat_announce(self.engine.active_world)
        self.refresh_ui()

    def _toggle_browser_unl(self) -> None:
        cur = self.engine.get_world_profile(self.engine.active_world).get("ignoreLimits", False)
        if (time.time() - self.engine._get_world_tel_pair(self.engine.active_world)[1]) < 4.8:
            cur = bool(self.engine.telemetry.get("ignoreLimits", cur))
        saved = self.engine.update_world_profile(self.engine.active_world, {"ignoreLimits": not bool(cur)})
        self.engine.log(
            f"♾️ Profil {get_world_spec(self.engine.active_world)['title']}: Bez limitů = "
            + ("ZAP" if saved["ignoreLimits"] else "VYP")
        )
        self.refresh_ui()

    @staticmethod
    def _camp_mode_short_label(mode: str) -> str:
        m = str(mode or "classic").strip().lower()
        if m == "vp":
            return "🏆 Max. body (až 3)"
        if m == "goods":
            return "📦 Šetřit surky"
        return "🏰 2× Polní tábor"

    def _cycle_browser_camp_mode(self) -> None:
        order = ("classic", "vp", "goods")
        cur = str(self.engine.get_world_profile(self.engine.active_world).get("campBuildMode") or "classic")
        if (time.time() - self.engine._get_world_tel_pair(self.engine.active_world)[1]) < 4.8:
            cur = str(self.engine.telemetry.get("campBuildMode") or cur)
        cur_norm = self.engine.normalize_camp_build_mode(cur)
        nxt = order[(order.index(cur_norm) + 1) % len(order)]
        saved = self.engine.update_world_profile(self.engine.active_world, {"campBuildMode": nxt})
        self.engine.log(
            f"🏰 Profil {get_world_spec(self.engine.active_world)['title']}: Režim oblehů = "
            f"{self._camp_mode_short_label(saved['campBuildMode'])} (< 80 000 stop, vyp 12h před koncem)"
        )
        self.refresh_ui()

    def _toggle_browser_camps(self) -> None:
        cur = self.engine.get_world_profile(self.engine.active_world).get("autoBuildCamps", False)
        if (time.time() - self.engine._get_world_tel_pair(self.engine.active_world)[1]) < 4.8:
            cur = bool(self.engine.telemetry.get("autoBuildCamps", cur))
        saved = self.engine.update_world_profile(self.engine.active_world, {"autoBuildCamps": not bool(cur)})
        self.engine.log(
            f"🏰 Profil {get_world_spec(self.engine.active_world)['title']}: Stavba táborů = "
            + ("ZAP" if saved["autoBuildCamps"] else "VYP")
        )
        self.refresh_ui()

    def _toggle_browser_panel_hidden(self) -> None:
        cur = self.engine.get_world_profile(self.engine.active_world).get("panelHidden", True)
        if (time.time() - self.engine._get_world_tel_pair(self.engine.active_world)[1]) < 4.8:
            cur = bool(self.engine.telemetry.get("panelHidden", cur))
        saved = self.engine.update_world_profile(self.engine.active_world, {"panelHidden": not bool(cur)})
        self.engine.log(
            f"👁️ Panel Štítu ve hře ({get_world_spec(self.engine.active_world)['title']}): "
            + ("SKRYTÝ (Alt+S pro zobrazení)" if saved["panelHidden"] else "VIDITELNÝ")
        )
        self.refresh_ui()

    def _move_active_world_priority(self, direction: str) -> None:
        act_w = self.engine.active_world
        if act_w == "H":
            return
        self.engine.move_world_priority(act_w, direction)
        cbt = getattr(self.engine, "cb_trial", None)
        if cbt is not None and cbt.is_planned_quiet_wait():
            with cbt._lock:
                cbt._refresh_planned_wait_note_locked()
        self.refresh_ui()

    def _push_limits_to_browser(self) -> None:
        act_w = self.engine.active_world
        self.engine.update_world_profile(
            act_w,
            {"maxPenalty": self.sp_pen.value(), "maxAttrition": self.sp_att.value()},
        )
        self.engine.log(
            f"💾 Uložen profil ({get_world_spec(act_w)['title']}): postih {self.sp_pen.value()} %, stop osl. {self.sp_att.value()}"
        )
        self.refresh_ui()

    def refresh_ui(self) -> None:
        s = self.engine.get_status_snapshot()
        t = s.get("telemetry") or {}
        wd = s.get("watchdog") or {}
        ki = s.get("ki") or {}
        cbt = s.get("cbTrial") or {}
        watched_list = [str(x) for x in (s.get("watchedWorlds") or []) if x]
        watched_set = set(watched_list)
        on = bool(s.get("autoToggle") or watched_list)
        ki_on = bool(ki.get("active"))
        cbt_on = bool(cbt.get("armed"))
        cfg = s.get("config") or {}
        act_w = str(s.get("activeWorld") or "H")
        exec_w = str(s.get("execWorld") or "")
        this_watched = bool(s.get("worldWatched")) if "worldWatched" in s else (act_w in watched_set or bool(s.get("autoToggle")))
        act_spec = get_world_spec(act_w)
        worlds_by_ltr = {str(w.get("letter")): w for w in (s.get("worlds") or [])}

        exec_note = f" • běží {exec_w}" if (on and exec_w and len(watched_list) > 1) else ""
        self.lbl_title.setText(f"🛡️ PM CB Dispečer • {act_spec['title']} ({act_spec['czCode']}){exec_note}")

        for ltr, wb in self.world_btns.items():
            wi = worlds_by_ltr.get(ltr) or {}
            live = bool(wi.get("online"))
            f9_armed = bool(wi.get("f9Armed") or (ltr in watched_set))
            dot = "🎯" if f9_armed else ("🟢" if live else "⚪")
            att_part = f" [{wi['attrition']}]" if (live and wi.get("attrition") is not None) else ""
            wb.setText(f"{dot} Svět {ltr}{att_part}")
            is_sel = ltr == act_w
            need_polish = False
            if (wb.property("activeMode") == "true") != is_sel:
                wb.setProperty("activeMode", "true" if is_sel else "false")
                need_polish = True
            if (wb.property("f9Armed") == "true") != f9_armed:
                wb.setProperty("f9Armed", "true" if f9_armed else "false")
                need_polish = True
            if need_polish:
                wb.style().unpolish(wb)
                wb.style().polish(wb)

        self._updating_combo = True
        for i_ex in range(1, self.cmb_extra_world.count()):
            ex_ltr = str(self.cmb_extra_world.itemData(i_ex) or "")
            ex_spec = get_world_spec(ex_ltr)
            ex_wi = worlds_by_ltr.get(ex_ltr) or {}
            ex_armed = bool(ex_wi.get("f9Armed") or (ex_ltr in watched_set))
            ex_live = bool(ex_wi.get("online"))
            ex_pref = "🎯 " if ex_armed else ("🟢 " if ex_live else "")
            self.cmb_extra_world.setItemText(i_ex, f"{ex_pref}{ex_spec['title']} ({ex_spec['czCode']})")
        idx_extra = self.cmb_extra_world.findData(act_w)
        self.cmb_extra_world.setCurrentIndex(idx_extra if idx_extra > 0 else 0)
        self._updating_combo = False

        self.btn_new_win.setText(f"🪟 Nové okno ({act_spec['czCode']})")

        if len(watched_list) > 1:
            self.b_f9.setText(f"🟢 F9: {', '.join(watched_list)}")
        elif len(watched_list) == 1:
            self.b_f9.setText(f"🟢 F9: Svět {watched_list[0]}")
        else:
            self.b_f9.setText("🟢 F9: ZAPNUTO" if on else "⏸ F9: VYPNUTO")
        ki_fights = int(ki.get("sessionFights") or 0)
        self.b_ki.setText(f"🟢 KI: ZAP ({ki_fights})" if ki_on else f"⚡ KI: VYP ({ki_fights})")

        if s.get("bridgeOnline"):
            self.b_bridge.setText(f"🔗 Most: {t.get('worldLabel') or act_spec['title']}")
        elif s.get("foeWindowFound"):
            self.b_bridge.setText(f"🪟 Okno ({act_spec['title']})")
        else:
            self.b_bridge.setText(f"⚪ {act_spec['title']} zavřeno")

        att = t.get("attrition") if t.get("attrition") is not None else "?"
        lim = "∞" if t.get("ignoreLimits") else (t.get("maxAttrition") or "?")
        sea = f" • 🏁 {t['seasonRemainingTxt']}" if t.get("seasonRemainingTxt") else ""
        self.b_att.setText(f"Oslabení: {att}/{lim}{sea}")
        built_c = int(t.get("sessionCampsBuilt") or 0)
        pend_c = int(t.get("pendingCampsCount") or 0)
        camps = (f" • 🏰 {built_c}" + (f" (+{pend_c})" if pend_c > 0 else "")) if (built_c or pend_c) else ""
        sea_f = t.get("seasonFights")
        sea_f_txt = f" • Kolo: {int(sea_f)}" if isinstance(sea_f, (int, float)) and int(sea_f) >= 0 else ""
        chev = "▴" if self._show_cb_round_stats else "▾"
        self.b_fights.setText(f"CB dnes: {t.get('sessionFights') or 0}{sea_f_txt}{camps} {chev}")

        if self._show_cb_round_stats:
            rs = t.get("cbRoundStats") if isinstance(t.get("cbRoundStats"), dict) else {}
            r_lbl = str(rs.get("roundLabel") or "").strip()
            r_part = f" ({r_lbl})" if r_lbl else ""
            tot_f = int(rs.get("totalFights") if rs.get("totalFights") is not None else (sea_f or t.get("sessionFights") or 0))
            tot_c = int(rs.get("totalCamps") if rs.get("totalCamps") is not None else built_c)
            p_rank = rs.get("playerRank") or t.get("playerRank")
            rk_part = f"  •  🏆 #{int(p_rank)} v cechu" if isinstance(p_rank, (int, float)) and int(p_rank) > 0 else ""
            self.lbl_cb_stats_hdr.setText(
                f"📊 Statistika kola CB — {act_spec['title']}{r_part}:   ⚔️ Boje za CB: {tot_f}   •   🏰 Oblehy za CB: {tot_c}{rk_part}"
            )
            days_arr = rs.get("days") if isinstance(rs.get("days"), list) else []
            if days_arr:
                day_parts = []
                for d_it in days_arr:
                    if not isinstance(d_it, dict):
                        continue
                    d_lbl = str(d_it.get("label") or d_it.get("dayKey") or "")
                    if d_it.get("isToday"):
                        d_lbl += " (dnes)"
                    day_parts.append(f"{d_lbl}: ⚔️ {int(d_it.get('fights') or 0)} • 🏰 {int(d_it.get('camps') or 0)}")
                self.lbl_cb_stats_days.setText("   |   ".join(day_parts))
            else:
                self.lbl_cb_stats_days.setText(f"Dnes: ⚔️ {t.get('sessionFights') or 0} • 🏰 {built_c}")

        cbt_w = str(cbt.get("targetWorld") or "H")
        cbt_tr = int(cbt.get("trial") or 50)
        cbt_nd_busy = bool(cbt.get("nextDayBusy"))
        cbt_busy = bool(cbt.get("busy"))
        cbt_planned = bool(cbt.get("plannedWait"))
        cbt_short_dt = str(cbt.get("nextRoundShortDate") or "").strip()
        cbt_queued = [str(x) for x in (cbt.get("queuedWorlds") or [cbt_w]) if x]
        cbt_q_set = set(cbt_queued)
        cbt_by_w = cbt.get("trialsByWorld") or {}
        cbt_q_short = ", ".join(f"{w}:{cbt_by_w.get(w, 50)}" for w in cbt_queued)

        for qltr, qb in self.cbt_queue_btns.items():
            q_in = qltr in cbt_q_set
            q_tr = int(cbt_by_w.get(qltr) or 50)
            qb.setText(f"{'✓ ' if q_in else ''}{qltr}:{q_tr}")
            qb.setEnabled(not cbt_busy and (not cbt_on or cbt_planned))
            if (qb.property("activeMode") == "true") != q_in:
                qb.setProperty("activeMode", "true" if q_in else "false")
                qb.style().unpolish(qb)
                qb.style().polish(qb)

        self.b_cbt.setVisible(cbt_on or cbt_nd_busy)
        if cbt_nd_busy:
            self.b_cbt.setText(f"📅 Zkouška T: {cbt_w} (Zk. {cbt_tr})")
        elif cbt_on and cbt_planned:
            dt_part = f" • {cbt_short_dt}" if cbt_short_dt else ""
            self.b_cbt.setText(f"📅 Plán CB: {cbt_q_short}{dt_part}")
        elif cbt_on:
            self.b_cbt.setText(f"🎯 Start CB: {cbt_q_short}")

        srv_sig = (cbt_w, cbt_tr)
        if (
            self._last_server_cbt_sig != srv_sig
            and not self.sp_cbt_trial.hasFocus()
            and not self.cmb_cbt_world.hasFocus()
        ) or (cbt_on and not cbt_planned) or cbt_nd_busy:
            self._updating_cbt_ui = True
            idx_cbt = self.cmb_cbt_world.findData(cbt_w)
            if idx_cbt >= 0:
                self.cmb_cbt_world.setCurrentIndex(idx_cbt)
            self.sp_cbt_trial.setValue(cbt_tr)
            self._updating_cbt_ui = False
            self._last_server_cbt_sig = srv_sig

        sel_cbt_w = self._selected_cbt_world()
        sel_cbt_wi = worlds_by_ltr.get(sel_cbt_w) or {}
        sel_cbt_open = bool(sel_cbt_wi.get("windowOpen") or sel_cbt_wi.get("online"))
        edit_locked = cbt_busy or (cbt_on and not cbt_planned)

        self.cmb_cbt_world.setEnabled(not edit_locked)
        self.sp_cbt_trial.setEnabled(not edit_locked)
        self.btn_cbt_save.setEnabled(not edit_locked)
        self.btn_cbt_next_day.setEnabled(sel_cbt_open and not cbt_on and not cbt_busy)
        self.btn_cbt_next_day.setText("⏳ Nastavuji (T)..." if cbt_nd_busy else "📅 Další den (T)")
        self.btn_cbt_arm.setEnabled(not cbt_nd_busy)
        if cbt_nd_busy:
            self.lbl_cbt_badge.setText(f"📅 MĚNÍM ({cbt_w} • Zk. {cbt_tr})")
        elif cbt_on and cbt_planned:
            dt_lbl = f" {cbt_short_dt}" if cbt_short_dt else ""
            self.lbl_cbt_badge.setText(f"📅 PLÁN{dt_lbl} ({cbt_q_short})")
        elif cbt_on:
            self.lbl_cbt_badge.setText(f"🟢 AKTIVNÍ ({cbt_q_short})")
        else:
            act_tr_today = sel_cbt_wi.get("activeTrial")
            nd_tr_map = cbt.get("nextDayTrialsByWorld") or {}
            nd_tr_val = nd_tr_map.get(sel_cbt_w)
            if act_tr_today and nd_tr_val and nd_tr_val != act_tr_today:
                self.lbl_cbt_badge.setText(f"Dnes Zk. {act_tr_today} → Zítra {nd_tr_val}")
            elif act_tr_today:
                self.lbl_cbt_badge.setText(f"Dnes Zk. {act_tr_today}")
            else:
                self.lbl_cbt_badge.setText("⏸ VYPNUTO")
        if cbt.get("note"):
            self.lbl_cbt_note.setText(str(cbt["note"]))

        arm_lbl = "⏹ Zrušit start CB" if cbt_on else f"🎯 Zapnout start CB ({', '.join(cbt_queued)})"
        if (self.btn_cbt_arm.property("armed") == "true") != cbt_on:
            self.btn_cbt_arm.setProperty("armed", "true" if cbt_on else "false")
            self.btn_cbt_arm.setText(arm_lbl)
            self.btn_cbt_arm.style().unpolish(self.btn_cbt_arm)
            self.btn_cbt_arm.style().polish(self.btn_cbt_arm)
        else:
            self.btn_cbt_arm.setText(arm_lbl)

        if cbt_nd_busy or (cbt_on and not (cbt_planned and ki_on)):
            self.lbl_status.setText(str(cbt.get("note") or "🎯 Nastavuji zkoušku CB..."))
        elif ki_on:
            self.lbl_status.setText(str(ki.get("note") or "⚡ KI Automat běží (filtr Artilerie + 10/10 zdraví)"))
        else:
            self.lbl_status.setText(str(t.get("statusText") or s.get("engineNote") or s.get("cmd")))

        mon = s.get("monitor") or {}
        fg_txt = "v popředí" if s.get("foeForeground") else ("na pozadí" if s.get("foeWindowFound") else "neběží")
        cb_xy = f"{cfg.get('cb_entry_x', 1353)},{cfg.get('cb_entry_y', 342)}"
        ki_xy = f"{ki.get('kiEntryX', 1486)},{ki.get('kiEntryY', 379)}"
        self.lbl_sub.setText(
            f"{act_spec['title']}: {fg_txt} • CB ({cb_xy}) • KI ({ki_xy}) • Monitor ({mon.get('x', 0)},{mon.get('y', 0)}) • {s.get('cmd')}"
        )

        iv_min = int(wd.get("intervalMin", cfg.get("watchdog_interval_min", 60)) or 0)
        restarting = bool(wd.get("restarting"))
        for mins, wb in self.wd_btns.items():
            is_sel = mins == iv_min
            if (wb.property("activeMode") == "true") != is_sel:
                wb.setProperty("activeMode", "true" if is_sel else "false")
                wb.style().unpolish(wb)
                wb.style().polish(wb)

        self.btn_restart_foe.setEnabled(not restarting)
        self.btn_restart_foe.setText(
            "⏳ Restartuji Chrome..." if restarting else f"🔄 Restart FoE ({act_spec['czCode']} → CB)"
        )

        wd_note = str(wd.get("note") or "").strip()
        rst_cnt = int(wd.get("restartCount") or 0)
        last_rst = str(wd.get("lastRestartTxt") or "").strip()
        last_part = f" • poslední: {last_rst}" if last_rst else ""
        if restarting:
            self.lbl_wd_status.setText(wd_note or "🔄 Probíhá restart okna Chrome a návrat do mapy CB...")
        elif iv_min <= 0:
            self.lbl_wd_status.setText(
                wd_note or f"⏸ Auto-restart Chrome vypnut (lze spustit ručně) • restartů: {rst_cnt}{last_part}"
            )
        elif not on:
            self.lbl_wd_status.setText(
                wd_note or f"♻️ Interval {iv_min} min (odpočet běží při zapnutém F9) • restartů: {rst_cnt}{last_part}"
            )
        else:
            rem_txt = _fmt_wd_countdown(int(wd.get("remainingSec") or 0))
            idle_s = int(wd.get("idleSec") or 0)
            extra = f" • {wd_note}" if wd_note else f" • klid myši/klávesnice: {idle_s}s"
            self.lbl_wd_status.setText(
                f"♻️ Další restart Chrome za: {rem_txt} (interval {iv_min}m, restartů: {rst_cnt}){extra}"
            )

        f9_lbl = (
            (f"⏸ Odebrat F9 ({act_spec['title']})" if len(watched_list) > 1 else f"⏸ Pozastavit F9 ({act_spec['title']})")
            if this_watched
            else (f"▶ Přidat do F9 ({act_spec['title']})" if on else f"▶ Zapnout F9 ({act_spec['title']})")
        )
        if (self.btn_f9.property("armed") == "true") != this_watched:
            self.btn_f9.setProperty("armed", "true" if this_watched else "false")
            self.btn_f9.setText(f9_lbl)
            self.btn_f9.style().unpolish(self.btn_f9)
            self.btn_f9.style().polish(self.btn_f9)
        else:
            self.btn_f9.setText(f9_lbl)

        if (self.btn_ki_auto.property("armed") == "true") != ki_on:
            self.btn_ki_auto.setProperty("armed", "true" if ki_on else "false")
            self.btn_ki_auto.setText("⏸ Pozastavit KI (F6)" if ki_on else "⚡ Zapnout KI Automat (F6)")
            self.btn_ki_auto.style().unpolish(self.btn_ki_auto)
            self.btn_ki_auto.style().polish(self.btn_ki_auto)
        else:
            self.btn_ki_auto.setText("⏸ Pozastavit KI (F6)" if ki_on else "⚡ Zapnout KI Automat (F6)")
        self.btn_ki_auto.setToolTip(str(ki.get("note") or ""))

        in_ki = bool(ki.get("inKiMap"))
        self.btn_enter_ki.setText(f"✅ Mapa KI ({act_spec['title']})" if in_ki else f"🌀 Vstoupit do KI ({act_spec['title']})")
        self.btn_calib_ki.setToolTip(f"Aktuální bod portálu KI po srovnání na RT: {ki_xy} (Shift+F7)")

        in_cb = bool(s.get("inCbMap"))
        self.btn_enter_cb.setText(
            f"✅ Mapa CB otevřená ({act_spec['title']})" if in_cb else f"⚔️ Vstoupit do CB ({act_spec['title']})"
        )
        self.btn_mode.setText(
            f"🗺️ Cíl ({act_w}): VŠECHNY" if t.get("fightUnmarked") else f"🎯 Cíl ({act_w}): JEN TERČE"
        )
        self.btn_unl.setText(
            f"♾️ Bez limitů ({act_w}): ZAP" if t.get("ignoreLimits") else f"♾️ Bez limitů ({act_w}): VYP"
        )
        gc_on = bool(t.get("guardCenterRings"))
        self.btn_guard_center.setText(
            f"🛡️ Střed 1–2 ({act_w}): HLÍDAT" if gc_on else f"🛡️ Střed 1–2 ({act_w}): NEHLÍDAT"
        )
        if (self.btn_guard_center.property("activeMode") == "true") != gc_on:
            self.btn_guard_center.setProperty("activeMode", "true" if gc_on else "false")
            self.btn_guard_center.style().unpolish(self.btn_guard_center)
            self.btn_guard_center.style().polish(self.btn_guard_center)
        m20_on = bool(t.get("autoMarkTarget20"))
        self.btn_mark20.setText(
            f"🎯 Značit 20% ({act_w}): ZAP" if m20_on else f"🎯 Značit 20% ({act_w}): VYP"
        )
        if (self.btn_mark20.property("activeMode") == "true") != m20_on:
            self.btn_mark20.setProperty("activeMode", "true" if m20_on else "false")
            self.btn_mark20.style().unpolish(self.btn_mark20)
            self.btn_mark20.style().polish(self.btn_mark20)
        ch_cb_on = bool(t.get("autoAnnounceCbChat"))
        self.btn_chat_cb.setText(
            f"📢 Chat CB ({act_w}): ZAP 🏹" if ch_cb_on else f"📢 Chat CB ({act_w}): VYP"
        )
        if (self.btn_chat_cb.property("activeMode") == "true") != ch_cb_on:
            self.btn_chat_cb.setProperty("activeMode", "true" if ch_cb_on else "false")
            self.btn_chat_cb.style().unpolish(self.btn_chat_cb)
            self.btn_chat_cb.style().polish(self.btn_chat_cb)
        self.btn_camps.setText(
            f"🏰 Oblehy ({act_w}): ZAP" if t.get("autoBuildCamps") else f"🏰 Oblehy ({act_w}): VYP"
        )
        cur_cm = self.engine.normalize_camp_build_mode(t.get("campBuildMode"))
        self.btn_camp_mode.setText(self._camp_mode_short_label(cur_cm))

        cb_guilds = t.get("cbGuilds") if isinstance(t.get("cbGuilds"), list) else []
        ally_ids = [int(x) for x in (t.get("allyGuildIds") or []) if isinstance(x, (int, float))]
        ally_set = set(ally_ids)
        sel_cnt = (
            sum(1 for g in cb_guilds if isinstance(g, dict) and int(g.get("guildId") or 0) in ally_set)
            if cb_guilds
            else len(ally_set)
        )
        chev_al = "▴" if self._show_allies_panel else "▾"
        if sel_cnt > 0:
            self.btn_allies_toggle.setText(f"🤝 Spojenci ({act_w}): {sel_cnt} ZAP {chev_al}")
        else:
            self.btn_allies_toggle.setText(f"🤝 Spojenci ({act_w}) {chev_al}")

        need_al_polish = False
        want_al_armed = sel_cnt > 0
        want_al_mode = self._show_allies_panel or sel_cnt > 0
        if (self.btn_allies_toggle.property("f9Armed") == "true") != want_al_armed:
            self.btn_allies_toggle.setProperty("f9Armed", "true" if want_al_armed else "false")
            need_al_polish = True
        if (self.btn_allies_toggle.property("activeMode") == "true") != want_al_mode:
            self.btn_allies_toggle.setProperty("activeMode", "true" if want_al_mode else "false")
            need_al_polish = True
        if need_al_polish:
            self.btn_allies_toggle.style().unpolish(self.btn_allies_toggle)
            self.btn_allies_toggle.style().polish(self.btn_allies_toggle)

        self.frm_allies_panel.setVisible(self._show_allies_panel)
        ally_sig = f"{act_w}:" + "|".join(
            f"{g.get('guildId')}:{g.get('name')}:{','.join(g.get('neighborShorts') or [])}:{1 if int(g.get('guildId') or 0) in ally_set else 0}"
            for g in cb_guilds
            if isinstance(g, dict)
        )
        if not cb_guilds:
            self.ally_btns_wrap.setVisible(False)
            self.lbl_ally_hint.setText("Otevři mapu CB ve hře pro načtení cechů (skončí s kolem CB)")
            self._last_ally_ui_sig = ally_sig
        else:
            self.ally_btns_wrap.setVisible(True)
            self.lbl_ally_hint.setText(
                f"aktivní: {sel_cnt} (jen toto kolo CB)" if sel_cnt > 0 else "klikni na přátelský cech (jen toto kolo CB)"
            )
            if ally_sig != self._last_ally_ui_sig:
                self._last_ally_ui_sig = ally_sig
                while self.ally_btns_grid.count():
                    it = self.ally_btns_grid.takeAt(0)
                    w_old = it.widget() if it is not None else None
                    if w_old is not None:
                        w_old.deleteLater()
                self._ally_btns.clear()
                col_count = 3
                btn_idx = 0
                for g in cb_guilds:
                    if not isinstance(g, dict):
                        continue
                    gid = int(g.get("guildId") or 0)
                    if gid <= 0:
                        continue
                    g_name = str(g.get("name") or f"Cech {gid}")
                    short_name = (g_name[:16] + "…") if len(g_name) > 17 else g_name
                    nb_list = [str(x) for x in (g.get("neighborShorts") or []) if x]
                    nb_txt = f" ({', '.join(nb_list)})" if nb_list else ""
                    is_al = gid in ally_set
                    ab = QPushButton(f"{'🤝 ' if is_al else ''}{short_name}{nb_txt}")
                    ab.setProperty("class", "wdChip")
                    ab.setProperty("f9Armed", "true" if is_al else "false")
                    ab.setProperty("activeMode", "true" if is_al else "false")
                    sp_txt = f" • domeček {g.get('spawnShort')}" if g.get("spawnShort") else ""
                    ab.setToolTip(
                        f"{g_name}{sp_txt}\nOkolí domečku k nezavírání: {', '.join(nb_list) if nb_list else '—'}\n"
                        "Kliknutím zapneš/vypneš pro aktuální 11denní kolo CB."
                    )
                    ab.clicked.connect(lambda _chk=False, w_l=act_w, g_i=gid: self._toggle_world_ally_from_ui(w_l, g_i))
                    self.ally_btns_grid.addWidget(ab, btn_idx // col_count, btn_idx % col_count)
                    self._ally_btns.append(ab)
                    btn_idx += 1
                for c_i in range(col_count):
                    self.ally_btns_grid.setColumnStretch(c_i, 1)

        prio_order = [str(x) for x in (s.get("worldPriorityOrder") or ["H", "A", "B", "C", "D", "E", "F", "G"]) if x]
        act_rank = (prio_order.index(act_w) + 1) if act_w in prio_order else 8
        prio_chain = " → ".join(prio_order[:5]) + ("…" if len(prio_order) > 5 else "")
        self.lbl_prio_info.setText(
            f"🥇 Priorita {act_spec['title']}: #{act_rank}"
            + (" (H je vždy #1)" if act_w == "H" else f"  •  Pořadí: {prio_chain}")
        )
        self.btn_prio_up.setEnabled(act_w != "H" and act_rank > 2)
        self.btn_prio_down.setEnabled(act_w != "H" and act_rank < len(prio_order))
        panel_hid = bool(t.get("panelHidden", True))
        self.btn_panel_vis.setText(
            "👁️ Panel ve hře: SKRYTÝ" if panel_hid else "👁️ Panel ve hře: VIDITELNÝ"
        )
        self.btn_push_lim.setText(f"💾 Uložit limity ({act_spec['title']})")

        prof_sig = f"{act_w}:{t.get('maxPenalty')}:{t.get('maxAttrition')}"
        world_switched = not self._last_profile_world_sig.startswith(f"{act_w}:")
        if world_switched or (not self.sp_pen.hasFocus() and not self.sp_att.hasFocus() and prof_sig != self._last_profile_world_sig):
            if t.get("maxPenalty") is not None:
                self.sp_pen.setValue(int(t["maxPenalty"]))
            if t.get("maxAttrition") is not None:
                self.sp_att.setValue(int(t["maxAttrition"]))
            self._last_profile_world_sig = prof_sig

        logs_joined = "\n".join(s.get("logs") or [])
        if logs_joined != self._last_log_sig:
            self._last_log_sig = logs_joined
            self.txt_log.setPlainText(logs_joined)
            sb = self.txt_log.verticalScrollBar()
            if sb is not None:
                sb.setValue(sb.maximum())

    def _set_update_btn_highlight(self, active: bool) -> None:
        val = "true" if active else "false"
        if self.btn_update.property("hasUpdate") != val:
            self.btn_update.setProperty("hasUpdate", val)
            self.btn_update.style().unpolish(self.btn_update)
            self.btn_update.style().polish(self.btn_update)

    def _on_tray_update_clicked(self) -> None:
        if self._update_busy:
            return
        if self._pending_update is not None:
            self._start_update_download(self._pending_update)
            return
        self.restore_from_tray()
        self._on_btn_update_clicked()

    def _on_btn_update_clicked(self) -> None:
        if self._update_busy:
            return
        if self._pending_update is not None:
            self._start_update_download(self._pending_update)
            return
        self._start_update_check(manual=True)

    def _sync_hammer_modules_silent(self) -> None:
        cfg_snap = dict(self.engine.config)
        threading.Thread(
            target=sync_forge_hammer_modules,
            kwargs={"config": cfg_snap, "log_fn": self.engine.log, "log_if_up_to_date": False},
            daemon=True,
        ).start()

    def _start_update_check(self, manual: bool = False) -> None:
        if self._update_busy:
            return
        self._last_upd_check_mono = time.monotonic()
        if manual:
            self._update_busy = True
            self.btn_update.setEnabled(False)
            self.btn_update.setText("⏳ Kontroluji…")

        cfg_snap = dict(self.engine.config)

        def _worker() -> None:
            if manual:
                try:
                    sync_forge_hammer_modules(
                        config=cfg_snap,
                        log_fn=self.engine.log,
                        log_if_up_to_date=True,
                    )
                except Exception:
                    pass
            res = check_latest_release(config=cfg_snap)
            self._sig_update_checked.emit(res, manual)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_update_checked(self, res: dict[str, Any], is_manual: bool) -> None:
        self._update_busy = False
        self.btn_update.setEnabled(True)

        if not res.get("ok"):
            if self._pending_update is None:
                self.btn_update.setText("🔄 Aktualizovat")
            if is_manual:
                err_msg = str(res.get("error") or "Kontrola aktualizace selhala.")
                self.engine.log(f"⚠️ Aktualizace: {err_msg}")
                if res.get("needs_token"):
                    tok, ok = QInputDialog.getText(
                        self,
                        "GitHub Token pro aktualizace",
                        "Repozitář na GitHubu vyžaduje přihlašovací token.\n"
                        "Zadej jednorázově svůj GitHub Personal Access Token (uloží se pouze lokálně v PC):",
                        QLineEdit.EchoMode.Password,
                    )
                    if ok and tok.strip():
                        self.engine.config["github_token"] = tok.strip()
                        self.engine.save_config()
                        self._start_update_check(manual=True)
                    return
                QMessageBox.warning(self, "Kontrola aktualizace", err_msg)
            return

        latest_v = str(res.get("latest_version") or "")
        if res.get("has_update"):
            prev_known = (self._pending_update or {}).get("latest_version")
            self._pending_update = res
            self._set_update_btn_highlight(True)
            self.lbl_copy.setText(self._copy_short_txt)
            self.btn_update.setText(f"🟢 Je dostupná nová verze ({latest_v}) — Aktualizovat")
            size_mb = round(int(res.get("size_bytes") or 0) / (1024 * 1024), 1)
            size_txt = f" ({size_mb} MB)" if size_mb > 0 else ""
            self.btn_update.setToolTip(
                f"Kliknutím stáhneš a tiše nainstaluješ novou verzi {latest_v}{size_txt} s automatickým restartem"
            )
            self.act_tray_update.setText(f"🟢 Je dostupná nová verze ({latest_v}) — Nainstalovat")
            if is_manual:
                self._start_update_download(res)
            elif prev_known != latest_v:
                self.engine.log(
                    f"🟢 Je dostupná nová verze PM CB Dispečera: v{latest_v} (aktuální v{self._app_version}) — klikni dole na Aktualizovat"
                )
                if self.tray.isVisible():
                    self.tray.showMessage(
                        f"Je dostupná nová verze ({latest_v})",
                        "V okně dispečera nebo v menu u hodin klikni na Aktualizovat pro instalaci na 1 klik.",
                        QSystemTrayIcon.MessageIcon.Information,
                        4000,
                    )
            return

        self._pending_update = None
        self._set_update_btn_highlight(False)
        self.lbl_copy.setText(self._copy_full_txt)
        self.act_tray_update.setText(f"🔄 Zkontrolovat aktualizaci (v{self._app_version})")

        if is_manual:
            if not res.get("is_frozen") and latest_v:
                ans = QMessageBox.question(
                    self,
                    "Vývojový režim Pythonu",
                    f"Aplikace nyní běží ze zdrojového kódu ({self._app_version}).\n"
                    f"Na GitHubu je k dispozici sestavený instalátor v{latest_v}.\n\n"
                    "Chceš ho stáhnout a nainstalovat do Windows?",
                    QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                )
                if ans == QMessageBox.StandardButton.Yes:
                    self._start_update_download(res)
                    return
            self.engine.log(f"✅ PM CB Dispečer je aktuální (v{self._app_version})")
            self.btn_update.setText(f"✅ Aktuální ({self._app_version})")
            QTimer.singleShot(
                4000,
                lambda: (
                    self.btn_update.setText("🔄 Aktualizovat")
                    if (not self._update_busy and self._pending_update is None)
                    else None
                ),
            )
        else:
            self.btn_update.setText("🔄 Aktualizovat")

    def _start_update_download(self, rel_info: dict[str, Any]) -> None:
        if self._update_busy:
            return
        self._update_busy = True
        self.btn_update.setEnabled(False)
        latest_v = str(rel_info.get("latest_version") or "")
        self.btn_update.setText(f"⬇️ Stahuji {latest_v} (0 %)…")
        self.engine.log(f"⬇️ Stahuji aktualizaci PM CB Dispečera v{latest_v} přímo z GitHubu…")
        cfg_snap = dict(self.engine.config)

        def _worker() -> None:
            dl_res = download_update_installer(
                rel_info,
                config=cfg_snap,
                on_progress=lambda done, total: self._sig_update_progress.emit(int(done), int(total)),
            )
            dl_res["latest_version"] = latest_v
            self._sig_update_downloaded.emit(dl_res)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_update_progress(self, done_bytes: int, total_bytes: int) -> None:
        if not self._update_busy:
            return
        if total_bytes > 0:
            pct = min(100, max(0, int(round((done_bytes * 100.0) / total_bytes))))
            self.btn_update.setText(f"⬇️ Stahuji ({pct} %)…")
        else:
            mb = round(done_bytes / (1024 * 1024), 1)
            self.btn_update.setText(f"⬇️ Stahuji ({mb} MB)…")

    def _on_update_downloaded(self, dl_res: dict[str, Any]) -> None:
        if not dl_res.get("ok"):
            self._update_busy = False
            self.btn_update.setEnabled(True)
            latest_v = str(dl_res.get("latest_version") or "")
            self.btn_update.setText(
                f"🟢 Je dostupná nová verze ({latest_v}) — Aktualizovat" if self._pending_update else "🔄 Aktualizovat"
            )
            err = str(dl_res.get("error") or "Stažení aktualizace selhalo.")
            self.engine.log(f"❌ Aktualizace selhala: {err}")
            QMessageBox.warning(self, "Chyba při aktualizaci", err)
            return

        installer_path = str(dl_res.get("installer_path") or "")
        latest_v = str(dl_res.get("latest_version") or "")
        self.btn_update.setText("🚀 Instaluji a restartuji…")
        self.engine.log(f"✅ SHA-256 ověřeno — spouštím tichou instalaci v{latest_v} a restart do lišty u hodin…")
        ki_mod = getattr(self.engine, "ki", None)
        cbt_mod = getattr(self.engine, "cb_trial", None)
        cbt_w = str(getattr(cbt_mod, "target_world", "H")) if cbt_mod is not None else "H"
        self.engine.config["just_updated_to"] = latest_v
        self.engine.config["resume_after_update"] = {
            "ts": time.time(),
            "active_world": str(self.engine.active_world or "H"),
            "watched_worlds": list(self.engine.get_watched_worlds()),
            "ki_active": bool(ki_mod is not None and getattr(ki_mod, "active", False)),
            "cbt_armed": bool(cbt_mod is not None and getattr(cbt_mod, "armed", False)),
            "cbt_world": cbt_w,
            "cbt_worlds": list(cbt_mod.get_queued_worlds()) if (cbt_mod is not None and hasattr(cbt_mod, "get_queued_worlds")) else [cbt_w],
            "cbt_trial": int(cbt_mod.get_world_trial(cbt_w)) if cbt_mod is not None else 50,
        }
        self.engine.save_config()

        ok_launch, launch_err = launch_silent_update_and_relaunch(installer_path)
        if not ok_launch:
            self.engine.config.pop("just_updated_to", None)
            self.engine.config.pop("resume_after_update", None)
            self.engine.save_config()
            self._update_busy = False
            self.btn_update.setEnabled(True)
            self.btn_update.setText(f"🟢 Je dostupná nová verze ({latest_v}) — Aktualizovat")
            self.engine.log(f"❌ {launch_err}")
            QMessageBox.warning(self, "Chyba spuštění instalátoru", launch_err)
            return

        self.quit_completely()

    def closeEvent(self, event: Any) -> None:
        if self._force_quit or not self.tray.isVisible():
            event.accept()
            return
        event.ignore()
        self.hide()
        self.tray.showMessage(
            "PM CB Dispečer běží na pozadí",
            "Server pro mobilní APK i klávesy F9/F6/F7 zůstávají aktivní v liště u hodin.",
            QSystemTrayIcon.MessageIcon.Information,
            2200,
        )

    def quit_completely(self) -> None:
        self._force_quit = True
        self._timer.stop()
        self._upd_periodic_timer.stop()
        self._fh_sync_timer.stop()
        self.tray.hide()
        self.server.shutdown()
        self.engine.shutdown()
        QApplication.quit()
