"""Simulator controls: selects."""

from __future__ import annotations

from homeassistant.components.select import SelectEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SimConfigEntry
from .entity import SimEntity
from .scenarios import SCENARIOS, SPEEDS


async def async_setup_entry(
    hass: HomeAssistant, entry: SimConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Set up selects."""
    runtime = entry.runtime_data
    async_add_entities([ScenarioSelect(runtime, "scenario"), SpeedSelect(runtime, "speed")])


class ScenarioSelect(SimEntity, SelectEntity):
    """Scenario to run."""

    _attr_options = SCENARIOS

    @property
    def current_option(self) -> str:
        """Current."""
        return self.runtime.scenario

    async def async_select_option(self, option: str) -> None:
        """Select."""
        self.runtime.scenario = option
        self.runtime.publish()


class SpeedSelect(SimEntity, SelectEntity):
    """Motion acceleration (alarm timers stay real-time)."""

    _attr_options = [f"{s}x" for s in SPEEDS]

    @property
    def current_option(self) -> str:
        """Current."""
        return f"{self.runtime.speed}x"

    async def async_select_option(self, option: str) -> None:
        """Select."""
        self.runtime.speed = int(option.rstrip("x"))
        self.runtime.publish()
