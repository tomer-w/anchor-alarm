"""Base entity for Smart Anchor Alarm."""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity, EntityDescription

from .const import DOMAIN
from .runtime import BoatRuntime

# Entities that only make sense with a given optional input configured.
DEPTH_KEYS = frozenset({"suggested_rode", "target_scope"})
WIND_DIR_KEYS = frozenset({"wind_shift_delta", "wind_shift", "rebaseline_wind"})
AWA_KEYS = frozenset({"awa_out_of_window"})
AIS_KEYS = frozenset({"nearest_ais_vessel", "ais_proximity", "ais_neighbour_drag", "ais_notifications"})


def available_keys(
    hass: HomeAssistant, runtime: BoatRuntime, platform: Platform, keys: Iterable[str]
) -> set[str]:
    """Return keys to create; drop registry entries of entities whose input is not configured."""
    keys = set(keys)
    settings = runtime.engine.settings
    unused: set[str] = set()
    if not settings.has_depth:
        unused |= DEPTH_KEYS
    if not settings.has_wind_dir:
        unused |= WIND_DIR_KEYS
    if not settings.has_awa:
        unused |= AWA_KEYS
    if runtime.ais is None:
        unused |= AIS_KEYS
    ent_reg = er.async_get(hass)
    for key in keys & unused:
        if old := ent_reg.async_get_entity_id(platform, DOMAIN, f"{runtime.entry.entry_id}:{key}"):
            ent_reg.async_remove(old)
    return keys - unused


class AnchorEntity(Entity):
    """Entity bound to one boat runtime; pushes on snapshot updates."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, runtime: BoatRuntime, description: EntityDescription) -> None:
        """Initialize."""
        self.runtime = runtime
        self.entity_description = description
        self._attr_unique_id = f"{runtime.entry.entry_id}:{description.key}"
        self._attr_translation_key = description.translation_key or description.key
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, runtime.entry.entry_id)})
        self._last_written: Any = None

    async def async_added_to_hass(self) -> None:
        """Subscribe to runtime updates."""
        self.async_on_remove(async_dispatcher_connect(self.hass, self.runtime.signal, self._handle_update))
        if self.runtime.ais is not None and self.entity_description.key in AIS_KEYS:
            self.async_on_remove(
                async_dispatcher_connect(self.hass, self.runtime.ais.signal, self._handle_update)
            )
        self._update_from_runtime()

    def _update_from_runtime(self) -> None:
        """Refresh _attr_* values from the runtime (override)."""

    def _fingerprint(self) -> Any:
        return (
            getattr(self, "_attr_native_value", None),
            getattr(self, "_attr_is_on", None),
            getattr(self, "_attr_current_option", None),
            getattr(self, "_attr_available", True),
            repr(getattr(self, "_attr_extra_state_attributes", None)),
        )

    @callback
    def _handle_update(self) -> None:
        self._update_from_runtime()
        fingerprint = self._fingerprint()
        if fingerprint != self._last_written:
            self._last_written = fingerprint
            self.async_write_ha_state()
