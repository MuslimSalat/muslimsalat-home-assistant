"""Event entity: fires at each prayer time (and at Imsak and sunrise).

One entity to trigger automations on, such as the adhan blueprint. Moments
that passed while Home Assistant was off are not fired late.
"""

from __future__ import annotations

from datetime import datetime

from homeassistant.components.event import EventEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import MuslimSalatConfigEntry
from .api import Day
from .const import MOMENTS, RAMADAN_MONTH
from .coordinator import MuslimSalatCoordinator
from .entity import MuslimSalatEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MuslimSalatConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the prayer event entity."""
    async_add_entities([PrayerEvent(entry.runtime_data)])


class PrayerEvent(MuslimSalatEntity, EventEntity):
    """Fires ``fajr``, ``dhuhr``, ``asr``, ``maghrib``, ``isha``, ``sunrise``, ``imsak``."""

    _attr_translation_key = "prayer"
    _attr_event_types = MOMENTS

    def __init__(self, coordinator: MuslimSalatCoordinator) -> None:
        """Set up the event entity."""
        super().__init__(coordinator, "prayer")

    async def async_added_to_hass(self) -> None:
        """Listen for moments."""
        await super().async_added_to_hass()
        self.async_on_remove(self.coordinator.async_add_moment_listener(self._async_moment))

    @callback
    def _async_moment(self, name: str, when: datetime, day: Day) -> None:
        data = self.coordinator.data
        hijri = data.hijri(day.day) if data else None
        ramadan = hijri is not None and hijri[1] == RAMADAN_MONTH
        self._trigger_event(
            name,
            {
                "time": when.isoformat(),
                "jumuah": name == "dhuhr" and when.weekday() == 4,
                "ramadan": ramadan,
                "iftar": name == "maghrib" and ramadan,
                "timetable": data.place.method_name if data else None,
            },
        )
        self.async_write_ha_state()
