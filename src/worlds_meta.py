# STAVITEL_WIN_APP: PmCbDispecer
"""Metadata ceskych svetu FoE (A az H / cz1 az cz8), JSONP znackovani oken a diagnostika Wake-on-LAN."""

from __future__ import annotations

import json
import re
import subprocess
import sys
import uuid
from typing import Any

IS_WIN = sys.platform == "win32"
CREATE_NO_WINDOW = 0x08000000

FOE_WORLDS: list[dict[str, Any]] = [
    {"letter": "A", "czCode": "cz1", "title": "Svět A", "worldName": "Arvahall", "primary": True},
    {"letter": "B", "czCode": "cz2", "title": "Svět B", "worldName": "Brisgard", "primary": True},
    {"letter": "H", "czCode": "cz8", "title": "Svět H", "worldName": "Houndsmoor", "primary": True},
    {"letter": "C", "czCode": "cz3", "title": "Svět C", "worldName": "Cirgard", "primary": False},
    {"letter": "D", "czCode": "cz4", "title": "Svět D", "worldName": "Dinegu", "primary": False},
    {"letter": "E", "czCode": "cz5", "title": "Svět E", "worldName": "East-Nagach", "primary": False},
    {"letter": "F", "czCode": "cz6", "title": "Svět F", "worldName": "Fel Dranghyr", "primary": False},
    {"letter": "G", "czCode": "cz7", "title": "Svět G", "worldName": "Greifental", "primary": False},
]

WORLD_BY_LETTER: dict[str, dict[str, Any]] = {w["letter"]: w for w in FOE_WORLDS}
WORLD_BY_CZ: dict[str, dict[str, Any]] = {w["czCode"].upper(): w for w in FOE_WORLDS}
WORLD_TAG_TITLE_RE = re.compile(r"\[W:([A-H])\]")
WORLD_NAME_TITLE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = tuple(
    (re.compile(rf"(?:^|[\s\-–—(]){re.escape(w['worldName'])}(?:$|[\s\-–—)])", re.IGNORECASE), w["letter"])
    for w in FOE_WORLDS
)
CZ_HOST_RE = re.compile(r"\b(cz[1-8])\.forgeofempires\.com\b", re.IGNORECASE)
MAC_CLEAN_RE = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")


def extract_world_from_title(title: str | None) -> str:
    """Rozpozna svet A-H z titulku okna Chrome (prirozeny nazev sveta 'Forge of Empires - Houndsmoor' i zpetne '[W:H]')."""
    if not title:
        return ""
    s = str(title)
    m_tag = WORLD_TAG_TITLE_RE.search(s)
    if m_tag:
        return m_tag.group(1)
    if "forge of empires" in s.lower() or "[cb:" in s.lower():
        for pat, ltr in WORLD_NAME_TITLE_PATTERNS:
            if pat.search(s):
                return ltr
    return ""


def detect_world_from_url(url: str | None) -> str:
    if not url:
        return ""
    m = CZ_HOST_RE.search(str(url))
    if not m:
        return ""
    spec = WORLD_BY_CZ.get(m.group(1).upper())
    return str(spec["letter"]) if spec else ""


def normalize_world_letter(val: str | None, fallback: str = "H") -> str:
    raw = str(val or "").strip()
    if not raw:
        return fallback
    from_url = detect_world_from_url(raw)
    if from_url:
        return from_url
    up = raw.upper()
    if up in WORLD_BY_LETTER:
        return up
    if up in WORLD_BY_CZ:
        return str(WORLD_BY_CZ[up]["letter"])
    for prefix in ("SVĚT ", "SVET ", "WORLD "):
        if up.startswith(prefix):
            tail = up[len(prefix):].strip()[:1]
            if tail in WORLD_BY_LETTER:
                return tail
    return fallback


def detect_world_from_payload(payload: dict[str, Any], fallback: str = "H") -> str:
    ltr = str(payload.get("worldLetter") or "").strip().upper()
    if ltr in WORLD_BY_LETTER:
        return ltr
    by_url = detect_world_from_url(str(payload.get("worldUrl") or ""))
    if by_url:
        return by_url
    lbl = str(payload.get("worldLabel") or "").strip()
    if lbl:
        return normalize_world_letter(lbl, fallback)
    return fallback


def get_world_spec(letter: str | None) -> dict[str, Any]:
    ltr = normalize_world_letter(letter, "H")
    return WORLD_BY_LETTER.get(ltr, WORLD_BY_LETTER["H"])


def get_world_url(letter: str | None) -> str:
    spec = get_world_spec(letter)
    return f"https://{spec['czCode']}.forgeofempires.com/game/index"


def format_mac_address(raw_mac: str | None) -> str:
    if not raw_mac:
        return ""
    hex_only = re.sub(r"[^0-9A-Fa-f]", "", str(raw_mac)).upper()
    if len(hex_only) != 12 or hex_only == "000000000000":
        return ""
    candidate = ":".join(hex_only[i : i + 2] for i in range(0, 12, 2))
    return candidate if MAC_CLEAN_RE.match(candidate) else ""


def build_jsonp_world_tagger_js(letter: str) -> str:
    """Vlozi do stranky FoE prirozeny nazev sveta v titulku ('Forge of Empires - Houndsmoor') bez hranatych zavorek."""
    ltr = normalize_world_letter(letter, "")
    if ltr not in WORLD_BY_LETTER:
        return ""
    w_name = WORLD_BY_LETTER[ltr]["worldName"]
    return (
        f"(function(){{var sfx=' - {w_name}';"
        "var apply=function(){var t=String(document.title||'Forge of Empires');"
        "var clean=t.replace(/^\\[CB:[^\\]]*\\]\\s*/i,'').replace(/\\s*\\[W:[A-H]\\]/gi,'')"
        ".replace(/\\s*[-\\u2013\\u2014]\\s*(?:Arvahall|Brisgard|Cirgard|Dinegu|East-Nagach|Fel Dranghyr|Greifental|Houndsmoor)\\s*$/i,'').trim()||'Forge of Empires';"
        "var want=clean+sfx;if(document.title!==want){document.title=want;}};"
        "apply();"
        "if(window.__pmCbWorldTag!==sfx){window.__pmCbWorldTag=sfx;"
        "if(window.__pmCbWorldTimer)clearInterval(window.__pmCbWorldTimer);"
        "window.__pmCbWorldTimer=setInterval(apply,900);}})();"
    )


def _fallback_uuid_mac() -> str:
    try:
        node = uuid.getnode()
        if ((node >> 40) & 1) == 0:
            return format_mac_address(f"{node:012X}")
    except Exception:
        pass
    return ""


def probe_wol_network_info(preferred_ip: str = "", saved_mac: str = "") -> dict[str, Any]:
    """Zjisti MAC adresu aktivni Wi-Fi/LAN karty a stav povoleni probuzeni ze spanku ve Windows 11."""
    mac = format_mac_address(saved_mac)
    adapter_desc = ""
    adapter_ip = preferred_ip
    is_wifi = False
    wake_armed = False
    magic_state = ""

    if IS_WIN:
        ps_script = (
            "[Console]::OutputEncoding = [System.Text.Encoding]::UTF8; "
            "$armed = @(powercfg /devicequery wake_armed 2>$null | Where-Object { $_ -and $_.Trim() -ne 'NONE' }); "
            "$list = @(Get-NetAdapter -ErrorAction SilentlyContinue | Where-Object { $_.Status -eq 'Up' } | ForEach-Object { "
            "  $ips = @(Get-NetIPAddress -InterfaceIndex $_.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue | "
            "    Select-Object -ExpandProperty IPAddress); "
            "  $pm = Get-NetAdapterPowerManagement -Name $_.Name -ErrorAction SilentlyContinue; "
            "  [PSCustomObject]@{ "
            "    Name = [string]$_.Name; "
            "    Desc = [string]$_.InterfaceDescription; "
            "    Mac = [string]$_.MacAddress; "
            "    Media = [string]$_.NdisPhysicalMedium; "
            "    WakeMagic = if ($pm) { [string]$pm.WakeOnMagicPacket } else { '' }; "
            "    Ips = $ips "
            "  } "
            "}); "
            "[PSCustomObject]@{ Armed = $armed; Adapters = $list } | ConvertTo-Json -Compress -Depth 4"
        )
        try:
            proc = subprocess.run(
                ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5.0,
                creationflags=CREATE_NO_WINDOW,
            )
            raw_out = (proc.stdout or "").strip()
            if raw_out.startswith("{"):
                parsed = json.loads(raw_out)
                armed_list = [str(x).strip().lower() for x in (parsed.get("Armed") or []) if str(x).strip()]
                adapters = parsed.get("Adapters") or []
                if isinstance(adapters, dict):
                    adapters = [adapters]

                chosen = None
                for ad in adapters:
                    ips = [str(i) for i in (ad.get("Ips") or [])]
                    if preferred_ip and preferred_ip in ips:
                        chosen = ad
                        break
                if chosen is None:
                    for ad in adapters:
                        ips = [str(i) for i in (ad.get("Ips") or [])]
                        if any(ip.startswith(("192.168.", "10.", "172.")) for ip in ips):
                            chosen = ad
                            break
                if chosen is None and adapters:
                    chosen = adapters[0]

                if chosen:
                    found_mac = format_mac_address(chosen.get("Mac"))
                    if found_mac:
                        mac = found_mac
                    adapter_desc = str(chosen.get("Desc") or chosen.get("Name") or "").strip()
                    ips = [str(i) for i in (chosen.get("Ips") or []) if not str(i).startswith("127.")]
                    if ips:
                        adapter_ip = ips[0]
                    media_str = f"{chosen.get('Media', '')} {chosen.get('Name', '')} {adapter_desc}".lower()
                    is_wifi = any(k in media_str for k in ("802.11", "wireless", "wi-fi", "wifi", "wlan"))
                    magic_state = str(chosen.get("WakeMagic") or "").strip()
                    desc_low = adapter_desc.lower()
                    wake_armed = bool(desc_low and any(desc_low in a or a in desc_low for a in armed_list))
                    if not wake_armed and magic_state.lower() == "enabled" and armed_list:
                        wake_armed = True
        except Exception:
            pass

    if not mac:
        mac = _fallback_uuid_mac()

    if not mac:
        note = "MAC adresu se nepodařilo načíst automaticky — můžeš ji zadat ručně v mobilu."
    elif wake_armed:
        kind = "Wi-Fi karta" if is_wifi else "Síťová karta"
        note = f"{kind} ({adapter_desc or mac}) má povolené probouzení ze spánku (Magic Packet)."
    else:
        kind = "Wi-Fi karty" if is_wifi else "síťové karty"
        note = (
            f"MAC {mac} načtena, ale ve Správci zařízení povol u {kind} "
            f"({adapter_desc or 'adaptér'}) na kartě Řízení spotřeby volbu Povolit probouzet počítač."
        )

    return {
        "mac": mac,
        "ip": adapter_ip,
        "port": 9,
        "adapter": adapter_desc,
        "isWifi": is_wifi,
        "wakeArmed": wake_armed,
        "magicPacket": magic_state,
        "note": note,
    }
