"""Tests for setup, the coordinator, its cache and its timing."""

from __future__ import annotations

from datetime import date, datetime, timedelta
import logging
import sys
import threading
from typing import Any
from zoneinfo import ZoneInfo

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import CONF_API_KEY, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.muslimsalat.api import Day, Place
from custom_components.muslimsalat.const import (
    API_BASE,
    CONF_ASR,
    CONF_HIJRI_ADJUSTMENT,
    CONF_LOCATION_MODE,
    CONF_METHOD,
    CONF_PLACE,
    DOMAIN,
    LOCATION_HOME,
    RETRY_INTERVAL,
)
from custom_components.muslimsalat.coordinator import MuslimSalatData, next_month

from .conftest import NOW, load, register_months

LONDON = ZoneInfo("Europe/London")


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()


def _state(hass: HomeAssistant, entity: str) -> Any:
    state = hass.states.get(entity)
    assert state is not None, entity
    return state


def _fail(aioclient_mock: AiohttpClientMocker, **kwargs: Any) -> None:
    aioclient_mock.clear_requests()
    aioclient_mock.get(f"{API_BASE}/London/monthly.json", **(kwargs or {"status": 500}))


async def _advance(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, to: str | timedelta
) -> None:
    if isinstance(to, timedelta):
        freezer.tick(to)
    else:
        freezer.move_to(to)
    async_fire_time_changed(hass, dt_util.utcnow())
    # Scheduled refreshes run as background tasks.
    await hass.async_block_till_done(wait_background_tasks=True)


@pytest.mark.freeze_time(NOW)
async def test_sensors(hass: HomeAssistant, mock_api, config_entry) -> None:
    """Times are the mosque's, in London's zone, not Home Assistant's."""
    assert hass.config.time_zone == "US/Pacific"
    await _setup(hass, config_entry)
    assert config_entry.state is ConfigEntryState.LOADED

    fajr = _state(hass, "sensor.london_uk_fajr")
    assert fajr.state == "2026-12-11T06:11:00+00:00"
    assert fajr.attributes["timetable"] == "Regent's Park Mosque (London Central Mosque)"
    assert fajr.attributes["tomorrow"] == "2026-12-12T06:12:00+00:00"
    assert fajr.attributes["attribution"] == "Prayer times from MuslimSalat.com"
    assert _state(hass, "sensor.london_uk_sunrise").state == "2026-12-11T07:53:00+00:00"
    dhuhr = _state(hass, "sensor.london_uk_dhuhr")
    assert dhuhr.attributes["jumuah"] is True
    asr = _state(hass, "sensor.london_uk_asr")
    assert asr.state == "2026-12-11T13:37:00+00:00"
    assert asr.attributes["asr_hanafi"] == "2026-12-11T14:07:00+00:00"
    assert _state(hass, "sensor.london_uk_maghrib").state == "2026-12-11T15:54:00+00:00"
    assert _state(hass, "sensor.london_uk_isha").state == "2026-12-11T17:31:00+00:00"
    assert _state(hass, "sensor.london_uk_imsak").state == "2026-12-11T06:11:00+00:00"
    iftar = _state(hass, "sensor.london_uk_iftar")
    assert iftar.state == "2026-12-11T15:54:00+00:00"
    assert iftar.attributes["ramadan"] is False

    nxt = _state(hass, "sensor.london_uk_next_prayer")
    assert nxt.state == "2026-12-11T11:59:00+00:00"
    assert nxt.attributes["prayer"] == "dhuhr"
    assert nxt.attributes["jumuah"] is True
    assert _state(hass, "sensor.london_uk_next_prayer_name").state == "jumuah"

    hijri = _state(hass, "sensor.london_uk_hijri_date")
    assert hijri.state == "2 Rajab 1448"
    assert hijri.attributes["date"] == "1448-07-02"
    assert hijri.attributes["month"] == 7

    qibla = _state(hass, "sensor.london_uk_qibla")
    assert float(qibla.state) == pytest.approx(118.99)
    assert qibla.attributes["unit_of_measurement"] == "°"
    assert 4700 < qibla.attributes["distance_to_makkah"] < 4850

    timetable = _state(hass, "sensor.london_uk_timetable")
    assert timetable.state == "Regent's Park Mosque (London Central Mosque)"
    assert timetable.attributes["method"] == "auto"
    assert timetable.attributes["time_zone"] == "Europe/London"

    ramadan = _state(hass, "binary_sensor.london_uk_ramadan")
    assert ramadan.state == "off"
    assert ramadan.attributes["day"] is None
    assert ramadan.attributes["iftar"] == "2026-12-11T15:54:00+00:00"

    # Disabled by default.
    assert hass.states.get("sensor.london_uk_last_update") is None

    # The automatic choice sends neither method nor asr.
    for _, url, _, headers in mock_api.mock_calls:
        assert "method" not in url.query
        assert "asr" not in url.query
        assert headers["X-API-Key"]


@pytest.mark.freeze_time(NOW)
async def test_unload_and_remove(
    hass: HomeAssistant, mock_api, config_entry, hass_storage: dict[str, Any]
) -> None:
    """The cache is saved, and removed with the entry."""
    await _setup(hass, config_entry)
    key = f"{DOMAIN}.{config_entry.entry_id}"
    assert "2026-12" in hass_storage[key]["data"]["months"]
    assert "items" not in hass_storage[key]["data"]["place"]
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    assert config_entry.state is ConfigEntryState.NOT_LOADED
    await hass.config_entries.async_remove(config_entry.entry_id)
    await hass.async_block_till_done()
    assert key not in hass_storage


@pytest.mark.freeze_time("2026-12-26T10:00:00+00:00")
async def test_fetches_next_month_near_month_end(
    hass: HomeAssistant, mock_api, config_entry
) -> None:
    """Within a week of the month's end, next month is fetched too."""
    await _setup(hass, config_entry)
    dates = [url.query.get("date") for _, url, _, _ in mock_api.mock_calls]
    assert dates == ["2026-12-01", "2027-01-01"]
    data = config_entry.runtime_data.data
    assert data.last_day == date(2027, 1, 31)


@pytest.mark.freeze_time(NOW)
async def test_offline_uses_cache(
    hass: HomeAssistant,
    mock_api,
    config_entry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """When MuslimSalat cannot be reached the cached month keeps working."""
    await _setup(hass, config_entry)
    _fail(mock_api)
    await _advance(hass, freezer, timedelta(hours=13))
    coordinator = config_entry.runtime_data
    assert coordinator.data.offline
    assert coordinator.update_interval == RETRY_INTERVAL
    assert coordinator.last_update_success
    assert "using the cached timetable" in caplog.text
    # 23:00 on the 11th: next prayer is tomorrow's Fajr, from the cache.
    assert _state(hass, "sensor.london_uk_next_prayer").state == "2026-12-12T06:12:00+00:00"
    assert _state(hass, "sensor.london_uk_fajr").state == "2026-12-11T06:11:00+00:00"

    # Logged once only.
    caplog.clear()
    await _advance(hass, freezer, RETRY_INTERVAL)
    assert "using the cached timetable" not in caplog.text

    # Back online.
    mock_api.clear_requests()
    register_months(mock_api)
    with caplog.at_level(logging.INFO):
        await _advance(hass, freezer, RETRY_INTERVAL)
    assert not coordinator.data.offline
    assert "reachable again" in caplog.text


@pytest.mark.freeze_time("2026-12-20T10:00:00+00:00")
async def test_offline_cache_running_out(
    hass: HomeAssistant,
    mock_api,
    config_entry,
    freezer: FrozenDateTimeFactory,
    issue_registry: ir.IssueRegistry,
) -> None:
    """A repair issue when offline and the cache is nearly used up."""
    await _setup(hass, config_entry)
    _fail(mock_api)
    await _advance(hass, freezer, "2026-12-30T10:00:00+00:00")
    issue_id = f"offline_{config_entry.entry_id}"
    issue = issue_registry.async_get_issue(DOMAIN, issue_id)
    assert issue is not None
    assert issue.translation_placeholders["days"] == "2"

    # Past the cache: unavailable.
    await _advance(hass, freezer, "2027-01-01T10:00:00+00:00")
    assert _state(hass, "sensor.london_uk_fajr").state == STATE_UNAVAILABLE

    # Back online: the issue goes, times come back.
    mock_api.clear_requests()
    register_months(mock_api)
    await _advance(hass, freezer, RETRY_INTERVAL)
    assert issue_registry.async_get_issue(DOMAIN, issue_id) is None
    assert _state(hass, "sensor.london_uk_fajr").state == "2027-01-01T06:26:00+00:00"


@pytest.mark.freeze_time(NOW)
async def test_restart_offline_from_disk(hass: HomeAssistant, mock_api, config_entry) -> None:
    """After a restart with no internet, the saved month is used."""
    await _setup(hass, config_entry)
    assert await hass.config_entries.async_unload(config_entry.entry_id)
    _fail(mock_api)
    await _setup(hass, config_entry)
    assert config_entry.state is ConfigEntryState.LOADED
    assert _state(hass, "sensor.london_uk_dhuhr").state == "2026-12-11T11:59:00+00:00"
    assert config_entry.runtime_data.data.offline


@pytest.mark.freeze_time(NOW)
async def test_no_cache_no_internet(hass: HomeAssistant, aioclient_mock, config_entry) -> None:
    """Without a cache and without internet, setup is retried."""
    _fail(aioclient_mock)
    await _setup(hass, config_entry)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


@pytest.mark.freeze_time(NOW)
async def test_place_not_found(hass: HomeAssistant, aioclient_mock, config_entry) -> None:
    """A place the API no longer finds, with no cache."""
    _fail(aioclient_mock, json=load("not_found.json"))
    await _setup(hass, config_entry)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


@pytest.mark.freeze_time(NOW)
async def test_empty_answer(hass: HomeAssistant, aioclient_mock, config_entry) -> None:
    """An answer with no usable days."""
    raw = load("london_2026-12.json")
    raw["items"] = []
    _fail(aioclient_mock, json=raw)
    await _setup(hass, config_entry)
    assert config_entry.state is ConfigEntryState.SETUP_RETRY


@pytest.mark.freeze_time(NOW)
async def test_auth_failure_without_cache(
    hass: HomeAssistant, aioclient_mock, config_entry
) -> None:
    """A refused key and nothing cached: setup error and reauth."""
    _fail(aioclient_mock, status=401)
    await _setup(hass, config_entry)
    assert config_entry.state is ConfigEntryState.SETUP_ERROR
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == [SOURCE_REAUTH]


@pytest.mark.freeze_time(NOW)
async def test_auth_failure_with_cache(
    hass: HomeAssistant, mock_api, config_entry, freezer: FrozenDateTimeFactory
) -> None:
    """A refused key with a cache: times keep going, reauth is asked for."""
    await _setup(hass, config_entry)
    _fail(mock_api, status=403)
    await _advance(hass, freezer, timedelta(hours=13))
    assert config_entry.state is ConfigEntryState.LOADED
    assert _state(hass, "sensor.london_uk_fajr").state != STATE_UNAVAILABLE
    flows = hass.config_entries.flow.async_progress()
    assert [f["context"]["source"] for f in flows] == [SOURCE_REAUTH]


@pytest.mark.freeze_time(NOW)
async def test_home_location(hass: HomeAssistant, aioclient_mock) -> None:
    """Home mode sends Home Assistant's own position."""
    register_months(aioclient_mock, "32.8734,-117.2274")
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Home",
        unique_id=LOCATION_HOME,
        data={
            CONF_API_KEY: "ms_test_0123456789",
            CONF_LOCATION_MODE: LOCATION_HOME,
            CONF_PLACE: None,
        },
        options={},
    )
    entry.add_to_hass(hass)
    await _setup(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    _, url, _, _ = aioclient_mock.mock_calls[0]
    assert url.raw_path == "/32.8734,-117.2274/monthly.json"


@pytest.mark.freeze_time(NOW)
async def test_options_change_refetches(hass: HomeAssistant, mock_api, config_entry) -> None:
    """A chosen method is sent; the old cache is not reused for it."""
    await _setup(hass, config_entry)
    mock_api.clear_requests()
    register_months(mock_api)
    hass.config_entries.async_update_entry(
        config_entry, options={CONF_METHOD: "diyanet", CONF_ASR: "hanafi", CONF_HIJRI_ADJUSTMENT: 0}
    )
    await hass.async_block_till_done()
    assert config_entry.state is ConfigEntryState.LOADED
    _, url, _, _ = mock_api.mock_calls[-1]
    assert url.query["method"] == "diyanet"
    assert url.query["asr"] == "hanafi"
    assert _state(hass, "sensor.london_uk_timetable").attributes["method"] == "diyanet"


@pytest.mark.freeze_time("2026-12-11T11:58:30+00:00")
async def test_prayer_event_and_next_prayer(
    hass: HomeAssistant, mock_api, config_entry, freezer: FrozenDateTimeFactory
) -> None:
    """The event fires at Dhuhr (Jumu'ah today) and the next prayer moves on."""
    await _setup(hass, config_entry)
    assert _state(hass, "event.london_uk_prayer").state == "unknown"
    await _advance(hass, freezer, "2026-12-11T11:59:00+00:00")
    event = _state(hass, "event.london_uk_prayer")
    assert event.attributes["event_type"] == "dhuhr"
    assert event.attributes["jumuah"] is True
    assert event.attributes["time"] == "2026-12-11T11:59:00+00:00"
    assert event.attributes["timetable"].startswith("Regent's Park")
    assert _state(hass, "sensor.london_uk_next_prayer").attributes["prayer"] == "asr"
    assert _state(hass, "sensor.london_uk_next_prayer_name").state == "asr"

    # Moments long missed (Home Assistant asleep) are not fired late.
    fired = event.state
    await _advance(hass, freezer, "2026-12-11T16:30:00+00:00")
    assert _state(hass, "event.london_uk_prayer").state == fired
    assert _state(hass, "sensor.london_uk_next_prayer_name").state == "isha"

    # Midnight at the place: tomorrow's times.
    await _advance(hass, freezer, "2026-12-12T00:00:01+00:00")
    assert _state(hass, "sensor.london_uk_fajr").state == "2026-12-12T06:12:00+00:00"
    assert _state(hass, "sensor.london_uk_hijri_date").state == "3 Rajab 1448"
    await _advance(hass, freezer, "2026-12-12T06:12:00+00:00")
    assert _state(hass, "event.london_uk_prayer").attributes["event_type"] == "fajr"


@pytest.mark.freeze_time("2027-02-10T12:00:00+00:00")
async def test_ramadan(hass: HomeAssistant, mock_api, config_entry) -> None:
    """Ramadan from the Hijri date."""
    await _setup(hass, config_entry)
    ramadan = _state(hass, "binary_sensor.london_uk_ramadan")
    assert ramadan.state == "on"
    assert ramadan.attributes["day"] == 3
    assert ramadan.attributes["imsak"] == "2027-02-10T05:44:00+00:00"
    assert _state(hass, "sensor.london_uk_hijri_date").attributes["ramadan_day"] == 3
    assert _state(hass, "sensor.london_uk_iftar").attributes["ramadan"] is True
    assert _state(hass, "sensor.london_uk_next_prayer").attributes["iftar"] is False


@pytest.mark.freeze_time("2027-02-08T17:04:30+00:00")
async def test_iftar_event(
    hass: HomeAssistant, mock_api, config_entry, freezer: FrozenDateTimeFactory
) -> None:
    """Maghrib in Ramadan is Iftar: one event, marked as such."""
    await _setup(hass, config_entry)
    assert _state(hass, "sensor.london_uk_next_prayer").attributes["iftar"] is True
    await _advance(hass, freezer, "2027-02-08T17:05:00+00:00")
    event = _state(hass, "event.london_uk_prayer")
    assert event.attributes["event_type"] == "maghrib"
    assert event.attributes["iftar"] is True
    assert event.attributes["ramadan"] is True


@pytest.mark.parametrize(
    ("now", "adjustment", "expected"),
    [
        ("2027-02-07T12:00:00+00:00", 0, "off"),
        ("2027-02-07T12:00:00+00:00", 1, "on"),
        ("2027-02-08T12:00:00+00:00", -1, "off"),
    ],
)
async def test_hijri_adjustment(
    hass: HomeAssistant,
    mock_api,
    config_entry,
    freezer: FrozenDateTimeFactory,
    now: str,
    adjustment: int,
    expected: str,
) -> None:
    """The adjustment moves Ramadan by whole days."""
    freezer.move_to(now)
    hass.config_entries.async_update_entry(
        config_entry, options={**config_entry.options, CONF_HIJRI_ADJUSTMENT: adjustment}
    )
    await _setup(hass, config_entry)
    assert _state(hass, "binary_sensor.london_uk_ramadan").state == expected


def _data(hijri: dict[int, tuple[int, int, int]], adjustment: int) -> MuslimSalatData:
    place = Place("q", "", "", "", "", None, None, None, "UTC", "", "")
    days = {}
    for d, h in hijri.items():
        day = date(2027, 2, d)
        t = datetime(2027, 2, d, 5, tzinfo=ZoneInfo("UTC"))
        days[day] = Day(day, {"fajr": t}, h)
    return MuslimSalatData(place, ZoneInfo("UTC"), days, None, hijri_adjustment=adjustment)


def test_hijri_adjustment_past_cache_edge() -> None:
    """Past the cache's edge the day moves within its month, never past it."""
    assert _data({28: (1448, 9, 21)}, 2).hijri(date(2027, 2, 28)) == (1448, 9, 23)
    assert _data({28: (1448, 9, 29)}, 1).hijri(date(2027, 2, 28)) == (1448, 9, 29)
    assert _data({1: (1448, 9, 1)}, -1).hijri(date(2027, 2, 1)) == (1448, 9, 1)
    assert _data({1: (1448, 9, 5)}, -2).hijri(date(2027, 2, 1)) == (1448, 9, 3)
    assert _data({}, 0).hijri(date(2027, 2, 1)) is None
    assert _data({}, 0).days_left() == 0
    assert _data({}, 0).next_prayer() is None


def test_next_month() -> None:
    """Month arithmetic."""
    assert next_month(date(2026, 12, 31)) == date(2027, 1, 1)
    assert next_month(date(2027, 1, 31)) == date(2027, 2, 1)
    assert next_month(date(2027, 2, 1)) == date(2027, 3, 1)


@pytest.mark.freeze_time(NOW)
async def test_time_zone_is_not_read_in_the_event_loop(
    hass: HomeAssistant, aioclient_mock, config_entry
) -> None:
    """ZoneInfo reads a file the first time; that must happen in an executor."""
    zone = "Pacific/Chatham"  # used by no other test, so not loaded yet
    raw = load("london_2026-12.json")
    raw["timezone_name"] = zone
    aioclient_mock.get(f"{API_BASE}/London/monthly.json", json=raw)
    ZoneInfo.clear_cache(only_keys=[zone])
    threads: list[int] = []
    watching = True

    def audit(event: str, args: tuple[Any, ...]) -> None:
        if watching and event == "open" and str(args[0]).endswith(zone):
            threads.append(threading.get_ident())

    sys.addaudithook(audit)  # cannot be removed, so it is switched off below
    try:
        await _setup(hass, config_entry)
    finally:
        watching = False
    assert config_entry.runtime_data.data.zone == ZoneInfo(zone)
    assert threads
    assert threading.get_ident() not in threads


@pytest.mark.freeze_time(NOW)
@pytest.mark.parametrize("name", ["Not/AZone", "../etc/passwd", "", None])
async def test_unknown_time_zone_uses_home_assistants(
    hass: HomeAssistant, aioclient_mock, config_entry, name: str | None
) -> None:
    """A zone that cannot be loaded falls back to Home Assistant's own."""
    raw = load("london_2026-12.json")
    raw["timezone_name"] = name
    aioclient_mock.get(f"{API_BASE}/London/monthly.json", json=raw)
    await _setup(hass, config_entry)
    assert config_entry.state is ConfigEntryState.LOADED
    assert str(config_entry.runtime_data.data.zone) == "US/Pacific"


@pytest.mark.freeze_time("2026-12-31T20:00:00+00:00")
async def test_new_month_at_home_but_not_at_the_place(
    hass: HomeAssistant, mock_api, config_entry
) -> None:
    """Already January in Auckland, still December in London, whose zone is not known yet."""
    await hass.config.async_set_time_zone("Pacific/Auckland")
    await _setup(hass, config_entry)
    dates = [url.query["date"] for _, url, _, _ in mock_api.mock_calls]
    assert dates == ["2027-01-01", "2026-12-01"]
    data = config_entry.runtime_data.data
    assert data.today() == date(2026, 12, 31)
    assert data.last_day == date(2027, 1, 31)
    fajr = _state(hass, "sensor.london_uk_fajr").state
    assert fajr.startswith("2026-12-31T06:")
