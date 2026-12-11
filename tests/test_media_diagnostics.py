"""Tests for the adhan media source, the audio files and diagnostics."""

from __future__ import annotations

from homeassistant.components import media_source
from homeassistant.components.media_player import BrowseError
from homeassistant.core import HomeAssistant
import pytest
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.muslimsalat.diagnostics import async_get_config_entry_diagnostics

from .conftest import KEY, NOW


@pytest.mark.freeze_time(NOW)
async def test_media_source(
    hass: HomeAssistant, mock_api, config_entry, hass_client_no_auth: ClientSessionGenerator
) -> None:
    """Both recordings resolve to local files that are served."""
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()

    root = await media_source.async_browse_media(hass, "media-source://muslimsalat")
    assert [c.identifier for c in root.children] == ["adhan", "adhan_fajr"]
    assert all(c.can_play for c in root.children)
    with pytest.raises(BrowseError):
        await media_source.async_browse_media(hass, "media-source://muslimsalat/adhan")

    client = await hass_client_no_auth()
    for ident, file in (
        ("adhan", "adhan.mp3"),
        ("adhan_fajr", "adhan-fajr.mp3"),
        ("adhan-fajr.mp3", "adhan-fajr.mp3"),
    ):
        play = await media_source.async_resolve_media(
            hass, f"media-source://muslimsalat/{ident}", None
        )
        assert play.url == f"/muslimsalat_audio/{file}"
        assert play.mime_type == "audio/mpeg"
        resp = await client.get(play.url)
        assert resp.status == 200
        assert len(await resp.read()) > 1_000_000

    with pytest.raises(media_source.Unresolvable):
        await media_source.async_resolve_media(hass, "media-source://muslimsalat/nope", None)


@pytest.mark.freeze_time(NOW)
async def test_diagnostics(hass: HomeAssistant, mock_api, config_entry) -> None:
    """The key and the position are redacted."""
    await hass.config_entries.async_setup(config_entry.entry_id)
    await hass.async_block_till_done()
    diag = await async_get_config_entry_diagnostics(hass, config_entry)
    text = str(diag)
    assert KEY not in text
    assert "51.508" not in text
    assert diag["entry"]["data"]["api_key"] == "**REDACTED**"
    assert diag["entry"]["data"]["place"] == "**REDACTED**"
    tt = diag["timetable"]
    assert tt["place"]["timetable"].startswith("Regent's Park")
    assert tt["place"]["latitude"] == "**REDACTED**"
    assert tt["method_sent"] is None
    assert tt["today"]["fajr"] == "2026-12-11T06:11:00+00:00"
    assert tt["first_day"] == "2026-12-01"
    assert tt["hijri_today"] == (1448, 7, 2)
    assert tt["ramadan"] is False


async def test_diagnostics_without_data(hass: HomeAssistant, config_entry) -> None:
    """Diagnostics before any data."""

    class Coord:
        data = None
        last_update_success = False

    config_entry.runtime_data = Coord()
    diag = await async_get_config_entry_diagnostics(hass, config_entry)
    assert "timetable" not in diag
