# STAVITEL_WIN_APP: PmCbDispecer
"""Moderni Windows 11 Fluent PyQt6 okno a ikona v liste u hodin (System Tray) pro PM CB Dispecer."""

from __future__ import annotations

import ctypes
import sys
import threading
import webbrowser
from typing import Any

from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtGui import QAction, QClipboard, QFont, QGuiApplication, QIcon
from PyQt6.QtWidgets import (
    QApplication, QCheckBox, QFrame, QHBoxLayout, QLabel, QLineEdit,
    QMainWindow, QMenu, QPlainTextEdit, QPushButton, QSpinBox,
    QSystemTrayIcon, QVBoxLayout, QWidget,
)

IS_WIN = sys.platform == "win32"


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
    QMainWindow, QWidget#rootWidget {{ background-color: {bg}; color: {txt}; font-family: "Segoe UI"; font-size: 13px; }}
    QFrame.card {{ background-color: {card}; border: 1px solid {brd}; border-radius: 12px; }}
    QLabel {{ color: {txt}; background: transparent; }}
    QLabel.sub {{ color: {sub}; font-size: 12px; }}
    QLabel.title {{ font-size: 17px; font-weight: 700; }}
    QLabel.secTitle {{ font-size: 13px; font-weight: 700; }}
    QLabel.badge {{ background-color: {inp}; border: 1px solid {brd}; border-radius: 10px; padding: 4px 10px; font-weight: 700; font-size: 12px; }}
    QPushButton {{ background-color: {inp}; color: {txt}; border: 1px solid {brd}; border-radius: 9px; padding: 8px 12px; font-weight: 600; }}
    QPushButton:hover {{ background-color: {hov}; border-color: {acc}; }}
    QPushButton#btnPrimary {{ background-color: #059669; color: #ffffff; border-color: #059669; font-size: 14px; font-weight: 700; padding: 10px 14px; }}
    QPushButton#btnPrimary[armed="true"] {{ background-color: #d97706; border-color: #d97706; }}
    QPushButton#btnDanger {{ background-color: #dc2626; color: #ffffff; border-color: #dc2626; font-size: 14px; font-weight: 700; padding: 10px 14px; }}
    QPushButton#btnEnterCb {{ background-color: #0284c7; color: #ffffff; border-color: #0284c7; font-weight: 700; }}
    QPushButton[activeMode="true"] {{ border: 2px solid {acc}; }}
    QLineEdit, QSpinBox, QPlainTextEdit {{ background-color: {inp}; color: {txt}; border: 1px solid {brd}; border-radius: 8px; padding: 5px 8px; }}
    QCheckBox {{ color: {txt}; spacing: 8px; font-weight: 600; }}
    """


class DispecerMainWindow(QMainWindow):
    """Hlavni okno PM CB Dispecera s podporou Light/Dark motivu, vstupu do CB, VPN adresy a System Tray."""

    def __init__(self, engine: Any, server: Any, app_icon: QIcon) -> None:
        super().__init__()
        self.engine = engine
        self.server = server
        self.app_icon = app_icon
        self._force_quit = False
        self._last_log_sig = ""

        self.setWindowTitle("PM CB Dispečer — FoE Autopilot & VPN Server")
        self.setWindowIcon(app_icon)
        self.setMinimumSize(620, 730)
        self.resize(655, 765)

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
        self.refresh_ui()

    def _make_card(self) -> tuple[QFrame, QVBoxLayout]:
        card = QFrame()
        card.setProperty("class", "card")
        lay = QVBoxLayout(card)
        lay.setContentsMargins(14, 11, 14, 11)
        lay.setSpacing(7)
        return card, lay

    def _build_ui(self) -> None:
        root = QWidget()
        root.setObjectName("rootWidget")
        self.setCentralWidget(root)
        main = QVBoxLayout(root)
        main.setContentsMargins(14, 12, 14, 10)
        main.setSpacing(9)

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

        badge_row = QHBoxLayout()
        self.b_f9 = QLabel("⏸ F9: VYPNUTO")
        self.b_bridge = QLabel("Prohlížeč: čekám")
        self.b_att = QLabel("Oslabení: ?")
        self.b_fights = QLabel("Bojů: 0")
        for b in (self.b_f9, self.b_bridge, self.b_att, self.b_fights):
            b.setProperty("class", "badge")
            badge_row.addWidget(b)
        badge_row.addStretch(1)
        hdr_lay.addLayout(badge_row)

        self.lbl_status = QLabel("Připraveno — čekám na otevření Cechovních bitev.")
        self.lbl_status.setWordWrap(True)
        f_bold = QFont("Segoe UI", 10)
        f_bold.setBold(True)
        self.lbl_status.setFont(f_bold)
        hdr_lay.addWidget(self.lbl_status)

        self.lbl_sub = QLabel("Zkratky: F9 Start/Pauza • F8 Doraz LT • F7 Kalibrace CB • Ctrl+Esc STOP")
        self.lbl_sub.setProperty("class", "sub")
        hdr_lay.addWidget(self.lbl_sub)
        main.addWidget(hdr_card)

        act_card, act_lay = self._make_card()
        r1 = QHBoxLayout()
        self.btn_f9 = QPushButton("▶ Zapnout F9 Autopilota")
        self.btn_f9.setObjectName("btnPrimary")
        self.btn_f9.clicked.connect(lambda: self.engine.set_auto_toggle(None, from_remote=True))
        self.btn_stop = QPushButton("🛑 Nouzový STOP (Ctrl+Esc)")
        self.btn_stop.setObjectName("btnDanger")
        self.btn_stop.clicked.connect(lambda: self.engine.emergency_stop("Tlačítko PC"))
        r1.addWidget(self.btn_f9, 1)
        r1.addWidget(self.btn_stop, 1)
        act_lay.addLayout(r1)

        r_cb = QHBoxLayout()
        self.btn_enter_cb = QPushButton("⚔️ Vstoupit do CB z města")
        self.btn_enter_cb.setObjectName("btnEnterCb")
        self.btn_enter_cb.clicked.connect(lambda: threading.Thread(target=self.engine.enter_cb_from_city, daemon=True).start())
        self.btn_calib_cb = QPushButton("🎯 Kalibrovat budovu CB (F7)")
        self.btn_calib_cb.clicked.connect(lambda: threading.Thread(target=self.engine.calibrate_cb_building, daemon=True).start())
        r_cb.addWidget(self.btn_enter_cb, 1)
        r_cb.addWidget(self.btn_calib_cb, 1)
        act_lay.addLayout(r_cb)

        r2 = QHBoxLayout()
        self.btn_wake = QPushButton("🌐 Probudit / Spustit Chrome s FoE")
        self.btn_wake.clicked.connect(lambda: self.engine.wake_or_launch_foe())
        self.btn_lt = QPushButton("🧭 Srovnat mapu na LT (F8)")
        self.btn_lt.clicked.connect(lambda: threading.Thread(target=self.engine.align_map_lt_manual, daemon=True).start())
        r2.addWidget(self.btn_wake, 1)
        r2.addWidget(self.btn_lt, 1)
        act_lay.addLayout(r2)

        r3 = QHBoxLayout()
        self.btn_mode = QPushButton("🎯 Cíl: JEN TERČE")
        self.btn_mode.clicked.connect(self._toggle_browser_mode)
        self.btn_unl = QPushButton("♾️ Bez limitů: VYP")
        self.btn_unl.clicked.connect(self._toggle_browser_unl)
        self.btn_camps = QPushButton("🏰 Oblehy: VYP")
        self.btn_camps.clicked.connect(self._toggle_browser_camps)
        for b in (self.btn_mode, self.btn_unl, self.btn_camps):
            r3.addWidget(b, 1)
        act_lay.addLayout(r3)
        main.addWidget(act_card)

        cfg_card, cfg_lay = self._make_card()
        lbl_vpn_t = QLabel("📱 Mobilní dispečink (Android APK & VPN) & Chování na pozadí")
        lbl_vpn_t.setProperty("class", "secTitle")
        cfg_lay.addWidget(lbl_vpn_t)

        vpn_row = QHBoxLayout()
        urls = self.server.get_lan_urls()
        self.vpn_url_str = urls[0] if urls else f"http://127.0.0.1:{self.server.port}"
        self.ed_vpn = QLineEdit("  |  ".join(urls))
        self.ed_vpn.setReadOnly(True)
        btn_copy = QPushButton("📋 Kopírovat URL")
        btn_copy.clicked.connect(self._copy_vpn_url)
        btn_open_web = QPushButton("🌍 Otevřít web")
        btn_open_web.clicked.connect(lambda: webbrowser.open(f"http://127.0.0.1:{self.server.port}"))
        vpn_row.addWidget(self.ed_vpn, 1)
        vpn_row.addWidget(btn_copy)
        vpn_row.addWidget(btn_open_web)
        cfg_lay.addLayout(vpn_row)

        self.chk_wake = QCheckBox("Automaticky vytáhnout okno Chrome z pozadí před bojem / odemčením terče")
        self.chk_wake.setChecked(bool(self.engine.config.get("auto_wake_browser", True)))
        self.chk_wake.toggled.connect(self._save_local_opts)
        cfg_lay.addWidget(self.chk_wake)

        self.chk_min_after = QCheckBox("Po skončení boje a přechodu do čekání okno Chrome opět minimalizovat")
        self.chk_min_after.setChecked(bool(self.engine.config.get("auto_minimize_after_fight", False)))
        self.chk_min_after.toggled.connect(self._save_local_opts)
        cfg_lay.addWidget(self.chk_min_after)

        url_row = QHBoxLayout()
        url_row.addWidget(QLabel("Výchozí URL světa FoE:"))
        self.ed_foe_url = QLineEdit(str(self.engine.config.get("default_foe_url") or ""))
        self.ed_foe_url.editingFinished.connect(self._save_local_opts)
        url_row.addWidget(self.ed_foe_url, 1)
        cfg_lay.addLayout(url_row)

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
        btn_push_lim = QPushButton("💾 Poslat limity do hry")
        btn_push_lim.clicked.connect(self._push_limits_to_browser)
        lim_row.addWidget(btn_push_lim)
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
        log_lay.addWidget(self.txt_log, 1)
        main.addWidget(log_card, 1)

        foot = QHBoxLayout()
        lbl_copy = QLabel("© 2026 Created by Pavel Mareš  •  Zavření křížkem schová dispečera do lišty u hodin")
        lbl_copy.setProperty("class", "sub")
        foot.addWidget(lbl_copy, 1)
        btn_quit = QPushButton("✖ Ukončit program")
        btn_quit.clicked.connect(self.quit_completely)
        foot.addWidget(btn_quit)
        main.addLayout(foot)

    def _setup_tray(self) -> None:
        self.tray = QSystemTrayIcon(self.app_icon, self)
        self.tray.setToolTip("PM CB Dispečer — FoE Autopilot")
        menu = QMenu()
        act_f9 = QAction("▶ Zapnout / Pozastavit F9", self)
        act_f9.triggered.connect(lambda: self.engine.set_auto_toggle(None, from_remote=True))
        menu.addAction(act_f9)
        act_enter = QAction("⚔️ Vstoupit do CB z města", self)
        act_enter.triggered.connect(lambda: threading.Thread(target=self.engine.enter_cb_from_city, daemon=True).start())
        menu.addAction(act_enter)
        act_stop = QAction("🛑 Nouzový STOP", self)
        act_stop.triggered.connect(lambda: self.engine.emergency_stop("Tray menu"))
        menu.addAction(act_stop)
        act_wake = QAction("🌐 Probudit / Spustit Chrome s FoE", self)
        act_wake.triggered.connect(lambda: self.engine.wake_or_launch_foe())
        menu.addAction(act_wake)
        menu.addSeparator()
        act_show = QAction("🪟 Otevřít okno dispečera", self)
        act_show.triggered.connect(self.restore_from_tray)
        menu.addAction(act_show)
        act_quit = QAction("✖ Ukončit PM CB Dispečer", self)
        act_quit.triggered.connect(self.quit_completely)
        menu.addAction(act_quit)
        self.tray.setContextMenu(menu)
        self.tray.activated.connect(self._on_tray_activated)
        self.tray.show()

    def _on_tray_activated(self, reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self.restore_from_tray()

    def restore_from_tray(self) -> None:
        self.showNormal()
        self.raise_()
        self.activateWindow()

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
        self.engine.log(f"Zkopirovana VPN adresa pro mobil: {self.vpn_url_str}")

    def _save_local_opts(self) -> None:
        self.engine.config["auto_wake_browser"] = self.chk_wake.isChecked()
        self.engine.config["auto_minimize_after_fight"] = self.chk_min_after.isChecked()
        url = self.ed_foe_url.text().strip()
        if url:
            self.engine.config["default_foe_url"] = url
        self.engine.save_config()

    def _toggle_browser_mode(self) -> None:
        self.engine.queue_browser_patch({"fightUnmarked": not bool(self.engine.telemetry.get("fightUnmarked"))})

    def _toggle_browser_unl(self) -> None:
        self.engine.queue_browser_patch({"ignoreLimits": not bool(self.engine.telemetry.get("ignoreLimits"))})

    def _toggle_browser_camps(self) -> None:
        self.engine.queue_browser_patch({"autoBuildCamps": not bool(self.engine.telemetry.get("autoBuildCamps"))})

    def _push_limits_to_browser(self) -> None:
        self.engine.queue_browser_patch({"maxPenalty": self.sp_pen.value(), "maxAttrition": self.sp_att.value()})
        self.engine.log(f"Odeslany nove limity do prohlizece: postih {self.sp_pen.value()} %, osl. {self.sp_att.value()}")

    def refresh_ui(self) -> None:
        s = self.engine.get_status_snapshot()
        t = s.get("telemetry") or {}
        on = bool(s.get("autoToggle"))
        cfg = s.get("config") or {}

        self.b_f9.setText("🟢 F9: ZAPNUTO" if on else "⏸ F9: VYPNUTO")
        if s.get("bridgeOnline"):
            self.b_bridge.setText(f"🔗 Most: {t.get('worldLabel') or 'Spojeno'}")
        elif s.get("foeWindowFound"):
            self.b_bridge.setText("🪟 Okno FoE (titulek)")
        else:
            self.b_bridge.setText("⚪ FoE zavřeno")

        att = t.get("attrition") if t.get("attrition") is not None else "?"
        lim = "∞" if t.get("ignoreLimits") else (t.get("maxAttrition") or "?")
        sea = f" • 🏁 {t['seasonRemainingTxt']}" if t.get("seasonRemainingTxt") else ""
        self.b_att.setText(f"Oslabení: {att}/{lim}{sea}")
        camps = f" • 🏰 {t['sessionCampsBuilt']}" if t.get("sessionCampsBuilt") else ""
        self.b_fights.setText(f"Bojů: {t.get('sessionFights') or 0}{camps}")

        self.lbl_status.setText(str(t.get("statusText") or s.get("engineNote") or s.get("cmd")))
        mon = s.get("monitor") or {}
        fg_txt = "v popředí" if s.get("foeForeground") else ("na pozadí" if s.get("foeWindowFound") else "neběží")
        cb_xy = f"{cfg.get('cb_entry_x', 1155)},{cfg.get('cb_entry_y', 505)}"
        self.lbl_sub.setText(f"Chrome: {fg_txt} • CB bod ({cb_xy}) • Monitor ({mon.get('x', 0)},{mon.get('y', 0)}) • Povel: {s.get('cmd')}")

        if (self.btn_f9.property("armed") == "true") != on:
            self.btn_f9.setProperty("armed", "true" if on else "false")
            self.btn_f9.setText("⏸ Pozastavit F9 Autopilota" if on else "▶ Zapnout F9 Autopilota")
            self.btn_f9.style().unpolish(self.btn_f9)
            self.btn_f9.style().polish(self.btn_f9)

        in_cb = bool(s.get("inCbMap"))
        self.btn_enter_cb.setText("✅ Mapa CB je otevřená" if in_cb else "⚔️ Vstoupit do CB z města")
        self.btn_mode.setText("🗺️ Cíl: VŠECHNY OTEVŘENÉ" if t.get("fightUnmarked") else "🎯 Cíl: JEN TERČE")
        self.btn_unl.setText("♾️ Bez limitů: ZAP" if t.get("ignoreLimits") else "♾️ Bez limitů: VYP")
        self.btn_camps.setText("🏰 Oblehy: ZAP" if t.get("autoBuildCamps") else "🏰 Oblehy: VYP")

        if not self.sp_pen.hasFocus() and t.get("maxPenalty") is not None:
            self.sp_pen.setValue(int(t["maxPenalty"]))
        if not self.sp_att.hasFocus() and t.get("maxAttrition") is not None:
            self.sp_att.setValue(int(t["maxAttrition"]))

        logs_joined = "\n".join(s.get("logs") or [])
        if logs_joined != self._last_log_sig:
            self._last_log_sig = logs_joined
            self.txt_log.setPlainText(logs_joined)
            sb = self.txt_log.verticalScrollBar()
            if sb is not None:
                sb.setValue(sb.maximum())

    def closeEvent(self, event: Any) -> None:
        if self._force_quit or not self.tray.isVisible():
            event.accept()
            return
        event.ignore()
        self.hide()
        self.tray.showMessage(
            "PM CB Dispečer běží na pozadí",
            "Server pro mobilní APK i klávesy F9/F7 zůstávají aktivní v liště u hodin.",
            QSystemTrayIcon.MessageIcon.Information,
            2200,
        )

    def quit_completely(self) -> None:
        self._force_quit = True
        self._timer.stop()
        self.tray.hide()
        self.server.shutdown()
        self.engine.shutdown()
        QApplication.quit()
