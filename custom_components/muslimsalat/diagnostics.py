"""Diagnostics for MuslimSalat (the key and the position are redacted)."""

from __future__ import annotations

from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant

from . import MuslimSalatConfigEntry
from .const import CONF_PLACE

# The exact Qibla bearing narrows the position down to a line on the map.
TO_REDACT = {CONF_API_KEY, CONF_PLACE, "latitude", "longitude", "qibla", "query"}


async def async_get_config_entry_diagnostics(
    hass: HomeAssistant, entry: MuslimSalatConfigEntry
) -> dict[str, Any]:
    """Return diagnostics for a place."""
    coordinator = entry.runtime_data
    data = coordinator.data
    result: dict[str, Any] = {
        "entry": {
            "data": async_redact_data(dict(entry.data), TO_REDACT),
            "options": dict(entry.options),
        },
        "last_update_success": coordinator.last_update_success,
    }
    if data is None:
        return result
    today = data.day()
    result["timetable"] = {
        "place": async_redact_data(
            {
                "city": data.place.city,
                "state": data.place.state,
                "country": data.place.country,
                "country_code": data.place.country_code,
                "time_zone": data.place.timezone,
                "timetable_id": data.place.method_id,
                "timetable": data.place.method_name,
                "qibla": data.place.qibla,
                "latitude": data.place.latitude,
                "longitude": data.place.longitude,
            },
            TO_REDACT,
        ),
        "method_sent": data.method,
        "asr_sent": data.asr,
        "fetched_at": data.fetched_at.isoformat() if data.fetched_at else None,
        "offline": data.offline,
        # The type only, in case an error text ever has the position in it.
        "last_error": data.last_error_type,
        "days_cached": len(data.days),
        "first_day": min(data.days).isoformat(),
        "last_day": data.last_day.isoformat() if data.last_day else None,
        "today": (
            {name: when.isoformat() for name, when in today.times.items()} if today else None
        ),
        "hijri_today": data.hijri(data.today()),
        "ramadan": data.is_ramadan(),
    }
    return result
