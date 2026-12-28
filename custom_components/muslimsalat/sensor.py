"""Sensors: each prayer time, the next prayer, Hijri date, Qibla, timetable."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
import math
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
)
from homeassistant.const import DEGREE, EntityCategory, UnitOfLength
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import dt as dt_util

from . import MuslimSalatConfigEntry
from .const import AUTO
from .coordinator import MuslimSalatCoordinator, MuslimSalatData
from .entity import MuslimSalatEntity

PARALLEL_UPDATES = 0

KAABA = (21.4225, 39.8262)

HIJRI_MONTHS = [
    "Muharram",
    "Safar",
    "Rabi al-Awwal",
    "Rabi al-Thani",
    "Jumada al-Ula",
    "Jumada al-Akhirah",
    "Rajab",
    "Shaban",
    "Ramadan",
    "Shawwal",
    "Dhul Qadah",
    "Dhul Hijjah",
]

NEXT_PRAYER_OPTIONS = ["fajr", "dhuhr", "jumuah", "asr", "maghrib", "isha"]


def distance_to_makkah(lat: float, lng: float) -> float:
    """Great-circle distance to the Kaaba in km."""
    p1, p2 = math.radians(lat), math.radians(KAABA[0])
    dp = p2 - p1
    dl = math.radians(KAABA[1] - lng)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return round(6371.0088 * 2 * math.asin(math.sqrt(a)), 1)


def _is_friday(when: datetime) -> bool:
    return when.weekday() == 4


@dataclass(frozen=True, kw_only=True)
class MuslimSalatSensorDescription(SensorEntityDescription):
    """Describes a MuslimSalat sensor."""

    value_fn: Callable[[MuslimSalatData, datetime], Any]
    attrs_fn: Callable[[MuslimSalatData, datetime], dict[str, Any]] | None = None


def _moment(name: str) -> Callable[[MuslimSalatData, datetime], datetime | None]:
    def value(data: MuslimSalatData, now: datetime) -> datetime | None:
        day = data.day(now)
        return day.times.get(name) if day else None

    return value


def _moment_attrs(name: str) -> Callable[[MuslimSalatData, datetime], dict[str, Any]]:
    def attrs(data: MuslimSalatData, now: datetime) -> dict[str, Any]:
        tomorrow = data.day(now, 1)
        result: dict[str, Any] = {
            "timetable": data.place.method_name,
            "tomorrow": (
                tomorrow.times[name].isoformat() if tomorrow and name in tomorrow.times else None
            ),
        }
        if name == "dhuhr":
            today = data.day(now)
            result["jumuah"] = bool(today and _is_friday(today.times["dhuhr"]))
        if name == "asr":
            today = data.day(now)
            result["asr_hanafi"] = (
                today.asr_hanafi.isoformat() if today and today.asr_hanafi else None
            )
        return result

    return attrs


def _fast_attrs(data: MuslimSalatData, now: datetime) -> dict[str, Any]:
    return {"timetable": data.place.method_name, "ramadan": data.is_ramadan(now)}


def _next_value(data: MuslimSalatData, now: datetime) -> datetime | None:
    found = data.next_prayer(now)
    return found[1] if found else None


def _next_name(data: MuslimSalatData, now: datetime) -> str | None:
    found = data.next_prayer(now)
    if not found:
        return None
    name, when, _ = found
    if name == "dhuhr" and _is_friday(when):
        return "jumuah"
    return name


def _next_attrs(data: MuslimSalatData, now: datetime) -> dict[str, Any]:
    found = data.next_prayer(now)
    if not found:
        return {"prayer": None, "timetable": data.place.method_name}
    name, when, _ = found
    return {
        "prayer": name,
        "jumuah": name == "dhuhr" and _is_friday(when),
        "iftar": name == "maghrib" and data.is_ramadan(when),
        "timetable": data.place.method_name,
    }


def _hijri_value(data: MuslimSalatData, now: datetime) -> str | None:
    hijri = data.hijri(data.today(now))
    if hijri is None:
        return None
    year, month, day = hijri
    return f"{day} {HIJRI_MONTHS[month - 1]} {year}"


def _hijri_attrs(data: MuslimSalatData, now: datetime) -> dict[str, Any]:
    hijri = data.hijri(data.today(now))
    if hijri is None:
        return {}
    year, month, day = hijri
    attrs: dict[str, Any] = {
        "year": year,
        "month": month,
        "day": day,
        "month_name": HIJRI_MONTHS[month - 1],
        "date": f"{year:04d}-{month:02d}-{day:02d}",
        "adjustment": data.hijri_adjustment,
    }
    if month == 9:
        attrs["ramadan_day"] = day
    return attrs


def _qibla_attrs(data: MuslimSalatData, now: datetime) -> dict[str, Any]:
    place = data.place
    if place.latitude is None or place.longitude is None:
        return {}
    return {
        "distance_to_makkah": distance_to_makkah(place.latitude, place.longitude),
        "distance_unit": UnitOfLength.KILOMETERS,
    }


def _timetable_attrs(data: MuslimSalatData, now: datetime) -> dict[str, Any]:
    return {
        "timetable_id": data.place.method_id,
        "method": data.method or AUTO,
        "asr": data.asr or AUTO,
        "place": data.place.name or None,
        "time_zone": data.place.timezone,
    }


def _updated_attrs(data: MuslimSalatData, now: datetime) -> dict[str, Any]:
    last = data.last_day
    return {
        "offline": data.offline,
        "cached_until": last.isoformat() if last else None,
        "days_cached": data.days_left(now),
        "last_error": data.last_error,
    }


SENSORS: tuple[MuslimSalatSensorDescription, ...] = (
    *(
        MuslimSalatSensorDescription(
            key=name,
            translation_key=name,
            device_class=SensorDeviceClass.TIMESTAMP,
            value_fn=_moment(name),
            attrs_fn=_moment_attrs(name),
        )
        for name in ("fajr", "sunrise", "dhuhr", "asr", "maghrib", "isha")
    ),
    MuslimSalatSensorDescription(
        key="imsak",
        translation_key="imsak",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=_moment("imsak"),
        attrs_fn=_fast_attrs,
    ),
    MuslimSalatSensorDescription(
        key="iftar",
        translation_key="iftar",
        device_class=SensorDeviceClass.TIMESTAMP,
        # Iftar is at Maghrib.
        value_fn=_moment("maghrib"),
        attrs_fn=_fast_attrs,
    ),
    MuslimSalatSensorDescription(
        key="next_prayer",
        translation_key="next_prayer",
        device_class=SensorDeviceClass.TIMESTAMP,
        value_fn=_next_value,
        attrs_fn=_next_attrs,
    ),
    MuslimSalatSensorDescription(
        key="next_prayer_name",
        translation_key="next_prayer_name",
        device_class=SensorDeviceClass.ENUM,
        options=NEXT_PRAYER_OPTIONS,
        value_fn=_next_name,
    ),
    MuslimSalatSensorDescription(
        key="hijri_date",
        translation_key="hijri_date",
        value_fn=_hijri_value,
        attrs_fn=_hijri_attrs,
    ),
    MuslimSalatSensorDescription(
        key="qibla",
        translation_key="qibla",
        native_unit_of_measurement=DEGREE,
        suggested_display_precision=1,
        value_fn=lambda data, now: data.place.qibla,
        attrs_fn=_qibla_attrs,
    ),
    MuslimSalatSensorDescription(
        key="timetable",
        translation_key="timetable",
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda data, now: data.place.method_name or None,
        attrs_fn=_timetable_attrs,
    ),
    MuslimSalatSensorDescription(
        key="last_update",
        translation_key="last_update",
        device_class=SensorDeviceClass.TIMESTAMP,
        entity_category=EntityCategory.DIAGNOSTIC,
        entity_registry_enabled_default=False,
        value_fn=lambda data, now: data.fetched_at,
        attrs_fn=_updated_attrs,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: MuslimSalatConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Add the sensors."""
    coordinator = entry.runtime_data
    async_add_entities(MuslimSalatSensor(coordinator, d) for d in SENSORS)


class MuslimSalatSensor(MuslimSalatEntity, SensorEntity):
    """A MuslimSalat sensor."""

    entity_description: MuslimSalatSensorDescription

    def __init__(
        self,
        coordinator: MuslimSalatCoordinator,
        description: MuslimSalatSensorDescription,
    ) -> None:
        """Set up the sensor."""
        super().__init__(coordinator, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> Any:
        """The value now."""
        if self.coordinator.data is None:
            return None
        return self.entity_description.value_fn(self.coordinator.data, dt_util.utcnow())

    @property
    def extra_state_attributes(self) -> dict[str, Any] | None:
        """Extra attributes."""
        if self.entity_description.attrs_fn is None or self.coordinator.data is None:
            return None
        return self.entity_description.attrs_fn(self.coordinator.data, dt_util.utcnow())
