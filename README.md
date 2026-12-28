# MuslimSalat Prayer Times for Home Assistant

[![HACS custom repository](https://img.shields.io/badge/HACS-custom-orange.svg)](https://hacs.xyz/docs/faq/custom_repositories)
[![Validate](https://github.com/MuslimSalat/muslimsalat-home-assistant/actions/workflows/validate.yml/badge.svg)](https://github.com/MuslimSalat/muslimsalat-home-assistant/actions/workflows/validate.yml)
[![Tests](https://github.com/MuslimSalat/muslimsalat-home-assistant/actions/workflows/tests.yml/badge.svg)](https://github.com/MuslimSalat/muslimsalat-home-assistant/actions/workflows/tests.yml)

Prayer times in Home Assistant from **your local mosque's own timetable**, by
[MuslimSalat.com](https://muslimsalat.com). Add your home (or any city) and you
get a sensor for each prayer, the next prayer, the Hijri date, the Qibla, Ramadan
with Imsak and Iftar, and an event at each prayer time. A blueprint plays the adhan on any
speaker, with Fajr's own adhan.

There is no calculation method to pick. Where MuslimSalat knows the local mosque's
timetable it uses that timetable: in London that is Regent's Park Mosque, in
Manchester Manchester Central Mosque. Everywhere else it uses the method usually
followed in that country. You can still choose a method or an Asr yourself.

![A dashboard with the day's prayer times in London](docs/images/dashboard.jpg)

## Contents

- [Why another prayer-times integration](#why-another-prayer-times-integration)
- [Install](#install)
- [Set up](#set-up)
- [What you get](#what-you-get)
- [Play the adhan (blueprint)](#play-the-adhan-blueprint)
- [More automation examples](#more-automation-examples)
- [How it keeps time, and offline](#how-it-keeps-time-and-offline)
- [Known limitations](#known-limitations)
- [Troubleshooting](#troubleshooting)
- [Remove](#remove)
- [Privacy](#privacy)
- [Development](#development)

## Why another prayer-times integration

Home Assistant has two prayer-time options already. We read their code, their issues
and the forum threads (December 2026). This integration exists for these gaps.

| What people run into | Built-in "Islamic Prayer Times" | Mawaqit (HACS) | This integration |
|---|---|---|---|
| Times don't match the local mosque ([London Unified request closed "not planned"](https://github.com/home-assistant/core/issues/138761), [Diyanet Asr 40 min off](https://github.com/home-assistant/core/issues/138067), [offsets changed by hand every day](https://community.home-assistant.io/t/prayer-times/355768), [a stale London timetable integration](https://community.home-assistant.io/t/london-unified-prayer-timetable-integration/557617)) | Calculation only; you pick one of its methods (default ISNA) | Exact, but only for mosques registered on Mawaqit | The local mosque's timetable by default, with nothing to choose |
| Picking a method and a high-latitude rule ([Isha 30 min late](https://github.com/home-assistant/core/issues/113237), ["custom" method can't be configured](https://github.com/home-assistant/core/issues/108388), [no way to adjust times](https://community.home-assistant.io/t/missing-elevation-rule-and-other-adjustment-configurations-in-islamic-prayer-times-integration/563529)) | Manual | Not needed | Chosen per place by MuslimSalat; a method is an optional override |
| An account and a password ([Mawaqit login failures](https://github.com/mawaqit/home-assistant/issues/55), [401 after login](https://github.com/mawaqit/home-assistant/issues/188)) | None | Mawaqit email and password | A free API key, no password stored |
| Works for any place ([Mawaqit #125](https://github.com/mawaqit/home-assistant/issues/125)) | Yes (by position) | Only registered mosques | Yes: home position, any city, postcode or `lat,lng` |
| Starting without internet | Yes (calculated on the device) | No: no disk cache, entities stay unavailable | Yes: the month's timetable is saved on disk |
| Hijri date, Ramadan, Imsak and Iftar | No | Hijri and Imsak (if the mosque publishes them) | Yes, with a ±2 day Hijri adjustment for local moon sighting |
| Qibla | No | No | Yes, with the distance to Makkah |
| Adhan on speakers | Write your own automation | Blueprints, audio streamed from Mawaqit | Blueprint; Fajr's own adhan; recordings served by Home Assistant itself |
| Time zone ([UTC in the state confused users](https://github.com/home-assistant/core/issues/140466)) | Timestamps | Timestamps ([UK summer time applied twice](https://github.com/mawaqit/home-assistant/issues/86)) | Timestamps, read in the place's own time zone (`timezone_name` from the API) |

To be fair to the others:

- The built-in integration has calculated times on the device since 2024
  ([#115146](https://github.com/home-assistant/core/pull/115146)), so older
  complaints that it broke when aladhan.com was down no longer apply. Next-prayer
  sensors and a calendar were added to it in November 2026
  ([#191988](https://github.com/home-assistant/core/pull/191988)).
- **No iqamah (jamaat) times.** MuslimSalat publishes prayer start times, not each
  mosque's congregation times. Mawaqit has iqamah for its mosques; if you pray at a
  Mawaqit mosque and need iqamah, use Mawaqit.

## Install

You need Home Assistant 2025.2 or later. The brand icon appears from Home Assistant 2026.3.

### With HACS (recommended)

1. Open HACS, then the three dots (top right), then **Custom repositories**.
2. Add `https://github.com/MuslimSalat/muslimsalat-home-assistant` with the type **Integration**.
3. Find **MuslimSalat Prayer Times** in HACS and download it.
4. Restart Home Assistant.

[![Open your Home Assistant instance and open this repository in HACS.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=MuslimSalat&repository=muslimsalat-home-assistant&category=integration)

(Once the integration is in the HACS default list you can skip steps 1 and 2.)

### By hand

Copy `custom_components/muslimsalat` from the
[latest release](https://github.com/MuslimSalat/muslimsalat-home-assistant/releases/latest)
into your `config/custom_components/` folder, then restart Home Assistant.

## Set up

1. Get your own free API key on the
   [Global Quran keys page](https://docs.globalquran.com/keys?for=salat) (choose MuslimSalat).
2. In Home Assistant go to **Settings > Devices & services > Add integration** and
   choose **MuslimSalat Prayer Times**.

   [![Open your Home Assistant instance and start setting up MuslimSalat.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=muslimsalat)

3. Fill in the form:

![The setup form](docs/images/setup.jpg)

| Field | What it does |
|---|---|
| **API key** | Your key from the keys page. It is sent as the `X-API-Key` header. |
| **Place** | **My home location** uses the home position in Settings > System > General (rounded to about 10 m), and follows it if you move it. **A city** asks for a city name (`London`, `Karachi, Pakistan`), a postcode or `lat,lng` on the next step. |
| **Calculation method** | Leave it on **Automatic: my local mosque**. Choosing a method replaces the mosque's timetable. |
| **Asr** | Leave it on **Automatic: as my local mosque**, or choose Standard (Shafi'i, Maliki, Hanbali) or Hanafi. |

You can add several places (home, your parents' city, a place you travel to). Each one
becomes its own device.

### Options

**Settings > Devices & services > MuslimSalat Prayer Times > cog icon** shows whose
timetable you get now and lets you change:

![The options dialog](docs/images/options.jpg)

| Option | Default | What it does |
|---|---|---|
| Calculation method | Automatic: my local mosque | A method or timetable from [the methods list](https://muslimsalat.com/api/methods.json) replaces the local mosque's timetable. |
| Asr | Automatic | Standard or Hanafi replaces the mosque's Asr. |
| Hijri date adjustment | 0 | Moves the Hijri date, and so Ramadan, by −2 to +2 days, for a local moon sighting. |

Nothing is sent to MuslimSalat for "Automatic": with no `method` and no `asr`, the
server picks the place's own timetable. To change the place itself, use
**Reconfigure** in the entry's menu. If the key ever stops working, Home Assistant
asks for a new one (a repair notice), and times keep coming from the saved timetable
meanwhile.

![The integration page](docs/images/integration.jpg)

## What you get

One device per place (named after the city, here "London"), with these entities:

| Entity | Example | State | Attributes |
|---|---|---|---|
| `sensor.london_fajr` | 06:11 | Today's Fajr (timestamp) | `tomorrow`, `timetable` |
| `sensor.london_sunrise` | 07:53 | Sunrise, the end of Fajr time | `tomorrow`, `timetable` |
| `sensor.london_dhuhr` | 11:59 | Dhuhr | `jumuah` (true on Friday), `tomorrow`, `timetable` |
| `sensor.london_asr` | 13:37 | Asr | `asr_hanafi`, `tomorrow`, `timetable` |
| `sensor.london_maghrib` | 15:54 | Maghrib | `tomorrow`, `timetable` |
| `sensor.london_isha` | 17:31 | Isha | `tomorrow`, `timetable` |
| `sensor.london_imsak` | 06:11 | Imsak, the precautionary end of suhoor | `ramadan` |
| `sensor.london_iftar` | 15:54 | Iftar (Maghrib) | `ramadan` |
| `sensor.london_next_prayer` | 17:31 | The next of the five prayers | `prayer`, `jumuah`, `iftar`, `timetable` |
| `sensor.london_next_prayer_name` | Isha | Fajr, Dhuhr, Jumuah, Asr, Maghrib or Isha | |
| `sensor.london_hijri_date` | 2 Rajab 1448 | Today's Hijri date at the place | `year`, `month`, `day`, `month_name`, `date`, `ramadan_day` |
| `sensor.london_qibla` | 119.0° | Qibla, degrees from true north | `distance_to_makkah` (km) |
| `binary_sensor.london_ramadan` | off | On during Ramadan | `day`, `imsak`, `iftar` |
| `event.london_prayer` | | Fires at each moment: `imsak`, `fajr`, `sunrise`, `dhuhr`, `asr`, `maghrib`, `isha` | `jumuah`, `ramadan`, `iftar`, `time`, `timetable` |
| `sensor.london_timetable` (diagnostic) | Regent's Park Mosque (London Central Mosque) | Whose times these are | `timetable_id`, `method`, `asr`, `place`, `time_zone` |
| `sensor.london_last_update` (diagnostic, off by default) | | When the timetable was last fetched | `offline`, `cached_until`, `days_cached`, `last_error` |

Every time sensor is a timestamp, so dashboards show it in your own format and
automations can trigger on it. All the times are today's at the place, in the
place's time zone, even if Home Assistant runs in another zone. Imsak and Iftar have
values all year, for voluntary fasts too; `binary_sensor.london_ramadan` says when it
is Ramadan. Entity names are translated into 38 more languages, from the website's own
words.

## Play the adhan (blueprint)

The integration includes the adhan recordings from MuslimSalat.com: the standard adhan
(3 min 33 s) and Fajr's own adhan with "as-salatu khayrun min an-nawm" (4 min 2 s).
Home Assistant serves them to your speakers itself, so nothing is downloaded at prayer
time. In the media browser they are under **Media > MuslimSalat**:
`media-source://muslimsalat/adhan` and `media-source://muslimsalat/adhan_fajr`.

1. Import the blueprint:

   [![Open your Home Assistant instance and show the blueprint import dialog with a specific blueprint pre-filled.](https://my.home-assistant.io/badges/blueprint_import.svg)](https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url=https%3A%2F%2Fgithub.com%2FMuslimSalat%2Fmuslimsalat-home-assistant%2Fblob%2Fmain%2Fblueprints%2Fautomation%2Fmuslimsalat%2Fadhan.yaml)

   Or go to **Settings > Automations & scenes > Blueprints > Import blueprint** and paste
   `https://github.com/MuslimSalat/muslimsalat-home-assistant/blob/main/blueprints/automation/muslimsalat/adhan.yaml`.
2. Choose **Create automation** on "MuslimSalat - Adhan on your speakers".
3. Pick the **Prayer event** of your place (for example `event.london_prayer`) and your
   **Speakers**.
4. Choose the prayers, the **Volume** (default 40%) and whether to put the volume back
   afterwards. Save.

![The blueprint](docs/images/blueprint.jpg)

![The blueprint's choices](docs/images/blueprint-options.jpg)

What it does:

- At each chosen prayer it sets the speakers to your volume and plays the adhan. Fajr
  gets Fajr's adhan. Sunrise and Imsak never get an adhan. In Ramadan, the Maghrib
  adhan is the Iftar adhan (one adhan, not two).
- When the adhan ends (or after 6 minutes) it puts each speaker back to the volume it had.
- **Recordings** (folded): use another recording, such as your own file in `/media`
  (`media-source://media_source/local/my-adhan.mp3`), or the standard adhan at Fajr too.
  **Play as an announcement** pauses music on speakers that support it (Sonos, ESPHome
  voice devices) and resumes it afterwards.
- **Only when** (folded): add conditions, for example only when someone is home, or not
  while a "Quiet" helper is on.
- It never plays a prayer late: if Home Assistant was off at prayer time, that adhan is
  skipped.

Tested in Home Assistant 2026.10 with its demo media players, and with automated tests
that run the blueprint as a real automation. Speakers must be able to reach Home
Assistant's own address (Settings > System > Network); Google Cast speakers need it to
be reachable on your network.

## More automation examples

Trigger at a prayer time with a plain time trigger on a sensor:

```yaml
automation:
  - alias: "Lights up for Fajr"
    triggers:
      - trigger: time
        at: sensor.london_fajr
    actions:
      - action: light.turn_on
        target:
          entity_id: light.bedroom
        data:
          brightness_pct: 30
```

A reminder 10 minutes before each prayer:

```yaml
automation:
  - alias: "Prayer in 10 minutes"
    triggers:
      - trigger: time
        at:
          entity_id: sensor.london_next_prayer
          offset: "-00:10:00"
    actions:
      - action: notify.notify
        data:
          message: >-
            {{ states('sensor.london_next_prayer_name') | title }} in 10 minutes
            ({{ as_timestamp(states('sensor.london_next_prayer')) | timestamp_custom('%H:%M') }}).
```

A suhoor reminder 30 minutes before Imsak, in Ramadan only (no adhan for suhoor):

```yaml
automation:
  - alias: "Suhoor reminder"
    triggers:
      - trigger: time
        at:
          entity_id: sensor.london_imsak
          offset: "-00:30:00"
    conditions:
      - condition: state
        entity_id: binary_sensor.london_ramadan
        state: "on"
    actions:
      - action: notify.notify
        data:
          message: "Suhoor: Imsak in 30 minutes. Fajr ends suhoor at {{ as_timestamp(states('sensor.london_fajr')) | timestamp_custom('%H:%M') }}."
```

Anything at any moment, with the event entity:

```yaml
automation:
  - alias: "Jumu'ah reminder on the speakers"
    triggers:
      - trigger: state
        entity_id: event.london_prayer
        attribute: event_type
        to: dhuhr
    conditions:
      - condition: template
        value_template: "{{ trigger.to_state.attributes.jumuah }}"
    actions:
      - action: tts.speak
        target:
          entity_id: tts.google_translate_en_com
        data:
          media_player_entity_id: media_player.living_room
          message: "It is time for Jumu'ah."
```

(A state trigger on `event_type` only fires when the type changes. To act on every
event, trigger on the entity's state, as the blueprint does.)

## How it keeps time, and offline

- **What is fetched:** the month's timetable for your place
  (`https://muslimsalat.com/<place>/monthly.json?ramadan=1&date=<first of the month>`),
  plus next month's in the last week of a month. That is two small requests a day,
  at most four.
- **When:** at setup, then every 12 hours. Changing the place, method or Asr fetches again
  at once.
- **Between fetches** nothing is fetched: the entities change at midnight (at the place)
  and at each prayer from the saved timetable, and the event fires on the minute.
- **Offline:** the timetable is saved on disk (`.storage/muslimsalat.<entry id>`). If
  MuslimSalat cannot be reached, times keep coming from it, also after a restart. It
  retries every 30 minutes and logs a single warning, and once more when it is back.
  If the saved days run low (under 3 days), a repair notice tells you. Only when no
  saved day covers today do the entities become unavailable.

## Known limitations

- No iqamah (jamaat) times (see above).
- The local mosque's timetable is used where MuslimSalat has one
  ([the list](https://muslimsalat.com/accuracy)). Elsewhere you get the country's usual
  calculation method, which may differ from your mosque by a few minutes. You can pick
  another method in the options.
- The Hijri date and Ramadan follow MuslimSalat's calendar for the country. Local moon
  sighting can differ by a day or two: use the Hijri adjustment.
- Home Assistant must be able to reach muslimsalat.com at least once to start; after that
  it runs from the saved month.
- The adhan blueprint needs speakers that can play media from Home Assistant's address.
  Nothing can sound while Home Assistant is off, and missed adhans are not played late.
- The API key is needed for every request. MuslimSalat answers unknown keys for now, so
  a typo is not caught at setup.

## Troubleshooting

- **The times differ from my mosque.** Check `sensor.<place>_timetable`: it says whose
  times these are. If it shows a calculation method rather than your mosque, MuslimSalat
  does not have your mosque's timetable yet; you can suggest it on
  [muslimsalat.com/accuracy](https://muslimsalat.com/accuracy). Check the options too:
  a chosen method or Asr replaces the mosque's timetable.
- **"Place not found".** Add the country (`Paris, France`), try a postcode, or use
  `lat,lng`.
- **The adhan does not play.** Open the automation's trace. Check that the speaker can
  play `media-source://muslimsalat/adhan` from **Media** in the sidebar. For Cast
  speakers, set an internal URL under Settings > System > Network.
- **Times are an hour off.** They are shown in your Home Assistant's time zone. Check
  the zone in Settings > System > General; the `time_zone` attribute of the timetable
  sensor shows the place's zone.
- **Debug logs:** add this to `configuration.yaml`, or use "Enable debug logging" on the
  integration's page:

  ```yaml
  logger:
    logs:
      custom_components.muslimsalat: debug
  ```

- **Diagnostics:** the integration's menu has **Download diagnostics**. The key, the
  position and the exact Qibla bearing are removed from the file. It still names the
  city and the time zone.

## Remove

1. **Settings > Devices & services > MuslimSalat Prayer Times**, then the three dots
   next to each place, then **Delete**. The saved timetable is deleted with it.
2. Delete any adhan automations made from the blueprint, and the blueprint under
   Settings > Automations & scenes > Blueprints.
3. In HACS, open MuslimSalat Prayer Times and choose **Remove**, then restart Home
   Assistant.

## Privacy

Home Assistant sends MuslimSalat the place (a city, or your home position rounded to
four decimals, about 10 m), your API key, and the method and Asr only if you chose them.
Nothing else, and no data about you or your home. See the
[MuslimSalat privacy policy](https://muslimsalat.com/privacy).

## Quality

The integration aims at the gold tier of the
[Home Assistant integration quality scale](https://developers.home-assistant.io/docs/core/integration-quality-scale/)
(self-assessed, see
[`quality_scale.yaml`](custom_components/muslimsalat/quality_scale.yaml)): config
flow with reauthentication and reconfiguration, translated entities, exceptions and
icons, diagnostics, repair issues, and over 95% test coverage. Strict typing is still
to do.

## Development

```bash
python3.14 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/python -m pytest --cov
uvx ruff check . && uvx ruff format --check .
```

The tests use [pytest-homeassistant-custom-component](https://github.com/MatthewFlamm/pytest-homeassistant-custom-component)
with real MuslimSalat answers saved in `tests/fixtures/`. They cover parsing (12- and
24-hour times, unpadded dates, daylight saving, Isha after midnight), the flows, the
offline cache, the timing of events and sensors, Ramadan and the Hijri adjustment, the
media source and the blueprint.

GitHub Actions run the tests, Ruff, [HACS validation](https://github.com/hacs/action) and
[hassfest](https://github.com/home-assistant/actions).

## Credits

Prayer times, Qibla and Hijri dates: [MuslimSalat.com](https://muslimsalat.com).
The code is under the [MIT licence](LICENSE). The adhan recordings and the brand images
belong to MuslimSalat.com and are included for use with this integration.
