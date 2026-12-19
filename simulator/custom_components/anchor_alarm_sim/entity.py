"""Base entity for the simulator."""

from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import Entity

from . import SimRuntime
from .const import DOMAIN


class SimEntity(Entity):
    """Simulator entity; writes on every publish so unchanged values are re-reported."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, runtime: SimRuntime, key: str) -> None:
        """Initialize."""
        self.runtime = runtime
        self._attr_translation_key = key
        self._attr_unique_id = f"{runtime.entry.entry_id}:{key}"
        self._attr_device_info = DeviceInfo(identifiers={(DOMAIN, runtime.entry.entry_id)})

    async def async_added_to_hass(self) -> None:
        """Subscribe."""
        self.async_on_remove(async_dispatcher_connect(self.hass, self.runtime.signal, self._publish))

    def should_write(self) -> bool:
        """Override to skip a write (e.g. GPS off)."""
        return True

    @callback
    def _publish(self) -> None:
        if self.should_write():
            self.async_write_ha_state()
