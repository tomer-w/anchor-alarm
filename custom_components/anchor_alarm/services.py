"""Domain services for Smart Anchor Alarm."""

from __future__ import annotations

from typing import Any

from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError, Unauthorized
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
)
import voluptuous as vol

from .const import DOMAIN, SNOOZE_MAX_MIN
from .runtime import BoatRuntime

ATTR_DEVICE_ID = "device_id"
ATTR_ENTITY_ID = "entity_id"

TARGET = {
    vol.Optional(ATTR_DEVICE_ID): vol.Any(cv.string, [cv.string]),
    vol.Optional(ATTR_ENTITY_ID): vol.Any(cv.string, [cv.string]),
}
BASE_SCHEMA = vol.Schema(TARGET)
DROP_SCHEMA = vol.Schema({**TARGET, vol.Optional("depth_m"): vol.All(vol.Coerce(float), vol.Range(min=0))})
LIFT_SCHEMA = vol.Schema({**TARGET, vol.Required("confirm"): cv.boolean})
SNOOZE_SCHEMA = vol.Schema(
    {
        **TARGET,
        vol.Optional("minutes"): vol.All(vol.Coerce(float), vol.Range(min=1, max=SNOOZE_MAX_MIN)),
    }
)
SET_ANCHOR_SCHEMA = vol.Schema(
    {
        **TARGET,
        vol.Optional("latitude"): cv.latitude,
        vol.Optional("longitude"): cv.longitude,
        vol.Optional("bearing"): vol.All(vol.Coerce(float), vol.Range(min=0, max=360)),
        vol.Optional("distance_m"): vol.All(vol.Coerce(float), vol.Range(min=0)),
        vol.Optional("radius_m"): vol.All(vol.Coerce(float), vol.Range(min=0, min_included=False)),
        vol.Optional("reset_radius", default=False): cv.boolean,
    }
)


def _as_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        return [value]
    return list(value)


@callback
def resolve_runtime(hass: HomeAssistant, call: ServiceCall) -> BoatRuntime:
    """Resolve exactly one boat from the call target."""
    entry_ids: set[str] = set()
    dev_reg = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    for device_id in _as_list(call.data.get(ATTR_DEVICE_ID)):
        device = dev_reg.async_get(device_id)
        if device is None:
            continue
        for domain, ident in device.identifiers:
            if domain == DOMAIN:
                entry_ids.add(ident)
    for entity_id in _as_list(call.data.get(ATTR_ENTITY_ID)):
        entity = ent_reg.async_get(entity_id)
        if entity is not None and entity.platform == DOMAIN and entity.config_entry_id:
            entry_ids.add(entity.config_entry_id)
    if len(entry_ids) != 1:
        raise ServiceValidationError(
            translation_domain=DOMAIN,
            translation_key="no_target" if not entry_ids else "ambiguous_target",
        )
    entry = hass.config_entries.async_get_entry(entry_ids.pop())
    if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_target")
    return entry.runtime_data


async def _check_control(hass: HomeAssistant, call: ServiceCall, runtime: BoatRuntime) -> None:
    """Require entity-control permission on the boat's state entity for non-admin users."""
    if not call.context.user_id:
        return
    user = await hass.auth.async_get_user(call.context.user_id)
    if user is None:
        raise Unauthorized(context=call.context)
    if user.is_admin:
        return
    entity_id = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{runtime.entry.entry_id}:anchor_watch_state"
    )
    if entity_id is None or not user.permissions.check_entity(entity_id, POLICY_CONTROL):
        raise Unauthorized(context=call.context, permission=POLICY_CONTROL, entity_id=entity_id)


async def _runtime(hass: HomeAssistant, call: ServiceCall) -> BoatRuntime:
    runtime = resolve_runtime(hass, call)
    await _check_control(hass, call, runtime)
    return runtime


@callback
def async_setup_services(hass: HomeAssistant) -> None:
    """Register domain services."""

    async def drop_anchor(call: ServiceCall) -> None:
        await (await _runtime(hass, call)).async_drop(call.data.get("depth_m"), call.context)

    async def anchor_set(call: ServiceCall) -> None:
        await (await _runtime(hass, call)).async_anchor_set(call.context)

    async def marina_mode(call: ServiceCall) -> None:
        await (await _runtime(hass, call)).async_marina(call.context)

    async def lift(call: ServiceCall) -> None:
        if not call.data["confirm"]:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="confirm_required")
        await (await _runtime(hass, call)).async_lift(call.context)

    async def set_anchor(call: ServiceCall) -> None:
        await (await _runtime(hass, call)).async_set_anchor(
            call.context,
            latitude=call.data.get("latitude"),
            longitude=call.data.get("longitude"),
            bearing=call.data.get("bearing"),
            distance=call.data.get("distance_m"),
            radius=call.data.get("radius_m"),
            reset_radius=call.data["reset_radius"],
        )

    async def rebaseline_wind(call: ServiceCall) -> None:
        await (await _runtime(hass, call)).async_rebaseline(call.context)

    async def test_notification(call: ServiceCall) -> None:
        await (await _runtime(hass, call)).async_test_notification()

    async def snooze_alarm(call: ServiceCall) -> None:
        await (await _runtime(hass, call)).async_snooze(call.data.get("minutes"))

    hass.services.async_register(DOMAIN, "snooze_alarm", snooze_alarm, SNOOZE_SCHEMA)
    hass.services.async_register(DOMAIN, "drop_anchor", drop_anchor, DROP_SCHEMA)
    hass.services.async_register(DOMAIN, "anchor_set", anchor_set, BASE_SCHEMA)
    hass.services.async_register(DOMAIN, "marina_mode", marina_mode, BASE_SCHEMA)
    hass.services.async_register(DOMAIN, "lift", lift, LIFT_SCHEMA)
    hass.services.async_register(DOMAIN, "set_anchor", set_anchor, SET_ANCHOR_SCHEMA)
    hass.services.async_register(DOMAIN, "rebaseline_wind", rebaseline_wind, BASE_SCHEMA)
    hass.services.async_register(DOMAIN, "test_notification", test_notification, BASE_SCHEMA)
