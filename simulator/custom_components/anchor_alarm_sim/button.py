"""Simulator controls: buttons."""

from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SimConfigEntry
from .entity import SimEntity

NUDGES = {"nudge_north": 0.0, "nudge_east": 90.0, "nudge_south": 180.0, "nudge_west": 270.0}


async def async_setup_entry(
    hass: HomeAssistant, entry: SimConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Set up buttons."""
    runtime = entry.runtime_data
    keys = ["start", "stop", "reset_position", *NUDGES]
    async_add_entities(SimButton(runtime, key) for key in keys)


class SimButton(SimEntity, ButtonEntity):
    """Simulator action."""

    def should_write(self) -> bool:
        """Buttons have no state to republish."""
        return False

    async def async_press(self) -> None:
        """Press."""
        rt = self.runtime
        key = self._attr_translation_key
        if key == "start":
            await rt.async_start()
        elif key == "stop":
            await rt.async_stop()
        elif key == "reset_position":
            rt.set_position(*rt.origin)
        else:
            rt.move(NUDGES[key], rt.nudge_distance)
