"""Simulated GPS tracker and synthetic AIS target trackers."""

from __future__ import annotations

from typing import Any

from homeassistant.components.device_tracker import SourceType, TrackerEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AIS_MMSI_BASE, AIS_OWN_MMSI, KNOT_MS, SimConfigEntry, SimRuntime
from .entity import SimEntity

# Synthetic names only (never real vessels).
NAMES = ["ALPHA", "BRAVO", "CHARLIE", "DELTA", "ECHO", "FOXTROT", "GOLF", "HOTEL", "INDIA", "JULIETT"]


async def async_setup_entry(
    hass: HomeAssistant, entry: SimConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    """Set up the tracker; AIS targets are added while AIS scenarios run."""
    runtime = entry.runtime_data
    async_add_entities([SimTracker(runtime, "tracker")])

    @callback
    def add_ais(indexes: list[int]) -> None:
        async_add_entities(SimAisTracker(runtime, index) for index in indexes)

    runtime.add_ais_trackers = add_ais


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

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Own (synthetic) MMSI, so the watch never shows our own AIS echo."""
        return {"mmsi": AIS_OWN_MMSI}

    def should_write(self) -> bool:
        """Publish no fixes while GPS is off."""
        return not self.runtime.gps_off


def ais_name(index: int) -> str:
    """Synthetic vessel name."""
    if index <= len(NAMES):
        return f"SIM {NAMES[index - 1]}"
    return f"SIM {index:03d}"


class SimAisTracker(TrackerEntity):
    """Synthetic AIS target following ha-nmea2000's AIS tracker contract."""

    _attr_should_poll = False
    _attr_source_type = SourceType.GPS
    _unrecorded_attributes = frozenset(
        {"vessel_role", "mmsi", "last_seen", "vessel_name", "speed", "course", "heading", "length", "beam"}
        | {"navigation_status_code", "ais_class"}
    )

    def __init__(self, runtime: SimRuntime, index: int) -> None:
        """Initialize."""
        self.runtime = runtime
        self.index = index
        self.mmsi = str(AIS_MMSI_BASE + index)
        self._attr_unique_id = f"{runtime.entry.entry_id}:ais_{self.mmsi}"
        self._attr_name = ais_name(index)
        self._written = -1

    async def async_added_to_hass(self) -> None:
        """Subscribe."""
        self.async_on_remove(async_dispatcher_connect(self.hass, self.runtime.signal, self._publish))
        self._publish()

    @callback
    def _publish(self) -> None:
        pub = self.runtime.ais.get(self.index)
        # Write only on a new report or availability change, like a real AIS integration.
        if pub is None or pub.version == self._written:
            return
        self._written = pub.version
        self.async_write_ha_state()

    @property
    def _pub(self):
        return self.runtime.ais.get(self.index)

    @property
    def available(self) -> bool:
        """Unavailable once the target times out (coordinates are cleared)."""
        pub = self._pub
        return pub is not None and pub.available and pub.latitude is not None

    @property
    def latitude(self) -> float | None:
        """Latitude of the last report."""
        pub = self._pub
        return pub.latitude if pub else None

    @property
    def longitude(self) -> float | None:
        """Longitude of the last report."""
        pub = self._pub
        return pub.longitude if pub else None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Contract attributes; unknown values are omitted."""
        pub = self._pub
        attrs: dict[str, Any] = {"vessel_role": "ais_target", "mmsi": self.mmsi, "ais_class": "A"}
        if pub is None or pub.last_seen is None:
            return attrs
        sim = pub.sim
        attrs.update(
            last_seen=pub.last_seen.isoformat(),
            vessel_name=ais_name(self.index),
            speed=round(sim.sog * KNOT_MS, 2),
            length=sim.length,
            beam=round(sim.length / 3, 1),
        )
        if sim.cog is not None:
            attrs["course"] = round(sim.cog) % 360
        if sim.heading is not None:
            attrs["heading"] = round(sim.heading) % 360
        if sim.nav is not None:
            attrs["navigation_status_code"] = sim.nav
        return attrs
