"""Binary sensor: is it Ramadan at the place."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import MuslimSalatConfigEntry
from .const import RAMADAN_MONTH
from .coordinator import MuslimSalatCoordinator
from .entity import MuslimSalatEntity

PARALLEL_UPDATES = 0


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MuslimSalatConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the Ramadan binary sensor."""
    async_add_entities([RamadanBinarySensor(entry.runtime_data)])


class RamadanBinarySensor(MuslimSalatEntity, BinarySensorEntity):
    """On during Ramadan, from the Hijri date (with the user's adjustment)."""

    _attr_translation_key = "ramadan"

    def __init__(self, coordinator: MuslimSalatCoordinator) -> None:
        """Set up the sensor."""
        super().__init__(coordinator, "ramadan")

    @property
    def is_on(self) -> bool | None:
        """Whether today is in Ramadan."""
        data = self.coordinator.data
        return data.is_ramadan() if data else None

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Day of Ramadan, and today's Imsak and Iftar."""
        data = self.coordinator.data
        if data is None:
            return None
        hijri = data.hijri(data.today())
        day = data.day()
        in_ramadan = hijri is not None and hijri[1] == RAMADAN_MONTH
        return {
            "day": hijri[2] if in_ramadan and hijri else None,
            "imsak": day.times["imsak"].isoformat() if day and "imsak" in day.times else None,
            "iftar": day.times["maghrib"].isoformat() if day else None,
        }
