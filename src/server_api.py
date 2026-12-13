# STAVITEL_WIN_APP: PmCbDispecer
"""Lokalni HTTP dispecer pro most 127.0.0.1 i mobilni ovladani pres domaci VPN."""

from __future__ import annotations

import base64
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
import socket
import threading
from typing import Any
from urllib.parse import parse_qs, urlparse
from PIL import Image, ImageDraw

from src.mobile_web_html import FAVICON_SVG, MOBILE_WEB_HTML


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


class LocalDispatchServer:
    """Threadovany HTTP server pro prohlizecovy most 127.0.0.1 i mobilni dispecink pres VPN."""

    def __init__(self, engine: Any, host: str = "0.0.0.0", port: int = 17580) -> None:
        self.engine = engine
        self.host = host
        self.port = int(port)
        self._httpd: ThreadingHTTPServer | None = None
        self._thread: threading.Thread | None = None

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
                    raw = MOBILE_WEB_HTML.encode("utf-8")
                    self.send_response(200)
                    self._send_cors()
                    self.send_header("Content-Type", "text/html; charset=utf-8")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
                    return

                if path == "/favicon.svg":
                    raw = FAVICON_SVG.encode("utf-8")
                    self.send_response(200)
                    self.send_header("Content-Type", "image/svg+xml")
                    self.send_header("Content-Length", str(len(raw)))
                    self.end_headers()
                    self.wfile.write(raw)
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
                        self.send_response(200)
                        self._send_cors()
                        self.send_header("Content-Type", "application/javascript; charset=utf-8")
                        self.send_header("Content-Length", str(len(js)))
                        self.end_headers()
                        self.wfile.write(js)
                        return
                    self._reply_json(res)
                    return

                if path == "/api/screenshot.jpg":
                    jpg = engine_ref.capture_preview_jpeg()
                    if not jpg:
                        jpg = _make_placeholder_jpeg("PM CB Dispecer — nahled obrazovky PC")
                    self.send_response(200)
                    self._send_cors()
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Content-Length", str(len(jpg)))
                    self.end_headers()
                    self.wfile.write(jpg)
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
                    res = engine_ref.ingest_telemetry(data)
                    self._reply_json(res)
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
                        engine_ref.emergency_stop("Mobil VPN")
                        self._reply_json({"ok": True})
                        return
                    if act == "wake_foe":
                        res_w = engine_ref.wake_or_launch_foe()
                        self._reply_json({"ok": True, "result": res_w})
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
                        for key in ("auto_wake_browser", "auto_minimize_after_fight", "default_foe_url"):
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
