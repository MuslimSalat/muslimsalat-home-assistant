"""The MuslimSalat integration: prayer times from the local mosque's timetable."""

from __future__ import annotations

from pathlib import Path

from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_API_KEY, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType

from .api import MuslimSalatClient
from .const import AUDIO_URL_PATH, DOMAIN, STORAGE_VERSION
from .coordinator import MuslimSalatCoordinator

PLATFORMS: list[Platform] = [Platform.BINARY_SENSOR, Platform.EVENT, Platform.SENSOR]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type MuslimSalatConfigEntry = ConfigEntry[MuslimSalatCoordinator]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool | None:
    """Serve the bundled adhan recordings to media players."""
    await hass.http.async_register_static_paths(
        [StaticPathConfig(AUDIO_URL_PATH, str(Path(__file__).parent / "audio"), True)]
    )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: MuslimSalatConfigEntry) -> bool:
    """Set up one place."""
    client = MuslimSalatClient(async_get_clientsession(hass), entry.data[CONF_API_KEY])
    coordinator = MuslimSalatCoordinator(hass, entry, client)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_options_updated))
    return True


async def _async_options_updated(hass: HomeAssistant, entry: MuslimSalatConfigEntry) -> None:
    """Method, Asr or Hijri adjustment changed: start again with them."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: MuslimSalatConfigEntry) -> bool:
    """Unload a place."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_shutdown()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: MuslimSalatConfigEntry) -> None:
    """Delete the cached timetable with the entry."""
    await Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}").async_remove()
