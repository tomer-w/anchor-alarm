"""Shared fixtures."""

from __future__ import annotations

from collections.abc import Generator
from datetime import timedelta
from unittest.mock import patch

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import pytest

from custom_components.anchor_alarm import const as c

pytest_plugins = ["pytest_homeassistant_custom_component"]

TRACKER = "device_tracker.boat"
LAT, LON = 36.0, -5.0


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations: None) -> None:
    """Enable custom integrations in all tests."""


class FakeClock:
    """Controllable monotonic clock."""

    def __init__(self, freezer=None) -> None:
        """Initialize."""
        self.t = 1000.0
        self.freezer = freezer

    def __call__(self) -> float:
        """Now."""
        return self.t

    def tick(self, seconds: float) -> None:
        """Advance."""
        self.t += seconds
        if self.freezer is not None:
            self.freezer.tick(timedelta(seconds=seconds))


@pytest.fixture
def clock(freezer) -> Generator[FakeClock]:
    """Patch the runtime clock (and advance wall time with it)."""
    fake = FakeClock(freezer)
    with patch("custom_components.anchor_alarm.runtime._monotonic", fake):
        yield fake


def set_fix(hass: HomeAssistant, lat: float, lon: float, acc: float = 5.0) -> None:
    """Write a tracker state (forces a report even if unchanged)."""
    hass.states.async_set(
        TRACKER,
        "not_home",
        {"latitude": lat, "longitude": lon, "gps_accuracy": acc, "source_type": "gps"},
        force_update=True,
    )


@pytest.fixture(params=["victron_gx", "victron_mqtt"])
def victron_tracker(hass: HomeAssistant, request: pytest.FixtureRequest) -> tuple[str, dict]:
    """Register a Victron Location entity and model its HA state attributes."""
    platform = request.param
    entity = er.async_get(hass).async_get_or_create("device_tracker", platform, "gps_location")
    attrs = {
        "latitude": LAT,
        "longitude": LON,
        "gps_accuracy": 0,
        "source_type": "gps",
        "speed": 0.514444,
        "course": 90.0,
    }
    if platform == "victron_gx":
        attrs["altitude"] = None
    return entity.entity_id, attrs


async def setup_boat(hass: HomeAssistant, options: dict | None = None, data: dict | None = None):
    """Create and set up a boat entry."""
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    from custom_components.anchor_alarm.config_flow import AnchorAlarmConfigFlow

    await async_setup_component(hass, "http", {})
    set_fix(hass, LAT, LON)
    entry = MockConfigEntry(
        domain=c.DOMAIN,
        title="Test boat",
        version=AnchorAlarmConfigFlow.VERSION,
        minor_version=AnchorAlarmConfigFlow.MINOR_VERSION,
        data={c.CONF_BOAT_NAME: "Test boat", c.CONF_TRACKER: TRACKER, **(data or {})},
        options={**c.DEFAULTS, **(options or {})},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry
