"""Set-up screens: pick the entities to share with the app, and which ones it may control."""

from __future__ import annotations

from typing import Any

import voluptuous as vol

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector

from . import logic
from .const import CONF_BASE_TOPIC, CONF_CONTROL, CONF_PUBLISH, DOMAIN


def _schema(values: dict[str, Any]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Optional(CONF_PUBLISH, default=values.get(CONF_PUBLISH, [])): selector.EntitySelector(
                selector.EntitySelectorConfig(multiple=True)
            ),
            vol.Optional(CONF_CONTROL, default=values.get(CONF_CONTROL, [])): selector.EntitySelector(
                selector.EntitySelectorConfig(multiple=True, domain=logic.CONTROLLABLE)
            ),
            vol.Optional(CONF_BASE_TOPIC, default=values.get(CONF_BASE_TOPIC, logic.DEFAULT_BASE_TOPIC)): selector.TextSelector(),
        }
    )


def _clean(user_input: dict[str, Any]) -> dict[str, Any]:
    return {
        CONF_PUBLISH: list(user_input.get(CONF_PUBLISH, [])),
        CONF_CONTROL: list(user_input.get(CONF_CONTROL, [])),
        CONF_BASE_TOPIC: logic.clean_base(user_input.get(CONF_BASE_TOPIC)),
    }


class PersonalHmiConfigFlow(ConfigFlow, domain=DOMAIN):
    """Adds the bridge from Settings → Devices & services → Add integration."""

    VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if not self.hass.config_entries.async_entries("mqtt"):
            return self.async_abort(reason="mqtt_required")
        errors: dict[str, str] = {}
        if user_input is not None:
            values = _clean(user_input)
            if not values[CONF_PUBLISH] and not values[CONF_CONTROL]:
                errors["base"] = "nothing_selected"
            else:
                return self.async_create_entry(title="Personal HMI", data={}, options=values)
        return self.async_show_form(step_id="user", data_schema=_schema(user_input or {}), errors=errors)

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return PersonalHmiOptionsFlow()


class PersonalHmiOptionsFlow(OptionsFlow):
    """Change the picked entities later (Configure on the integration)."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            values = _clean(user_input)
            if not values[CONF_PUBLISH] and not values[CONF_CONTROL]:
                errors["base"] = "nothing_selected"
            else:
                return self.async_create_entry(title="", data=values)
        current = user_input or {**self.config_entry.data, **self.config_entry.options}
        return self.async_show_form(step_id="init", data_schema=_schema(current), errors=errors)
