# STAVITEL_WIN_APP: PmCbDispecer
"""Vestaveny 1-klik aktualizacni modul pro PM CB Dispecer (stazeni z GitHubu mimo prohlizec + SHA-256 + ticha instalace)."""

from __future__ import annotations

import ctypes
from ctypes import wintypes
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from typing import Any, Callable
import urllib.error
import urllib.request

IS_WIN = sys.platform == "win32"
CREATE_NO_WINDOW = 0x08000000 if IS_WIN else 0
DEFAULT_GITHUB_REPO = "drozkar-glitch/PmCbDispecer"
RELEASE_TAG = "exe-latest"
USER_AGENT = "PmCbDispecer-Updater/1.0"
AUTOSTART_REG_PATH = r"Software\Microsoft\Windows\CurrentVersion\Run"
AUTOSTART_VALUE_NAME = "PmCbDispecer"

_CACHED_GIT_TOKEN: str | None = None


class _VS_FIXEDFILEINFO(ctypes.Structure):
    _fields_ = [
        ("dwSignature", wintypes.DWORD),
        ("dwStrucVersion", wintypes.DWORD),
        ("dwFileVersionMS", wintypes.DWORD),
        ("dwFileVersionLS", wintypes.DWORD),
        ("dwProductVersionMS", wintypes.DWORD),
        ("dwProductVersionLS", wintypes.DWORD),
        ("dwFileFlagsMask", wintypes.DWORD),
        ("dwFileFlags", wintypes.DWORD),
        ("dwFileOS", wintypes.DWORD),
        ("dwFileType", wintypes.DWORD),
        ("dwFileSubtype", wintypes.DWORD),
        ("dwFileDateMS", wintypes.DWORD),
        ("dwFileDateLS", wintypes.DWORD),
    ]


def _read_win32_exe_version(exe_path: str) -> tuple[str, int] | None:
    """Precte FileVersion a cislo sestaveni primo z Win32 VS_FIXEDFILEINFO hlavicky zkompilovaneho .exe."""
    if not IS_WIN or not exe_path or not os.path.isfile(exe_path):
        return None
    try:
        ver_dll = ctypes.windll.version
        ver_dll.GetFileVersionInfoSizeW.argtypes = [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)]
        ver_dll.GetFileVersionInfoSizeW.restype = wintypes.DWORD
        ver_dll.GetFileVersionInfoW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p]
        ver_dll.GetFileVersionInfoW.restype = wintypes.BOOL
        ver_dll.VerQueryValueW.argtypes = [
            ctypes.c_void_p,
            wintypes.LPCWSTR,
            ctypes.POINTER(ctypes.c_void_p),
            ctypes.POINTER(ctypes.c_uint),
        ]
        ver_dll.VerQueryValueW.restype = wintypes.BOOL

        dummy = wintypes.DWORD(0)
        size = ver_dll.GetFileVersionInfoSizeW(exe_path, ctypes.byref(dummy))
        if not size:
            return None
        buf = ctypes.create_string_buffer(size)
        if not ver_dll.GetFileVersionInfoW(exe_path, 0, size, buf):
            return None
        ptr = ctypes.c_void_p()
        length = ctypes.c_uint(0)
        if not ver_dll.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(length)):
            return None
        if not ptr.value or length.value < ctypes.sizeof(_VS_FIXEDFILEINFO):
            return None

        ffi = _VS_FIXEDFILEINFO.from_address(ptr.value)
        if int(ffi.dwSignature) != 0xFEEF04BD:
            return None
        major = (int(ffi.dwFileVersionMS) >> 16) & 0xFFFF
        minor = int(ffi.dwFileVersionMS) & 0xFFFF
        patch = (int(ffi.dwFileVersionLS) >> 16) & 0xFFFF
        build = int(ffi.dwFileVersionLS) & 0xFFFF
        full_ver = f"{major}.{minor}.{patch}.{build}" if patch > 0 else f"{major}.{minor}.{build}"
        return full_ver, build
    except Exception:
        return None


def _parse_version_tuple(ver_str: str) -> tuple[int, ...]:
    nums = [int(x) for x in re.findall(r"\d+", str(ver_str or ""))]
    return tuple(nums) if nums else (0,)


def get_current_version_info() -> dict[str, Any]:
    """Vrati aktualni verzi bezici aplikace (z assets/build_version.json, Win32 hlavicky .exe nebo dev rezimu)."""
    is_frozen = bool(getattr(sys, "frozen", False))
    base_dir = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ver_json_path = os.path.join(base_dir, "assets", "build_version.json")
    if os.path.isfile(ver_json_path):
        try:
            with open(ver_json_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and data.get("full_version"):
                b_num = int(data.get("build_number") or 0)
                f_ver = str(data["full_version"]).strip()
                if b_num <= 0:
                    vt = _parse_version_tuple(f_ver)
                    b_num = vt[-1] if len(vt) >= 3 else 0
                return {"full_version": f_ver, "build_number": b_num, "is_frozen": is_frozen}
        except Exception:
            pass

    if is_frozen and IS_WIN:
        pe_ver = _read_win32_exe_version(sys.executable)
        if pe_ver is not None:
            full_v, b_num = pe_ver
            return {"full_version": full_v, "build_number": b_num, "is_frozen": True}

    return {"full_version": "1.0.0-dev", "build_number": 0, "is_frozen": False}


def resolve_github_token(config: dict[str, Any] | None = None) -> str:
    """Ziska GitHub token pro pripad soukromeho repozitare (z config.json, env nebo Windows Git Credential Manageru)."""
    global _CACHED_GIT_TOKEN
    cfg_tok = str((config or {}).get("github_token") or "").strip()
    if cfg_tok:
        return cfg_tok
    env_tok = str(os.environ.get("GH_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip()
    if env_tok:
        return env_tok
    if _CACHED_GIT_TOKEN is not None:
        return _CACHED_GIT_TOKEN
    try:
        proc = subprocess.run(
            ["git", "credential", "fill"],
            input="protocol=https\nhost=github.com\n\n",
            text=True,
            encoding="utf-8",
            errors="replace",
            capture_output=True,
            timeout=4.0,
            creationflags=CREATE_NO_WINDOW,
        )
        if proc.returncode == 0 and proc.stdout:
            for line in proc.stdout.splitlines():
                if line.startswith("password="):
                    tok = line.split("=", 1)[1].strip()
                    if tok:
                        _CACHED_GIT_TOKEN = tok
                        return tok
    except Exception:
        pass
    _CACHED_GIT_TOKEN = ""
    return ""


def get_updates_dir() -> str:
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    up_dir = os.path.join(base, "PmCbDispecer", "updates")
    os.makedirs(up_dir, exist_ok=True)
    return up_dir


def _http_get_bytes(url: str, headers: dict[str, str], timeout: float = 12.0) -> bytes:
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return resp.read()


def check_latest_release(
    config: dict[str, Any] | None = None,
    repo: str = DEFAULT_GITHUB_REPO,
) -> dict[str, Any]:
    """Zjisti nejnovejsi sestaveni Setup.exe v GitHub Release exe-latest (funguje pro verejny i soukromy repozitar)."""
    cur = get_current_version_info()
    cur_ver = str(cur["full_version"])
    cur_build = int(cur["build_number"])
    is_frozen = bool(cur["is_frozen"])

    ver_obj: dict[str, Any] | None = None
    api_asset_url = ""
    used_token = False

    # 1) Pokus o prime verejne stazeni version.json bez nutnosti tokenu
    direct_ver_url = f"https://github.com/{repo}/releases/download/{RELEASE_TAG}/version.json?t={int(time.time())}"
    try:
        raw = _http_get_bytes(direct_ver_url, {"User-Agent": USER_AGENT, "Cache-Control": "no-cache"}, timeout=9.0)
        parsed = json.loads(raw.decode("utf-8"))
        if isinstance(parsed, dict) and parsed.get("exe_name"):
            ver_obj = parsed
    except Exception:
        ver_obj = None

    # 2) Fallback pres GitHub REST API (funguje i pro soukrome repozitare s tokenem)
    if ver_obj is None:
        tok = resolve_github_token(config)
        headers = {
            "User-Agent": USER_AGENT,
            "Accept": "application/vnd.github+json",
        }
        if tok:
            headers["Authorization"] = f"Bearer {tok}"
            used_token = True

        api_rel_url = f"https://api.github.com/repos/{repo}/releases/tags/{RELEASE_TAG}"
        try:
            rel_raw = _http_get_bytes(api_rel_url, headers, timeout=12.0)
            rel = json.loads(rel_raw.decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code in (401, 403, 404):
                return {
                    "ok": False,
                    "needs_token": not bool(tok) or e.code in (401, 403),
                    "error": (
                        f"Přístup k GitHub Release '{RELEASE_TAG}' vyžaduje platný GitHub token (HTTP {e.code})."
                        if (not tok or e.code in (401, 403))
                        else f"Release '{RELEASE_TAG}' zatím na GitHubu neexistuje (HTTP 404)."
                    ),
                }
            return {"ok": False, "needs_token": False, "error": f"GitHub API vrátilo chybu HTTP {e.code}."}
        except Exception as e:
            return {"ok": False, "needs_token": False, "error": f"Nelze se spojit s GitHubem: {e}"}

        assets = rel.get("assets") if isinstance(rel, dict) else []
        if not isinstance(assets, list):
            assets = []
        ver_asset = next((a for a in assets if isinstance(a, dict) and a.get("name") == "version.json"), None)
        exe_asset = next(
            (a for a in assets if isinstance(a, dict) and str(a.get("name") or "").lower().endswith(".exe")),
            None,
        )
        if exe_asset:
            api_asset_url = str(exe_asset.get("url") or "").strip()

        if ver_asset and ver_asset.get("url"):
            dl_headers = {"User-Agent": USER_AGENT, "Accept": "application/octet-stream"}
            if tok:
                dl_headers["Authorization"] = f"Bearer {tok}"
            try:
                v_raw = _http_get_bytes(str(ver_asset["url"]), dl_headers, timeout=12.0)
                parsed_v = json.loads(v_raw.decode("utf-8"))
                if isinstance(parsed_v, dict):
                    ver_obj = parsed_v
            except Exception:
                ver_obj = None

        if ver_obj is None and isinstance(rel, dict) and exe_asset:
            # Zpetny fallback z JSON body releasu, pokud by chybel soubor version.json
            body_meta: dict[str, Any] = {}
            try:
                body_meta = json.loads(str(rel.get("body") or "{}"))
            except Exception:
                body_meta = {}
            exe_nm = str(exe_asset.get("name") or body_meta.get("exe_name") or "")
            f_ver = str(body_meta.get("version") or "").strip()
            vt = _parse_version_tuple(f_ver or exe_nm)
            b_num = vt[-1] if len(vt) >= 3 else 0
            ver_obj = {
                "app_name": "PmCbDispecer",
                "full_version": f_ver or (f"1.0.{b_num}" if b_num else "1.0"),
                "build_number": b_num,
                "exe_name": exe_nm,
                "size_bytes": int(exe_asset.get("size") or body_meta.get("size_bytes") or 0),
                "sha256": str(body_meta.get("sha256") or ""),
                "download_url": str(exe_asset.get("browser_download_url") or ""),
            }

    if not isinstance(ver_obj, dict) or not ver_obj.get("exe_name"):
        return {"ok": False, "needs_token": False, "error": "V GitHub Release nebyl nalezen platný instalátor."}

    exe_name = os.path.basename(str(ver_obj.get("exe_name") or "").strip())
    latest_ver = str(ver_obj.get("full_version") or "").strip()
    latest_build = int(ver_obj.get("build_number") or 0)
    if latest_build <= 0:
        vt = _parse_version_tuple(latest_ver or exe_name)
        latest_build = vt[-1] if len(vt) >= 3 else 0
    if not latest_ver:
        latest_ver = f"1.0.{latest_build}" if latest_build > 0 else "1.0"

    dl_url = str(ver_obj.get("download_url") or "").strip()
    if not dl_url:
        dl_url = f"https://github.com/{repo}/releases/download/{RELEASE_TAG}/{exe_name}"

    if is_frozen and cur_build > 0:
        has_update = (latest_build > cur_build) or (_parse_version_tuple(latest_ver) > _parse_version_tuple(cur_ver))
    elif is_frozen:
        has_update = _parse_version_tuple(latest_ver) > _parse_version_tuple(cur_ver)
    else:
        has_update = False

    return {
        "ok": True,
        "has_update": bool(has_update),
        "is_frozen": is_frozen,
        "current_version": cur_ver,
        "current_build": cur_build,
        "latest_version": latest_ver,
        "latest_build": latest_build,
        "exe_name": exe_name,
        "size_bytes": int(ver_obj.get("size_bytes") or 0),
        "sha256": str(ver_obj.get("sha256") or "").strip().lower(),
        "download_url": dl_url,
        "api_asset_url": api_asset_url,
        "used_token": used_token,
    }


def _sha256_file(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            chunk = f.read(1048576)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest().lower()


def _cleanup_old_installers(updates_dir: str, keep_name: str) -> None:
    try:
        for fn in os.listdir(updates_dir):
            if fn == keep_name or fn == (keep_name + ".part"):
                continue
            if fn.lower().endswith((".exe", ".part")):
                try:
                    os.remove(os.path.join(updates_dir, fn))
                except OSError:
                    pass
    except Exception:
        pass


def download_update_installer(
    release_info: dict[str, Any],
    config: dict[str, Any] | None = None,
    on_progress: Callable[[int, int], None] | None = None,
) -> dict[str, Any]:
    """Stahne Setup.exe primo pres Python (bez Zone.Identifier / SmartScreen blokace prohlizece) a overi SHA-256."""
    exe_name = os.path.basename(str(release_info.get("exe_name") or "").strip())
    if not exe_name or not exe_name.lower().endswith(".exe"):
        return {"ok": False, "error": "Neplatný název instalačního souboru."}

    expected_sha = str(release_info.get("sha256") or "").strip().lower()
    expected_size = int(release_info.get("size_bytes") or 0)
    updates_dir = get_updates_dir()
    _cleanup_old_installers(updates_dir, exe_name)
    dst_path = os.path.join(updates_dir, exe_name)
    part_path = dst_path + ".part"

    if os.path.isfile(dst_path) and expected_sha:
        try:
            if _sha256_file(dst_path) == expected_sha:
                sz = os.path.getsize(dst_path)
                if on_progress:
                    on_progress(sz, sz)
                return {"ok": True, "installer_path": dst_path, "sha256": expected_sha}
        except Exception:
            pass

    api_asset_url = str(release_info.get("api_asset_url") or "").strip()
    dl_url = str(release_info.get("download_url") or "").strip()
    tok = resolve_github_token(config) if (api_asset_url or release_info.get("used_token")) else ""

    if api_asset_url:
        target_url = api_asset_url
        headers = {"User-Agent": USER_AGENT, "Accept": "application/octet-stream"}
        if tok:
            headers["Authorization"] = f"Bearer {tok}"
    else:
        target_url = dl_url
        headers = {"User-Agent": USER_AGENT}
        if tok:
            headers["Authorization"] = f"Bearer {tok}"

    if not target_url:
        return {"ok": False, "error": "Chybí stahovací URL instalátoru."}

    h256 = hashlib.sha256()
    done_bytes = 0
    try:
        req = urllib.request.Request(target_url, headers=headers, method="GET")
        with urllib.request.urlopen(req, timeout=180.0) as resp:
            hdr_len = int(resp.headers.get("Content-Length") or "0")
            total_bytes = hdr_len if hdr_len > 0 else expected_size
            with open(part_path, "wb") as out_f:
                while True:
                    chunk = resp.read(262144)
                    if not chunk:
                        break
                    out_f.write(chunk)
                    h256.update(chunk)
                    done_bytes += len(chunk)
                    if on_progress:
                        on_progress(done_bytes, total_bytes)
    except Exception as e:
        try:
            if os.path.isfile(part_path):
                os.remove(part_path)
        except OSError:
            pass
        return {"ok": False, "error": f"Stahování instalátoru selhalo: {e}"}

    actual_sha = h256.hexdigest().lower()
    if expected_sha and actual_sha != expected_sha:
        try:
            os.remove(part_path)
        except OSError:
            pass
        return {
            "ok": False,
            "error": f"Kontrolní součet SHA-256 nesouhlasí (očekáváno {expected_sha[:12]}…, staženo {actual_sha[:12]}…).",
        }

    try:
        os.replace(part_path, dst_path)
    except Exception as e:
        return {"ok": False, "error": f"Nelze uložit instalátor na disk: {e}"}

    # Pojistka: odstraneni pripadneho NTFS proudu Zone.Identifier (Mark-of-the-Web)
    if IS_WIN:
        try:
            os.remove(dst_path + ":Zone.Identifier")
        except OSError:
            pass

    return {"ok": True, "installer_path": dst_path, "sha256": actual_sha}


def _resolve_installed_exe_path() -> str:
    """Najde cestu k nainstalovanemu PmCbDispecer.exe (nikdy nevrati python.exe ve vyvojovem rezimu)."""
    if getattr(sys, "frozen", False) and os.path.isfile(sys.executable):
        return os.path.abspath(sys.executable)
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    cand = os.path.join(base, "Programs", "PmCbDispecer", "PmCbDispecer.exe")
    if os.path.isfile(cand):
        return os.path.abspath(cand)
    return ""


def sync_windows_autostart(enabled: bool) -> bool:
    """Zaregistruje nebo odebere automaticke spusteni PmCbDispecera po prihlaseni do Windows 11 (schovane v Tray)."""
    if not IS_WIN:
        return False
    try:
        import winreg

        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, AUTOSTART_REG_PATH) as key:
            if enabled:
                exe_path = _resolve_installed_exe_path()
                if not exe_path:
                    return False
                cmd_val = f'"{exe_path}" --tray'
                winreg.SetValueEx(key, AUTOSTART_VALUE_NAME, 0, winreg.REG_SZ, cmd_val)
                return True
            try:
                winreg.DeleteValue(key, AUTOSTART_VALUE_NAME)
            except FileNotFoundError:
                pass
            return True
    except Exception:
        return False


def launch_silent_update_and_relaunch(installer_path: str) -> tuple[bool, str]:
    """Spusti stazeny Fluent Setup.exe v tichem rezimu s automatickym znovuspusenim po aktualizaci."""
    if not installer_path or not os.path.isfile(installer_path):
        return False, "Instalační soubor nebyl nalezen."
    try:
        args = [
            installer_path,
            "--silent",
            "--relaunch",
            f"--wait-pid={os.getpid()}",
        ]
        subprocess.Popen(
            args,
            cwd=os.path.dirname(installer_path),
            close_fds=True,
        )
        return True, ""
    except Exception as e:
        return False, f"Nepodařilo se spustit instalátor aktualizace: {e}"
