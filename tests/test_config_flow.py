"""Tests for the config, reauth, reconfigure and options flows."""

from __future__ import annotations

from unittest.mock import patch

from homeassistant.config_entries import SOURCE_USER
from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry
from pytest_homeassistant_custom_component.test_util.aiohttp import AiohttpClientMocker

from custom_components.muslimsalat.const import (
    API_BASE,
    AUTO,
    CONF_ASR,
    CONF_HIJRI_ADJUSTMENT,
    CONF_LOCATION_MODE,
    CONF_METHOD,
    CONF_PLACE,
    DOMAIN,
    LOCATION_CITY,
    LOCATION_HOME,
)

from .conftest import KEY, NOW, load

HOME_URL = f"{API_BASE}/32.8734,-117.2274/daily.json"  # tests' default home


@pytest.fixture(autouse=True)
def no_setup():
    """Flows only: do not set the entry up."""
    with patch("custom_components.muslimsalat.async_setup_entry", return_value=True):
        yield


async def _start(hass: HomeAssistant):
    return await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})


async def test_home_location(hass: HomeAssistant, mock_api: AiohttpClientMocker) -> None:
    """Home location: nothing but the key, everything automatic."""
    mock_api.get(HOME_URL, json=load("london_daily.json"))
    result = await _start(hass)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    assert "docs.globalquran.com/keys" in result["description_placeholders"]["keys_url"]

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: f" {KEY} ", CONF_LOCATION_MODE: LOCATION_HOME}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "London"
    assert result["data"] == {
        CONF_API_KEY: KEY,
        CONF_LOCATION_MODE: LOCATION_HOME,
        CONF_PLACE: None,
    }
    assert result["options"] == {CONF_METHOD: AUTO, CONF_ASR: AUTO, CONF_HIJRI_ADJUSTMENT: 0}
    assert result["result"].unique_id == LOCATION_HOME
    _, url, _, _ = mock_api.mock_calls[-1]
    assert "method" not in url.query and "asr" not in url.query


async def test_city_with_method(hass: HomeAssistant, mock_api: AiohttpClientMocker) -> None:
    """A city, with a method and Asr chosen: both are sent and kept."""
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {
            CONF_API_KEY: KEY,
            CONF_LOCATION_MODE: LOCATION_CITY,
            CONF_METHOD: "diyanet",
            CONF_ASR: "hanafi",
        },
    )
    assert result["step_id"] == "city"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PLACE: "  London  "}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "London"
    assert result["data"][CONF_PLACE] == "London"
    assert result["options"][CONF_METHOD] == "diyanet"
    assert result["options"][CONF_ASR] == "hanafi"
    assert result["result"].unique_id == "city:london"
    _, url, _, _ = mock_api.mock_calls[-1]
    assert url.query["method"] == "diyanet"
    assert url.query["asr"] == "hanafi"


@pytest.mark.parametrize(
    ("kwargs", "error"),
    [
        ({"json": load("not_found.json")}, "place_not_found"),
        ({"status": 500}, "cannot_connect"),
        ({"status": 401}, "invalid_auth"),
    ],
)
async def test_city_errors_then_ok(
    hass: HomeAssistant, aioclient_mock: AiohttpClientMocker, kwargs, error
) -> None:
    """Errors show on the city form; a good answer then finishes."""
    aioclient_mock.get(f"{API_BASE}/api/methods.json", status=500)
    aioclient_mock.get(f"{API_BASE}/Nowhere/daily.json", **kwargs)
    aioclient_mock.get(f"{API_BASE}/London/daily.json", json=load("london_daily.json"))
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: KEY, CONF_LOCATION_MODE: LOCATION_CITY}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PLACE: "Nowhere"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"base": error}
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PLACE: "London"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_unexpected_error(hass: HomeAssistant, mock_api: AiohttpClientMocker) -> None:
    """Anything unexpected is 'unknown'."""
    result = await _start(hass)
    with patch(
        "custom_components.muslimsalat.config_flow.MuslimSalatClient.async_get_times",
        side_effect=ValueError,
    ):
        result = await hass.config_entries.flow.async_configure(
            result["flow_id"], {CONF_API_KEY: KEY, CONF_LOCATION_MODE: LOCATION_HOME}
        )
    assert result["errors"] == {"base": "unknown"}


async def test_home_error_shows_on_first_form(
    hass: HomeAssistant, mock_api: AiohttpClientMocker
) -> None:
    """With the home location, errors show on the first form."""
    mock_api.get(HOME_URL, status=500)
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: KEY, CONF_LOCATION_MODE: LOCATION_HOME}
    )
    assert result["step_id"] == "user"
    assert result["errors"] == {"base": "cannot_connect"}


async def test_bad_key_and_no_home(hass: HomeAssistant, mock_api: AiohttpClientMocker) -> None:
    """A key that cannot be one, and no home location set."""
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: "abc", CONF_LOCATION_MODE: LOCATION_HOME}
    )
    assert result["errors"] == {CONF_API_KEY: "invalid_key_format"}

    hass.config.latitude = 0
    hass.config.longitude = 0
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: KEY, CONF_LOCATION_MODE: LOCATION_HOME}
    )
    assert result["errors"] == {CONF_LOCATION_MODE: "no_home_location"}


async def test_already_configured(
    hass: HomeAssistant, mock_api: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """The same city twice is refused."""
    result = await _start(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: KEY, CONF_LOCATION_MODE: LOCATION_CITY}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_PLACE: "london"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"


async def test_reauth(
    hass: HomeAssistant, mock_api: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """A new key replaces the old one."""
    result = await config_entry.start_reauth_flow(hass)
    assert result["step_id"] == "reauth_confirm"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {CONF_API_KEY: "x"})
    assert result["errors"] == {CONF_API_KEY: "invalid_key_format"}

    mock_api.clear_requests()
    mock_api.get(f"{API_BASE}/London/daily.json", status=403)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: "ms_bad_key_000"}
    )
    assert result["errors"] == {"base": "invalid_auth"}

    mock_api.clear_requests()
    mock_api.get(f"{API_BASE}/London/daily.json", json=load("london_daily.json"))
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_API_KEY: "ms_new_key_123"}
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reauth_successful"
    assert config_entry.data[CONF_API_KEY] == "ms_new_key_123"


async def test_reconfigure_city(
    hass: HomeAssistant, mock_api: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Move an entry to another city, or to the home location."""
    result = await config_entry.start_reconfigure_flow(hass)
    assert result["step_id"] == "reconfigure"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_LOCATION_MODE: LOCATION_CITY, CONF_PLACE: ""}
    )
    assert result["errors"] == {CONF_PLACE: "place_required"}

    mock_api.get(f"{API_BASE}/Manchester/daily.json", json=load("london_daily.json"))
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_LOCATION_MODE: LOCATION_CITY, CONF_PLACE: "Manchester"}
    )
    assert result["reason"] == "reconfigure_successful"
    assert config_entry.data[CONF_PLACE] == "Manchester"
    assert config_entry.unique_id == "city:manchester"

    mock_api.get(HOME_URL, json=load("london_daily.json"))
    result = await config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_LOCATION_MODE: LOCATION_HOME}
    )
    assert result["reason"] == "reconfigure_successful"
    assert config_entry.data[CONF_LOCATION_MODE] == LOCATION_HOME
    assert config_entry.data[CONF_PLACE] is None
    assert config_entry.title == "London"


async def test_reconfigure_errors(
    hass: HomeAssistant, mock_api: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Duplicate place, no home location, place not found."""
    MockConfigEntry(domain=DOMAIN, unique_id="city:paris", data={}).add_to_hass(hass)
    result = await config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_LOCATION_MODE: LOCATION_CITY, CONF_PLACE: "Paris"}
    )
    assert result["reason"] == "already_configured"

    hass.config.latitude = hass.config.longitude = 0
    result = await config_entry.start_reconfigure_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_LOCATION_MODE: LOCATION_HOME}
    )
    assert result["errors"] == {CONF_LOCATION_MODE: "no_home_location"}

    mock_api.get(f"{API_BASE}/Nowhere/daily.json", json=load("not_found.json"))
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {CONF_LOCATION_MODE: LOCATION_CITY, CONF_PLACE: "Nowhere"}
    )
    assert result["errors"] == {"base": "place_not_found"}


@pytest.mark.freeze_time(NOW)
async def test_options(
    hass: HomeAssistant, mock_api: AiohttpClientMocker, config_entry: MockConfigEntry
) -> None:
    """Choose a method, then back to automatic."""
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    assert result["step_id"] == "init"
    values = [o["value"] for o in result["data_schema"].schema[CONF_METHOD].config["options"]]
    assert values[0] == AUTO
    assert "diyanet" in values
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {CONF_METHOD: "diyanet", CONF_ASR: "shafi", CONF_HIJRI_ADJUSTMENT: 1},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert config_entry.options == {
        CONF_METHOD: "diyanet",
        CONF_ASR: "shafi",
        CONF_HIJRI_ADJUSTMENT: 1,
    }

    # A method no longer in the list is still offered, so it can be seen.
    hass.config_entries.async_update_entry(config_entry, options={CONF_METHOD: "gone"})
    result = await hass.config_entries.options.async_init(config_entry.entry_id)
    values = [o["value"] for o in result["data_schema"].schema[CONF_METHOD].config["options"]]
    assert "gone" in values
