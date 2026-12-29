"""Coordinator: fetch the monthly timetable, keep it on disk, work from it."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, tzinfo
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import ConfigEntryAuthFailed
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.storage import Store
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from homeassistant.util import dt as dt_util

from .api import (
    Day,
    MuslimSalatAuthError,
    MuslimSalatClient,
    MuslimSalatError,
    MuslimSalatPlaceNotFoundError,
    Place,
    parse_days,
    parse_place,
    place_from_coordinates,
)
from .const import (
    AUTO,
    CONF_ASR,
    CONF_HIJRI_ADJUSTMENT,
    CONF_LOCATION_MODE,
    CONF_METHOD,
    CONF_PLACE,
    DOMAIN,
    LOCATION_HOME,
    LOGGER,
    LOW_CACHE_DAYS,
    MOMENTS,
    NEXT_MONTH_DAYS,
    PRAYERS,
    RAMADAN_MONTH,
    RETRY_INTERVAL,
    STORAGE_VERSION,
    UPDATE_INTERVAL,
)

if TYPE_CHECKING:
    from . import MuslimSalatConfigEntry

# Fields of a response that are not needed later; not kept on disk.
_DROP = ("map_image", "today_weather", "link", "title")

type MomentListener = Callable[[str, datetime, Day], None]


def month_start(day: date) -> date:
    """The first day of the month."""
    return day.replace(day=1)


def next_month(day: date) -> date:
    """The first day of the next month."""
    return (day.replace(day=28) + timedelta(days=4)).replace(day=1)


@dataclass(slots=True)
class MuslimSalatData:
    """The timetable as the entities see it."""

    place: Place
    zone: tzinfo
    days: dict[date, Day]
    fetched_at: datetime | None
    offline: bool = False
    last_error: str | None = None
    last_error_type: str | None = None
    hijri_adjustment: int = 0
    method: str | None = None
    asr: str | None = None
    _sorted: list[date] = field(default_factory=list)

    def __post_init__(self) -> None:
        """Sort the days once."""
        self._sorted = sorted(self.days)

    def today(self, now: datetime | None = None) -> date:
        """Today's date at the place."""
        return (now or dt_util.utcnow()).astimezone(self.zone).date()

    def day(self, now: datetime | None = None, offset: int = 0) -> Day | None:
        """The timetable for today (or a day before or after it)."""
        return self.days.get(self.today(now) + timedelta(days=offset))

    @property
    def last_day(self) -> date | None:
        """The last day in the cache."""
        return self._sorted[-1] if self._sorted else None

    def days_left(self, now: datetime | None = None) -> int:
        """How many days, from today, the cache still covers."""
        last = self.last_day
        if last is None:
            return 0
        return max(0, (last - self.today(now)).days + 1)

    def moments_after(
        self, now: datetime, names: list[str] | None = None
    ) -> list[tuple[str, datetime, Day]]:
        """Moments later than ``now`` (today and the following days), in order."""
        names = names or MOMENTS
        found: list[tuple[str, datetime, Day]] = []
        start = self.today(now) - timedelta(days=1)
        for offset in range(4):
            day = self.days.get(start + timedelta(days=offset))
            if day is None:
                continue
            for name in names:
                when = day.times.get(name)
                if when is not None and when > now:
                    found.append((name, when, day))
        found.sort(key=lambda item: item[1])
        return found

    def next_prayer(self, now: datetime | None = None) -> tuple[str, datetime, Day] | None:
        """The next of the five daily prayers."""
        moments = self.moments_after(now or dt_util.utcnow(), PRAYERS)
        return moments[0] if moments else None

    def hijri(self, day: date) -> tuple[int, int, int] | None:
        """The Hijri date for a day, with the user's adjustment.

        The adjustment moves the date by whole days (for a local moon
        sighting a day or two from the calculated one). The neighbouring
        day in the timetable gives month lengths right; past the cache's
        edge the day is moved within its month.
        """
        base = self.days.get(day)
        if base is None or base.hijri is None:
            return None
        if not self.hijri_adjustment:
            return base.hijri
        other = self.days.get(day + timedelta(days=self.hijri_adjustment))
        if other is not None and other.hijri is not None:
            return other.hijri
        year, month, mday = base.hijri
        moved = mday + self.hijri_adjustment
        if 1 <= moved <= 29:
            return (year, month, moved)
        return base.hijri

    def is_ramadan(self, now: datetime | None = None) -> bool:
        """Whether today (at the place) is in Ramadan."""
        hijri = self.hijri(self.today(now))
        return hijri is not None and hijri[1] == RAMADAN_MONTH


class MuslimSalatCoordinator(DataUpdateCoordinator[MuslimSalatData]):
    """Fetch twice a day; between fetches and offline, use the cache."""

    config_entry: MuslimSalatConfigEntry

    def __init__(
        self,
        hass: HomeAssistant,
        entry: MuslimSalatConfigEntry,
        client: MuslimSalatClient,
    ) -> None:
        """Set up the coordinator."""
        super().__init__(
            hass,
            LOGGER,
            config_entry=entry,
            name=DOMAIN,
            update_interval=UPDATE_INTERVAL,
            always_update=True,
        )
        self.client = client
        self._store: Store[dict[str, Any]] = Store(
            hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}"
        )
        self._cache: dict[str, Any] = {}
        self._zone: tuple[str, tzinfo] | None = None
        self._offline = False
        self._unsub_tick: CALLBACK_TYPE | None = None
        self._last_fired: datetime = dt_util.utcnow()
        self._moment_listeners: list[MomentListener] = []

    # ------------------------------------------------------------ settings

    @property
    def place_query(self) -> str:
        """The place sent to the API: home coordinates or the chosen city."""
        if self.config_entry.data.get(CONF_LOCATION_MODE) == LOCATION_HOME:
            return place_from_coordinates(self.hass.config.latitude, self.hass.config.longitude)
        return str(self.config_entry.data[CONF_PLACE])

    @property
    def method(self) -> str | None:
        """The method the user chose, or None for the local mosque."""
        value = self.config_entry.options.get(CONF_METHOD, AUTO)
        return None if not value or value == AUTO else str(value)

    @property
    def asr(self) -> str | None:
        """The Asr the user chose, or None for the local mosque's."""
        value = self.config_entry.options.get(CONF_ASR, AUTO)
        return None if not value or value == AUTO else str(value)

    @property
    def settings_key(self) -> str:
        """Cached times belong to one place, method and Asr."""
        return f"{self.place_query}|{self.method or ''}|{self.asr or ''}"

    # ------------------------------------------------------------ updates

    async def _async_setup(self) -> None:
        """Load the cache from disk."""
        stored = await self._store.async_load()
        if isinstance(stored, dict) and stored.get("key") == self.settings_key:
            self._cache = stored
        else:
            self._cache = {"key": self.settings_key, "months": {}, "place": None}

    async def _async_zone(self) -> tzinfo:
        """The place's time zone, or Home Assistant's while it is not known.

        Loading a zone reads a file, so Home Assistant's helper does it in an
        executor; it is loaded again only when the place's zone changes.
        """
        name = str((self._cache.get("place") or {}).get("timezone_name") or "")
        if self._zone is not None and self._zone[0] == name:
            return self._zone[1]
        zone: tzinfo | None = None
        if name:
            try:
                zone = await dt_util.async_get_time_zone(name)
            except (OSError, ValueError):
                zone = None  # not a zone name at all
        if zone is None:
            return dt_util.get_default_time_zone()
        self._zone = (name, zone)
        return zone

    def _build(self, zone: tzinfo) -> MuslimSalatData | None:
        raw_place = self._cache.get("place")
        if not raw_place:
            return None
        place = parse_place(raw_place, self.place_query)
        days: dict[date, Day] = {}
        for key in sorted(self._cache.get("months", {})):
            for day in parse_days(self._cache["months"][key], zone):
                days[day.day] = day
        if not days:
            return None
        fetched = self._cache.get("fetched_at")
        return MuslimSalatData(
            place=place,
            zone=zone,
            days=days,
            fetched_at=dt_util.parse_datetime(fetched) if fetched else None,
            hijri_adjustment=int(self.config_entry.options.get(CONF_HIJRI_ADJUSTMENT, 0)),
            method=self.method,
            asr=self.asr,
        )

    @staticmethod
    def _wanted_months(zone: tzinfo) -> list[date]:
        """This month at the place, and next month near the end of this one."""
        today = dt_util.utcnow().astimezone(zone).date()
        wanted = [month_start(today)]
        if (next_month(today) - today).days <= NEXT_MONTH_DAYS:
            wanted.append(next_month(today))
        return wanted

    async def _async_update_data(self) -> MuslimSalatData:
        """Fetch this month (and next month near its end); fall back to the cache."""
        if self._cache.get("key") != self.settings_key:
            # Home moved, or the options changed: old times do not apply.
            self._cache = {"key": self.settings_key, "months": {}, "place": None}

        zone = await self._async_zone()
        error: MuslimSalatError | None = None
        fetched: set[date] = set()
        # Worked out again after each answer: the first one names the place's
        # zone, where it can still be last month (or already the next one).
        while first := next((m for m in self._wanted_months(zone) if m not in fetched), None):
            try:
                raw = await self.client.async_get_times(
                    self.place_query,
                    "monthly",
                    day=first,
                    method=self.method,
                    asr=self.asr,
                )
            except MuslimSalatError as err:
                error = err
                break
            items = raw.pop("items")
            for drop in _DROP:
                raw.pop(drop, None)
            self._cache["place"] = raw
            self._cache["months"][first.strftime("%Y-%m")] = {"items": items}
            fetched.add(first)
            zone = await self._async_zone()

        if fetched:
            today = dt_util.utcnow().astimezone(zone).date()
            keep = (month_start(today) - timedelta(days=1)).strftime("%Y-%m")
            self._cache["months"] = {k: v for k, v in self._cache["months"].items() if k >= keep}
            self._cache["fetched_at"] = dt_util.utcnow().isoformat()
            await self._store.async_save(self._cache)

        data = self._build(zone)

        if error is None:
            if self._offline:
                LOGGER.info("MuslimSalat is reachable again; timetable updated")
            self._offline = False
            self.update_interval = UPDATE_INTERVAL
            ir.async_delete_issue(self.hass, DOMAIN, f"offline_{self.config_entry.entry_id}")
            if data is None:
                raise UpdateFailed(translation_domain=DOMAIN, translation_key="no_times")
        else:
            self._handle_error(error, data)
            assert data is not None  # _handle_error raises without cached times
            data.offline = True
            data.last_error = str(error)
            data.last_error_type = type(error).__name__

        self._schedule_tick(data)
        return data

    def _handle_error(self, error: MuslimSalatError, data: MuslimSalatData | None) -> None:
        """Keep working from the cache when it covers today; raise otherwise."""
        has_today = data is not None and data.day() is not None
        if isinstance(error, MuslimSalatAuthError):
            if not has_today:
                raise ConfigEntryAuthFailed(
                    translation_domain=DOMAIN, translation_key="invalid_auth"
                ) from error
            # Times keep coming from the cache while the user fixes the key.
            self.config_entry.async_start_reauth(self.hass)
        if not has_today:
            key = (
                "place_not_found"
                if isinstance(error, MuslimSalatPlaceNotFoundError)
                else "cannot_connect"
            )
            raise UpdateFailed(
                translation_domain=DOMAIN,
                translation_key=key,
                translation_placeholders={"error": str(error)},
            ) from error
        assert data is not None
        if not self._offline:
            LOGGER.warning(
                "Could not update the MuslimSalat timetable (%s); using the cached "
                "timetable, which covers %s more day(s)",
                error,
                data.days_left(),
            )
        self._offline = True
        self.update_interval = RETRY_INTERVAL
        if data.days_left() < LOW_CACHE_DAYS:
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                f"offline_{self.config_entry.entry_id}",
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key="offline",
                translation_placeholders={
                    "title": self.config_entry.title,
                    "days": str(data.days_left()),
                },
            )

    # ------------------------------------------------------------ ticks

    @callback
    def async_add_moment_listener(self, listener: MomentListener) -> CALLBACK_TYPE:
        """Call ``listener`` at each moment (prayer, sunrise, imsak) as it comes."""
        self._moment_listeners.append(listener)

        @callback
        def remove() -> None:
            self._moment_listeners.remove(listener)

        return remove

    @callback
    def _schedule_tick(self, data: MuslimSalatData) -> None:
        """Wake up at the next moment or at midnight at the place."""
        if self._unsub_tick:
            self._unsub_tick()
            self._unsub_tick = None
        now = dt_util.utcnow()
        local = now.astimezone(data.zone)
        midnight = datetime.combine(
            local.date() + timedelta(days=1), datetime.min.time(), tzinfo=data.zone
        )
        targets = [midnight]
        upcoming = data.moments_after(now)
        if upcoming:
            targets.append(upcoming[0][1])
        self._unsub_tick = async_track_point_in_utc_time(
            self.hass, self._async_tick, dt_util.as_utc(min(targets))
        )

    @callback
    def _async_tick(self, now: datetime) -> None:
        """A moment or midnight came: tell listeners, refresh entity states."""
        self._unsub_tick = None
        data = self.data
        if data is None:
            return
        now = dt_util.utcnow()
        # Fire moments since the last tick, but never ones long missed
        # (Home Assistant was off or asleep): an adhan an hour late is wrong.
        since = max(self._last_fired, now - timedelta(minutes=2))
        for name, when, day in data.moments_after(since):
            if when > now:
                break
            for listener in list(self._moment_listeners):
                listener(name, when, day)
        self._last_fired = now
        self.async_update_listeners()
        self._schedule_tick(data)

    async def async_shutdown(self) -> None:
        """Stop the timer."""
        await super().async_shutdown()
        if self._unsub_tick:
            self._unsub_tick()
            self._unsub_tick = None
