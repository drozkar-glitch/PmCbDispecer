# STAVITEL_WIN_APP: PmCbDispecer
"""Lokalni HTTP dispecer a Chrome PWA server pro most 127.0.0.1, spravu svetu A-H, CB, KI, udrzbu Chrome a mobilni APK."""

from __future__ import annotations

import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import os
import socket
import sys
import threading
from typing import Any
from urllib.parse import parse_qs, urlparse
from PIL import Image, ImageDraw

from src.mobile_web_html import FAVICON_SVG, MOBILE_WEB_HTML, PWA_SW_JS
from src.worlds_meta import build_jsonp_world_tagger_js

_ICON_CACHE: dict[int, bytes] = {}


def get_lan_ipv4_list() -> list[str]:
    ips: list[str] = []
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            primary = s.getsockname()[0]
            if primary and not primary.startswith("127."):
                ips.append(primary)
    except Exception:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    except Exception:
        pass
    return ips or ["127.0.0.1"]


def _make_placeholder_jpeg(text: str) -> bytes:
    im = Image.new("RGB", (640, 360), (15, 23, 42))
    dr = ImageDraw.Draw(im)
    dr.rounded_rectangle((24, 24, 616, 336), radius=18, outline=(56, 189, 248), width=2)
    dr.text((48, 165), text, fill=(226, 232, 240))
    out = io.BytesIO()
    im.save(out, format="JPEG", quality=72)
    return out.getvalue()


def _get_pwa_icon_png(size: int) -> bytes:
    sz = 512 if size >= 512 else 192
    if sz in _ICON_CACHE:
        return _ICON_CACHE[sz]

    base_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    src_img: Image.Image | None = None
    for cand in (
        os.path.join(base_dir, "assets", "icon.png"),
        os.path.join(base_dir, "assets", "app.ico"),
    ):
        if os.path.isfile(cand):
            try:
                src_img = Image.open(cand).convert("RGBA")
                break
            except Exception:
                src_img = None

    canvas = Image.new("RGBA", (sz, sz), (11, 17, 32, 255))
    if src_img is not None:
        pad = int(round(sz * 0.06))
        inner = sz - 2 * pad
        resized = src_img.resize((inner, inner), Image.Resampling.LANCZOS)
        canvas.alpha_composite(resized, (pad, pad))
    else:
        dr = ImageDraw.Draw(canvas)
        m = int(round(sz * 0.08))
        dr.rounded_rectangle(
            (m, m, sz - m, sz - m),
            radius=int(round(sz * 0.22)),
            fill=(21, 36, 64, 255),
            outline=(56, 189, 248, 255),
            width=max(2, sz // 32),
        )
        cx = sz // 2
        sh_out = [
            (cx, int(sz * 0.19)), (int(sz * 0.75), int(sz * 0.28)),
            (int(sz * 0.72), int(sz * 0.56)), (cx, int(sz * 0.81)),
            (int(sz * 0.28), int(sz * 0.56)), (int(sz * 0.25), int(sz * 0.28)),
        ]
        sh_in = [
            (cx, int(sz * 0.25)), (int(sz * 0.68), int(sz * 0.32)),
            (int(sz * 0.66), int(sz * 0.54)), (cx, int(sz * 0.74)),
            (int(sz * 0.34), int(sz * 0.54)), (int(sz * 0.32), int(sz * 0.32)),
        ]
        dr.polygon(sh_out, fill=(245, 158, 11, 255))
        dr.polygon(sh_in, fill=(14, 116, 144, 255))
        r_gem = int(round(sz * 0.11))
        cy = int(round(sz * 0.49))
        dr.ellipse((cx - r_gem, cy - r_gem, cx + r_gem, cy + r_gem), fill=(16, 185, 129, 255))

    out = io.BytesIO()
    canvas.convert("RGB").save(out, format="PNG", optimize=True)
    raw = out.getvalue()
    _ICON_CACHE[sz] = raw
    return raw


def _build_pwa_manifest() -> dict[str, Any]:
    return {
        "id": "/",
        "name": "PM CB Dispečer",
        "short_name": "CB Dispečer",
        "description": "Dálkový dispečink více světů FoE Cechovních bitev a Kvantových invazí přes domácí Wi-Fi a VPN.",
        "lang": "cs",
        "start_url": "/",
        "scope": "/",
        "display": "standalone",
        "orientation": "portrait",
        "background_color": "#0b1120",
        "theme_color": "#0b1120",
        "icons": [
            {"src": "/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "any"},
            {"src": "/icon-192.png", "sizes": "192x192", "type": "image/png", "purpose": "maskable"},
            {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "any"},
            {"src": "/icon-512.png", "sizes": "512x512", "type": "image/png", "purpose": "maskable"},
            {"src": "/favicon.svg", "sizes": "any", "type": "image/svg+xml", "purpose": "any"},
        ],
    }


class LocalDispatchServer:
    """Threadovany HTTP server pro prohlizecovy most 127.0.0.1 i nativni Android APK pres Wi-Fi a VPN."""

    def __init__(self, engine: Any, host: str = "0.0.0.0", port: int = 17580) -> None:
        self.engine = engine
        self.host = host
        self.port = int(port)
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._web_bytes = MOBILE_WEB_HTML.encode("utf-8")

    def get_lan_urls(self) -> list[str]:
        return [f"http://{ip}:{self.port}" for ip in get_lan_ipv4_list()]

    def start(self) -> int:
        engine_ref = self.engine
        server_ref = self
        lan_ips = get_lan_ipv4_list()
        if lan_ips and lan_ips[0] != "127.0.0.1":
            engine_ref.refresh_wol_info_async(lan_ips[0])

        class _DispatchHTTPServer(ThreadingHTTPServer):
            daemon_threads = True
            allow_reuse_address = True

        class Handler(BaseHTTPRequestHandler):
            timeout = 10

            def log_message(self, _format: str, *_args: Any) -> None:
                return

            def _send_cors(self) -> None:
                origin = self.headers.get("Origin") or "*"
                self.send_header("Access-Control-Allow-Origin", origin)
                self.send_header("Vary", "Origin")
                self.send_header("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
                self.send_header("Access-Control-Allow-Headers", "Content-Type")
                self.send_header("Access-Control-Allow-Private-Network", "true")
                self.send_header("Cache-Control", "no-store")

            def _reply_bytes(self, raw: bytes, ctype: str, extra_headers: dict[str, str] | None = None) -> None:
                self.send_response(200)
                self._send_cors()
                self.send_header("Content-Type", ctype)
                if extra_headers:
                    for hk, hv in extra_headers.items():
                        self.send_header(hk, hv)
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _reply_json(self, obj: dict[str, Any], code: int = 200) -> None:
                raw = json.dumps(obj, ensure_ascii=False).encode("utf-8")
                self.send_response(code)
                self._send_cors()
                self.send_header("Content-Type", "application/json; charset=utf-8")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_OPTIONS(self) -> None:
                self.send_response(204)
                self._send_cors()
                self.end_headers()

            def do_GET(self) -> None:
                parsed = urlparse(self.path)
                path = parsed.path

                if path in ("/", "/index.html"):
                    self._reply_bytes(server_ref._web_bytes, "text/html; charset=utf-8")
                    return
                if path in ("/manifest.webmanifest", "/manifest.json"):
                    raw = json.dumps(_build_pwa_manifest(), ensure_ascii=False).encode("utf-8")
                    self._reply_bytes(raw, "application/manifest+json; charset=utf-8")
                    return
                if path == "/sw.js":
                    self._reply_bytes(
                        PWA_SW_JS.encode("utf-8"),
                        "application/javascript; charset=utf-8",
                        {"Service-Worker-Allowed": "/"},
                    )
                    return
                if path in ("/icon-192.png", "/apple-touch-icon.png"):
                    self._reply_bytes(_get_pwa_icon_png(192), "image/png")
                    return
                if path == "/icon-512.png":
                    self._reply_bytes(_get_pwa_icon_png(512), "image/png")
                    return
                if path == "/favicon.svg":
                    self._reply_bytes(FAVICON_SVG.encode("utf-8"), "image/svg+xml")
                    return
                if path == "/api/status":
                    qs = parse_qs(parsed.query)
                    req_world = (qs.get("world") or [""])[0].strip() or None
                    snap = engine_ref.get_status_snapshot(requested_world=req_world)
                    snap["lanUrls"] = server_ref.get_lan_urls()
                    self._reply_json(snap)
                    return
                if path == "/api/ping":
                    qs = parse_qs(parsed.query)
                    d_b64 = (qs.get("d") or [""])[0]
                    cb_name = (qs.get("cb") or [""])[0]
                    res: dict[str, Any] = {"ok": True, "patch": {"pcAutoToggle": engine_ref.auto_toggle}}
                    res_world = ""
                    if d_b64:
                        try:
                            pad = d_b64 + ("=" * ((4 - len(d_b64) % 4) % 4))
                            payload = json.loads(base64.urlsafe_b64decode(pad.encode("ascii")).decode("utf-8"))
                            if isinstance(payload, dict):
                                res = engine_ref.ingest_telemetry(payload)
                                res_world = str(res.get("world") or "")
                        except Exception:
                            pass
                    if cb_name and cb_name.isidentifier():
                        tag_js = build_jsonp_world_tagger_js(res_world) if res_world else ""
                        js = f"{tag_js}window.{cb_name} && window.{cb_name}({json.dumps(res, ensure_ascii=False)});".encode(
                            "utf-8"
                        )
                        self._reply_bytes(js, "application/javascript; charset=utf-8")
                        return
                    self._reply_json(res)
                    return
                if path == "/api/rc_step":
                    qs = parse_qs(parsed.query)
                    d_b64 = (qs.get("d") or [""])[0]
                    cb_name = (qs.get("cb") or [""])[0]
                    req_obj: dict[str, Any] = {"op": "ping"}
                    if d_b64:
                        try:
                            pad = d_b64 + ("=" * ((4 - len(d_b64) % 4) % 4))
                            dec = json.loads(base64.urlsafe_b64decode(pad.encode("ascii")).decode("utf-8"))
                            if isinstance(dec, dict):
                                req_obj = dec
                        except Exception:
                            pass
                    rc_p = getattr(engine_ref, "rc_placer", None)
                    res_rc = rc_p.handle_step(req_obj) if rc_p is not None else {"ok": False, "reason": "unavailable"}
                    if cb_name and cb_name.isidentifier():
                        js = f"window.{cb_name} && window.{cb_name}({json.dumps(res_rc, ensure_ascii=False)});".encode("utf-8")
                        self._reply_bytes(js, "application/javascript; charset=utf-8")
                        return
                    self._reply_json(res_rc)
                    return
                if path == "/api/screenshot.jpg":
                    jpg = engine_ref.capture_preview_jpeg()
                    if not jpg:
                        jpg = _make_placeholder_jpeg("PM CB Dispecer — nahled obrazovky PC")
                    self._reply_bytes(jpg, "image/jpeg")
                    return

                self._reply_json({"ok": False, "error": "Not found"}, code=404)

            def do_POST(self) -> None:
                parsed = urlparse(self.path)
                ln = int(self.headers.get("Content-Length") or "0")
                raw = self.rfile.read(min(ln, 524288)) if ln > 0 else b"{}"
                try:
                    data = json.loads(raw.decode("utf-8"))
                    if not isinstance(data, dict):
                        data = {}
                except Exception:
                    data = {}

                if parsed.path == "/api/telemetry":
                    self._reply_json(engine_ref.ingest_telemetry(data))
                    return

                if parsed.path == "/api/rc_step":
                    rc_p = getattr(engine_ref, "rc_placer", None)
                    res_rc = rc_p.handle_step(data) if rc_p is not None else {"ok": False, "reason": "unavailable"}
                    self._reply_json(res_rc)
                    return

                if parsed.path == "/api/action":
                    act = str(data.get("action") or "")
                    w_arg = str(data.get("world") or "").strip() or None
                    wd = getattr(engine_ref, "watchdog", None)
                    ki = getattr(engine_ref, "ki", None)
                    cbt = getattr(engine_ref, "cb_trial", None)

                    if act == "select_world":
                        chosen = engine_ref.select_world(w_arg, focus_window=bool(data.get("focusWindow", True)))
                        self._reply_json({"ok": True, "activeWorld": chosen})
                        return
                    if act == "open_world_window":
                        res_o = engine_ref.open_world_window(
                            w_arg,
                            url=str(data.get("url") or "").strip() or None,
                            new_window=bool(data.get("newWindow", True)),
                        )
                        self._reply_json({"ok": True, "result": res_o, "activeWorld": engine_ref.active_world})
                        return
                    if act == "toggle_auto":
                        st = engine_ref.set_auto_toggle(None, from_remote=True, world=w_arg)
                        self._reply_json({"ok": True, "autoToggle": st})
                        return
                    if act == "set_auto":
                        st = engine_ref.set_auto_toggle(bool(data.get("enabled")), from_remote=True, world=w_arg)
                        self._reply_json({"ok": True, "autoToggle": st})
                        return
                    if act == "emergency_stop":
                        engine_ref.emergency_stop("Mobil APK/VPN")
                        self._reply_json({"ok": True})
                        return
                    if act == "wake_foe":
                        res_w = engine_ref.wake_or_launch_foe(
                            world=w_arg,
                            url=str(data.get("url") or "").strip() or None,
                        )
                        self._reply_json({"ok": True, "result": res_w})
                        return
                    if act == "save_cb_trial":
                        if cbt is not None:
                            ltr, tr = cbt.save_world_trial(w_arg, data.get("trial"))
                            self._reply_json({"ok": True, "world": ltr, "trial": tr, "cbTrial": cbt.get_status_dict()})
                        else:
                            self._reply_json({"ok": False, "error": "CB Trial starter unavailable"}, code=503)
                        return
                    if act == "arm_cb_trial":
                        if cbt is not None:
                            raw_worlds = data.get("worlds")
                            w_list = [str(x).strip() for x in raw_worlds if str(x).strip()] if isinstance(raw_worlds, list) else None
                            st_cbt = cbt.arm(w_arg, data.get("trial"), worlds=w_list)
                            self._reply_json({"ok": True, "cbTrial": st_cbt})
                        else:
                            self._reply_json({"ok": False, "error": "CB Trial starter unavailable"}, code=503)
                        return
                    if act == "toggle_cb_trial_world":
                        if cbt is not None:
                            inc = data.get("included") if isinstance(data.get("included"), bool) else None
                            st_cbt = cbt.set_world_in_queue(w_arg or "H", included=inc, trial=data.get("trial"))
                            self._reply_json({"ok": True, "cbTrial": st_cbt})
                        else:
                            self._reply_json({"ok": False, "error": "CB Trial starter unavailable"}, code=503)
                        return
                    if act == "disarm_cb_trial":
                        if cbt is not None:
                            st_cbt = cbt.disarm(reason="Zrušeno uživatelem")
                            self._reply_json({"ok": True, "cbTrial": st_cbt})
                        else:
                            self._reply_json({"ok": False, "error": "CB Trial starter unavailable"}, code=503)
                        return
                    if act == "set_next_day_trial":
                        if cbt is not None:
                            res_nd = cbt.trigger_next_day_trial_async(w_arg, data.get("trial"))
                            self._reply_json(res_nd, code=200 if res_nd.get("ok", True) else 409)
                        else:
                            self._reply_json({"ok": False, "error": "CB Trial starter unavailable"}, code=503)
                        return
                    if act == "enter_cb":
                        threading.Thread(target=engine_ref.enter_cb_from_city, args=(w_arg,), daemon=True).start()
                        self._reply_json({"ok": True, "result": "entering_cb"})
                        return
                    if act == "calibrate_cb":
                        threading.Thread(target=engine_ref.calibrate_cb_building, args=(w_arg,), daemon=True).start()
                        self._reply_json({"ok": True, "result": "calibrating_cb"})
                        return
                    if act == "align_lt":
                        threading.Thread(target=engine_ref.align_map_lt_manual, args=(w_arg,), daemon=True).start()
                        self._reply_json({"ok": True})
                        return
                    if act == "enter_ki":
                        if ki is not None:
                            threading.Thread(target=ki.enter_ki_from_city, args=(w_arg,), daemon=True).start()
                            self._reply_json({"ok": True, "result": "entering_ki"})
                        else:
                            self._reply_json({"ok": False, "error": "KI module unavailable"}, code=503)
                        return
                    if act == "calibrate_ki":
                        if ki is not None:
                            threading.Thread(target=ki.calibrate_ki_portal, args=(w_arg,), daemon=True).start()
                            self._reply_json({"ok": True, "result": "calibrating_ki"})
                        else:
                            self._reply_json({"ok": False, "error": "KI module unavailable"}, code=503)
                        return
                    if act == "toggle_ki":
                        if ki is not None:
                            st_ki = ki.set_active(None, world=w_arg)
                            self._reply_json({"ok": True, "kiActive": st_ki, "ki": ki.get_status_dict(w_arg)})
                        else:
                            self._reply_json({"ok": False, "error": "KI module unavailable"}, code=503)
                        return
                    if act == "set_ki":
                        if ki is not None:
                            st_ki = ki.set_active(bool(data.get("enabled")), world=w_arg)
                            self._reply_json({"ok": True, "kiActive": st_ki, "ki": ki.get_status_dict(w_arg)})
                        else:
                            self._reply_json({"ok": False, "error": "KI module unavailable"}, code=503)
                        return
                    if act == "remote_click":
                        try:
                            nx = float(data.get("nx", 0.5))
                            ny = float(data.get("ny", 0.5))
                        except Exception:
                            nx, ny = 0.5, 0.5
                        if ki is not None:
                            res_rc = ki.perform_remote_click(nx, ny, world=w_arg)
                            self._reply_json(res_rc)
                        else:
                            hwnd, _, _ = engine_ref.ctrl.find_foe_window(engine_ref.resolve_world(w_arg))
                            mx, my, mw, mh = engine_ref.ctrl.get_monitor_rect(hwnd)
                            lx = max(2, min(mw - 3, int(round(max(0.0, min(1.0, nx)) * mw))))
                            ly = max(2, min(mh - 3, int(round(max(0.0, min(1.0, ny)) * mh))))
                            engine_ref.ctrl.wake_displays()
                            engine_ref.ctrl.click_at(mx + lx, my + ly, hold_ms=22)
                            self._reply_json({"ok": True, "x": lx, "y": ly})
                        return
                    if act == "browser_patch":
                        patch = data.get("patch")
                        if isinstance(patch, dict):
                            engine_ref.queue_browser_patch(patch, world=w_arg)
                        self._reply_json({"ok": True, "profile": engine_ref.get_world_profile(w_arg)})
                        return
                    if act == "update_world_profile":
                        patch = data.get("patch") if isinstance(data.get("patch"), dict) else data
                        prof = engine_ref.update_world_profile(w_arg, patch, push_to_browser=True)
                        self._reply_json({"ok": True, "world": engine_ref.resolve_world(w_arg), "profile": prof})
                        return
                    if act == "toggle_world_ally":
                        try:
                            gid = int(data.get("guildId") or 0)
                        except Exception:
                            gid = 0
                        en_arg = data.get("enabled") if isinstance(data.get("enabled"), bool) else None
                        res_al = engine_ref.toggle_world_ally_guild(w_arg, gid, enabled=en_arg)
                        self._reply_json(res_al, code=200 if res_al.get("ok", True) else 400)
                        return
                    if act == "clear_world_allies":
                        res_cl = engine_ref.toggle_world_ally_guild(w_arg, 0, enabled=False)
                        self._reply_json(res_cl)
                        return
                    if act == "move_world_priority":
                        order_arg = data.get("order")
                        if isinstance(order_arg, list) and order_arg:
                            new_ord = engine_ref.set_world_priority_order([str(x) for x in order_arg])
                        else:
                            new_ord = engine_ref.move_world_priority(w_arg or "A", str(data.get("direction") or "up"))
                        if cbt is not None and cbt.is_planned_quiet_wait():
                            with cbt._lock:
                                cbt._refresh_planned_wait_note_locked()
                        self._reply_json({"ok": True, "worldPriorityOrder": new_ord})
                        return
                    if act == "display_off":
                        ok = engine_ref.turn_off_pc_displays()
                        self._reply_json({"ok": ok})
                        return
                    if act == "display_on":
                        ok = wd.mark_display_awake_manual() if wd is not None else engine_ref.ctrl.wake_displays()
                        self._reply_json({"ok": ok})
                        return
                    if act == "set_watchdog_interval":
                        try:
                            mins = int(data.get("intervalMin", 60))
                        except Exception:
                            mins = 60
                        if wd is not None:
                            clean_m = wd.set_interval_minutes(mins)
                            self._reply_json({"ok": True, "intervalMin": clean_m, "watchdog": wd.get_status_dict()})
                        else:
                            engine_ref.config["watchdog_interval_min"] = max(0, mins)
                            engine_ref.save_config()
                            self._reply_json({"ok": True, "intervalMin": max(0, mins)})
                        return
                    if act == "restart_browser_now":
                        if wd is not None:
                            started = wd.trigger_restart_async(world=w_arg, reason="Rucni restart z mobilu")
                            self._reply_json({"ok": True, "started": started, "watchdog": wd.get_status_dict()})
                        else:
                            self._reply_json({"ok": False, "error": "Watchdog unavailable"}, code=503)
                        return
                    if act == "refresh_wol":
                        ips = get_lan_ipv4_list()
                        engine_ref.refresh_wol_info_async(ips[0] if ips and ips[0] != "127.0.0.1" else "")
                        self._reply_json({"ok": True})
                        return
                    if act == "set_config":
                        for key in (
                            "auto_wake_browser",
                            "auto_minimize_after_fight",
                            "default_foe_url",
                            "cb_entry_x",
                            "cb_entry_y",
                            "wol_mac",
                        ):
                            if key in data:
                                engine_ref.config[key] = data[key]
                        if "watchdog_interval_min" in data and wd is not None:
                            try:
                                wd.set_interval_minutes(int(data["watchdog_interval_min"]))
                            except Exception:
                                pass
                        engine_ref.save_config()
                        self._reply_json({"ok": True, "config": engine_ref.config})
                        return
                    self._reply_json({"ok": False, "error": "Unknown action"}, code=400)
                    return

                self._reply_json({"ok": False, "error": "Not found"}, code=404)

        self._httpd = _DispatchHTTPServer((self.host, self.port), Handler)
        self.port = int(self._httpd.server_address[1])
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()
        return self.port

    def shutdown(self) -> None:
        if self._httpd is not None:
            try:
                self._httpd.shutdown()
                self._httpd.server_close()
            except Exception:
                pass
            self._httpd = None
