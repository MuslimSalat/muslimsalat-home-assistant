"""Fixtures for the MuslimSalat tests."""

from __future__ import annotations

from collections.abc import Generator
import json
from pathlib import Path
from typing import Any

from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant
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
)

FIXTURES = Path(__file__).parent / "fixtures"
KEY = "ms_test_0123456789"
# A Friday in London; London is UTC in December, Home Assistant's own zone
# in tests is US/Pacific, so a mix-up of zones shows at once.
NOW = "2026-12-11T10:00:00+00:00"


def load(name: str) -> Any:
    """Read a fixture."""
    return json.loads((FIXTURES / name).read_text())


def month_url(place: str, first: str) -> str:
    """The monthly URL the client calls for a month."""
    return f"{API_BASE}/{place}/monthly.json?date={first}"


def register_months(aioclient_mock: AiohttpClientMocker, place: str = "London") -> None:
    """Answer the three months in the fixtures."""
    for month in ("2026-12", "2027-01", "2027-02"):
        aioclient_mock.get(month_url(place, f"{month}-01"), json=load(f"london_{month}.json"))


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> Generator[None]:
    """Load custom_components/ in every test."""
    yield


@pytest.fixture
def mock_api(aioclient_mock: AiohttpClientMocker) -> AiohttpClientMocker:
    """MuslimSalat answering as it did on 11 Dec 2026."""
    register_months(aioclient_mock)
    aioclient_mock.get(f"{API_BASE}/London/daily.json", json=load("london_daily.json"))
    aioclient_mock.get(f"{API_BASE}/api/methods.json", json=load("methods.json"))
    return aioclient_mock


@pytest.fixture
def config_entry(hass: HomeAssistant) -> MockConfigEntry:
    """A London entry with everything automatic."""
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="London, UK",
        unique_id="city:london",
        data={CONF_API_KEY: KEY, CONF_LOCATION_MODE: LOCATION_CITY, CONF_PLACE: "London"},
        options={CONF_METHOD: AUTO, CONF_ASR: AUTO, CONF_HIJRI_ADJUSTMENT: 0},
    )
    entry.add_to_hass(hass)
    return entry
