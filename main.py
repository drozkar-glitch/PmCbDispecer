# STAVITEL_WIN_APP: PmCbDispecer
"""Vstupni bod aplikace PM CB Dispecer (Windows 11 Autopilot CB + KI + lokalni VPN server pro FoE)."""

from __future__ import annotations

import ctypes
import os
import socket
import sys
import time
import urllib.request

IS_WIN = sys.platform == "win32"


def enable_per_monitor_dpi_awareness() -> None:
    """Zajisti 1:1 fyzicke pixely (1920x1080) pro BitBlt i SetCursorPos na vsech monitorech."""
    if not IS_WIN:
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("cz.mares.pmcbdispecer")
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        return
    except Exception:
        pass
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)
        return
    except Exception:
        pass
    try:
        ctypes.windll.user32.SetProcessDPIAware()
    except Exception:
        pass


def is_port_already_active(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.25)
        return s.connect_ex(("127.0.0.1", int(port))) == 0


def ensure_app_icon_path() -> str:
    base_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    ico_path = os.path.join(base_dir, "assets", "app.ico")
    if os.path.isfile(ico_path):
        return ico_path
    try:
        from icon_gen import generate_icons

        ico_gen, _ = generate_icons(base_dir)
        return ico_gen
    except Exception:
        return ico_path


def main() -> int:
    app_dir = os.path.dirname(os.path.abspath(sys.executable if getattr(sys, "frozen", False) else __file__))
    try:
        os.chdir(app_dir)
    except OSError:
        pass

    enable_per_monitor_dpi_awareness()

    from PyQt6.QtCore import QTimer
    from PyQt6.QtGui import QIcon
    from PyQt6.QtWidgets import QApplication, QMessageBox, QSystemTrayIcon

    from src.app_updater import sync_windows_autostart
    from src.autopilot_engine import AutopilotEngine
    from src.browser_watchdog import BrowserWatchdog
    from src.cb_trial_starter import CbTrialStarter
    from src.gui_window import DispecerMainWindow
    from src.ki_autopilot import KiAutopilot
    from src.server_api import LocalDispatchServer

    app = QApplication(sys.argv)
    app.setApplicationName("PM CB Dispečer")
    app.setOrganizationName("Pavel Mareš")
    app.setQuitOnLastWindowClosed(False)

    ico_path = ensure_app_icon_path()
    app_icon = QIcon(ico_path) if os.path.isfile(ico_path) else QIcon()
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)

    engine = AutopilotEngine()
    if "autostart_windows" not in engine.config:
        engine.config["autostart_windows"] = True
        engine.save_config()
    sync_windows_autostart(bool(engine.config.get("autostart_windows", True)))
    just_updated_ver = str(engine.config.pop("just_updated_to", "") or "").strip()
    resume_state = engine.config.pop("resume_after_update", None)
    if just_updated_ver or resume_state is not None:
        engine.save_config()

    watchdog = BrowserWatchdog(engine)
    ki_auto = KiAutopilot(engine)
    cb_trial = CbTrialStarter(engine)
    port = int(engine.config.get("port") or 17580)

    if is_port_already_active(port):
        try:
            urllib.request.urlopen(f"http://127.0.0.1:{port}/api/status", timeout=0.6).read()
            QMessageBox.information(
                None,
                "PM CB Dispečer již běží",
                f"PM CB Dispečer už běží na pozadí (port {port}).\nNajdeš ho v liště u hodin (System Tray).",
            )
            return 0
        except Exception:
            port += 1

    server = LocalDispatchServer(engine, host="0.0.0.0", port=port)
    try:
        bound_port = server.start()
    except OSError:
        server = LocalDispatchServer(engine, host="0.0.0.0", port=0)
        bound_port = server.start()

    engine.log(f"VPN web server bezi na portu {bound_port} ({', '.join(server.get_lan_urls())})")
    engine.start()
    watchdog.start()
    ki_auto.start()
    cb_trial.start()

    if isinstance(resume_state, dict) and (time.time() - float(resume_state.get("ts") or 0.0)) < 180.0:
        res_act_w = str(resume_state.get("active_world") or "").strip()
        if res_act_w:
            engine._set_active_world_quiet(res_act_w)
        res_watched = [str(w).strip() for w in (resume_state.get("watched_worlds") or []) if str(w).strip()]
        if res_watched:
            for rw in res_watched:
                engine.scheduler._arm_world_internal(
                    rw,
                    notify_browser=True,
                    source="Obnova po aktualizaci",
                    beep=False,
                    wake_display=False,
                )
        elif resume_state.get("ki_active"):
            ki_auto.set_active(
                True,
                world=res_act_w or engine.active_world,
                reason="Obnova po aktualizaci",
                silent_beep=True,
            )
        if resume_state.get("cbt_armed") and not res_watched:
            raw_cbt_ws = resume_state.get("cbt_worlds")
            cbt_ws = [str(x).strip() for x in raw_cbt_ws if str(x).strip()] if isinstance(raw_cbt_ws, list) else None
            cb_trial.arm(
                str(resume_state.get("cbt_world") or "H"),
                int(resume_state.get("cbt_trial") or 50),
                worlds=cbt_ws,
                silent=True,
                source="Obnova po aktualizaci",
            )

    if not cb_trial.armed:
        cb_trial.restore_persisted_arm_if_needed()

    win = DispecerMainWindow(engine, server, app_icon)
    if "--show" in sys.argv:
        win.show()
    elif just_updated_ver:
        resumed_f9 = engine.get_watched_worlds()
        tray_note = (
            f"Nová verze běží u hodin — pokračuji v hlídání F9: {', '.join(resumed_f9)}."
            if resumed_f9
            else (
                "Nová verze běží u hodin — pokračuji v KI Automatu."
                if ki_auto.active
                else (
                    f"Nová verze běží u hodin — naplánovaný start CB ({cb_trial._format_queue_summary()}) zůstává aktivní."
                    if cb_trial.armed
                    else "Nová verze běží schovaná na pozadí v liště u hodin."
                )
            )
        )
        QTimer.singleShot(
            900,
            lambda msg_txt=tray_note: (
                win.tray.showMessage(
                    f"PM CB Dispečer aktualizován (v{just_updated_ver})",
                    msg_txt,
                    QSystemTrayIcon.MessageIcon.Information,
                    3000,
                )
                if win.tray.isVisible()
                else None
            ),
        )

    exit_code = app.exec()
    cb_trial.shutdown()
    ki_auto.shutdown()
    watchdog.shutdown()
    server.shutdown()
    engine.shutdown()
    return int(exit_code)


if __name__ == "__main__":
    raise SystemExit(main())
