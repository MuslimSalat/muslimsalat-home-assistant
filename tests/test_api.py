"""Tests for the API client and parsing."""

from __future__ import annotations

from datetime import date, datetime
from zoneinfo import ZoneInfo

import aiohttp
from homeassistant.core import HomeAssistant
from homeassistant.helpers.aiohttp_client import async_get_clientsession
import pytest
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.muslimsalat.api import (
    MuslimSalatAuthError,
    MuslimSalatClient,
    MuslimSalatConnectionError,
    MuslimSalatPlaceNotFoundError,
    clean_key,
    parse_clock,
    parse_date,
    parse_days,
    parse_hijri,
    parse_place,
    place_from_coordinates,
    zone_for,
)
from custom_components.muslimsalat.const import API_BASE

from .conftest import KEY, load

NY = ZoneInfo("America/New_York")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("6:11 am", (6, 11)),
        ("12:05 am", (0, 5)),
        ("12:05 pm", (12, 5)),
        ("1:37 PM", (13, 37)),
        ("11:59 a.m.", (11, 59)),
        ("18:11", (18, 11)),
        ("0:30", (0, 30)),
        ("13:00 pm", None),
        ("25:00", None),
        ("", None),
        (None, None),
        ("soon", None),
    ],
)
def test_parse_clock(text, expected) -> None:
    """12- and 24-hour clock times."""
    assert parse_clock(text) == expected


def test_parse_date_and_hijri() -> None:
    """The API does not always pad months and days."""
    assert parse_date("2027-2-5") == date(2027, 2, 5)
    assert parse_date("2026-12-11") == date(2026, 12, 11)
    assert parse_hijri("1448-09-01") == (1448, 9, 1)
    assert parse_hijri("1448-13-01") is None
    assert parse_hijri("x") is None
    assert parse_hijri(None) is None


def test_clean_key_and_place() -> None:
    """Keys keep safe characters only; positions are rounded."""
    assert clean_key("  ms_abc-123 ") == "ms_abc-123"
    assert clean_key("short") == ""
    assert clean_key("abc<script>12345") == "abcscript12345"
    assert place_from_coordinates(51.50735, -0.12776) == "51.5074,-0.1278"


def test_zone_for() -> None:
    """Unknown zones fall back to Home Assistant's, then UTC."""
    assert zone_for("Europe/London", "UTC") == ZoneInfo("Europe/London")
    assert zone_for("Not/AZone", "Asia/Karachi") == ZoneInfo("Asia/Karachi")
    assert zone_for("", "") == ZoneInfo("UTC")


def test_parse_place_name() -> None:
    """Name without repeats or empty parts."""
    raw = load("london_daily.json")
    place = parse_place(raw, "London")
    assert place.method_name == "Regent's Park Mosque (London Central Mosque)"
    assert place.method_id == "regents-park"
    assert place.timezone == "Europe/London"
    assert place.qibla == pytest.approx(118.99)
    assert place.name == "London, UK"
    assert parse_place({"city": "", "state": "", "country": ""}, "q").name == "q"
    assert parse_place({"city": "A", "state": "A", "country": "B"}, "q").name == "A, B"


def test_parse_days_london() -> None:
    """A real month: wall-clock times in the place's zone, Imsak included."""
    days = parse_days(load("london_2027-02.json"), ZoneInfo("Europe/London"))
    assert len(days) == 28
    first = days[7]
    assert first.day == date(2027, 2, 8)
    assert first.hijri == (1448, 9, 1)
    assert first.times["fajr"] == datetime(2027, 2, 8, 5, 47, tzinfo=ZoneInfo("Europe/London"))
    assert first.times["imsak"] == first.times["fajr"]
    assert first.times["maghrib"].hour == 17
    assert first.asr_hanafi is not None


def test_parse_days_dst_and_midnight() -> None:
    """Times follow the place's daylight saving; Isha after midnight moves a day."""
    raw = {
        "items": [
            {
                "date_for": "2026-3-8",  # US clocks go forward this day
                "fajr": "6:10 am",
                "shurooq": "7:30 am",
                "dhuhr": "1:10 pm",
                "asr": "4:30 pm",
                "maghrib": "7:05 pm",
                "isha": "12:20 am",
                "imsak": "6:00 am",
                "hijri_date": "1447-09-19",
            },
            {"date_for": "2026-3-9", "fajr": "bad"},
            {"no_date": True},
        ]
    }
    (day,) = parse_days(raw, NY)
    assert day.times["fajr"].utcoffset().total_seconds() == -4 * 3600
    assert day.times["isha"] == datetime(2026, 3, 9, 0, 20, tzinfo=NY)
    assert day.times["imsak"] < day.times["fajr"]


def test_parse_days_imsak_after_fajr_ignored() -> None:
    """An Imsak later than Fajr is not used."""
    raw = load("london_daily.json")
    raw["items"][0]["imsak"] = "9:00 am"
    (day,) = parse_days(raw, ZoneInfo("Europe/London"))
    assert "imsak" not in day.times


async def test_client_sends_no_method_by_default(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """Only ramadan=1 and the date; never method or asr unless chosen."""
    aioclient_mock.get(f"{API_BASE}/new%20york/monthly.json", json=load("london_2026-12.json"))
    client = MuslimSalatClient(async_get_clientsession(hass), KEY)
    await client.async_get_times("new york", "monthly", day=date(2026, 12, 1))
    _, url, _, headers = aioclient_mock.mock_calls[-1]
    assert url.path == "/new york/monthly.json"
    assert dict(url.query) == {"ramadan": "1", "date": "2026-12-01"}
    assert headers["X-API-Key"] == KEY

    await client.async_get_times("new york", method="isna", asr="hanafi")
    _, url, _, _ = aioclient_mock.mock_calls[-1]
    assert dict(url.query) == {"ramadan": "1", "method": "isna", "asr": "hanafi"}


async def test_client_coordinates_in_path(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A position is sent as lat,lng with the comma kept."""
    aioclient_mock.get(f"{API_BASE}/51.5074,-0.1278/daily.json", json=load("london_daily.json"))
    client = MuslimSalatClient(async_get_clientsession(hass), "")
    await client.async_get_times("51.5074,-0.1278", "daily")
    _, url, _, headers = aioclient_mock.mock_calls[-1]
    assert url.raw_path == "/51.5074,-0.1278/daily.json"
    assert "X-API-Key" not in headers


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"status": 401}, MuslimSalatAuthError),
        ({"status": 403}, MuslimSalatAuthError),
        ({"status": 429}, MuslimSalatConnectionError),
        ({"status": 500}, MuslimSalatConnectionError),
        ({"text": "<html>"}, MuslimSalatConnectionError),
        ({"json": ["x"]}, MuslimSalatConnectionError),
        ({"json": {"status_valid": 1}}, MuslimSalatConnectionError),
        ({"json": load("not_found.json")}, MuslimSalatPlaceNotFoundError),
        ({"exc": aiohttp.ClientError()}, MuslimSalatConnectionError),
        ({"exc": TimeoutError()}, MuslimSalatConnectionError),
    ],
)
async def test_client_errors(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, kwargs, error
) -> None:
    """Each failure maps to one error."""
    aioclient_mock.get(f"{API_BASE}/London/daily.json", **kwargs)
    client = MuslimSalatClient(async_get_clientsession(hass), KEY)
    with pytest.raises(error):
        await client.async_get_times("London", "daily")


async def test_methods(hass: HomeAssistant, aioclient_mock: AiohttpClientMocker) -> None:
    """The methods list, and a bad answer."""
    aioclient_mock.get(f"{API_BASE}/api/methods.json", json=[*load("methods.json"), {"x": 1}])
    client = MuslimSalatClient(async_get_clientsession(hass), KEY)
    methods = await client.async_get_methods()
    assert [m["id"] for m in methods][:2] == ["acju-lk", "adams-center"]
    assert len(methods) == 5

    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{API_BASE}/api/methods.json", json={"no": "list"})
    with pytest.raises(MuslimSalatConnectionError):
        await client.async_get_methods()
