"""Simulator acceptance: drive the real sim entities with the scenario engine and a virtual clock."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.anchor_alarm import const as c
from custom_components.anchor_alarm.geometry import haversine
from custom_components.anchor_alarm_sim.const import CONF_BOUND_ENTRY, DOMAIN as SIM
from custom_components.anchor_alarm_sim.scenarios import (
    AIS_ANCHORAGE_ORIGIN,
    AIS_SHOWCASE_ORIGIN,
    ScenarioEngine,
    scenario_origin,
)

from ..conftest import FakeClock

ORIGIN = (36.0, -5.0)


def _eid(hass: HomeAssistant, platform: str, domain: str, uid: str) -> str:
    entity_id = er.async_get(hass).async_get_entity_id(platform, domain, uid)
    assert entity_id, uid
    return entity_id


async def _setup(hass: HomeAssistant, options: dict | None = None):
    await async_setup_component(hass, "http", {})
    sim_entry = MockConfigEntry(domain=SIM, title="Sim", data={"latitude": ORIGIN[0], "longitude": ORIGIN[1]})
    sim_entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(sim_entry.entry_id)
    await hass.async_block_till_done()
    sim = sim_entry.runtime_data
    for unsub in sim._unsubs:  # the test drives publishing itself
        unsub()
    sim._unsubs.clear()
    sid = sim_entry.entry_id

    def sensor(key: str) -> str:
        return _eid(hass, "sensor", SIM, f"{sid}:{key}")

    main = MockConfigEntry(
        domain=c.DOMAIN,
        title="Test boat",
        data={c.CONF_BOAT_NAME: "Test boat", c.CONF_TRACKER: sim.tracker_entity_id},
        options={
            **c.DEFAULTS,
            c.CONF_DEPTH: sensor("depth"),
            c.CONF_WIND_SPEED: sensor("wind_speed"),
            c.CONF_WIND_DIR: sensor("wind_dir"),
            c.CONF_AWA: sensor("awa"),
            c.CONF_SOG: sensor("sog"),
            c.CONF_DIRECTION_MODE: c.DIRECTION_FOLLOW_WIND,
            **(options or {}),
        },
    )
    main.add_to_hass(hass)
    assert await hass.config_entries.async_setup(main.entry_id)
    await hass.async_block_till_done()
    hass.config_entries.async_update_entry(sim_entry, options={CONF_BOUND_ENTRY: main.entry_id})
    await hass.async_block_till_done()
    assert sim.bound_target()
    return sim, main.runtime_data


async def _run(hass: HomeAssistant, clock: FakeClock, sim, boat, scenario: str, speed: int = 1):
    history = []
    sim.scenario_origin = scenario_origin(scenario, ORIGIN)
    for frame in ScenarioEngine(scenario, sim.scenario_origin, speed).frames():
        clock.tick(1)
        sim.apply_frame(frame)
        sim.publish()
        await hass.async_block_till_done()
        await sim.async_run_actions(frame.actions)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        snap = boat.snapshot
        history.append((frame.phase, snap.level, list(snap.reasons), snap))
    return history


def _levels(history, phase_prefix: str | None = None) -> set[str]:
    return {lvl for phase, lvl, _r, _s in history if phase_prefix is None or phase.startswith(phase_prefix)}


@pytest.mark.parametrize("speed", [1, 60])
async def test_calm_swing_no_critical(hass: HomeAssistant, clock: FakeClock, speed: int) -> None:
    sim, boat = await _setup(hass)
    history = await _run(hass, clock, sim, boat, "calm_swing", speed)
    assert boat.snapshot.mode == c.MODE_ANCHORED
    assert c.LEVEL_CRITICAL not in _levels(history)


@pytest.mark.parametrize("speed", [1, 60])
async def test_slow_drag_warning_then_critical(hass: HomeAssistant, clock: FakeClock, speed: int) -> None:
    sim, boat = await _setup(hass)
    history = await _run(hass, clock, sim, boat, "slow_drag", speed)
    levels = [lvl for _p, lvl, _r, _s in history]
    assert c.LEVEL_WARNING in levels
    assert levels[-1] == c.LEVEL_CRITICAL
    assert levels.index(c.LEVEL_WARNING) < levels.index(c.LEVEL_CRITICAL)


@pytest.mark.parametrize("speed", [1, 10])
async def test_slow_drag_sector_critical_at_arc(hass: HomeAssistant, clock: FakeClock, speed: int) -> None:
    sim, boat = await _setup(hass, {c.CONF_ZONE_SHAPE: c.SHAPE_WIND_SHAPED})
    history = await _run(hass, clock, sim, boat, "slow_drag", speed)
    crit = [s for _p, lvl, _r, s in history if lvl == c.LEVEL_CRITICAL]
    assert crit and crit[0].effective_shape == c.SHAPE_WIND_SHAPED
    assert crit[0].distance > crit[0].radius


async def test_sector_after_wind_shift_no_false_critical(hass: HomeAssistant, clock: FakeClock) -> None:
    """Live test: wind_shift_swing then slow_drag raised critical 1 s after Anchor Set."""
    sim, boat = await _setup(hass, {c.CONF_ZONE_SHAPE: c.SHAPE_WIND_SHAPED})
    await _run(hass, clock, sim, boat, "wind_shift_swing", 1)
    history = await _run(hass, clock, sim, boat, "slow_drag", 1)
    crit = [s for _p, lvl, _r, s in history if lvl == c.LEVEL_CRITICAL]
    assert crit and crit[0].distance > crit[0].radius


async def test_fast_drag_sector_no_critical_while_upwind(hass: HomeAssistant, clock: FakeClock) -> None:
    sim, boat = await _setup(hass, {c.CONF_ZONE_SHAPE: c.SHAPE_WIND_SHAPED})
    history = await _run(hass, clock, sim, boat, "fast_drag", 1)
    upwind = [lvl for p, lvl, _r, _s in history if p in ("set", "swing_upwind")]
    assert c.LEVEL_CRITICAL not in upwind


async def test_fast_drag_combined_before_boundary(hass: HomeAssistant, clock: FakeClock) -> None:
    sim, boat = await _setup(hass)
    history = await _run(hass, clock, sim, boat, "fast_drag", 1)
    reasons = [r for _p, _l, r, _s in history]
    first_combined = next(i for i, r in enumerate(reasons) if c.REASON_COMBINED in r)
    first_position = next((i for i, r in enumerate(reasons) if c.REASON_POSITION_CRITICAL in r), len(reasons))
    assert first_combined < first_position
    assert history[first_combined][1] == c.LEVEL_CRITICAL


@pytest.mark.parametrize("speed", [1, 60])
async def test_gps_dropout(hass: HomeAssistant, clock: FakeClock, speed: int) -> None:
    sim, boat = await _setup(hass)
    history = await _run(hass, clock, sim, boat, "gps_dropout", speed)
    dropout = [lvl for p, lvl, _r, _s in history if p == "dropout"]
    assert dropout[25] == c.LEVEL_OK
    assert dropout[31] == c.LEVEL_WARNING
    assert dropout[62] == c.LEVEL_CRITICAL
    assert history[-1][1] == c.LEVEL_OK


async def test_gps_noise_no_critical_and_no_notifications(hass: HomeAssistant, clock: FakeClock) -> None:
    calls = async_mock_service(hass, "notify", "phone")
    sim, boat = await _setup(hass, {c.CONF_NOTIFY_TARGETS: ["phone"]})
    history = await _run(hass, clock, sim, boat, "gps_noise", 1)
    await hass.async_block_till_done()
    assert c.LEVEL_CRITICAL not in _levels(history)
    assert any(s.low_accuracy for _p, _l, _r, s in history)
    assert not any(s.position_warning for _p, _l, _r, s in history)
    sent = [call.data["message"] for call in calls if "Anchor Watch Active" not in call.data["message"]]
    assert sent == []


async def test_wind_shift_swing_sector_no_position_flapping(hass: HomeAssistant, clock: FakeClock) -> None:
    calls = async_mock_service(hass, "notify", "phone")
    sim, boat = await _setup(hass, {c.CONF_ZONE_SHAPE: c.SHAPE_WIND_SHAPED, c.CONF_NOTIFY_TARGETS: ["phone"]})
    history = await _run(hass, clock, sim, boat, "wind_shift_swing", 1)
    await hass.async_block_till_done()
    assert not any(s.position_warning or s.position_pending for _p, _l, _r, s in history)
    warnings = [call for call in calls if "Warning" in call.data["message"]]
    assert len(warnings) <= 1  # the wind-shift warning, not position flapping


async def test_wind_shift_swing_sector(hass: HomeAssistant, clock: FakeClock) -> None:
    sim, boat = await _setup(hass, {c.CONF_ZONE_SHAPE: c.SHAPE_WIND_SHAPED})
    history = await _run(hass, clock, sim, boat, "wind_shift_swing", 10)
    assert c.LEVEL_CRITICAL not in _levels(history)
    assert any(s.wind_shift_alarm for _p, _l, _r, s in history)
    light = [s for p, _l, _r, s in history if p == "light_air"]
    assert light[-1].effective_shape == c.SHAPE_CIRCLE and light[-1].fallback_reason == "low_wind"
    assert history[-1][3].effective_shape == c.SHAPE_WIND_SHAPED


async def test_drop_and_set_with_bow_offset(hass: HomeAssistant, clock: FakeClock) -> None:
    sim, boat = await _setup(hass, {c.CONF_BOW_OFFSET: 5.0})
    sid = sim.entry.entry_id
    hass.config_entries.async_update_entry(
        boat.entry,
        options={
            **boat.entry.options,
            c.CONF_HEADING: _eid(hass, "sensor", SIM, f"{sid}:heading"),
        },
    )
    await hass.async_block_till_done()
    boat = boat.entry.runtime_data  # reloaded because inputs changed
    history = await _run(hass, clock, sim, boat, "drop_and_set", 10)
    session = boat.engine.session
    assert haversine(ORIGIN[0], ORIGIN[1], session.anchor_lat, session.anchor_lon) == pytest.approx(
        5, abs=0.2
    )
    assert session.anchor_lon > ORIGIN[1]
    assert session.rode == pytest.approx(30.59, abs=0.3)
    assert session.scope == pytest.approx(5.10, abs=0.05)
    assert boat.snapshot.radius == pytest.approx(45.59, abs=0.3)
    off = [s for p, _l, _r, s in history if p == "heading_off"]
    assert off[-1].offset_unapplied
    assert not history[-1][3].offset_unapplied
    # The simulator publishes magnetic heading from the same model the watch converts it back with.
    assert history[-1][3].true_heading == pytest.approx(90, abs=0.1)
    assert history[-1][3].variation_source == "wmm"
    assert session.anchor_lat == boat.engine.session.anchor_lat


async def test_marina_drift(hass: HomeAssistant, clock: FakeClock) -> None:
    sim, boat = await _setup(hass)
    history = await _run(hass, clock, sim, boat, "marina_drift", 10)
    assert boat.snapshot.mode == c.MODE_MARINA
    assert history[-1][1] == c.LEVEL_CRITICAL
    assert not any(s.wind_shift_alarm or s.awa_alarm for _p, _l, _r, s in history)


async def test_scenarios_need_a_watch_and_auto_bind_the_only_boat(
    hass: HomeAssistant, clock: FakeClock
) -> None:
    from homeassistant.exceptions import ServiceValidationError

    sim, boat = await _setup(hass)
    hass.config_entries.async_update_entry(sim.entry, options={CONF_BOUND_ENTRY: ""})
    target = _eid(hass, "sensor", c.DOMAIN, f"{boat.entry.entry_id}:anchor_watch_state")
    assert sim.bound_target() == target  # the only boat on this tracker
    second = MockConfigEntry(
        domain=c.DOMAIN,
        title="Second boat",
        data={c.CONF_BOAT_NAME: "Second boat", c.CONF_TRACKER: sim.tracker_entity_id},
        options=dict(c.DEFAULTS),
    )
    second.add_to_hass(hass)
    assert await hass.config_entries.async_setup(second.entry_id)
    await hass.async_block_till_done()
    assert sim.bound_target() is None  # ambiguous: bind one in the options
    for scenario in ("drop_and_set", "slow_drag", "marina_drift"):
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call(SIM, "sim_run_scenario", {"scenario": scenario}, blocking=True)
    hass.config_entries.async_update_entry(sim.entry, options={CONF_BOUND_ENTRY: boat.entry.entry_id})
    assert sim.bound_target() == target


async def test_sim_services_and_entities(hass: HomeAssistant, clock: FakeClock) -> None:
    sim, _boat = await _setup(hass)
    await hass.services.async_call(SIM, "sim_move", {"bearing": 0, "meters": 100}, blocking=True)
    state = hass.states.get(sim.tracker_entity_id)
    assert haversine(
        ORIGIN[0], ORIGIN[1], state.attributes["latitude"], state.attributes["longitude"]
    ) == pytest.approx(100, abs=0.5)
    await hass.services.async_call(SIM, "sim_set_sensor", {"key": "depth", "value": 7.5}, blocking=True)
    assert hass.states.get(_eid(hass, "sensor", SIM, f"{sim.entry.entry_id}:depth")).state == "7.5"
    await hass.services.async_call(
        SIM, "sim_run_scenario", {"scenario": "calm_swing", "speed": 60}, blocking=True
    )
    assert sim.running
    await hass.services.async_call(SIM, "sim_stop", {}, blocking=True)
    assert not sim.running


async def test_ais_passing_boat_warns_without_touching_the_alarm(
    hass: HomeAssistant, clock: FakeClock
) -> None:
    events = async_capture_events(hass, c.EVENT_AIS_WARNING)
    sim, boat = await _setup(hass, {c.CONF_AIS_ENABLED: True})
    history = await _run(hass, clock, sim, boat, "ais_passing", 1)
    assert [(e.data["warning"], e.data["active"]) for e in events] == [
        (c.AIS_PROXIMITY, True),
        (c.AIS_PROXIMITY, False),
    ]
    assert _levels(history, "passing") == {c.LEVEL_OK}
    # Our own transponder echo (the sim tracker's MMSI) is never a target.
    assert all(n.target.mmsi != "999000099" for n in boat.ais.view)
    # AIS scenarios play out in the fixed anchorage, not at the configured origin.
    state = hass.states.get(sim.tracker_entity_id)
    assert haversine(*AIS_ANCHORAGE_ORIGIN, state.attributes["latitude"], state.attributes["longitude"]) < 60


async def test_ais_scenarios_start_in_the_fixed_anchorage(hass: HomeAssistant, clock: FakeClock) -> None:
    sim, _boat = await _setup(hass)
    await hass.services.async_call(SIM, "sim_run_scenario", {"scenario": "ais_crowded"}, blocking=True)
    assert sim.scenario_origin == AIS_ANCHORAGE_ORIGIN
    await hass.services.async_call(SIM, "sim_stop", {}, blocking=True)
    await hass.services.async_call(
        SIM, "sim_run_scenario", {"scenario": "calm_swing", "speed": 60}, blocking=True
    )
    assert sim.scenario_origin == ORIGIN
    await hass.services.async_call(SIM, "sim_stop", {}, blocking=True)


def test_scenario_origin_only_moves_ais_scenarios() -> None:
    assert scenario_origin("ais_crowded", ORIGIN) == AIS_ANCHORAGE_ORIGIN
    assert scenario_origin("slow_drag", ORIGIN) == ORIGIN
    assert scenario_origin("ais_showcase", ORIGIN) == AIS_SHOWCASE_ORIGIN


async def test_ais_showcase_warms_up_twelve_hours_of_history(hass: HomeAssistant, clock: FakeClock) -> None:
    events = async_capture_events(hass, c.EVENT_AIS_WARNING)
    sim, boat = await _setup(hass, {c.CONF_AIS_ENABLED: True})
    sim.scenario_origin = scenario_origin("ais_showcase", ORIGIN)
    live = 0
    for frame in ScenarioEngine("ais_showcase", sim.scenario_origin, 1).frames():
        clock.tick(1)
        sim.apply_frame(frame)
        sim.publish()
        await hass.async_block_till_done()
        await sim.async_run_actions(frame.actions)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        if frame.phase == "showcase":
            if live == 0:
                # Right after the first showcase frame: a full night of history, at the live cadence.
                now = boat.ais.now_ts
                tracks = boat.ais.history.tracks
                assert sorted(tracks) == [f"99900000{i}" for i in range(1, 5)]
                for track in tracks.values():
                    assert len(track) >= 700
                    assert track.row(0)[1] <= now - 11.9 * 3600
                    gaps = [track.row(i + 1)[1] - track.row(i)[1] for i in range(len(track) - 1)]
                    assert min(gaps) >= 60 - 1e-6
                own = boat.samples.samples
                assert len(own) >= 700 and own[0][1] <= now - 11.9 * 3600
                # Swing circles are fitted from the replayed track at once.
                assert {n.target.mmsi: boat.ais.circles[n.target.mmsi].kind for n in boat.ais.view} == {
                    f"99900000{i}": "swing" for i in range(1, 5)
                }
                before = {m: t.last_t for m, t in tracks.items()}
            live += 1
            if live > 150:
                break
    # Live reports keep extending the same history afterwards (the oldest rows roll off at 12 h).
    assert all(t.last_t > before[m] for m, t in boat.ais.history.tracks.items())
    assert boat.snapshot.level == c.LEVEL_OK
    assert events == []  # neighbours swinging on their anchors never warn


async def test_sim_ais_tracker_lifecycle(hass: HomeAssistant, clock: FakeClock) -> None:
    sim, _boat = await _setup(hass)
    frames = list(ScenarioEngine("ais_stale", ORIGIN, 1).frames())
    first = next(f for f in frames if f.phase == "reporting")
    sim.apply_frame(first)
    sim.publish()
    await hass.async_block_till_done()
    entity_id = sim.ais_entity_id(1)
    state = hass.states.get(entity_id)
    assert state.attributes["vessel_role"] == "ais_target"
    assert state.attributes["mmsi"] == "999000001"
    assert state.attributes["vessel_name"] == "SIM ALPHA"
    assert state.attributes["navigation_status_code"] == 1
    assert "course" not in state.attributes  # unknown values are omitted
    seen = state.attributes["last_seen"]
    # Silent: no new report, so last_seen and the position stay as they were.
    clock.tick(120)
    sim.apply_frame(next(f for f in frames if f.phase == "silent"))
    sim.publish()
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).attributes["last_seen"] == seen
    sim.apply_frame(next(f for f in frames if f.phase == "unavailable"))
    sim.publish()
    await hass.async_block_till_done()
    assert hass.states.get(entity_id).state == "unavailable"
    sim.apply_frame(next(f for f in frames if f.phase == "removed"))
    await hass.async_block_till_done()
    assert hass.states.get(entity_id) is None
    assert sim.ais_entity_id(1) is None


async def _until(predicate, timeout: float = 15.0) -> None:
    import asyncio

    for _ in range(int(timeout / 0.05)):
        if predicate():
            return
        await asyncio.sleep(0.05)
    raise AssertionError("timed out")


async def _restart_sim(hass: HomeAssistant, sim, *, shutdown: bool):
    """Restart the simulator entry; with ``shutdown`` HA first cancels its tasks as when stopping."""
    from homeassistant.core import CoreState

    if shutdown:
        hass.set_state(CoreState.stopping)
        task = sim._task
        task.cancel()
        with pytest.raises(BaseException):  # noqa: B017 - CancelledError
            await task
        hass.set_state(CoreState.running)
    assert await hass.config_entries.async_reload(sim.entry.entry_id)
    await hass.async_block_till_done()
    return sim.entry.runtime_data


async def test_restart_mid_scenario_resumes_it(hass: HomeAssistant) -> None:
    sim, boat = await _setup(hass, {c.CONF_AIS_ENABLED: True})
    await hass.services.async_call(SIM, "sim_run_scenario", {"scenario": "ais_showcase"}, blocking=True)
    await _until(lambda: (sim.resume_frame or 0) >= 4)
    frame = sim.resume_frame
    assert boat.snapshot.mode == c.MODE_ANCHORED
    new = await _restart_sim(hass, sim, shutdown=True)
    assert new is not sim
    await _until(lambda: new.running and new.phase == "showcase" and (new.resume_frame or 0) > frame)
    assert new.scenario == "ais_showcase" and new.status == "running"
    # No teleport: the boat stays in the showcase anchorage, and the neighbours are back.
    state = hass.states.get(new.tracker_entity_id)
    assert haversine(*AIS_SHOWCASE_ORIGIN, state.attributes["latitude"], state.attributes["longitude"]) < 100
    assert hass.states.get(new.ais_entity_id(1)).attributes["vessel_role"] == "ais_target"
    # The skipped drop/set were not replayed; the warm-up was redone for the in-memory history.
    assert boat.snapshot.mode == c.MODE_ANCHORED and boat.snapshot.level == c.LEVEL_OK
    await _until(lambda: len(boat.ais.history.tracks) == 4)
    assert all(len(t) >= 700 for t in boat.ais.history.tracks.values())
    await new.async_stop()
    assert new.resume_frame is None


async def test_idle_restart_keeps_the_last_position(hass: HomeAssistant) -> None:
    sim, _boat = await _setup(hass)
    await hass.services.async_call(SIM, "sim_move", {"bearing": 0, "meters": 100}, blocking=True)
    await hass.services.async_call(SIM, "sim_set_sensor", {"key": "depth", "value": 7.5}, blocking=True)
    new = await _restart_sim(hass, sim, shutdown=False)
    assert not new.running and new.resume_frame is None
    state = hass.states.get(new.tracker_entity_id)
    assert haversine(
        ORIGIN[0], ORIGIN[1], state.attributes["latitude"], state.attributes["longitude"]
    ) == pytest.approx(100, abs=0.5)
    assert new.values["depth"] == 7.5
