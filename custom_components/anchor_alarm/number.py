"""Number entities for Smart Anchor Alarm."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from homeassistant.components.number import (
    DOMAIN as NUMBER_DOMAIN,
    NumberDeviceClass,
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.const import CONF_UNIT_OF_MEASUREMENT, DEGREE, EntityCategory, Platform, UnitOfLength
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import const as c
from .entity import AnchorEntity, available_keys
from .runtime import AnchorConfigEntry, BoatRuntime

MAX_RADIUS = 1000.0


@dataclass(frozen=True, kw_only=True)
class AnchorNumberDescription(NumberEntityDescription):
    """Number description."""

    value_fn: Callable[[BoatRuntime], float | None]
    set_fn: Callable[[BoatRuntime, float], Awaitable[None] | None]


def _option(key: str) -> Callable[[BoatRuntime], float | None]:
    def getter(rt: BoatRuntime) -> float | None:
        value = rt.entry.options.get(key, c.DEFAULTS.get(key))
        return None if value is None else float(value)

    return getter


def _set_option(key: str) -> Callable[[BoatRuntime, float], None]:
    def setter(rt: BoatRuntime, value: float) -> None:
        rt.async_set_option(key, float(value))

    return setter


def _set_margin(key: str) -> Callable[[BoatRuntime, float], None]:
    def setter(rt: BoatRuntime, value: float) -> None:
        settings = rt.engine.settings
        warning = float(value) if key == c.CONF_WARNING_MARGIN else settings.warning_margin
        critical = float(value) if key == c.CONF_CRITICAL_MARGIN else settings.critical_margin
        if critical <= warning:
            raise ServiceValidationError(
                translation_domain=c.DOMAIN,
                translation_key="margin_order",
                translation_placeholders={
                    "warning": rt.fmt_length(warning),
                    "critical": rt.fmt_length(critical),
                },
            )
        rt.async_set_option(key, float(value))

    return setter


def _set_inner(rt: BoatRuntime, value: float) -> None:
    radius = rt.snapshot.radius if rt.engine.armed else None
    if radius is not None and value > radius:
        raise ServiceValidationError(
            translation_domain=c.DOMAIN,
            translation_key="inner_radius_too_large",
            translation_placeholders={"radius": rt.fmt_length(radius)},
        )
    rt.async_set_option(c.CONF_INNER_RADIUS, float(value))


NUMBERS: tuple[AnchorNumberDescription, ...] = (
    AnchorNumberDescription(
        key="alarm_radius_override",
        native_min_value=0,
        native_max_value=MAX_RADIUS,
        native_step=1,
        native_unit_of_measurement=UnitOfLength.METERS,
        device_class=NumberDeviceClass.DISTANCE,
        mode=NumberMode.BOX,
        value_fn=lambda rt: rt.engine.session.radius_override or 0.0,
        set_fn=lambda rt, v: rt.async_set_radius_override(v or None),
    ),
    AnchorNumberDescription(
        key="warning_margin",
        native_min_value=0,
        native_max_value=200,
        native_step=1,
        native_unit_of_measurement=UnitOfLength.METERS,
        device_class=NumberDeviceClass.DISTANCE,
        entity_category=EntityCategory.CONFIG,
        mode=NumberMode.BOX,
        value_fn=_option(c.CONF_WARNING_MARGIN),
        set_fn=_set_margin(c.CONF_WARNING_MARGIN),
    ),
    AnchorNumberDescription(
        key="critical_margin",
        native_min_value=1,
        native_max_value=300,
        native_step=1,
        native_unit_of_measurement=UnitOfLength.METERS,
        device_class=NumberDeviceClass.DISTANCE,
        entity_category=EntityCategory.CONFIG,
        mode=NumberMode.BOX,
        value_fn=_option(c.CONF_CRITICAL_MARGIN),
        set_fn=_set_margin(c.CONF_CRITICAL_MARGIN),
    ),
    AnchorNumberDescription(
        key="target_scope",
        native_min_value=3,
        native_max_value=10,
        native_step=0.5,
        mode=NumberMode.SLIDER,
        value_fn=_option(c.CONF_TARGET_SCOPE),
        set_fn=_set_option(c.CONF_TARGET_SCOPE),
    ),
    AnchorNumberDescription(
        key="sector_half_angle",
        native_min_value=20,
        native_max_value=180,
        native_step=5,
        native_unit_of_measurement=DEGREE,
        mode=NumberMode.SLIDER,
        value_fn=_option(c.CONF_HALF_ANGLE),
        set_fn=_set_option(c.CONF_HALF_ANGLE),
    ),
    AnchorNumberDescription(
        key="inner_safe_radius",
        native_min_value=0,
        native_max_value=MAX_RADIUS,
        native_step=1,
        native_unit_of_measurement=UnitOfLength.METERS,
        device_class=NumberDeviceClass.DISTANCE,
        mode=NumberMode.SLIDER,
        value_fn=_option(c.CONF_INNER_RADIUS),
        set_fn=_set_inner,
    ),
    AnchorNumberDescription(
        key="fixed_sector_bearing",
        native_min_value=0,
        native_max_value=359,
        native_step=1,
        native_unit_of_measurement=DEGREE,
        mode=NumberMode.SLIDER,
        value_fn=lambda rt: (
            None if rt.snapshot.fixed_bearing is None else round(rt.snapshot.fixed_bearing) % 360
        ),
        set_fn=lambda rt, v: rt.async_set_fixed_bearing(v),
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AnchorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up numbers."""
    runtime = entry.runtime_data
    keys = available_keys(hass, runtime, Platform.NUMBER, (d.key for d in NUMBERS))
    async_add_entities(AnchorNumber(runtime, d) for d in NUMBERS if d.key in keys)


class AnchorNumber(AnchorEntity, NumberEntity):
    """Adjustable value."""

    entity_description: AnchorNumberDescription

    async def async_added_to_hass(self) -> None:
        """Show distances in feet on US customary systems, like distance sensors do."""
        await super().async_added_to_hass()
        entry = self.registry_entry
        if (
            self.device_class == NumberDeviceClass.DISTANCE
            and entry is not None
            and not entry.options.get(NUMBER_DOMAIN)
            and self.hass.config.units.length_unit == UnitOfLength.MILES
        ):
            er.async_get(self.hass).async_update_entity_options(
                entry.entity_id, NUMBER_DOMAIN, {CONF_UNIT_OF_MEASUREMENT: UnitOfLength.FEET}
            )

    def _update_from_runtime(self) -> None:
        self._attr_native_value = self.entity_description.value_fn(self.runtime)
        key = self.entity_description.key
        if key == "inner_safe_radius":
            snap = self.runtime.snapshot
            if self.runtime.engine.armed and snap.radius:
                self._attr_native_max_value = max(1.0, round(snap.radius))
            else:
                self._attr_native_max_value = MAX_RADIUS
            self._attr_extra_state_attributes = {
                "automatic_radius": None
                if snap.inner_radius_auto is None
                else round(snap.inner_radius_auto, 1),
                "applied_radius": None
                if snap.zone is None or snap.effective_shape != c.SHAPE_WIND_SHAPED
                else round(snap.zone.inner_radius, 1),
            }
        elif key == "fixed_sector_bearing":
            session = self.runtime.engine.session
            self._attr_extra_state_attributes = {
                "explicit": session.fixed_bearing is not None,
                "set_bearing": None if session.set_bearing is None else round(session.set_bearing, 1),
            }
        elif key == "alarm_radius_override":
            self._attr_extra_state_attributes = {"calculated_radius": self._calculated()}

    def _calculated(self) -> float | None:
        engine = self.runtime.engine
        session = engine.session
        if session.mode == c.MODE_MARINA:
            return engine.settings.marina_radius
        if session.rode is not None:
            return round(session.rode + engine.settings.critical_margin, 1)
        return None

    def _fingerprint(self):
        return (super()._fingerprint(), getattr(self, "_attr_native_max_value", None))

    async def async_set_native_value(self, value: float) -> None:
        """Set a new value."""
        result = self.entity_description.set_fn(self.runtime, value)
        if result is not None:
            await result
