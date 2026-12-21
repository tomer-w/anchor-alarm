"""Config flow for the simulator."""

from __future__ import annotations

from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import selector
import voluptuous as vol

from .const import CONF_BOUND_ENTRY, CONF_LATITUDE, CONF_LONGITUDE, DOMAIN, MAIN_DOMAIN

DASHBOARDS_URL = "https://my.home-assistant.io/redirect/lovelace_dashboards/"


class SimConfigFlow(ConfigFlow, domain=DOMAIN):
    """Add a simulator."""

    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> SimOptionsFlow:
        """Options."""
        return SimOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Name and origin."""
        if user_input is not None:
            return self.async_create_entry(
                title=user_input["name"],
                data={
                    CONF_LATITUDE: user_input[CONF_LATITUDE],
                    CONF_LONGITUDE: user_input[CONF_LONGITUDE],
                },
                description="dashboard",
                description_placeholders={"dashboards_url": DASHBOARDS_URL},
            )
        schema = vol.Schema(
            {
                vol.Required("name", default="Anchor simulator"): str,
                vol.Required(CONF_LATITUDE, default=self.hass.config.latitude): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=-90, max=90, step="any", mode=selector.NumberSelectorMode.BOX
                    )
                ),
                vol.Required(CONF_LONGITUDE, default=self.hass.config.longitude): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=-180, max=180, step="any", mode=selector.NumberSelectorMode.BOX
                    )
                ),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema)


class SimOptionsFlow(OptionsFlow):
    """Bind a test watch that scenarios may control."""

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Choose the bound test watch."""
        if user_input is not None:
            bound = user_input.get(CONF_BOUND_ENTRY) or ""
            return self.async_create_entry(data={CONF_BOUND_ENTRY: "" if bound == "none" else bound})
        options = [selector.SelectOptionDict(value="none", label="None")]
        options += [
            selector.SelectOptionDict(value=e.entry_id, label=e.title)
            for e in self.hass.config_entries.async_entries(MAIN_DOMAIN)
        ]
        current = self.config_entry.options.get(CONF_BOUND_ENTRY) or "none"
        schema = vol.Schema(
            {
                vol.Required(CONF_BOUND_ENTRY, default=current): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=options,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                        translation_key="bound_watch",
                    )
                )
            }
        )
        return self.async_show_form(step_id="init", data_schema=schema)
