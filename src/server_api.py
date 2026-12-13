# STAVITEL_WIN_APP: PmCbDispecer
"""Lokalni HTTP dispecer a Chrome PWA server pro most 127.0.0.1 i mobilni APK/VPN ovladani."""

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

_ICON_CACHE: dict[int, bytes] = {}


def _inject_enter_cb_into_web(html: str) -> str:
    """Prida tlacitko Vstoupit do CB z mesta i do zalozniho weboveho rozhrani."""
    if 'id="btn-enter-cb"' in html:
        return html
    html = html.replace(
        '<div class="grid2">\n    <button class="btn" id="btn-wake">',
        '<button class="btn" id="btn-enter-cb" style="margin-bottom:8px;border-color:var(--acc);">⚔️ Vstoupit do CB z města</button>\n  <div class="grid2">\n    <button class="btn" id="btn-wake">',
    )
    html = html.replace(
        "document.getElementById('btn-wake').onclick = () => postAction({action: 'wake_foe'});",
        "document.getElementById('btn-wake').onclick = () => postAction({action: 'wake_foe'});\ndocument.getElementById('btn-enter-cb').onclick = () => postAction({action: 'enter_cb'});",
    )
    return html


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
        "description": "Dálkový dispečink a živý náhled FoE Cechovních bitev přes domácí VPN.",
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
    """Threadovany HTTP server pro prohlizecovy most 127.0.0.1 i nativni Android APK pres VPN."""

    def __init__(self, engine: Any, host: str = "0.0.0.0", port: int = 17580) -> None:
        self.engine = engine
        self.host = host
        self.port = int(port)
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None
        self._web_bytes = _inject_enter_cb_into_web(MOBILE_WEB_HTML).encode("utf-8")

    def get_lan_urls(self) -> list[str]:
        return [f"http://{ip}:{self.port}" for ip in get_lan_ipv4_list()]

    def start(self) -> int:
        engine_ref = self.engine
        server_ref = self

        class Handler(BaseHTTPRequestHandler):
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
                    self._reply_bytes(PWA_SW_JS.encode("utf-8"), "application/javascript; charset=utf-8", {"Service-Worker-Allowed": "/"})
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
                    snap = engine_ref.get_status_snapshot()
                    snap["lanUrls"] = server_ref.get_lan_urls()
                    self._reply_json(snap)
                    return
                if path == "/api/ping":
                    qs = parse_qs(parsed.query)
                    d_b64 = (qs.get("d") or [""])[0]
                    cb_name = (qs.get("cb") or [""])[0]
                    res: dict[str, Any] = {"ok": True, "patch": {"pcAutoToggle": engine_ref.auto_toggle}}
                    if d_b64:
                        try:
                            pad = d_b64 + ("=" * ((4 - len(d_b64) % 4) % 4))
                            payload = json.loads(base64.urlsafe_b64decode(pad.encode("ascii")).decode("utf-8"))
                            if isinstance(payload, dict):
                                res = engine_ref.ingest_telemetry(payload)
                        except Exception:
                            pass
                    if cb_name and cb_name.isidentifier():
                        js = f"window.{cb_name} && window.{cb_name}({json.dumps(res, ensure_ascii=False)});".encode("utf-8")
                        self._reply_bytes(js, "application/javascript; charset=utf-8")
                        return
                    self._reply_json(res)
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

                if parsed.path == "/api/action":
                    act = str(data.get("action") or "")
                    if act == "toggle_auto":
                        st = engine_ref.set_auto_toggle(None, from_remote=True)
                        self._reply_json({"ok": True, "autoToggle": st})
                        return
                    if act == "set_auto":
                        st = engine_ref.set_auto_toggle(bool(data.get("enabled")), from_remote=True)
                        self._reply_json({"ok": True, "autoToggle": st})
                        return
                    if act == "emergency_stop":
                        engine_ref.emergency_stop("Mobil APK/VPN")
                        self._reply_json({"ok": True})
                        return
                    if act == "wake_foe":
                        res_w = engine_ref.wake_or_launch_foe()
                        self._reply_json({"ok": True, "result": res_w})
                        return
                    if act == "enter_cb":
                        threading.Thread(target=engine_ref.enter_cb_from_city, daemon=True).start()
                        self._reply_json({"ok": True, "result": "entering_cb"})
                        return
                    if act == "calibrate_cb":
                        threading.Thread(target=engine_ref.calibrate_cb_building, daemon=True).start()
                        self._reply_json({"ok": True, "result": "calibrating_cb"})
                        return
                    if act == "align_lt":
                        threading.Thread(target=engine_ref.align_map_lt_manual, daemon=True).start()
                        self._reply_json({"ok": True})
                        return
                    if act == "browser_patch":
                        patch = data.get("patch")
                        if isinstance(patch, dict):
                            engine_ref.queue_browser_patch(patch)
                        self._reply_json({"ok": True})
                        return
                    if act == "set_config":
                        for key in ("auto_wake_browser", "auto_minimize_after_fight", "default_foe_url", "cb_entry_x", "cb_entry_y"):
                            if key in data:
                                engine_ref.config[key] = data[key]
                        engine_ref.save_config()
                        self._reply_json({"ok": True, "config": engine_ref.config})
                        return
                    self._reply_json({"ok": False, "error": "Unknown action"}, code=400)
                    return

                self._reply_json({"ok": False, "error": "Not found"}, code=404)

        self._httpd = ThreadingHTTPServer((self.host, self.port), Handler)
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
