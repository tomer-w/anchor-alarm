"""Versioned persistence for sessions and position samples."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN

SESSION_VERSION = 1
SAMPLES_VERSION = 1
CHECKPOINT_DELAY = 60


class CorruptStore(Exception):
    """Stored data could not be understood."""


class _VersionedStore(Store[dict[str, Any]]):
    """Store that refuses unknown future versions instead of discarding data."""

    async def _async_migrate_func(
        self, old_major_version: int, old_minor_version: int, old_data: dict[str, Any]
    ) -> dict[str, Any]:
        raise CorruptStore(f"unsupported version {old_major_version}.{old_minor_version}")


def session_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Session store for one entry."""
    return _VersionedStore(hass, SESSION_VERSION, f"{DOMAIN}.session.{entry_id}")


def samples_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Position samples store for one entry."""
    return _VersionedStore(hass, SAMPLES_VERSION, f"{DOMAIN}.samples.{entry_id}")
