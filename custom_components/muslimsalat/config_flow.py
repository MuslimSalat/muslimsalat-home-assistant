"""Config flow for MuslimSalat."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    OptionsFlow,
)
from homeassistant.const import CONF_API_KEY
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import (
    NumberSelector,
    NumberSelectorConfig,
    NumberSelectorMode,
    SelectOptionDict,
    SelectSelector,
    SelectSelectorConfig,
    SelectSelectorMode,
    TextSelector,
    TextSelectorConfig,
    TextSelectorType,
)
import voluptuous as vol

from .api import (
    MuslimSalatAuthError,
    MuslimSalatClient,
    MuslimSalatConnectionError,
    MuslimSalatPlaceNotFoundError,
    Place,
    clean_key,
    parse_place,
    place_from_coordinates,
)
from .const import (
    ASR_OPTIONS,
    AUTO,
    CONF_ASR,
    CONF_HIJRI_ADJUSTMENT,
    CONF_LOCATION_MODE,
    CONF_METHOD,
    CONF_PLACE,
    DOMAIN,
    KEYS_URL,
    LOCATION_CITY,
    LOCATION_HOME,
    LOGGER,
)

KEY_SELECTOR = TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD))
LOCATION_SELECTOR = SelectSelector(
    SelectSelectorConfig(
        options=[LOCATION_HOME, LOCATION_CITY],
        translation_key=CONF_LOCATION_MODE,
        mode=SelectSelectorMode.LIST,
    )
)
ASR_SELECTOR = SelectSelector(
    SelectSelectorConfig(
        options=ASR_OPTIONS, translation_key=CONF_ASR, mode=SelectSelectorMode.DROPDOWN
    )
)
HIJRI_SELECTOR = NumberSelector(
    NumberSelectorConfig(min=-2, max=2, step=1, mode=NumberSelectorMode.SLIDER)
)


def _unique_id(mode: str, place: str) -> str:
    if mode == LOCATION_HOME:
        return LOCATION_HOME
    return f"{LOCATION_CITY}:{' '.join(place.lower().split())}"


async def _methods(hass: HomeAssistant) -> list[SelectOptionDict]:
    """Automatic first, then the server's methods and timetables."""
    client = MuslimSalatClient(async_get_clientsession(hass), "")
    try:
        methods = await client.async_get_methods()
    except MuslimSalatConnectionError:
        methods = []
    options = [SelectOptionDict(value=AUTO, label="Automatic: my local mosque")]
    options.extend(
        SelectOptionDict(value=str(m["id"]), label=str(m.get("name") or m["id"]))
        for m in sorted(methods, key=lambda m: str(m.get("name") or m["id"]).casefold())
    )
    return options


def _method_selector(options: list[SelectOptionDict]) -> SelectSelector:
    return SelectSelector(SelectSelectorConfig(options=options, mode=SelectSelectorMode.DROPDOWN))


async def _check(
    hass: HomeAssistant,
    key: str,
    place: str,
    method: str | None = None,
    asr: str | None = None,
) -> tuple[Place | None, dict[str, str]]:
    """Fetch today's times once; return the place or form errors."""
    client = MuslimSalatClient(async_get_clientsession(hass), key)
    try:
        raw = await client.async_get_times(place, "daily", method=method, asr=asr)
    except MuslimSalatAuthError:
        return None, {"base": "invalid_auth"}
    except MuslimSalatPlaceNotFoundError:
        return None, {"base": "place_not_found"}
    except MuslimSalatConnectionError:
        return None, {"base": "cannot_connect"}
    except Exception:
        LOGGER.exception("Unexpected error checking MuslimSalat")
        return None, {"base": "unknown"}
    return parse_place(raw, place), {}


def _auto_none(value: Any) -> str | None:
    return None if not value or value == AUTO else str(value)


class MuslimSalatConfigFlow(ConfigFlow, domain=DOMAIN):
    """Set up a place."""

    VERSION = 1
    MINOR_VERSION = 1

    def __init__(self) -> None:
        """Start the flow."""
        self._input: dict[str, Any] = {}
        self._methods: list[SelectOptionDict] = []

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Method, Asr and Hijri adjustment."""
        return MuslimSalatOptionsFlow()

    def _home_place(self) -> str | None:
        lat, lng = self.hass.config.latitude, self.hass.config.longitude
        if lat is None or lng is None or (lat == 0 and lng == 0):
            return None
        return place_from_coordinates(lat, lng)

    def _title(self, found: Place, mode: str, place: str) -> str:
        """The city; never the home position when MuslimSalat has no name for it."""
        fallback = self.hass.config.location_name if mode == LOCATION_HOME else place
        return found.city or found.name or fallback

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Key, where, and (optionally) method and Asr."""
        errors: dict[str, str] = {}
        if not self._methods:
            self._methods = await _methods(self.hass)
        if user_input is not None:
            key = clean_key(user_input[CONF_API_KEY])
            if not key:
                errors[CONF_API_KEY] = "invalid_key_format"
            elif user_input[CONF_LOCATION_MODE] == LOCATION_HOME and not self._home_place():
                errors[CONF_LOCATION_MODE] = "no_home_location"
            else:
                self._input = {**user_input, CONF_API_KEY: key}
                if user_input[CONF_LOCATION_MODE] == LOCATION_CITY:
                    return await self.async_step_city()
                result = await self._async_finish(LOCATION_HOME, self._home_place() or "")
                if not isinstance(result, dict) or "type" in result:
                    return result  # type: ignore[return-value]
                errors = result

        schema = vol.Schema(
            {
                vol.Required(CONF_API_KEY): KEY_SELECTOR,
                vol.Required(CONF_LOCATION_MODE, default=LOCATION_HOME): LOCATION_SELECTOR,
                vol.Required(CONF_METHOD, default=AUTO): _method_selector(self._methods),
                vol.Required(CONF_ASR, default=AUTO): ASR_SELECTOR,
            }
        )
        return self.async_show_form(
            step_id="user",
            data_schema=self.add_suggested_values_to_schema(schema, user_input or {}),
            errors=errors,
            description_placeholders={"keys_url": KEYS_URL},
        )

    async def async_step_city(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """A city, address or ``lat,lng``."""
        errors: dict[str, str] = {}
        if user_input is not None and user_input.get(CONF_PLACE):
            place = " ".join(str(user_input[CONF_PLACE]).split())[:120]
            result = await self._async_finish(LOCATION_CITY, place)
            if "type" in result:
                return result  # type: ignore[return-value]
            errors = result  # type: ignore[assignment]
        return self.async_show_form(
            step_id="city",
            data_schema=vol.Schema({vol.Required(CONF_PLACE): TextSelector()}),
            errors=errors,
        )

    async def _async_finish(self, mode: str, place: str) -> ConfigFlowResult | dict[str, str]:
        """Check the place and create the entry, or return form errors."""
        await self.async_set_unique_id(_unique_id(mode, place))
        self._abort_if_unique_id_configured()
        method = _auto_none(self._input.get(CONF_METHOD))
        asr = _auto_none(self._input.get(CONF_ASR))
        found, errors = await _check(self.hass, self._input[CONF_API_KEY], place, method, asr)
        if found is None:
            return errors
        title = self._title(found, mode, place)
        return self.async_create_entry(
            title=title,
            data={
                CONF_API_KEY: self._input[CONF_API_KEY],
                CONF_LOCATION_MODE: mode,
                CONF_PLACE: place if mode == LOCATION_CITY else None,
            },
            options={
                CONF_METHOD: method or AUTO,
                CONF_ASR: asr or AUTO,
                CONF_HIJRI_ADJUSTMENT: 0,
            },
        )

    # ------------------------------------------------------------ reauth

    async def async_step_reauth(self, entry_data: Mapping[str, Any]) -> ConfigFlowResult:
        """The key was not accepted."""
        return await self.async_step_reauth_confirm()

    async def async_step_reauth_confirm(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Ask for a new key."""
        errors: dict[str, str] = {}
        entry = self._get_reauth_entry()
        if user_input is not None:
            key = clean_key(user_input[CONF_API_KEY])
            if not key:
                errors[CONF_API_KEY] = "invalid_key_format"
            else:
                place = entry.data.get(CONF_PLACE) or self._home_place() or ""
                found, errors = await _check(self.hass, key, place)
                if found is not None:
                    return self.async_update_reload_and_abort(
                        entry, data_updates={CONF_API_KEY: key}
                    )
        return self.async_show_form(
            step_id="reauth_confirm",
            data_schema=vol.Schema({vol.Required(CONF_API_KEY): KEY_SELECTOR}),
            errors=errors,
            description_placeholders={"keys_url": KEYS_URL, "title": entry.title},
        )

    # ------------------------------------------------------------ reconfigure

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Change the place."""
        errors: dict[str, str] = {}
        entry = self._get_reconfigure_entry()
        if user_input is not None:
            mode = user_input[CONF_LOCATION_MODE]
            place = " ".join(str(user_input.get(CONF_PLACE) or "").split())[:120]
            if mode == LOCATION_HOME:
                place = self._home_place() or ""
                if not place:
                    errors[CONF_LOCATION_MODE] = "no_home_location"
            elif not place:
                errors[CONF_PLACE] = "place_required"
            if not errors:
                unique_id = _unique_id(mode, place)
                if unique_id != entry.unique_id:
                    await self.async_set_unique_id(unique_id)
                    self._abort_if_unique_id_configured()
                found, errors = await _check(self.hass, entry.data[CONF_API_KEY], place)
                if found is not None:
                    return self.async_update_reload_and_abort(
                        entry,
                        unique_id=unique_id,
                        title=self._title(found, mode, place),
                        data_updates={
                            CONF_LOCATION_MODE: mode,
                            CONF_PLACE: place if mode == LOCATION_CITY else None,
                        },
                    )
        schema = vol.Schema(
            {
                vol.Required(CONF_LOCATION_MODE): LOCATION_SELECTOR,
                vol.Optional(CONF_PLACE): TextSelector(),
            }
        )
        return self.async_show_form(
            step_id="reconfigure",
            data_schema=self.add_suggested_values_to_schema(
                schema,
                user_input
                or {
                    CONF_LOCATION_MODE: entry.data.get(CONF_LOCATION_MODE),
                    CONF_PLACE: entry.data.get(CONF_PLACE) or "",
                },
            ),
            errors=errors,
        )


class MuslimSalatOptionsFlow(OptionsFlow):
    """Method, Asr and Hijri adjustment. Automatic is the default."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Show the options."""
        if user_input is not None:
            return self.async_create_entry(
                data={
                    CONF_METHOD: user_input.get(CONF_METHOD) or AUTO,
                    CONF_ASR: user_input.get(CONF_ASR) or AUTO,
                    CONF_HIJRI_ADJUSTMENT: int(user_input.get(CONF_HIJRI_ADJUSTMENT, 0)),
                }
            )
        options = self.config_entry.options
        methods = await _methods(self.hass)
        current = options.get(CONF_METHOD, AUTO)
        if current not in {m["value"] for m in methods}:
            methods.append(SelectOptionDict(value=current, label=current))
        coordinator = getattr(self.config_entry, "runtime_data", None)
        timetable = ""
        if coordinator is not None and coordinator.data is not None:
            timetable = coordinator.data.place.method_name
        schema = vol.Schema(
            {
                vol.Required(CONF_METHOD, default=AUTO): _method_selector(methods),
                vol.Required(CONF_ASR, default=AUTO): ASR_SELECTOR,
                vol.Required(CONF_HIJRI_ADJUSTMENT, default=0): HIJRI_SELECTOR,
            }
        )
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(schema, dict(options)),
            description_placeholders={"timetable": timetable or "-"},
        )
