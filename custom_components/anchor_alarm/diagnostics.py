"""Diagnostics for Smart Anchor Alarm."""

from __future__ import annotations

from dataclasses import asdict
from typing import Any

from homeassistant.components.diagnostics import async_redact_data
from homeassistant.core import HomeAssistant

from . import dashboard
from .runtime import AnchorConfigEntry
from .storage import SAMPLES_VERSION, SESSION_VERSION

TO_REDACT = {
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
            "notifications": {
                "targets": len(runtime.notifier.targets),
                "failed": len(runtime.notifier.failed),
                "last_error": runtime.notifier.last_error,
            },
            "samples": {
                "count": len(runtime.samples.samples),
                "fault": runtime.samples_fault,
            },
            "store_fault": runtime.store_fault,
            "storage_versions": {"session": SESSION_VERSION, "samples": SAMPLES_VERSION},
            "frontend_registered": dashboard.is_registered(hass),
        },
        TO_REDACT,
    )
