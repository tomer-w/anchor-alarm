"""Serve the dashboard strategy and zone map card (no dashboard CRUD)."""

from __future__ import annotations

import logging
from pathlib import Path

from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant
from homeassistant.loader import async_get_integration

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)
STATIC_URL = f"/{DOMAIN}_static"
FRONTEND_DIR = Path(__file__).parent / "frontend"
DATA_REGISTERED = f"{DOMAIN}_frontend_registered"


def is_registered(hass: HomeAssistant) -> bool:
    """True when assets were registered."""
    return bool(hass.data.get(DATA_REGISTERED))


async def async_register_frontend(hass: HomeAssistant) -> None:
    """Register static assets and the module URL; failures never block the watch."""
    if is_registered(hass):
        return
    try:
        if hass.http is not None:
            await hass.http.async_register_static_paths(
                [StaticPathConfig(STATIC_URL, str(FRONTEND_DIR), cache_headers=True)]
            )
        if "frontend" in hass.config.components:
            from homeassistant.components.frontend import add_extra_js_url

            # The manifest version busts the long-lived cache; nested modules inherit ?v=.
            version = (await async_get_integration(hass, DOMAIN)).version
            add_extra_js_url(hass, f"{STATIC_URL}/anchor-alarm.js?v={version}")
    except Exception as err:
        _LOGGER.warning("Anchor Watch dashboard assets could not be registered (%s)", type(err).__name__)
        return
    hass.data[DATA_REGISTERED] = True
