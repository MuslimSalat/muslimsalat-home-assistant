"""The adhan blueprint, run as a real automation."""

from __future__ import annotations

import asyncio
from pathlib import Path
import shutil
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.automation.config import AUTOMATION_BLUEPRINT_SCHEMA
from homeassistant.components.blueprint import models
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import load_yaml_dict
import pytest
from pytest_homeassistant_custom_component.common import (
    async_fire_time_changed,
    async_mock_service,
)

BLUEPRINT = Path(__file__).parent.parent / "blueprints/automation/muslimsalat/adhan.yaml"


def test_blueprint_is_valid() -> None:
    """The file is a valid automation blueprint."""
    bp = models.Blueprint(
        load_yaml_dict(str(BLUEPRINT)),
        expected_domain="automation",
        schema=AUTOMATION_BLUEPRINT_SCHEMA,
    )
    assert bp.domain == "automation"
    assert "prayer_event" in bp.inputs
    assert "fajr_adhan" in bp.inputs


async def _automation(hass: HomeAssistant, tmp_path: Path, **inputs: Any) -> tuple[list, list]:
    hass.config.config_dir = str(tmp_path)
    target = tmp_path / "blueprints/automation/muslimsalat"
    target.mkdir(parents=True)
    shutil.copy(BLUEPRINT, target / "adhan.yaml")
    hass.states.async_set("media_player.kitchen", "idle", {"volume_level": 0.2})
    hass.states.async_set("media_player.lounge", "off", {})
    hass.states.async_set("event.london_prayer", "unknown", {"event_type": None})
    play = async_mock_service(hass, "media_player", "play_media")
    volume = async_mock_service(hass, "media_player", "volume_set")
    assert await async_setup_component(
        hass,
        "automation",
        {
            "automation": {
                "use_blueprint": {
                    "path": "muslimsalat/adhan.yaml",
                    "input": {
                        "prayer_event": "event.london_prayer",
                        "media_players": ["media_player.kitchen", "media_player.lounge"],
                        **inputs,
                    },
                }
            }
        },
    )
    await hass.async_block_till_done()
    return play, volume


def _fire(hass: HomeAssistant, prayer: str, when: str | None = None) -> None:
    hass.states.async_set(
        "event.london_prayer",
        when or dt_util.utcnow().isoformat(),
        {"event_type": prayer},
    )


@pytest.mark.freeze_time("2026-12-11T06:11:00+00:00")
async def test_fajr_and_volume_restore(
    hass: HomeAssistant, tmp_path: Path, freezer: FrozenDateTimeFactory
) -> None:
    """Fajr plays Fajr's adhan at the chosen volume, then the volume goes back."""
    play, volume = await _automation(hass, tmp_path, volume=60)
    _fire(hass, "fajr")
    # The run now waits 10 s; block_till_done would wait for it, so step the loop.
    for _ in range(20):
        await asyncio.sleep(0)
    assert len(play) == 1
    assert play[0].data["media_content_id"] == "media-source://muslimsalat/adhan_fajr"
    assert play[0].data["entity_id"] == ["media_player.kitchen", "media_player.lounge"]
    assert "announce" not in play[0].data
    assert volume[0].data["volume_level"] == 0.6

    freezer.tick(15)
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()
    assert volume[-1].data == {"entity_id": ["media_player.kitchen"], "volume_level": 0.2}


@pytest.mark.freeze_time("2026-12-11T11:59:00+00:00")
async def test_other_prayers_and_filters(hass: HomeAssistant, tmp_path: Path) -> None:
    """Standard adhan for Dhuhr; nothing for sunrise, unchosen prayers or old events."""
    play, _ = await _automation(
        hass, tmp_path, prayers=["dhuhr", "maghrib"], restore_volume=False, announce=True
    )
    _fire(hass, "sunrise")
    _fire(hass, "asr")
    _fire(hass, "maghrib", "2026-12-10T15:54:00+00:00")  # restored, a day old
    await hass.async_block_till_done()
    assert play == []
    _fire(hass, "dhuhr")
    await hass.async_block_till_done()
    assert len(play) == 1
    assert play[0].data["media_content_id"] == "media-source://muslimsalat/adhan"
    assert play[0].data["announce"] is True


@pytest.mark.freeze_time("2026-12-11T11:59:00+00:00")
async def test_conditions(hass: HomeAssistant, tmp_path: Path) -> None:
    """Extra conditions can hold the adhan back."""
    hass.states.async_set("input_boolean.quiet", "on")
    play, _ = await _automation(
        hass,
        tmp_path,
        extra_conditions=[
            {"condition": "state", "entity_id": "input_boolean.quiet", "state": "off"}
        ],
    )
    _fire(hass, "dhuhr")
    await hass.async_block_till_done()
    assert play == []
