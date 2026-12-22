"""Sensors for Smart Anchor Alarm."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    DEGREE,
    EntityCategory,
    Platform,
    UnitOfLength,
    UnitOfSpeed,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import const as c
from .entity import AnchorEntity, available_keys
from .models import Snapshot
from .runtime import AnchorConfigEntry, BoatRuntime


def _round(value: float | None, digits: int = 1) -> float | None:
    return None if value is None else round(value, digits)


@dataclass(frozen=True, kw_only=True)
class AnchorSensorDescription(SensorEntityDescription):
    """Sensor description with value accessor."""

    value_fn: Callable[[Snapshot], Any]
    attrs_fn: Callable[[BoatRuntime, Snapshot], dict[str, Any]] | None = None


def _state_attrs(rt: BoatRuntime, s: Snapshot) -> dict[str, Any]:
    session = rt.engine.session
    return {
        "lift_armed": s.lift_armed,
        "session_id": s.session_id,
        "drop_time": session.drop_utc,
        "set_time": session.set_utc,
        "depth_source": session.depth_source,
        "drop_method": session.drop_method,
        "set_method": session.set_method,
        "center_overridden": s.center_overridden,
        "tracker": rt.tracker,
    }


def _level_attrs(rt: BoatRuntime, s: Snapshot) -> dict[str, Any]:
    return {
        "active_reasons": s.reasons,
        "gps_status": s.gps_status,
        "low_accuracy": s.low_accuracy,
        "last_known": s.last_known,
        "position_pending": s.position_pending,
        "unavailable_inputs": sorted(rt.unavailable_inputs),
        "wind_gate_open": s.wind_gate_open,
        "snoozed_until": rt.snoozed_until.isoformat() if rt.snoozed_until else None,
    }


def _distance_attrs(rt: BoatRuntime, s: Snapshot) -> dict[str, Any]:
    return {
        "distance_to_boundary": _round(s.distance_to_boundary),
        "true_heading": _round(s.true_heading),
        "variation_source": s.variation_source,
        "offset_unapplied": s.offset_unapplied,
        "offset_reason": s.offset_reason,
        "accuracy": _round(s.accuracy),
        "low_accuracy": s.low_accuracy,
        "last_known": s.last_known,
    }


def _location_attrs(rt: BoatRuntime, s: Snapshot) -> dict[str, Any]:
    attrs: dict[str, Any] = {
        "requested_shape": s.requested_shape,
        "effective_shape": s.effective_shape,
        "requested_direction_mode": s.requested_direction_mode,
        "effective_direction_mode": s.effective_direction_mode,
        "fallback_reason": s.fallback_reason,
        "revision": s.revision,
        "session_id": s.session_id,
        "level": s.level,
        "entry_id": rt.entry.entry_id,
        "fixed_bearing": _round(s.fixed_bearing),
        "inner_radius_auto": _round(s.inner_radius_auto),
        "wind_direction": _round(s.wind_dir),
        "wind_speed": _round(s.wind_speed),
    }
    if s.mode != c.MODE_IDLE and s.anchor_lat is not None:
        attrs["latitude"] = s.anchor_lat
        attrs["longitude"] = s.anchor_lon
        attrs["radius"] = _round(s.radius)
        attrs["zone"] = s.zone.as_dict() if s.zone else None
    return attrs


SENSORS: tuple[AnchorSensorDescription, ...] = (
    AnchorSensorDescription(
        key="anchor_watch_state",
        device_class=SensorDeviceClass.ENUM,
        options=c.MODES,
        value_fn=lambda s: s.mode,
        attrs_fn=_state_attrs,
    ),
    AnchorSensorDescription(
        key="alarm_level",
        device_class=SensorDeviceClass.ENUM,
        options=c.LEVELS,
        value_fn=lambda s: s.level,
        attrs_fn=_level_attrs,
    ),
    AnchorSensorDescription(
        key="distance_to_anchor",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.METERS,
        suggested_display_precision=0,
        value_fn=lambda s: _round(s.distance),
        attrs_fn=_distance_attrs,
    ),
    AnchorSensorDescription(
        key="bearing_to_anchor",
        native_unit_of_measurement=DEGREE,
        suggested_display_precision=0,
        value_fn=lambda s: _round(s.bearing_to_anchor),
    ),
    AnchorSensorDescription(
        key="alarm_radius",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.METERS,
        suggested_display_precision=0,
        value_fn=lambda s: _round(s.radius),
    ),
    AnchorSensorDescription(
        key="rode_length",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.METERS,
        suggested_display_precision=0,
        value_fn=lambda s: _round(s.rode),
    ),
    AnchorSensorDescription(
        key="scope",
        suggested_display_precision=1,
        value_fn=lambda s: _round(s.scope, 2),
    ),
    AnchorSensorDescription(
        key="depth_at_drop",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.METERS,
        suggested_display_precision=1,
        value_fn=lambda s: _round(s.depth_at_drop),
    ),
    AnchorSensorDescription(
        key="suggested_rode",
        device_class=SensorDeviceClass.DISTANCE,
        native_unit_of_measurement=UnitOfLength.METERS,
        suggested_display_precision=0,
        value_fn=lambda s: _round(s.suggested_rode),
        attrs_fn=lambda rt, s: {
            "depth_used": _round(s.suggested_depth),
            "depth_source": s.suggested_depth_source,
            "target_scope": s.target_scope,
        },
    ),
    AnchorSensorDescription(
        key="sog",
        device_class=SensorDeviceClass.SPEED,
        native_unit_of_measurement=UnitOfSpeed.KNOTS,
        suggested_display_precision=1,
        value_fn=lambda s: _round(s.sog, 2),
        attrs_fn=lambda rt, s: {"source": s.sog_source},
    ),
    AnchorSensorDescription(
        key="wind_shift_delta",
        native_unit_of_measurement=DEGREE,
        suggested_display_precision=0,
        value_fn=lambda s: _round(s.wind_shift_delta),
        attrs_fn=lambda rt, s: {"reference": _round(s.wind_ref)},
    ),
    AnchorSensorDescription(
        key="gps_age",
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.SECONDS,
        entity_category=EntityCategory.DIAGNOSTIC,
        suggested_display_precision=0,
        value_fn=lambda s: None if s.gps_age is None else int(s.gps_age),
        attrs_fn=lambda rt, s: {"gps_status": s.gps_status},
    ),
    AnchorSensorDescription(
        key="anchor_location",
        value_fn=lambda s: "set" if s.mode != c.MODE_IDLE and s.anchor_lat is not None else None,
        attrs_fn=_location_attrs,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AnchorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up sensors."""
    runtime = entry.runtime_data
    keys = available_keys(hass, runtime, Platform.SENSOR, [*(d.key for d in SENSORS), NEAREST_AIS.key])
    entities: list[SensorEntity] = [AnchorSensor(runtime, d) for d in SENSORS if d.key in keys]
    if NEAREST_AIS.key in keys:
        entities.append(NearestAisSensor(runtime, NEAREST_AIS))
    async_add_entities(entities)


NEAREST_AIS = SensorEntityDescription(
    key="nearest_ais_vessel",
    device_class=SensorDeviceClass.DISTANCE,
    native_unit_of_measurement=UnitOfLength.METERS,
    suggested_display_precision=0,
)


class NearestAisSensor(AnchorEntity, SensorEntity):
    """Distance from the bow to the nearest AIS vessel in range."""

    _attr_state_class = SensorStateClass.MEASUREMENT
    # Vessel identities change all the time and are not ours to keep in history.
    _unrecorded_attributes = frozenset({"name", "mmsi", "bearing", "target_count"})

    def _update_from_runtime(self) -> None:
        ais = self.runtime.ais
        nearest = ais.nearest if ais is not None else None
        # A whole number in the user's unit: converting metres would publish long floats (49.2125…).
        self._attr_native_unit_of_measurement = self.runtime.length_unit
        self._attr_native_value = None if nearest is None else self.runtime.length_value(nearest.distance)
        self._attr_extra_state_attributes = {
            "name": nearest.target.name if nearest else None,
            "mmsi": nearest.target.mmsi if nearest else None,
            "bearing": _round(nearest.bearing, 0) if nearest else None,
            # Every boat in range, not only the nearest ones shown on the map.
            "target_count": ais.in_range if ais is not None else 0,
        }


class AnchorSensor(AnchorEntity, SensorEntity):
    """Snapshot-driven sensor."""

    entity_description: AnchorSensorDescription
    _unrecorded_attributes = frozenset(
        {
            "zone",
            "revision",
            "wind_direction",
            "wind_speed",
            "distance_to_boundary",
            "accuracy",
            "true_heading",
            "inner_radius_auto",
            "unavailable_inputs",
        }
    )

    def __init__(self, runtime: BoatRuntime, description: AnchorSensorDescription) -> None:
        """Initialize."""
        super().__init__(runtime, description)
        if description.device_class != SensorDeviceClass.ENUM and description.native_unit_of_measurement:
            self._attr_state_class = SensorStateClass.MEASUREMENT
        if description.key in ("gps_age", "wind_shift_delta", "bearing_to_anchor", "sog"):
            self._attr_state_class = None

    def _update_from_runtime(self) -> None:
        snap = self.runtime.snapshot
        self._attr_native_value = self.entity_description.value_fn(snap)
        if self.entity_description.attrs_fn:
            self._attr_extra_state_attributes = self.entity_description.attrs_fn(self.runtime, snap)
