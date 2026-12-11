"""A small client for the MuslimSalat v5 API (https://muslimsalat.com/api/).

Rule from the MuslimSalat apps spec: with no ``method`` and no ``asr`` the
server answers with the place's own convention, which is the local mosque's
timetable where one is known. So ``method`` and ``asr`` are sent only when
the user chose one; they are never filled in from a default.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import re
from typing import Any
from urllib.parse import quote
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import aiohttp

from .const import API_BASE, API_FIELDS

TIMEOUT = aiohttp.ClientTimeout(total=20)
USER_AGENT = (
    "HomeAssistant-MuslimSalat/1.0 (+https://github.com/MuslimSalat/muslimsalat-home-assistant)"
)

_TIME_RE = re.compile(r"^\s*(\d{1,2}):(\d{2})\s*([ap])?\.?\s*m?\.?\s*$", re.IGNORECASE)
_KEY_RE = re.compile(r"[^A-Za-z0-9_\-]")


class MuslimSalatError(Exception):
    """Base error."""


class MuslimSalatConnectionError(MuslimSalatError):
    """The API could not be reached or answered with an error."""


class MuslimSalatAuthError(MuslimSalatError):
    """The API did not accept the key."""


class MuslimSalatPlaceNotFoundError(MuslimSalatError):
    """The API could not find the place."""


def clean_key(key: str) -> str:
    """Keep letters, digits, underscore and dash; a key is at least 8 long."""
    key = _KEY_RE.sub("", key or "")
    return key if len(key) >= 8 else ""


def place_from_coordinates(latitude: float, longitude: float) -> str:
    """The place string for a position: ``lat,lng`` rounded to 4 decimals."""
    return f"{latitude:.4f},{longitude:.4f}"


@dataclass(frozen=True, slots=True)
class Place:
    """What the API says about the place."""

    query: str
    city: str
    state: str
    country: str
    country_code: str
    latitude: float | None
    longitude: float | None
    qibla: float | None
    timezone: str
    method_id: str
    method_name: str

    @property
    def name(self) -> str:
        """City, state, country without empty parts or repeats."""
        parts: list[str] = []
        for part in (self.city, self.state, self.country):
            if part and part not in parts:
                parts.append(part)
        return ", ".join(parts) or self.query


@dataclass(frozen=True, slots=True)
class Day:
    """One day of the timetable, with aware datetimes in the place's zone."""

    day: date
    times: dict[str, datetime]
    hijri: tuple[int, int, int] | None
    asr_hanafi: datetime | None = None


@dataclass(slots=True)
class Timetable:
    """A place and the days known for it."""

    place: Place
    days: dict[date, Day] = field(default_factory=dict)


def _f(value: Any) -> float | None:
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


def parse_date(value: str) -> date:
    """Parse ``2026-12-11`` or ``2027-2-20`` (the API does not always pad)."""
    year, month, day = (int(p) for p in str(value).strip().split("-"))
    return date(year, month, day)


def parse_hijri(value: Any) -> tuple[int, int, int] | None:
    """Parse ``1448-07-02`` into (year, month, day)."""
    try:
        year, month, day = (int(p) for p in str(value).strip().split("-"))
    except (TypeError, ValueError):
        return None
    if not 1 <= month <= 12 or not 1 <= day <= 30:
        return None
    return (year, month, day)


def parse_clock(value: Any) -> tuple[int, int] | None:
    """Parse ``6:11 am``, ``12:05 pm`` or ``18:11`` into (hour, minute)."""
    match = _TIME_RE.match(str(value or ""))
    if not match:
        return None
    hour, minute, half = int(match.group(1)), int(match.group(2)), match.group(3)
    if half:
        if not 1 <= hour <= 12:
            return None
        hour = hour % 12 + (12 if half.lower() == "p" else 0)
    if not 0 <= hour <= 23 or not 0 <= minute <= 59:
        return None
    return hour, minute


def parse_place(raw: dict[str, Any], query: str) -> Place:
    """Read the place fields of a response."""
    timezone = str(raw.get("timezone_name") or "")
    return Place(
        query=query,
        city=str(raw.get("city") or ""),
        state=str(raw.get("state") or ""),
        country=str(raw.get("country") or ""),
        country_code=str(raw.get("country_code") or ""),
        latitude=_f(raw.get("latitude")),
        longitude=_f(raw.get("longitude")),
        qibla=_f(raw.get("qibla_direction")),
        timezone=timezone,
        method_id=str(raw.get("prayer_method_id") or raw.get("method") or ""),
        method_name=str(raw.get("prayer_method_name") or ""),
    )


def zone_for(name: str, fallback: str) -> ZoneInfo:
    """The place's zone; the fallback (Home Assistant's zone) if unknown."""
    for candidate in (name, fallback, "UTC"):
        if not candidate:
            continue
        try:
            return ZoneInfo(candidate)
        except (ZoneInfoNotFoundError, ValueError):
            continue
    return ZoneInfo("UTC")


def parse_days(raw: dict[str, Any], zone: ZoneInfo) -> list[Day]:
    """Turn ``items`` into days. Times are wall-clock times in ``zone``.

    Maghrib and Isha can pass midnight far north in summer; a time earlier
    than the one before it belongs to the next calendar day.
    """
    days: list[Day] = []
    for item in raw.get("items") or []:
        try:
            day = parse_date(item["date_for"])
        except (KeyError, ValueError, TypeError):
            continue
        times: dict[str, datetime] = {}
        previous: datetime | None = None
        for moment in ("fajr", "sunrise", "dhuhr", "asr", "maghrib", "isha"):
            clock = parse_clock(item.get(API_FIELDS[moment]))
            if clock is None:
                continue
            when = datetime(day.year, day.month, day.day, *clock, tzinfo=zone)
            if previous is not None and when < previous and moment in ("maghrib", "isha"):
                when += timedelta(days=1)
            times[moment] = when
            previous = when
        if not all(p in times for p in ("fajr", "dhuhr", "asr", "maghrib", "isha")):
            continue
        imsak = parse_clock(item.get("imsak"))
        if imsak is not None:
            when = datetime(day.year, day.month, day.day, *imsak, tzinfo=zone)
            if when <= times["fajr"]:
                times["imsak"] = when
        hanafi = parse_clock(item.get("asr_hanafi"))
        days.append(
            Day(
                day=day,
                times=times,
                hijri=parse_hijri(item.get("hijri_date")),
                asr_hanafi=(
                    datetime(day.year, day.month, day.day, *hanafi, tzinfo=zone) if hanafi else None
                ),
            )
        )
    return days


class MuslimSalatClient:
    """Fetch timetables for one place."""

    def __init__(
        self,
        session: aiohttp.ClientSession,
        api_key: str,
        base_url: str = API_BASE,
    ) -> None:
        """Create the client."""
        self._session = session
        self._key = api_key
        self._base = base_url.rstrip("/")

    def _url(self, place: str, period: str) -> str:
        return f"{self._base}/{quote(place.strip(), safe=',')}/{period}.json"

    async def _get(self, url: str, params: dict[str, str] | None = None) -> Any:
        headers = {"Accept": "application/json", "User-Agent": USER_AGENT}
        if self._key:
            headers["X-API-Key"] = self._key
        try:
            async with self._session.get(
                url, params=params, headers=headers, timeout=TIMEOUT
            ) as resp:
                if resp.status in (401, 403):
                    raise MuslimSalatAuthError(f"key not accepted ({resp.status})")
                if resp.status == 429:
                    raise MuslimSalatConnectionError("too many requests (429)")
                if resp.status >= 400:
                    raise MuslimSalatConnectionError(f"HTTP {resp.status}")
                try:
                    return await resp.json(content_type=None)
                except ValueError as err:
                    raise MuslimSalatConnectionError("not JSON") from err
        except (TimeoutError, aiohttp.ClientError) as err:
            raise MuslimSalatConnectionError(str(err) or type(err).__name__) from err

    async def async_get_times(
        self,
        place: str,
        period: str = "monthly",
        *,
        day: date | None = None,
        method: str | None = None,
        asr: str | None = None,
    ) -> dict[str, Any]:
        """Return the raw response for a place.

        ``method`` and ``asr`` are sent only when given; ``ramadan=1`` adds
        Imsak and Iftar to every day.
        """
        params = {"ramadan": "1"}
        if day is not None:
            params["date"] = day.isoformat()
        if method:
            params["method"] = method
        if asr:
            params["asr"] = asr
        raw = await self._get(self._url(place, period), params)
        if not isinstance(raw, dict):
            raise MuslimSalatConnectionError("unexpected answer")
        if str(raw.get("status_valid")) != "1":
            raise MuslimSalatPlaceNotFoundError(place)
        if not isinstance(raw.get("items"), list):
            raise MuslimSalatConnectionError("no items")
        return raw

    async def async_get_methods(self) -> list[dict[str, Any]]:
        """Return the list of calculation methods and timetables."""
        raw = await self._get(f"{self._base}/api/methods.json")
        if not isinstance(raw, list):
            raise MuslimSalatConnectionError("unexpected methods answer")
        return [m for m in raw if isinstance(m, dict) and m.get("id")]
