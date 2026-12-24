"""Smart Anchor Alarm integration."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, device_registry as dr
from homeassistant.helpers.typing import ConfigType
from homeassistant.loader import async_get_integration

from . import dashboard, services, websocket
from .const import CONF_TRACKER, DOMAIN, NAME, ais_enabled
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


async def async_setup_entry(hass: HomeAssistant, entry: AnchorConfigEntry) -> bool:
    """Set up one boat."""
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
