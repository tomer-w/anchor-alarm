"""Simulated GPS tracker."""

from __future__ import annotations

from homeassistant.components.device_tracker import SourceType, TrackerEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import SimConfigEntry
from .entity import SimEntity


async def async_setup_entry(
    hass: HomeAssistant, entry: SimConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Set up the tracker."""
    async_add_entities([SimTracker(entry.runtime_data, "tracker")])


class SimTracker(SimEntity, TrackerEntity):
    """GPS tracker driven by the simulator."""

    _attr_source_type = SourceType.GPS

    @property
    def latitude(self) -> float:
        """Latitude."""
        return self.runtime.latitude

    @property
    def longitude(self) -> float:
        """Longitude."""
        return self.runtime.longitude

    @property
    def location_accuracy(self) -> float:
        """GPS accuracy (m)."""
        return self.runtime.accuracy

    def should_write(self) -> bool:
        """Publish no fixes while GPS is off."""
        return not self.runtime.gps_off
