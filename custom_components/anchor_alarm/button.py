"""Buttons for Smart Anchor Alarm."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import AnchorEntity
from .runtime import AnchorConfigEntry, BoatRuntime


@dataclass(frozen=True, kw_only=True)
class AnchorButtonDescription(ButtonEntityDescription):
    """Button description."""

    press_fn: Callable[[BoatRuntime, Any], Awaitable[Any]]


BUTTONS: tuple[AnchorButtonDescription, ...] = (
    AnchorButtonDescription(key="drop_anchor", press_fn=lambda rt, ctx: rt.async_drop(context=ctx)),
    AnchorButtonDescription(key="anchor_set", press_fn=lambda rt, ctx: rt.async_anchor_set(ctx)),
    AnchorButtonDescription(key="lift_anchor", press_fn=lambda rt, ctx: rt.async_lift_press(ctx)),
    AnchorButtonDescription(key="marina_mode", press_fn=lambda rt, ctx: rt.async_marina(ctx)),
    AnchorButtonDescription(key="rebaseline_wind", press_fn=lambda rt, ctx: rt.async_rebaseline(ctx)),
    AnchorButtonDescription(
        key="reset_sector_bearing", press_fn=lambda rt, ctx: rt.async_set_fixed_bearing(None)
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AnchorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up buttons."""
    runtime = entry.runtime_data
    async_add_entities(AnchorButton(runtime, d) for d in BUTTONS)


class AnchorButton(AnchorEntity, ButtonEntity):
    """Action button."""

    entity_description: AnchorButtonDescription

    def _update_from_runtime(self) -> None:
        if self.entity_description.key == "lift_anchor":
            self._attr_extra_state_attributes = {"confirm_pending": self.runtime.snapshot.lift_armed}

    async def async_press(self) -> None:
        """Handle press."""
        await self.entity_description.press_fn(self.runtime, self._context)
