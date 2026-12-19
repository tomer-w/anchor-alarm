"""Simulator controls: switches."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SimConfigEntry
from .entity import SimEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: SimConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Set up switches."""
    runtime = entry.runtime_data
    async_add_entities([SimSwitch(runtime, "gps_off"), SimSwitch(runtime, "heading_off")])


class SimSwitch(SimEntity, SwitchEntity):
    """Turn GPS fixes or the heading sensor off."""

    @property
    def is_on(self) -> bool:
        """State."""
        return getattr(self.runtime, self._attr_translation_key)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Turn on."""
        self.runtime.set_value(self._attr_translation_key, True)
        self.async_write_ha_state()

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Turn off."""
        self.runtime.set_value(self._attr_translation_key, False)
        self.async_write_ha_state()
