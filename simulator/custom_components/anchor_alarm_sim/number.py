"""Simulator controls: numbers."""

from __future__ import annotations

from homeassistant.components.number import NumberEntity, NumberMode
from homeassistant.const import DEGREE, UnitOfLength, UnitOfSpeed
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SimConfigEntry, SimRuntime
from .entity import SimEntity

NUMBERS = {
    "set_depth": ("depth", 0, 50, 0.5, UnitOfLength.METERS),
    "set_wind_speed": ("wind_speed", 0, 60, 0.5, UnitOfSpeed.KNOTS),
    "set_wind_dir": ("wind_dir", 0, 359, 1, DEGREE),
    "set_awa": ("awa", -180, 180, 1, DEGREE),
    "set_sog": ("sog", 0, 10, 0.1, UnitOfSpeed.KNOTS),
    "set_heading": ("heading", 0, 359, 1, DEGREE),
    "set_variation": ("variation", -30, 30, 0.5, DEGREE),
    "set_accuracy": ("accuracy", 1, 300, 1, UnitOfLength.METERS),
    "nudge_distance": ("nudge_distance", 1, 200, 1, UnitOfLength.METERS),
}


async def async_setup_entry(
    hass: HomeAssistant, entry: SimConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Set up numbers."""
    async_add_entities(SimNumber(entry.runtime_data, key) for key in NUMBERS)


class SimNumber(SimEntity, NumberEntity):
    """Slider bound to a simulator value."""

    _attr_mode = NumberMode.SLIDER

    def __init__(self, runtime: SimRuntime, key: str) -> None:
        """Initialize."""
        super().__init__(runtime, key)
        self.value_key, lo, hi, step, unit = NUMBERS[key]
        self._attr_native_min_value = lo
        self._attr_native_max_value = hi
        self._attr_native_step = step
        self._attr_native_unit_of_measurement = unit

    @property
    def native_value(self) -> float:
        """Value."""
        if self.value_key == "accuracy":
            return self.runtime.accuracy
        if self.value_key == "nudge_distance":
            return self.runtime.nudge_distance
        return self.runtime.values[self.value_key]

    async def async_set_native_value(self, value: float) -> None:
        """Set (stops a running scenario first)."""
        self.runtime.set_value(self.value_key, value)
