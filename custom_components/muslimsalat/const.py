"""Constants for the MuslimSalat integration."""

from __future__ import annotations

from datetime import timedelta
import logging
from typing import Final

DOMAIN: Final = "muslimsalat"
LOGGER = logging.getLogger(__package__)

API_BASE: Final = "https://muslimsalat.com"
KEYS_URL: Final = "https://docs.globalquran.com/keys?for=salat"

CONF_PLACE: Final = "place"
CONF_LOCATION_MODE: Final = "location_mode"
CONF_METHOD: Final = "method"
CONF_ASR: Final = "asr"
CONF_HIJRI_ADJUSTMENT: Final = "hijri_adjustment"

LOCATION_HOME: Final = "home"
LOCATION_CITY: Final = "city"

# "auto" is never sent: with no method and no Asr the server uses the
# place's own timetable (the local mosque where one is known).
AUTO: Final = "auto"
ASR_OPTIONS: Final = [AUTO, "shafi", "hanafi"]

# Fetch the timetable twice a day; the cache covers the days in between.
UPDATE_INTERVAL: Final = timedelta(hours=12)
RETRY_INTERVAL: Final = timedelta(minutes=30)
# Fetch next month's timetable this many days before the month ends.
NEXT_MONTH_DAYS: Final = 7
# Raise a repair issue when offline and the cache has fewer days than this.
LOW_CACHE_DAYS: Final = 3

STORAGE_VERSION: Final = 1

# The five daily prayers, in order. Sunrise is not a prayer but ends Fajr.
PRAYERS: Final = ["fajr", "dhuhr", "asr", "maghrib", "isha"]
MOMENTS: Final = ["imsak", "fajr", "sunrise", "dhuhr", "asr", "maghrib", "isha"]
# Field names in the API response for each moment.
API_FIELDS: Final = {
    "imsak": "imsak",
    "fajr": "fajr",
    "sunrise": "shurooq",
    "dhuhr": "dhuhr",
    "asr": "asr",
    "maghrib": "maghrib",
    "isha": "isha",
}

RAMADAN_MONTH: Final = 9

AUDIO_URL_PATH: Final = "/muslimsalat_audio"
AUDIO_FILES: Final = {
    "adhan": "adhan.mp3",
    "adhan_fajr": "adhan-fajr.mp3",
}

ATTRIBUTION: Final = "Prayer times from MuslimSalat.com"
