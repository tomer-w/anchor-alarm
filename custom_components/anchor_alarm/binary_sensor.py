"""Binary sensors for Smart Anchor Alarm."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
    BinarySensorEntityDescription,
)
from homeassistant.const import EntityCategory, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import const as c
from .entity import AnchorEntity, available_keys
from .runtime import AnchorConfigEntry, BoatRuntime


@dataclass(frozen=True, kw_only=True)
class AnchorBinaryDescription(BinarySensorEntityDescription):
    """Binary sensor description."""

    is_on_fn: Callable[[BoatRuntime], bool]
    attrs_fn: Callable[[BoatRuntime], dict[str, Any]] | None = None


def _wind_attrs(rt: BoatRuntime) -> dict[str, Any]:
    s = rt.snapshot
    return {"enabled": rt.engine.settings.has_wind_speed, "wind_gate_open": s.wind_gate_open}


BINARY_SENSORS: tuple[AnchorBinaryDescription, ...] = (
    AnchorBinaryDescription(
        key="position_warning",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda rt: rt.snapshot.position_warning,
        attrs_fn=lambda rt: {"pending_confirmation": rt.snapshot.position_pending},
    ),
    AnchorBinaryDescription(
        key="position_alarm",
        device_class=BinarySensorDeviceClass.SAFETY,
        is_on_fn=lambda rt: rt.snapshot.position_alarm,
    ),
    AnchorBinaryDescription(
        key="drag",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda rt: rt.snapshot.drag,
        attrs_fn=lambda rt: {"source": rt.snapshot.sog_source},
    ),
    AnchorBinaryDescription(
        key="awa_out_of_window",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda rt: rt.snapshot.awa_alarm,
        attrs_fn=_wind_attrs,
    ),
    AnchorBinaryDescription(
        key="wind_shift",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda rt: rt.snapshot.wind_shift_alarm,
        attrs_fn=_wind_attrs,
    ),
    AnchorBinaryDescription(
        key="gps_stale",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda rt: rt.snapshot.gps_stale,
        attrs_fn=lambda rt: {"gps_status": rt.snapshot.gps_status},
    ),
    AnchorBinaryDescription(
        key="ais_proximity",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda rt: rt.ais is not None and rt.ais.warnings.is_on(c.AIS_PROXIMITY),
        attrs_fn=lambda rt: rt.ais.warning_attrs(c.AIS_PROXIMITY) if rt.ais else {},
    ),
    AnchorBinaryDescription(
        key="ais_neighbour_drag",
        device_class=BinarySensorDeviceClass.PROBLEM,
        is_on_fn=lambda rt: rt.ais is not None and rt.ais.warnings.is_on(c.AIS_NEIGHBOUR_DRAG),
        attrs_fn=lambda rt: rt.ais.warning_attrs(c.AIS_NEIGHBOUR_DRAG) if rt.ais else {},
    ),
    AnchorBinaryDescription(
        key="watch_fault",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=lambda rt: rt.watch_fault,
        attrs_fn=lambda rt: {
            "store_fault": rt.store_fault,
            "samples_fault": rt.samples_fault,
            "unavailable_inputs": dict(rt.unavailable_inputs),
            "unitless_inputs": dict(rt.unitless_inputs),
        },
    ),
    AnchorBinaryDescription(
        key="notification_fault",
        device_class=BinarySensorDeviceClass.PROBLEM,
        entity_category=EntityCategory.DIAGNOSTIC,
        is_on_fn=lambda rt: rt.notifier.fault,
        attrs_fn=lambda rt: {
            "configured_targets": rt.notifier.targets,
            "failed_targets": sorted(rt.notifier.failed),
            "missing_targets": list(rt.notifier.missing),
            "no_targets": rt.notifier.no_targets,
        },
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AnchorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up binary sensors."""
    runtime = entry.runtime_data
    keys = available_keys(hass, runtime, Platform.BINARY_SENSOR, (d.key for d in BINARY_SENSORS))
    async_add_entities(AnchorBinarySensor(runtime, d) for d in BINARY_SENSORS if d.key in keys)


class AnchorBinarySensor(AnchorEntity, BinarySensorEntity):
    """Snapshot-driven binary sensor."""

    entity_description: AnchorBinaryDescription

    def _update_from_runtime(self) -> None:
        self._attr_is_on = self.entity_description.is_on_fn(self.runtime)
        if self.entity_description.attrs_fn:
            self._attr_extra_state_attributes = self.entity_description.attrs_fn(self.runtime)
