"""Diagnostics for Smart Anchor Alarm."""

from __future__ import annotations

from dataclasses import asdict
import re
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import const as c, dashboard
from .runtime import AnchorConfigEntry
from .storage import SAMPLES_VERSION, SESSION_VERSION

# Entity IDs and notify service names can contain boat or person names.
_ENTITY_ID = re.compile(r"\b([a-z_]+)\.[a-z0-9_]+\b")

TO_REDACT = {
    *c.INPUT_KEYS,
    "latitude",
    "longitude",
    "drop_lat",
    "drop_lon",
    "anchor_lat",
    "anchor_lon",
    "bow_lat",
    "bow_lon",
    "bearing_to_anchor",
    "set_bearing",
    "fixed_bearing",
    "sector_axis",
    "axis",
    "name",
    "tracker",
    "notify_targets",
    "session_id",
}


def _scrub(text: str | None) -> str | None:
    """Replace entity IDs and service names in free text."""
    if text is None:
        return None
    return _ENTITY_ID.sub(lambda m: f"{m.group(1)}.**REDACTED**", text)


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: AnchorConfigEntry) -> dict[str, Any]:
    """Return redacted diagnostics."""
    runtime = entry.runtime_data
    snap = asdict(runtime.snapshot)
    engine = runtime.engine
    now = runtime.now()
    return async_redact_data(
        {
            "entry": {"data": dict(entry.data), "options": dict(entry.options)},
            "settings": asdict(engine.settings),
            "session": engine.session.as_dict(),
            "snapshot": snap,
            "inputs": {
                key: {"age": round(now - reading.mono, 1)} for key, reading in engine.readings.items()
            },
            "unavailable_inputs": sorted(runtime.unavailable_inputs),
            "unitless_inputs": sorted(runtime.unitless_inputs),
            "notifications": {
                "targets": len(runtime.notifier.targets),
                "failed": len(runtime.notifier.failed),
                "missing": len(runtime.notifier.missing),
                "last_error": _scrub(runtime.notifier.last_error),
            },
            "samples": {
                "count": len(runtime.samples.samples),
                "fault": _scrub(runtime.samples_fault),
            },
            "store_fault": _scrub(runtime.store_fault),
            "storage_versions": {"session": SESSION_VERSION, "samples": SAMPLES_VERSION},
            "frontend_registered": dashboard.is_registered(hass),
        },
        TO_REDACT,
    )
