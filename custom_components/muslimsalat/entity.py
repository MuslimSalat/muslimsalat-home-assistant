"""Base entity for MuslimSalat."""

from __future__ import annotations

from urllib.parse import quote

from homeassistant.helpers.device_registry import DeviceEntryType, DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import API_BASE, ATTRIBUTION, DOMAIN
from .coordinator import MuslimSalatCoordinator


class MuslimSalatEntity(CoordinatorEntity[MuslimSalatCoordinator]):
    """An entity of one MuslimSalat place (one service device per place)."""

    _attr_attribution = ATTRIBUTION
    _attr_has_entity_name = True

    def __init__(self, coordinator: MuslimSalatCoordinator, key: str) -> None:
        """Set up the entity."""
        super().__init__(coordinator)
        entry = coordinator.config_entry
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            entry_type=DeviceEntryType.SERVICE,
            name=entry.title,
            manufacturer="MuslimSalat",
            model="Prayer times",
            configuration_url=f"{API_BASE}/{quote(coordinator.place_query, safe=',')}",
        )

    @property
    def available(self) -> bool:
        """Available while the cache has today's times, even offline."""
        data = self.coordinator.data
        return data is not None and data.day() is not None
