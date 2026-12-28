"""The home position stays out of everything a person might share."""

from __future__ import annotations

from http import HTTPStatus
import json
from typing import Any
from unittest.mock import Mock

import aiohttp
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator
from yarl import URL

from custom_components.muslimsalat.const import (
    API_BASE,
    CONF_LOCATION_MODE,
    CONF_PLACE,
    DOMAIN,
    LOCATION_HOME,
)

from .conftest import KEY, load, register_months

HOME = "32.8734,-117.2274"  # the tests' home position, as sent to the API
SECRETS = ("32.87", "117.22")
HOME_MONTHLY = f"{API_BASE}/{HOME}/monthly.json"


def _redirects() -> aiohttp.TooManyRedirects:
    """An aiohttp error whose text has the whole address in it."""
    error = aiohttp.TooManyRedirects(
        Mock(real_url=URL(HOME_MONTHLY)), (), status=302, message="Found"
    )
    assert HOME in str(error)
    return error


FAILURES = {
    "place_not_found": {"json": load("not_found.json")},
    "redirects": {"exc": _redirects()},
    "invalid_url": {"exc": aiohttp.InvalidURL(HOME_MONTHLY)},
    "server_error": {"status": 500},
}


def _entry(hass: HomeAssistant) -> MockConfigEntry:
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Home",
        unique_id=LOCATION_HOME,
        data={CONF_API_KEY: KEY, CONF_LOCATION_MODE: LOCATION_HOME, CONF_PLACE: None},
        options={},
    )
    entry.add_to_hass(hass)
    return entry


def _assert_private(text: str) -> None:
    for secret in SECRETS:
        assert secret not in text


@pytest.mark.freeze_time("2026-12-20T10:00:00+00:00")
@pytest.mark.parametrize("failure", FAILURES)
async def test_failed_refresh(
    hass: HomeAssistant,
    hass_client: ClientSessionGenerator,
    hass_access_token: str,
    aioclient_mock: AiohttpClientMocker,
    entity_registry: er.EntityRegistry,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
    failure: str,
) -> None:
    """A refresh fails while the cache covers today: file, sensor and log are clean."""
    refresh_token = hass.auth.async_validate_access_token(hass_access_token)
    assert refresh_token is not None
    register_months(aioclient_mock, HOME)
    entry = _entry(hass)
    entity_registry.async_get_or_create(
        "sensor",
        DOMAIN,
        f"{entry.entry_id}_last_update",
        suggested_object_id="last_update",
        disabled_by=None,
    )
    assert await async_setup_component(hass, "diagnostics", {})
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.LOADED

    aioclient_mock.clear_requests()
    aioclient_mock.get(HOME_MONTHLY, **FAILURES[failure])
    freezer.move_to("2026-12-30T10:00:00+00:00")  # two days left: a repair issue too
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done(wait_background_tasks=True)
    assert entry.runtime_data.data.offline

    # The whole file, as Home Assistant hands it to the person.
    # A new token: the first one ran out in the ten days that passed.
    client = await hass_client(hass.auth.async_create_access_token(refresh_token))
    response = await client.get(f"/api/diagnostics/config_entry/{entry.entry_id}")
    assert response.status == HTTPStatus.OK
    diagnostics: dict[str, Any] = await response.json()
    _assert_private(json.dumps(diagnostics))
    assert diagnostics["data"]["timetable"]["last_error"].startswith("MuslimSalat")
    assert diagnostics["data"]["timetable"]["place"]["qibla"] == "**REDACTED**"

    state = hass.states.get("sensor.last_update")
    assert state is not None
    assert state.attributes["last_error"]
    _assert_private(str(state.attributes))

    warnings = [
        r.getMessage() for r in caplog.records if r.name.startswith("custom_components.muslimsalat")
    ]
    assert any("using the cached timetable" in w for w in warnings)
    _assert_private(str(warnings))


@pytest.mark.parametrize("failure", FAILURES)
async def test_failed_setup(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, failure: str
) -> None:
    """Nothing cached: the reason shown on the integration's page is clean."""
    aioclient_mock.get(HOME_MONTHLY, **FAILURES[failure])
    entry = _entry(hass)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert entry.reason
    _assert_private(entry.reason)


async def test_title_is_never_the_position(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker
) -> None:
    """A home MuslimSalat has no name for gets Home Assistant's name for it."""
    raw = load("london_daily.json")
    raw.update(city="", state="", country="")
    aioclient_mock.get(f"{API_BASE}/{HOME}/daily.json", json=raw)
    register_months(aioclient_mock, HOME)
    aioclient_mock.get(f"{API_BASE}/api/methods.json", json=load("methods.json"))
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: KEY, CONF_LOCATION_MODE: LOCATION_HOME}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "test home"
