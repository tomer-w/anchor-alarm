"""Select entities for Smart Anchor Alarm."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.select import SelectEntity, SelectEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import const as c
from .entity import AnchorEntity
from .runtime import AnchorConfigEntry, BoatRuntime


@dataclass(frozen=True, kw_only=True)
class AnchorSelectDescription(SelectEntityDescription):
    """Select description."""

    option_key: str
    current_fn: Callable[[BoatRuntime], str]


SELECTS: tuple[AnchorSelectDescription, ...] = (
    AnchorSelectDescription(
        key="zone_shape",
        options=c.SHAPES,
        option_key=c.CONF_ZONE_SHAPE,
        current_fn=lambda rt: rt.engine.settings.zone_shape,
    ),
    AnchorSelectDescription(
        key="sector_direction_mode",
        options=c.DIRECTION_MODES,
        option_key=c.CONF_DIRECTION_MODE,
        current_fn=lambda rt: rt.engine.settings.requested_direction_mode,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AnchorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up selects."""
    runtime = entry.runtime_data
    async_add_entities(AnchorSelect(runtime, d) for d in SELECTS)


class AnchorSelect(AnchorEntity, SelectEntity):
    """Persistent zone preference."""

    entity_description: AnchorSelectDescription

    def _update_from_runtime(self) -> None:
        snap = self.runtime.snapshot
        self._attr_current_option = self.entity_description.current_fn(self.runtime)
        if self.entity_description.key == "zone_shape":
            effective = snap.effective_shape
        else:
            effective = snap.effective_direction_mode
        self._attr_extra_state_attributes = {
            "effective": effective,
            "fallback_reason": snap.fallback_reason,
        }

    async def async_select_option(self, option: str) -> None:
        """Change the option."""
        self.runtime.async_set_option(self.entity_description.option_key, option)
