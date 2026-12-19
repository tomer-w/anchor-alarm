"""Serve the simulator dashboard strategy."""

from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
STATIC_URL = f"/{DOMAIN}_static"


async def async_register_frontend(hass: HomeAssistant) -> None:
    """Register static assets; never fail setup on presentation errors."""
    key = f"{DOMAIN}_frontend"
    if hass.data.get(key):
        return
    try:
        if hass.http is not None:
            await hass.http.async_register_static_paths(
                [StaticPathConfig(STATIC_URL, str(Path(__file__).parent / "frontend"), cache_headers=True)]
            )
        if "frontend" in hass.config.components:
            from homeassistant.components.frontend import add_extra_js_url

            version = (await async_get_integration(hass, DOMAIN)).version
            add_extra_js_url(hass, f"{STATIC_URL}/anchor-alarm-sim.js?v={version}")
    except Exception:
        _LOGGER.warning("Simulator dashboard assets could not be registered", exc_info=True)
        return
    hass.data[key] = True
