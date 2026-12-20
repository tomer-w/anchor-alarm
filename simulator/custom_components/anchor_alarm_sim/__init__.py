"""Smart Anchor Alarm Simulator: fake GPS tracker and boat instruments for testing."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.typing import ConfigType
import voluptuous as vol

from .const import (
    CONF_BOUND_ENTRY,
    CONF_LATITUDE,
    CONF_LONGITUDE,
    DOMAIN,
    MAIN_DOMAIN,
    SENSOR_KEYS,
)
from .dashboard import async_register_frontend
from .geo import destination
from .scenarios import REQUIRES_BINDING, SCENARIOS, SPEEDS, Frame, ScenarioEngine

_LOGGER = logging.getLogger(__name__)
PLATFORMS = [
    Platform.BUTTON,
    Platform.DEVICE_TRACKER,
    Platform.NUMBER,
    Platform.SELECT,
    Platform.SENSOR,
    Platform.SWITCH,
]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type SimConfigEntry = ConfigEntry[SimRuntime]

DEFAULT_VALUES = {
    "depth": 5.0,
    "wind_speed": 12.0,
    "wind_dir": 90.0,
    "awa": 0.0,
    "sog": 0.0,
    "heading": 80.0,
    "variation": 10.0,
}


class SimRuntime:
    """State and scenario runner for one simulator entry."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize."""
        self.hass = hass
        self.entry = entry
        self.signal = f"{DOMAIN}_update_{entry.entry_id}"
        self.origin = (float(entry.data[CONF_LATITUDE]), float(entry.data[CONF_LONGITUDE]))
        self.latitude, self.longitude = self.origin
        self.accuracy = 5.0
        self.gps_off = False
        self.heading_off = False
        self.values: dict[str, float] = dict(DEFAULT_VALUES)
        self.scenario = SCENARIOS[0]
        self.speed = 1
        self.nudge_distance = 10.0
        self.status = "idle"
        self.phase: str | None = None
        self.error: str | None = None
        self.generation = 0
        self._task: asyncio.Task | None = None
        self._unsubs: list[Callable[[], None]] = []

    @property
    def running(self) -> bool:
        """True while a scenario runs."""
        return self._task is not None and not self._task.done()

    @property
    def tracker_entity_id(self) -> str | None:
        """Entity id of this simulator's tracker."""
        return er.async_get(self.hass).async_get_entity_id(
            "device_tracker", DOMAIN, f"{self.entry.entry_id}:tracker"
        )

    @callback
    def start_publishing(self) -> None:
        """Publish fixes/sensor reports every second while no scenario runs."""
        self._unsubs.append(
            async_track_time_interval(self.hass, self._tick, timedelta(seconds=1), name=f"{DOMAIN} publish")
        )

    async def _tick(self, _now: Any) -> None:
        if not self.running:
            self.publish()

    @callback
    def publish(self) -> None:
        """Ask entities to write their state (repeated unchanged fixes are reported too)."""
        async_dispatcher_send(self.hass, self.signal)

    async def async_unload(self) -> None:
        """Stop everything."""
        await self.async_stop()
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()

    # ------------------------------------------------------------------ manual control
    def _manual(self) -> None:
        if self.running:
            self.generation += 1
            if self._task:
                self._task.cancel()
            self._task = None
            self.status = "stopped"
            self.phase = None

    @callback
    def set_position(self, latitude: float, longitude: float) -> None:
        """Teleport the boat."""
        self._manual()
        self.latitude, self.longitude = latitude, longitude
        self.publish()

    @callback
    def move(self, bearing: float, meters: float) -> None:
        """Nudge the boat."""
        self._manual()
        self.latitude, self.longitude = destination(self.latitude, self.longitude, bearing, meters)
        self.publish()

    @callback
    def set_value(self, key: str, value: float | bool) -> None:
        """Set an instrument value."""
        self._manual()
        if key == "accuracy":
            self.accuracy = float(value)
        elif key == "gps_off":
            self.gps_off = bool(value)
        elif key == "heading_off":
            self.heading_off = bool(value)
        elif key == "nudge_distance":
            self.nudge_distance = float(value)
        elif key in SENSOR_KEYS:
            self.values[key] = float(value)
        else:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="unknown_key",
                translation_placeholders={"key": key},
            )
        self.publish()

    # ------------------------------------------------------------------ scenarios
    @callback
    def apply_frame(self, frame: Frame) -> None:
        """Apply one scenario frame to the simulated instruments."""
        s = frame.state
        self.gps_off = frame.latitude is None
        if frame.latitude is not None:
            self.latitude, self.longitude = frame.latitude, frame.longitude
        self.accuracy = s.accuracy
        self.heading_off = not s.heading_on
        self.values.update(
            depth=s.depth,
            wind_speed=s.wind_speed,
            wind_dir=s.wind_dir % 360,
            awa=s.awa,
            sog=s.sog,
            heading=s.heading_mag % 360,
            variation=s.variation,
        )
        self.phase = frame.phase
        if self.status != "action_failed":
            self.status = "real_time" if frame.realtime and self.speed > 1 else "running"

    def bound_target(self) -> str | None:
        """Entity of the test watch scenarios drive.

        The bound watch from the options, or, with nothing bound, the only loaded boat that
        uses this simulator's tracker.
        """
        tracker = self.tracker_entity_id
        bound = self.entry.options.get(CONF_BOUND_ENTRY)
        if bound:
            candidates = [self.hass.config_entries.async_get_entry(bound)]
        else:
            candidates = [
                e
                for e in self.hass.config_entries.async_entries(MAIN_DOMAIN)
                if e.data.get("tracker") == tracker
            ]
            if len(candidates) != 1:
                return None
        main = candidates[0]
        if main is None or main.domain != MAIN_DOMAIN or main.state is not ConfigEntryState.LOADED:
            return None
        if main.data.get("tracker") != tracker:
            return None
        return er.async_get(self.hass).async_get_entity_id(
            "sensor", MAIN_DOMAIN, f"{main.entry_id}:anchor_watch_state"
        )

    async def async_run_actions(self, actions: list[str]) -> None:
        """Execute scenario directives against the bound test watch only."""
        if not actions:
            return
        target = self.bound_target()
        if target is None:
            return
        for action in actions:
            state = self.hass.states.get(target)
            if action in ("drop", "marina") and state is not None and state.state not in ("idle",):
                await self.hass.services.async_call(
                    MAIN_DOMAIN, "lift", {"entity_id": target, "confirm": True}, blocking=True
                )
            service = {"drop": "drop_anchor", "set": "anchor_set", "marina": "marina_mode", "lift": "lift"}[
                action
            ]
            data: dict[str, Any] = {"entity_id": target}
            if action == "lift":
                data["confirm"] = True
            await self.hass.services.async_call(MAIN_DOMAIN, service, data, blocking=True)

    def check_can_run(self, scenario: str) -> None:
        """Validate scenario preconditions."""
        if scenario in REQUIRES_BINDING and self.bound_target() is None:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="binding_required")

    async def async_start(self, scenario: str | None = None, speed: int | None = None) -> None:
        """Start a scenario in the background."""
        scenario = scenario or self.scenario
        speed = int(speed or self.speed)
        if scenario not in SCENARIOS or speed not in SPEEDS:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="bad_scenario")
        self.check_can_run(scenario)
        await self.async_stop()
        self.scenario, self.speed = scenario, speed
        self.generation += 1
        engine = ScenarioEngine(scenario, self.origin, speed)
        self.status = "starting"
        self.error = None
        self._task = self.entry.async_create_background_task(
            self.hass, self._async_run(engine, self.generation), f"{DOMAIN} scenario {scenario}"
        )
        self.publish()

    async def _async_run(self, engine: ScenarioEngine, generation: int) -> None:
        try:
            for frame in engine.frames():
                if generation != self.generation:
                    return
                self.apply_frame(frame)
                self.publish()
                await asyncio.sleep(0)
                try:
                    await self.async_run_actions(frame.actions)
                except Exception as err:
                    _LOGGER.warning("Scenario action failed: %s", err)
                    self.status = "action_failed"
                    self.error = str(err)
                await asyncio.sleep(1)
            self.status = "finished"
        finally:
            if generation == self.generation:
                self._task = None
                self.phase = None
                self.gps_off = False
                self.heading_off = False
                self.publish()

    async def async_stop(self) -> None:
        """Stop a running scenario, leaving the final state for inspection."""
        task = self._task
        if task is None:
            return
        self.generation += 1
        self._task = None
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
        self.status = "stopped"
        self.phase = None
        self.gps_off = False
        self.heading_off = False
        self.publish()


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register services and frontend."""
    _register_services(hass)
    await async_register_frontend(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: SimConfigEntry) -> bool:
    """Set up a simulator."""
    dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, entry.entry_id)},
        name=entry.title,
        manufacturer="Smart Anchor Alarm",
        model="Simulator",
    )
    runtime = SimRuntime(hass, entry)
    entry.runtime_data = runtime
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    runtime.start_publishing()
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))
    return True


async def _async_update_listener(hass: HomeAssistant, entry: SimConfigEntry) -> None:
    """Options (binding) changed; nothing to reload."""
    entry.runtime_data.publish()


async def async_unload_entry(hass: HomeAssistant, entry: SimConfigEntry) -> bool:
    """Unload."""
    await entry.runtime_data.async_unload()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)


TARGET = {
    vol.Optional("device_id"): vol.Any(cv.string, [cv.string]),
    vol.Optional("entity_id"): vol.Any(cv.string, [cv.string]),
}


def _resolve(hass: HomeAssistant, call: ServiceCall) -> SimRuntime:
    ids: set[str] = set()
    devices = call.data.get("device_id") or []
    entities = call.data.get("entity_id") or []
    for device_id in [devices] if isinstance(devices, str) else devices:
        device = dr.async_get(hass).async_get(device_id)
        if device:
            ids.update(i for d, i in device.identifiers if d == DOMAIN)
    for entity_id in [entities] if isinstance(entities, str) else entities:
        ent = er.async_get(hass).async_get(entity_id)
        if ent and ent.platform == DOMAIN and ent.config_entry_id:
            ids.add(ent.config_entry_id)
    if not devices and not entities:
        loaded = [e for e in hass.config_entries.async_entries(DOMAIN) if e.state is ConfigEntryState.LOADED]
        if len(loaded) == 1:
            ids.add(loaded[0].entry_id)
    if len(ids) != 1:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_target")
    entry = hass.config_entries.async_get_entry(ids.pop())
    if entry is None or entry.state is not ConfigEntryState.LOADED:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_target")
    return entry.runtime_data


@callback
def _register_services(hass: HomeAssistant) -> None:
    async def set_position(call: ServiceCall) -> None:
        _resolve(hass, call).set_position(call.data["latitude"], call.data["longitude"])

    async def move(call: ServiceCall) -> None:
        _resolve(hass, call).move(call.data["bearing"], call.data["meters"])

    async def set_sensor(call: ServiceCall) -> None:
        _resolve(hass, call).set_value(call.data["key"], call.data["value"])

    async def run_scenario(call: ServiceCall) -> None:
        await _resolve(hass, call).async_start(call.data["scenario"], call.data.get("speed", 1))

    async def stop(call: ServiceCall) -> None:
        await _resolve(hass, call).async_stop()

    hass.services.async_register(
        DOMAIN,
        "sim_set_position",
        set_position,
        vol.Schema(
            {**TARGET, vol.Required("latitude"): cv.latitude, vol.Required("longitude"): cv.longitude}
        ),
    )
    hass.services.async_register(
        DOMAIN,
        "sim_move",
        move,
        vol.Schema(
            {**TARGET, vol.Required("bearing"): vol.Coerce(float), vol.Required("meters"): vol.Coerce(float)}
        ),
    )
    hass.services.async_register(
        DOMAIN,
        "sim_set_sensor",
        set_sensor,
        vol.Schema(
            {
                **TARGET,
                vol.Required("key"): vol.In([*SENSOR_KEYS, "accuracy", "gps_off", "heading_off"]),
                vol.Required("value"): vol.Any(vol.Coerce(float), cv.boolean),
            }
        ),
    )
    hass.services.async_register(
        DOMAIN,
        "sim_run_scenario",
        run_scenario,
        vol.Schema(
            {
                **TARGET,
                vol.Required("scenario"): vol.In(SCENARIOS),
                vol.Optional("speed", default=1): vol.All(vol.Coerce(int), vol.In(SPEEDS)),
            }
        ),
    )
    hass.services.async_register(DOMAIN, "sim_stop", stop, vol.Schema(TARGET))
