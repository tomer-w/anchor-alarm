"""Smart Anchor Alarm integration."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from . import dashboard, services, websocket
from .const import (
    CONF_AIS_ENABLED,
    CONF_CRITICAL_MARGIN,
    CONF_TRACKER,
    CONF_WARNING_MARGIN,
    DEFAULTS,
    DOMAIN,
    NAME,
    ais_enabled,
)
from .runtime import AnchorConfigEntry, BoatRuntime, input_entities
from .storage import samples_store, session_store

PLATFORMS = [
    Platform.BINARY_SENSOR,
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Set up domain-wide services, websocket commands and frontend assets."""
    services.async_setup_services(hass)
    websocket.async_setup(hass)
    await dashboard.async_register_frontend(hass)
    return True


def _signature(entry: AnchorConfigEntry) -> tuple:
    return (
        entry.data.get(CONF_TRACKER),
        tuple(sorted(input_entities(entry).items())),
        ais_enabled(entry.options),
    )


_LEGACY_MARGINS = ("swing_margin", "warning_distance", "safety_margin")
# Pre-release options that were dropped; stale values are removed on setup.
_REMOVED_OPTIONS = frozenset({"ais_own_mmsi"})


def _migrate_margins(source: Mapping[str, Any]) -> dict[str, Any]:
    """Map legacy margin keys onto warning/critical margins."""
    out = {k: v for k, v in source.items() if k not in _LEGACY_MARGINS}
    legacy = source.get("safety_margin", source.get("swing_margin"))
    if legacy is None:
        return out
    critical = float(legacy) if float(legacy) > 0 else DEFAULTS[CONF_CRITICAL_MARGIN]
    out.setdefault(CONF_CRITICAL_MARGIN, critical)
    out.setdefault(CONF_WARNING_MARGIN, min(DEFAULTS[CONF_WARNING_MARGIN], critical / 2))
    return out


async def async_migrate_entry(hass: HomeAssistant, entry: AnchorConfigEntry) -> bool:
    """Migrate older config entries."""
    if entry.version > 1:
        return False
    if entry.minor_version < 3:
        # 1.1 swing margin + warning distance, 1.2 single safety margin -> 1.3 warning/critical margins.
        ent_reg = er.async_get(hass)
        for key in _LEGACY_MARGINS:
            if old := ent_reg.async_get_entity_id(Platform.NUMBER, DOMAIN, f"{entry.entry_id}:{key}"):
                ent_reg.async_remove(old)
        hass.config_entries.async_update_entry(
            entry,
            data=_migrate_margins(entry.data),
            options=_migrate_margins(entry.options),
            minor_version=3,
        )
    if entry.minor_version < 4:
        # 1.4: AIS became on by default. Setup in 2026.12.4/.5 saved ais_enabled: False from the
        # old defaults, so turn it on once; a later explicit off is kept (no re-migration).
        hass.config_entries.async_update_entry(
            entry, options={**entry.options, CONF_AIS_ENABLED: True}, minor_version=4
        )
    return True


async def async_setup_entry(hass: HomeAssistant, entry: AnchorConfigEntry) -> bool:
    """Set up one boat."""
    if _REMOVED_OPTIONS & entry.options.keys():
        hass.config_entries.async_update_entry(
            entry, options={k: v for k, v in entry.options.items() if k not in _REMOVED_OPTIONS}
        )
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer=NAME,
        model="Anchor watch",
        sw_version=str((await async_get_integration(hass, DOMAIN)).version),
    )
    runtime = BoatRuntime(hass, entry)
    entry.runtime_data = runtime
    await runtime.async_setup()
    runtime.signature = _signature(entry)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: AnchorConfigEntry) -> None:
    """Apply option changes live; reload only when inputs change."""
    runtime = entry.runtime_data
    if getattr(runtime, "signature", None) != _signature(entry):
        await hass.config_entries.async_reload(entry.entry_id)
        return
    runtime.apply_settings()


async def async_unload_entry(hass: HomeAssistant, entry: AnchorConfigEntry) -> bool:
    """Unload a boat."""
    unloaded = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    if unloaded:
        await entry.runtime_data.async_unload()
    return unloaded


async def async_remove_entry(hass: HomeAssistant, entry: AnchorConfigEntry) -> None:
    """Delete stored session and samples."""
    await session_store(hass, entry.entry_id).async_remove()
    await samples_store(hass, entry.entry_id).async_remove()
