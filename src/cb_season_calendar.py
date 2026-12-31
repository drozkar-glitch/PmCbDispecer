# STAVITEL_WIN_APP: PmCbDispecer
"""14denni kalendar kol Cechovnich bitev (CB) pro Forge of Empires v pasmu Europe/Prague (CET/CEST).

Overeny rytmus FoE CB:
- Start noveho 11denniho kola: kazdy 2. ctvrtek v 08:00 Europe/Prague (na Svete H typicky ~08:05).
  Ukotveno na overena kola: Ct 03.12.2026 -> Ct 17.12.2026 -> Ct 31.12.2026 -> Ct 14.01.2027 ...
- Konec 11denniho kola: o 11 dni pozdeji v pondeli v 08:00:00 Europe/Prague
  (napr. Po 28.12.2026 08:00:00 = Unix 1798441200 z paketu GuildBattlegroundService.getBattleground).
- Prestavka mezi koly (OFF_SEASON): 72 hodin od pondeli 08:00:00 do startovniho ctvrtka 08:00:00.
"""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
import time
from typing import Any

try:
    from zoneinfo import ZoneInfo

    _PRAGUE_ZI: Any = ZoneInfo("Europe/Prague")
except Exception:
    _PRAGUE_ZI = None

ANCHOR_START_THU = date(2026, 12, 3)
ANCHOR_START_THU_ORD = ANCHOR_START_THU.toordinal()
CYCLE_DAYS = 14

PRECHECK_START_SEC = 7 * 3600 + 55 * 60
POLL_WINDOW_START_SEC = 8 * 3600 + 2
ROUND_OPEN_SEC = 8 * 3600
POLL_WINDOW_END_SEC = 8 * 3600 + 45 * 60

_CZ_WEEKDAYS_SHORT = ("Po", "Út", "St", "Čt", "Pá", "So", "Ne")


def _eu_dst_bounds_utc(year: int) -> tuple[datetime, datetime]:
    """Vrati UTC okamzik zacatku (posledni nedele v breznu 01:00 UTC) a konce (posledni nedele v rijnu 01:00 UTC) CEST."""
    mar31 = date(year, 3, 31)
    last_sun_mar = 31 - ((mar31.weekday() + 1) % 7)
    oct31 = date(year, 10, 31)
    last_sun_oct = 31 - ((oct31.weekday() + 1) % 7)
    start_utc = datetime(year, 3, last_sun_mar, 1, 0, 0, tzinfo=timezone.utc)
    end_utc = datetime(year, 10, last_sun_oct, 1, 0, 0, tzinfo=timezone.utc)
    return start_utc, end_utc


def epoch_to_prague_datetime(epoch_sec: float) -> datetime:
    """Prevede Unix epoch na datetime v pasmu Europe/Prague (funguje i v PyInstalleru bez balicku tzdata)."""
    ts = float(epoch_sec)
    if _PRAGUE_ZI is not None:
        return datetime.fromtimestamp(ts, tz=_PRAGUE_ZI)
    dt_utc = datetime.fromtimestamp(ts, tz=timezone.utc)
    dst_start, dst_end = _eu_dst_bounds_utc(dt_utc.year)
    offset_hours = 2 if (dst_start <= dt_utc < dst_end) else 1
    tz_fixed = timezone(timedelta(hours=offset_hours), name="CEST" if offset_hours == 2 else "CET")
    return dt_utc.astimezone(tz_fixed)


def prague_local_to_epoch(
    year: int,
    month: int,
    day: int,
    hour: int = 8,
    minute: int = 0,
    second: int = 0,
) -> int:
    """Prevede lokalni datum a cas v Europe/Prague (napr. Ct 08:00:00) na presny Unix timestamp."""
    if _PRAGUE_ZI is not None:
        dt_loc = datetime(year, month, day, hour, minute, second, tzinfo=_PRAGUE_ZI)
        return int(round(dt_loc.timestamp()))
    naive_as_utc = datetime(year, month, day, hour, minute, second, tzinfo=timezone.utc)
    guess_cet_utc = naive_as_utc - timedelta(hours=1)
    dst_start, dst_end = _eu_dst_bounds_utc(year)
    if dst_start <= guess_cet_utc < dst_end:
        return int(round((naive_as_utc - timedelta(hours=2)).timestamp()))
    return int(round(guess_cet_utc.timestamp()))


def prague_now_parts(now_epoch: float | None = None) -> dict[str, Any]:
    """Vrati rozlozene datum a cas v Europe/Prague."""
    now = time.time() if now_epoch is None else float(now_epoch)
    dt = epoch_to_prague_datetime(now)
    d_obj = date(dt.year, dt.month, dt.day)
    sec_of_day = dt.hour * 3600 + dt.minute * 60 + dt.second
    return {
        "epoch": now,
        "year": dt.year,
        "month": dt.month,
        "day": dt.day,
        "hour": dt.hour,
        "minute": dt.minute,
        "second": dt.second,
        "weekday": dt.weekday(),
        "weekdayCz": _CZ_WEEKDAYS_SHORT[dt.weekday()],
        "secOfDay": sec_of_day,
        "dateObj": d_obj,
        "dayKey": f"{dt.year:04d}-{dt.month:02d}-{dt.day:02d}",
    }


def format_prague_dt_cz(epoch_sec: float, include_time: bool = True) -> str:
    """Naformatuje timestamp jako napr. 'Čt 31.12. 08:00' nebo 'Čt 31.12.'."""
    dt = epoch_to_prague_datetime(epoch_sec)
    wd = _CZ_WEEKDAYS_SHORT[dt.weekday()]
    if include_time:
        return f"{wd} {dt.day}.{dt.month}. {dt.hour:02d}:{dt.minute:02d}"
    return f"{wd} {dt.day}.{dt.month}."


def format_duration_cz(seconds: float) -> str:
    """Lidsky citelny odpocet (napr. '1d 21h 52m', '4h 12m', '14m 08s', '35s')."""
    rem = max(0, int(round(float(seconds))))
    days, rem = divmod(rem, 86400)
    hours, rem = divmod(rem, 3600)
    mins, secs = divmod(rem, 60)
    if days > 0:
        return f"{days}d {hours:02d}h {mins:02d}m"
    if hours > 0:
        return f"{hours}h {mins:02d}m"
    if mins > 0:
        return f"{mins}m {secs:02d}s"
    return f"{secs}s"


def get_cb_calendar_state(now_epoch: float | None = None) -> dict[str, Any]:
    """Vyhodnoti stav 14denniho kalendare CB pro dany okamzik.

    Mozne hodnoty `state`:
    - 'OFF_SEASON': prestavka mezi koly (Po 08:00 -> startovni Ct 07:54:59) — starter je 100% v klidu.
    - 'START_PRECHECK': startovni ctvrtek 07:55:00..08:00:01 — kontrola/restart Chrome s cistou cache.
    - 'START_POLL_WINDOW': startovni ctvrtek 08:00:02..08:45:00 — polling otevreni CB (pokryje ~08:05–08:06 na H).
    - 'ACTIVE_ROUND': bezici 11denni kolo CB (od Ct 08:45:01 az do 2. pondeli 07:59:59).
    """
    p = prague_now_parts(now_epoch)
    now = float(p["epoch"])
    cur_date: date = p["dateObj"]
    sec_of_day = int(p["secOfDay"])
    cyc = (cur_date.toordinal() - ANCHOR_START_THU_ORD) % CYCLE_DAYS

    is_off_season_break = bool(
        cyc in (12, 13)
        or (cyc == 11 and sec_of_day >= ROUND_OPEN_SEC)
        or (cyc == 0 and sec_of_day < ROUND_OPEN_SEC)
    )

    if cyc in (12, 13) or (cyc == 11 and sec_of_day >= ROUND_OPEN_SEC) or (cyc == 0 and sec_of_day < PRECHECK_START_SEC):
        state = "OFF_SEASON"
    elif cyc == 0 and PRECHECK_START_SEC <= sec_of_day < POLL_WINDOW_START_SEC:
        state = "START_PRECHECK"
    elif cyc == 0 and POLL_WINDOW_START_SEC <= sec_of_day <= POLL_WINDOW_END_SEC:
        state = "START_POLL_WINDOW"
    else:
        state = "ACTIVE_ROUND"

    if cyc == 0 and sec_of_day <= POLL_WINDOW_END_SEC:
        target_thu = cur_date
    else:
        days_ahead = (CYCLE_DAYS - cyc) % CYCLE_DAYS or CYCLE_DAYS
        target_thu = cur_date + timedelta(days=days_ahead)

    next_start_ep = prague_local_to_epoch(target_thu.year, target_thu.month, target_thu.day, 8, 0, 0)
    next_precheck_ep = next_start_ep - (ROUND_OPEN_SEC - PRECHECK_START_SEC)
    next_poll_start_ep = next_start_ep - (ROUND_OPEN_SEC - POLL_WINDOW_START_SEC)
    next_poll_end_ep = next_start_ep + (POLL_WINDOW_END_SEC - ROUND_OPEN_SEC)

    sec_to_precheck = max(0, int(round(next_precheck_ep - now)))
    sec_to_start = max(0, int(round(next_start_ep - now)))

    return {
        "state": state,
        "isOffSeasonBreak": is_off_season_break,
        "isStartThursday": cyc == 0,
        "cycleDay": cyc,
        "todayKey": p["dayKey"],
        "secOfDay": sec_of_day,
        "nextStartEpoch": next_start_ep,
        "nextPrecheckEpoch": next_precheck_ep,
        "nextPollStartEpoch": next_poll_start_ep,
        "nextPollEndEpoch": next_poll_end_ep,
        "nextStartLabel": format_prague_dt_cz(next_start_ep, include_time=True),
        "nextStartShortDate": format_prague_dt_cz(next_start_ep, include_time=False),
        "nextPrecheckLabel": format_prague_dt_cz(next_precheck_ep, include_time=True),
        "secondsToPrecheck": sec_to_precheck,
        "secondsToStart": sec_to_start,
        "countdownToStartTxt": format_duration_cz(sec_to_start),
        "countdownToPrecheckTxt": format_duration_cz(sec_to_precheck),
    }


def is_cb_off_season_break(now_epoch: float | None = None) -> bool:
    """Vrati True behem 72hodinove prestavky mezi koly CB (Po 08:00:00 -> startovni Ct 07:59:59)."""
    return bool(get_cb_calendar_state(now_epoch)["isOffSeasonBreak"])


def format_day_key_short_cz(day_key: str) -> str:
    """Prevede 'YYYY-MM-DD' na kratky cesky popis dne (napr. 'Čt 31.12.')."""
    try:
        d_obj = date.fromisoformat(str(day_key or "").strip())
        return f"{_CZ_WEEKDAYS_SHORT[d_obj.weekday()]} {d_obj.day}.{d_obj.month}."
    except Exception:
        return str(day_key or "")


def get_current_cb_round_info(now_epoch: float | None = None) -> dict[str, Any]:
    """Vrati identifikator a rozsah aktualniho (nebo v 72h prestavce prave skonceneho) 11denniho kola CB."""
    p = prague_now_parts(now_epoch)
    cur_date: date = p["dateObj"]
    sec_of_day = int(p["secOfDay"])
    cyc = (cur_date.toordinal() - ANCHOR_START_THU_ORD) % CYCLE_DAYS
    back_days = CYCLE_DAYS if (cyc == 0 and sec_of_day < ROUND_OPEN_SEC) else cyc
    start_date = cur_date - timedelta(days=back_days)
    end_date = start_date + timedelta(days=11)
    is_break = bool(
        cyc in (12, 13)
        or (cyc == 11 and sec_of_day >= ROUND_OPEN_SEC)
        or (cyc == 0 and sec_of_day < ROUND_OPEN_SEC)
    )
    round_key = f"{start_date.year:04d}-{start_date.month:02d}-{start_date.day:02d}"
    label_cz = f"{start_date.day}.{start_date.month}. – {end_date.day}.{end_date.month}." + (
        " (ukončeno)" if is_break else ""
    )
    return {
        "roundKey": round_key,
        "todayKey": str(p["dayKey"]),
        "labelCz": label_cz,
        "isBreak": is_break,
        "startEpoch": prague_local_to_epoch(start_date.year, start_date.month, start_date.day, 8, 0, 0),
        "endEpoch": prague_local_to_epoch(end_date.year, end_date.month, end_date.day, 8, 0, 0),
    }
