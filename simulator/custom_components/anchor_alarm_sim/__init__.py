"""Smart Anchor Alarm Simulator: fake GPS tracker and boat instruments for testing."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
import logging
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STOP, Platform
from homeassistant.core import Event, HomeAssistant, ServiceCall, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import (
    config_validation as cv,
    device_registry as dr,
    entity_registry as er,
)
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import Store
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util
import voluptuous as vol

from custom_components.anchor_alarm import magvar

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
from .scenarios import (
    AIS_OWN_INDEX,
    REQUIRES_BINDING,
    SCENARIOS,
    SPEEDS,
    AisSim,
    Frame,
    ScenarioEngine,
    scenario_origin,
    showcase_history,
)

_LOGGER = logging.getLogger(__name__)
AIS_MMSI_BASE = 999_000_000  # no valid country code: never a real vessel
AIS_OWN_MMSI = str(AIS_MMSI_BASE + AIS_OWN_INDEX)
KNOT_MS = 1852.0 / 3600.0
AIS_MOVING_KN = 0.5
AIS_MOVING_INTERVAL_S = 10.0  # ha-nmea2000 writes at most every 10 s
AIS_ANCHORED_INTERVAL_S = 60.0
STATE_VERSION = 1
SAVE_EVERY_FRAMES = 30  # while a scenario runs; a clean shutdown saves the exact frame


@dataclass
class AisPublished:
    """What a synthetic AIS tracker currently publishes (positions only change on a report)."""

    sim: AisSim
    latitude: float | None = None
    longitude: float | None = None
    last_seen: datetime | None = None
    available: bool = True
    version: int = 0


@dataclass(frozen=True)
class _HistoryReport:
    """One past AIS report for the showcase warm-up (the fields the watch's history reads)."""

    entity_id: str | None
    mmsi: str
    name: str
    length: float
    lat: float
    lon: float
    last_seen: float
    heading: float | None
    sog: float


def _offset(lat: float, lon: float, north: float, east: float) -> tuple[float, float]:
    """A point ``north`` / ``east`` metres from (lat, lon); negative values go south / west."""
    lat, lon = destination(lat, lon, 0.0 if north >= 0 else 180.0, abs(north))
    return destination(lat, lon, 90.0 if east >= 0 else 270.0, abs(east))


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
    "heading": 90.0,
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
        # Origin of the running (or last) scenario; AIS scenarios use a fixed anchorage.
        self.scenario_origin = self.origin
        self.accuracy = 5.0
        self.gps_off = False
        self.heading_off = False
        self.values: dict[str, float] = dict(DEFAULT_VALUES)
        # Set at setup; the heading sensor publishes true heading minus the WMM variation.
        self.variation: magvar.VariationCache | None = None
        self.scenario = SCENARIOS[0]
        self.speed = 1
        self.nudge_distance = 10.0
        self.status = "idle"
        self.phase: str | None = None
        self.error: str | None = None
        self.generation = 0
        self._task: asyncio.Task | None = None
        self._unsubs: list[Callable[[], None]] = []
        self.ais: dict[int, AisPublished] = {}
        # Set by the device_tracker platform: adds AIS trackers as scenarios create them.
        self.add_ais_trackers: Callable[[list[int]], None] | None = None
        # Last applied frame of the running scenario (None when idle), so a restart resumes it.
        self.resume_frame: int | None = None
        self._store: Store[dict[str, Any]] = Store(hass, STATE_VERSION, f"{DOMAIN}.state.{entry.entry_id}")

    # ------------------------------------------------------------------ persistence
    def _state_data(self) -> dict[str, Any]:
        return {
            "latitude": self.latitude,
            "longitude": self.longitude,
            "accuracy": self.accuracy,
            "values": dict(self.values),
            "nudge_distance": self.nudge_distance,
            "scenario": self.scenario,
            "speed": self.speed,
            "scenario_origin": list(self.scenario_origin),
            "resume_frame": self.resume_frame,
        }

    @callback
    def save(self, delay: float = 1.0) -> None:
        """Persist the simulator state soon (flushed at shutdown if still pending)."""
        self._store.async_delay_save(self._state_data, delay)

    @callback
    def _forget_scenario(self) -> None:
        # HA cancels background tasks while stopping: keep the frame so the restart resumes.
        if not self.hass.is_stopping:
            self.resume_frame = None
            self.save()

    async def async_restore(self) -> dict[str, Any] | None:
        """Load the last simulated position and instruments; return what was saved."""
        try:
            data = await self._store.async_load()
        except Exception as err:
            _LOGGER.warning("Ignoring unreadable simulator state: %s", err)
            return None
        if not isinstance(data, dict):
            return None
        try:
            self.latitude, self.longitude = float(data["latitude"]), float(data["longitude"])
            self.accuracy = float(data.get("accuracy", self.accuracy))
            self.nudge_distance = float(data.get("nudge_distance", self.nudge_distance))
            for key, value in (data.get("values") or {}).items():
                if key in self.values:
                    self.values[key] = float(value)
            if data.get("scenario") in SCENARIOS:
                self.scenario = data["scenario"]
            if data.get("speed") in SPEEDS:
                self.speed = int(data["speed"])
            if origin := data.get("scenario_origin"):
                self.scenario_origin = (float(origin[0]), float(origin[1]))
        except (KeyError, TypeError, ValueError) as err:
            _LOGGER.warning("Ignoring invalid simulator state: %s", err)
            self.latitude, self.longitude = self.origin
            return None
        return data

    async def async_resume(self, frame: int) -> None:
        """Continue the saved scenario after ``frame`` (its setup actions are not replayed)."""
        try:
            await self.async_start(self.scenario, self.speed, resume_after=frame)
        except ServiceValidationError as err:
            _LOGGER.warning("Could not resume scenario %s: %s", self.scenario, err)
            self.resume_frame = None
            self.save()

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
        """Stop everything, keeping a running scenario to resume when set up again."""
        frame = self.resume_frame
        await self.async_stop()
        self.resume_frame = frame
        await self._store.async_save(self._state_data())
        self.clear_ais()
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()

    # ------------------------------------------------------------------ synthetic AIS targets
    def ais_entity_id(self, index: int) -> str | None:
        """Entity id of a synthetic AIS tracker."""
        return er.async_get(self.hass).async_get_entity_id(
            "device_tracker", DOMAIN, f"{self.entry.entry_id}:ais_{AIS_MMSI_BASE + index}"
        )

    @callback
    def apply_ais(self, sims: tuple[AisSim, ...]) -> None:
        """Update synthetic AIS targets; create and remove their trackers as needed."""
        now = dt_util.utcnow()
        current = {s.index for s in sims}
        for sim in sims:
            pub = self.ais.get(sim.index)
            new = pub is None
            if pub is None:
                pub = self.ais[sim.index] = AisPublished(sim)
            if sim.own:
                lat, lon = self.latitude, self.longitude
            else:
                lat, lon = destination(self.scenario_origin[0], self.scenario_origin[1], 0.0, sim.north)
                lat, lon = destination(lat, lon, 90.0, sim.east)
            interval = AIS_MOVING_INTERVAL_S if sim.sog >= AIS_MOVING_KN else AIS_ANCHORED_INTERVAL_S
            due = pub.last_seen is None or (now - pub.last_seen).total_seconds() >= interval
            if sim.available and sim.report and due:
                pub.sim, pub.latitude, pub.longitude, pub.last_seen = sim, lat, lon, now
                pub.version += 1
            if sim.available != pub.available:
                pub.available = sim.available
                if not sim.available:
                    pub.latitude = pub.longitude = None
                pub.version += 1
            if new and self.add_ais_trackers is not None:
                self.add_ais_trackers([sim.index])
        for index in [i for i in self.ais if i not in current]:
            self._remove_ais(index)

    def _remove_ais(self, index: int) -> None:
        self.ais.pop(index, None)
        if entity_id := self.ais_entity_id(index):
            er.async_get(self.hass).async_remove(entity_id)

    @callback
    def clear_ais(self) -> None:
        """Remove every synthetic AIS tracker (scenario ended)."""
        for index in list(self.ais):
            self._remove_ais(index)

    # ------------------------------------------------------------------ manual control
    def _manual(self) -> None:
        if self.running:
            self.generation += 1
            if self._task:
                self._task.cancel()
            self._task = None
            self.status = "stopped"
            self.phase = None
            self.clear_ais()
        self.resume_frame = None
        self.save()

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

    def magnetic_heading(self) -> float | None:
        """The simulated true heading converted to magnetic, or None without a variation."""
        if self.variation is None:
            return None
        variation = self.variation(self.latitude, self.longitude, dt_util.utcnow())
        if variation is None:
            return None
        return (self.values["heading"] - variation) % 360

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
            heading=s.heading % 360,
        )
        self.phase = frame.phase
        self.apply_ais(s.ais)
        if self.status != "action_failed":
            self.status = "real_time" if frame.realtime and self.speed > 1 else "running"

    def bound_target(self) -> str | None:
        """Entity of the test watch scenarios drive.

        The bound watch from the options, or, with nothing bound, the only loaded boat that
        uses this simulator's tracker.
        """
        main = self.bound_entry()
        if main is None:
            return None
        return er.async_get(self.hass).async_get_entity_id(
            "sensor", MAIN_DOMAIN, f"{main.entry_id}:anchor_watch_state"
        )

    def bound_entry(self) -> ConfigEntry | None:
        """Loaded Anchor Alarm entry of the test watch, if any (see ``bound_target``)."""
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
        return main

    async def async_run_actions(self, actions: list[str]) -> None:
        """Execute scenario directives against the bound test watch only."""
        if not actions:
            return
        target = self.bound_target()
        if target is None:
            return
        for action in actions:
            if action == "warm_up":
                self.warm_up_history()
                continue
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

    @callback
    def warm_up_history(self) -> int:
        """Give the bound watch the previous hours of the showcase as history; returns rows added.

        Test tooling only: AIS history is in memory and fills at one report per boat per minute,
        so a fresh demo would need hours to show a meaningful track or heatmap. This replays the
        same deterministic showcase model, at the same one-minute cadence, through the watch's own
        history buffers with past timestamps, as if the anchorage had been watched overnight.
        Nothing is persisted beyond what the watch itself saves, and live reports carry on after.
        """
        main = self.bound_entry()
        runtime = getattr(main, "runtime_data", None) if main is not None else None
        ais = getattr(runtime, "ais", None)
        if runtime is None or ais is None or not runtime.engine.armed:
            return 0
        from .device_tracker import ais_name

        session_id = runtime.snapshot.session_id
        now = dt_util.utcnow().timestamp()
        lat0, lon0 = self.scenario_origin
        history = showcase_history()
        samples = runtime.samples
        samples.reset(session_id)
        ais.history.reset(session_id)
        added = 0
        for t, own, boats in history:
            ts = now + t
            lat, lon = destination(lat0, lon0, own["bearing"] % 360, own["distance"])
            lat, lon = _offset(lat, lon, *own.get("noise", (0.0, 0.0)))
            added += samples.add(ts, lat, lon, 5.0)
            nearest = {str(AIS_MMSI_BASE + b.index) for b in boats}
            for boat in boats:
                blat, blon = _offset(lat0, lon0, boat.north, boat.east)
                report = _HistoryReport(
                    entity_id=self.ais_entity_id(boat.index),
                    mmsi=str(AIS_MMSI_BASE + boat.index),
                    name=ais_name(boat.index),
                    length=boat.length,
                    lat=blat,
                    lon=blon,
                    last_seen=ts,
                    heading=boat.heading,
                    sog=boat.sog,
                )
                added += ais.history.record(report, nearest, len(boats))
        ais.tick()
        _LOGGER.debug("Showcase history warm-up: %d rows", added)
        return added

    async def async_start(
        self, scenario: str | None = None, speed: int | None = None, *, resume_after: int = -1
    ) -> None:
        """Start a scenario in the background (or resume one after its frame ``resume_after``)."""
        scenario = scenario or self.scenario
        speed = int(speed or self.speed)
        if scenario not in SCENARIOS or speed not in SPEEDS:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="bad_scenario")
        if resume_after < 0:
            self.check_can_run(scenario)
        await self.async_stop()
        self.scenario, self.speed = scenario, speed
        self.generation += 1
        engine = ScenarioEngine(scenario, scenario_origin(scenario, self.origin), speed)
        self.scenario_origin = engine.origin
        self.status = "starting"
        self.error = None
        self.resume_frame = resume_after
        self.save()
        self._task = self.entry.async_create_background_task(
            self.hass,
            self._async_run(engine, self.generation, resume_after),
            f"{DOMAIN} scenario {scenario}",
        )
        self.publish()

    async def _async_run(self, engine: ScenarioEngine, generation: int, resume_after: int = -1) -> None:
        warm_up = False
        try:
            for frame in engine.frames():
                if generation != self.generation:
                    return
                index = int(frame.wall)
                if index <= resume_after:
                    # Fast-forward: the watch restored itself, so skipped drop/set actions stay
                    # skipped; a showcase warm-up is redone once (AIS history is in memory only).
                    warm_up = warm_up or "warm_up" in frame.actions
                    if index % 2000 == 0:
                        await asyncio.sleep(0)
                    continue
                self.apply_frame(frame)
                self.resume_frame = index
                if index % SAVE_EVERY_FRAMES == 0:
                    self.save()
                self.publish()
                await asyncio.sleep(0)
                actions = [*frame.actions, "warm_up"] if warm_up else frame.actions
                warm_up = False
                try:
                    await self.async_run_actions(actions)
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
                self.clear_ais()
                self._forget_scenario()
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
        self.clear_ais()
        self._forget_scenario()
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
    runtime.variation = magvar.VariationCache.for_model(await magvar.async_get_model(hass))
    entry.runtime_data = runtime
    saved = await runtime.async_restore()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    runtime.start_publishing()
    entry.async_on_unload(entry.add_update_listener(_async_update_listener))

    @callback
    def _on_stop(_event: Event) -> None:
        runtime.save(0)  # pending, so the final write stores the exact frame

    entry.async_on_unload(hass.bus.async_listen_once(EVENT_HOMEASSISTANT_STOP, _on_stop))
    if saved is not None and isinstance(frame := saved.get("resume_frame"), int):
        # Resume once Home Assistant has started, so the bound watch is loaded (and restored).
        @callback
        def _resume(_hass: HomeAssistant) -> None:
            entry.async_create_background_task(
                hass, runtime.async_resume(frame), f"{DOMAIN} resume {runtime.scenario}"
            )

        entry.async_on_unload(async_at_started(hass, _resume))
    return True


async def async_remove_entry(hass: HomeAssistant, entry: SimConfigEntry) -> None:
    """Forget the saved simulator state."""
    await Store(hass, STATE_VERSION, f"{DOMAIN}.state.{entry.entry_id}").async_remove()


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
