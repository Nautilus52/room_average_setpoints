"""Setup dialogs: shared options, and one zone per thermostat."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
    SubentryFlowResult,
)
from homeassistant.core import callback
from homeassistant.helpers import selector

from .const import (
    CONF_CLIMATE,
    CONF_MAX_OFFSET,
    CONF_NAME,
    CONF_OUTAGE,
    CONF_SENSORS,
    CONF_SUN_CLOUDS,
    CONF_SUN_ELEVATION,
    CONF_THERMOSTAT_SENSOR,
    CONF_WEATHER,
    DEFAULT_MAX_OFFSET,
    DEFAULT_SUN_CLOUDS,
    DEFAULT_SUN_ELEVATION,
    DOMAIN,
    NAME,
    SUBENTRY_ZONE,
)


def _entity(*domains: str, multiple: bool = False, device_class: str | None = None):
    config: dict[str, Any] = {"domain": list(domains), "multiple": multiple}
    if device_class:
        config["device_class"] = device_class
    return selector.EntitySelector(selector.EntitySelectorConfig(**config))


def _number(low: float, high: float, step: float, unit: str):
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=low, max=high, step=step, unit_of_measurement=unit, mode=selector.NumberSelectorMode.BOX
        )
    )


SHARED = vol.Schema(
    {
        vol.Optional(CONF_OUTAGE): _entity("binary_sensor", "input_boolean"),
        vol.Optional(CONF_WEATHER): _entity("weather"),
        vol.Required(CONF_SUN_ELEVATION, default=DEFAULT_SUN_ELEVATION): _number(0, 45, 1, "°"),
        vol.Required(CONF_SUN_CLOUDS, default=DEFAULT_SUN_CLOUDS): _number(0, 100, 5, "%"),
    }
)
ZONE = vol.Schema(
    {
        vol.Required(CONF_NAME): selector.TextSelector(),
        vol.Required(CONF_CLIMATE): _entity("climate"),
        vol.Required(CONF_SENSORS): _entity("sensor", multiple=True, device_class="temperature"),
        vol.Optional(CONF_THERMOSTAT_SENSOR): _entity("sensor", device_class="temperature"),
        vol.Required(CONF_MAX_OFFSET, default=DEFAULT_MAX_OFFSET): _number(0.5, 10, 0.5, "°"),
    }
)


class RoomAverageConfigFlow(ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if user_input is not None:
            return self.async_create_entry(title=NAME, data={}, options=user_input)
        return self.async_show_form(step_id="user", data_schema=SHARED)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return RoomAverageOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        return {SUBENTRY_ZONE: ZoneFlow}


class RoomAverageOptionsFlow(OptionsFlow):
    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(data=user_input)
        return self.async_show_form(
            step_id="init",
            data_schema=self.add_suggested_values_to_schema(SHARED, self.config_entry.options),
        )


class ZoneFlow(ConfigSubentryFlow):
    """Add or change a zone."""

    def _errors(self, user_input: dict[str, Any], own_id: str | None = None) -> dict[str, str]:
        if not user_input[CONF_SENSORS]:
            return {CONF_SENSORS: "need_one"}
        for other in self._get_entry().subentries.values():
            if other.subentry_id != own_id and other.data.get(CONF_CLIMATE) == user_input[CONF_CLIMATE]:
                return {CONF_CLIMATE: "already_used"}     # two zones would fight over it
        return {}

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = self._errors(user_input)
            if not errors:
                return self.async_create_entry(title=user_input[CONF_NAME], data=user_input)
        return self.async_show_form(
            step_id="user", errors=errors,
            data_schema=self.add_suggested_values_to_schema(ZONE, user_input),
        )

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> SubentryFlowResult:
        subentry = self._get_reconfigure_subentry()
        errors: dict[str, str] = {}
        if user_input is not None:
            errors = self._errors(user_input, subentry.subentry_id)
            if not errors:
                return self.async_update_and_abort(
                    self._get_entry(), subentry, title=user_input[CONF_NAME], data=user_input
                )
        return self.async_show_form(
            step_id="reconfigure", errors=errors,
            data_schema=self.add_suggested_values_to_schema(ZONE, user_input or subentry.data),
        )
