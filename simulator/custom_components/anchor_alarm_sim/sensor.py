"""Simulated instrument sensors."""

from __future__ import annotations

from homeassistant.components.sensor import SensorDeviceClass, SensorEntity, SensorStateClass
from homeassistant.const import DEGREE, UnitOfLength, UnitOfSpeed
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SimConfigEntry, SimRuntime
from .const import STATUSES
from .entity import SimEntity

UNITS = {
    "depth": (UnitOfLength.METERS, SensorDeviceClass.DISTANCE),
    "wind_speed": (UnitOfSpeed.KNOTS, SensorDeviceClass.WIND_SPEED),
    "wind_dir": (DEGREE, SensorDeviceClass.WIND_DIRECTION),
    "awa": (DEGREE, None),
    "sog": (UnitOfSpeed.KNOTS, SensorDeviceClass.SPEED),
    "heading": (DEGREE, None),
}


async def async_setup_entry(
    hass: HomeAssistant, entry: SimConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Set up sensors."""
    runtime = entry.runtime_data
    entities: list[SensorEntity] = [SimSensor(runtime, key) for key in UNITS]
    entities.append(SimStatus(runtime, "status"))
    async_add_entities(entities)


class SimSensor(SimEntity, SensorEntity):
    """Instrument value."""

    def __init__(self, runtime: SimRuntime, key: str) -> None:
        """Initialize."""
        super().__init__(runtime, key)
        self.key = key
        unit, device_class = UNITS[key]
        self._attr_native_unit_of_measurement = unit
        self._attr_device_class = device_class
        if device_class != SensorDeviceClass.WIND_DIRECTION:
            self._attr_state_class = SensorStateClass.MEASUREMENT
        else:
            self._attr_state_class = SensorStateClass.MEASUREMENT_ANGLE

    @property
    def available(self) -> bool:
        """Heading can be switched off to exercise the GPS-as-bow fallback."""
        return not (self.key == "heading" and self.runtime.heading_off)

    @property
    def native_value(self) -> float | None:
        """Value; the heading is published in degrees magnetic."""
        if self.key == "heading":
            heading = self.runtime.magnetic_heading()
            return None if heading is None else round(heading, 2)
        return round(self.runtime.values[self.key], 2)


class SimStatus(SimEntity, SensorEntity):
    """Scenario status."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = STATUSES

    @property
    def native_value(self) -> str:
        """Status."""
        return self.runtime.status

    @property
    def extra_state_attributes(self) -> dict:
        """Details."""
        return {
            "scenario": self.runtime.scenario,
            "speed": self.runtime.speed,
            "running": self.runtime.running,
            "phase": self.runtime.phase,
            "error": self.runtime.error,
            "bound_watch": self.runtime.bound_target(),
        }
