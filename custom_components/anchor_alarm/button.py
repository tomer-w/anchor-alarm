"""Buttons for Smart Anchor Alarm."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .entity import AnchorEntity, available_keys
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
    AnchorButtonDescription(key="snooze_alarm", press_fn=lambda rt, _ctx: rt.async_snooze()),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AnchorConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up buttons."""
    runtime = entry.runtime_data
    keys = available_keys(hass, runtime, Platform.BUTTON, (d.key for d in BUTTONS))
    async_add_entities(AnchorButton(runtime, d) for d in BUTTONS if d.key in keys)


class AnchorButton(AnchorEntity, ButtonEntity):
    """Action button."""

    entity_description: AnchorButtonDescription

    def _update_from_runtime(self) -> None:
        if self.entity_description.key == "lift_anchor":
            self._attr_extra_state_attributes = {"confirm_pending": self.runtime.snapshot.lift_armed}
        elif self.entity_description.key == "snooze_alarm":
            until = self.runtime.snoozed_until
            self._attr_extra_state_attributes = {"snoozed_until": until.isoformat() if until else None}

    async def async_press(self) -> None:
        """Handle press."""
        await self.entity_description.press_fn(self.runtime, self._context)
