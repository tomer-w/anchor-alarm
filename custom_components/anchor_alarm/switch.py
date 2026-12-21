"""Switches for Smart Anchor Alarm."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import STATE_OFF, EntityCategory, Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .entity import AnchorEntity, available_keys
from .runtime import AnchorConfigEntry

AIS_NOTIFICATIONS = SwitchEntityDescription(key="ais_notifications", entity_category=EntityCategory.CONFIG)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AnchorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up switches."""
    runtime = entry.runtime_data
    keys = available_keys(hass, runtime, Platform.SWITCH, (AIS_NOTIFICATIONS.key,))
    if AIS_NOTIFICATIONS.key in keys:
        async_add_entities([AisNotificationsSwitch(runtime, AIS_NOTIFICATIONS)])


class AisNotificationsSwitch(AnchorEntity, RestoreEntity, SwitchEntity):
    """Mute AIS warning notifications; the sensors, event and map keep working."""

    async def async_added_to_hass(self) -> None:
        """Restore the last choice (default on)."""
        last = await self.async_get_last_state()
        if self.runtime.ais is not None:
            self.runtime.ais.notify_enabled = last is None or last.state != STATE_OFF
        await super().async_added_to_hass()

    def _update_from_runtime(self) -> None:
        self._attr_is_on = self.runtime.ais is not None and self.runtime.ais.notify_enabled

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Send AIS warning notifications."""
        self._set(True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Mute AIS warning notifications."""
        self._set(False)

    def _set(self, on: bool) -> None:
        if self.runtime.ais is not None:
            self.runtime.ais.notify_enabled = on
        self._handle_update()
