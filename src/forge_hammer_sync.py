# STAVITEL_WIN_APP: PmCbDispecer
"""Okamzita ticha synchronizace JS modulu (pm-podhozy.js, pm-cb-stit.js, pm-diamanty.js) z GitHubu primo do D:\\ForgeHammer\\js."""

from __future__ import annotations

import hashlib
import os
import re
import threading
import time
from typing import Any, Callable
import urllib.error
import urllib.request

from src.app_updater import resolve_github_token

DEFAULT_FORGE_HAMMER_DIR = r"D:\ForgeHammer"
CUSTOM_HAMMER_MODULES: tuple[tuple[str, str], ...] = (
    ("pm-podhozy.js", "drozkar-glitch/PmPodhozy"),
    ("pm-cb-stit.js", "drozkar-glitch/PmCbStit"),
    ("pm-diamanty.js", "drozkar-glitch/PmDiamanty"),
)
USER_AGENT = "PmCbDispecer-HammerSync/1.0"
INJECT_ANCHOR = 'scriptLoaded("primed", "internal");'

PM_DIAMANTY_BRIDGE_LINES: tuple[str, ...] = (
    "function setupPmDiamantyStorageBridge() {",
    '\tconst MSG_TYPE = "__PM_DIA_BRIDGE__";',
    '\tconst KEY_PREFIX = "PmDiamanty_";',
    '\twindow.addEventListener("message", function(event) {',
    '\t\tif (event.source !== window || !event.data || event.data.type !== MSG_TYPE) return;',
    '\t\tif (event.data.direction !== "to-ext") return;',
    '\t\tconst { action, reqId, key, value } = event.data;',
    '\t\tif (typeof key !== "string" || !key.startsWith(KEY_PREFIX) || typeof chrome === "undefined" || !chrome.storage || !chrome.storage.local) {',
    '\t\t\twindow.postMessage({ type: MSG_TYPE, direction: "to-page", action: "response", reqId: reqId, ok: false }, "*");',
    '\t\t\treturn;',
    '\t\t}',
    '\t\tif (action === "get") {',
    '\t\t\tchrome.storage.local.get([key], function(res) {',
    '\t\t\t\tconst ok = !chrome.runtime.lastError;',
    '\t\t\t\tconst val = (ok && res && Object.prototype.hasOwnProperty.call(res, key)) ? res[key] : null;',
    '\t\t\t\twindow.postMessage({ type: MSG_TYPE, direction: "to-page", action: "response", reqId: reqId, ok: ok, value: val }, "*");',
    '\t\t\t});',
    '\t\t} else if (action === "set") {',
    '\t\t\tchrome.storage.local.set({ [key]: value }, function() {',
    '\t\t\t\tconst ok = !chrome.runtime.lastError;',
    '\t\t\t\twindow.postMessage({ type: MSG_TYPE, direction: "to-page", action: "response", reqId: reqId, ok: ok }, "*");',
    '\t\t\t});',
    '\t\t}',
    '\t});',
    '\tif (typeof chrome !== "undefined" && chrome.storage && chrome.storage.onChanged) {',
    '\t\tchrome.storage.onChanged.addListener(function(changes, areaName) {',
    '\t\t\tif (areaName !== "local") return;',
    '\t\t\tfor (const key of Object.keys(changes)) {',
    '\t\t\t\tif (key.startsWith(KEY_PREFIX)) {',
    '\t\t\t\t\twindow.postMessage({',
    '\t\t\t\t\t\ttype: MSG_TYPE,',
    '\t\t\t\t\t\tdirection: "to-page",',
    '\t\t\t\t\t\taction: "changed",',
    '\t\t\t\t\t\tkey: key,',
    '\t\t\t\t\t\tnewValue: changes[key].newValue',
    '\t\t\t\t\t}, "*");',
    '\t\t\t\t}',
    '\t\t\t}',
    '\t\t});',
    '\t}',
    "}",
    "",
    "setupPmDiamantyStorageBridge();",
)

_SYNC_LOCK = threading.Lock()
_ETAG_CACHE: dict[str, tuple[str, bytes]] = {}


def _norm_lf(data: bytes) -> bytes:
    return data.replace(b"\r\n", b"\n")


def _norm_sha256(data: bytes) -> str:
    return hashlib.sha256(_norm_lf(data)).hexdigest()


def _atomic_write_bytes(dst_path: str, payload: bytes) -> None:
    tmp_path = dst_path + ".tmp"
    with open(tmp_path, "wb") as f:
        f.write(payload)
    os.replace(tmp_path, dst_path)


def _fetch_live_module_bytes(repo: str, filename: str, token: str, timeout: float = 8.0) -> bytes | None:
    """Stahne nejnovejsi JS modul z GitHub API bez 5min CDN prodlevy (s ETag 304 usporou a raw fallbackem)."""
    cache_key = f"{repo}/{filename}"
    cached_entry = _ETAG_CACHE.get(cache_key)

    api_url = f"https://api.github.com/repos/{repo}/contents/{filename}?ref=main"
    headers = {
        "User-Agent": USER_AGENT,
        "Accept": "application/vnd.github.raw",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if cached_entry and cached_entry[0]:
        headers["If-None-Match"] = cached_entry[0]

    try:
        req = urllib.request.Request(api_url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read()
            if len(raw) > 200:
                etag = str(resp.headers.get("ETag") or "").strip()
                _ETAG_CACHE[cache_key] = (etag, raw)
                return raw
    except urllib.error.HTTPError as e:
        if e.code == 304 and cached_entry:
            return cached_entry[1]
    except Exception:
        pass

    # Fallback na raw.githubusercontent.com
    raw_url = f"https://raw.githubusercontent.com/{repo}/main/{filename}?t={int(time.time())}"
    fb_headers = {
        "User-Agent": USER_AGENT,
        "Cache-Control": "no-cache",
    }
    try:
        req_fb = urllib.request.Request(raw_url, headers=fb_headers, method="GET")
        with urllib.request.urlopen(req_fb, timeout=timeout) as resp_fb:
            raw_fb = resp_fb.read()
            if len(raw_fb) > 200:
                return raw_fb
    except Exception:
        pass
    return None


def _ensure_inject_js_hooks(inject_path: str, filenames: list[str]) -> bool:
    """Zajisti, ze D:\\ForgeHammer\\js\\inject.js nacita vsechny vlastni moduly s ?v=${Date.now()} bez cache."""
    if not os.path.isfile(inject_path):
        return False
    try:
        raw_b = open(inject_path, "rb").read()
        txt = raw_b.decode("utf-8-sig")
    except Exception:
        return False

    nl = "\r\n" if "\r\n" in txt else "\n"
    orig_txt = txt

    if "pm-diamanty.js" in filenames and "setupPmDiamantyStorageBridge" not in txt:
        bridge_block = nl.join(PM_DIAMANTY_BRIDGE_LINES)
        m_inj = re.search(r"(?m)^([ \t]*inject\(\);)", txt)
        if m_inj:
            txt = txt[: m_inj.start()] + bridge_block + nl + txt[m_inj.start() :]

    for fn in filenames:
        legacy_v = f'await promisedLoadCode(`${{extUrl}}js/{fn}?v=${{v}}`, "internal");'
        legacy_now = f'await promisedLoadCode(`${{extUrl}}js/{fn}?v=${{Date.now()}}`, "internal");'
        modern = (
            f'await promisedLoadCode(`${{extUrl}}js/{fn}?v=${{Date.now()}}`)'
            f'.catch(function(e){{ console.warn("[PM] Nelze nacist {fn}:", e); }});'
        )
        if legacy_v in txt:
            txt = txt.replace(legacy_v, modern)
        elif legacy_now in txt:
            txt = txt.replace(legacy_now, modern)
        elif fn not in txt and INJECT_ANCHOR in txt:
            txt = txt.replace(INJECT_ANCHOR, f"{modern}{nl}\t\t\t{INJECT_ANCHOR}", 1)

    if txt == orig_txt:
        return False

    try:
        _atomic_write_bytes(inject_path, txt.encode("utf-8"))
        return True
    except Exception:
        return False


def sync_forge_hammer_modules(
    config: dict[str, Any] | None = None,
    log_fn: Callable[[str], None] | None = None,
    log_if_up_to_date: bool = False,
    timeout: float = 8.0,
) -> dict[str, Any]:
    """Zkontroluje GitHub a okamzite aktualizuje pm-cb-stit.js i pm-podhozy.js v D:\\ForgeHammer\\js."""
    fh_dir = str((config or {}).get("forge_hammer_dir") or DEFAULT_FORGE_HAMMER_DIR).strip()
    js_dir = os.path.join(fh_dir, "js")
    if not fh_dir or not os.path.isdir(js_dir):
        return {"ok": True, "present": False, "updated": [], "inject_patched": False}

    with _SYNC_LOCK:
        tok = resolve_github_token(config)
        updater_cache_dir = os.path.join(
            os.environ.get("LOCALAPPDATA") or os.path.expanduser("~"),
            "ForgeHammerUpdater",
        )
        has_updater_cache = os.path.isdir(updater_cache_dir)

        updated: list[str] = []
        available_files: list[str] = []

        for filename, repo in CUSTOM_HAMMER_MODULES:
            dst_path = os.path.join(js_dir, filename)
            remote_bytes = _fetch_live_module_bytes(repo, filename, tok, timeout=timeout)

            if remote_bytes is not None:
                clean_remote = _norm_lf(remote_bytes)
                remote_sha = hashlib.sha256(clean_remote).hexdigest()
                local_sha = ""
                if os.path.isfile(dst_path):
                    try:
                        local_sha = _norm_sha256(open(dst_path, "rb").read())
                    except Exception:
                        local_sha = ""

                if local_sha != remote_sha:
                    try:
                        _atomic_write_bytes(dst_path, clean_remote)
                        updated.append(filename)
                    except Exception:
                        pass

                if has_updater_cache:
                    cache_file = os.path.join(updater_cache_dir, filename)
                    try:
                        cache_sha = _norm_sha256(open(cache_file, "rb").read()) if os.path.isfile(cache_file) else ""
                        if cache_sha != remote_sha:
                            _atomic_write_bytes(cache_file, clean_remote)
                    except Exception:
                        pass

            if os.path.isfile(dst_path):
                available_files.append(filename)

        inject_patched = _ensure_inject_js_hooks(os.path.join(js_dir, "inject.js"), available_files)

        if log_fn is not None:
            if updated:
                log_fn(
                    f"📜 Forge Hammer aktualizován z GitHubu: {', '.join(updated)} (načte se při F5 / Restartu FoE)"
                )
            elif inject_patched:
                log_fn("📜 Forge Hammer: opraveno napojení modulů v inject.js (?v=Date.now)")
            elif log_if_up_to_date:
                log_fn("📜 Moduly Forge Hammeru (pm-podhozy.js, pm-cb-stit.js, pm-diamanty.js) jsou aktuální")

        return {
            "ok": True,
            "present": True,
            "updated": updated,
            "inject_patched": inject_patched,
        }
