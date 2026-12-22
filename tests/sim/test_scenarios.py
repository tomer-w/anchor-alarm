"""Pure scenario engine tests."""

from __future__ import annotations

import itertools
import math

import pytest

from custom_components.anchor_alarm_sim.scenarios import AIS_SCENARIOS, LIE, SCENARIOS, ScenarioEngine

ORIGIN = (36.0, -5.0)


@pytest.mark.parametrize("scenario", SCENARIOS)
@pytest.mark.parametrize("speed", [1, 10, 60])
def test_frames_are_deterministic(scenario: str, speed: int) -> None:
    a = [
        (f.wall, f.latitude, f.longitude, f.actions) for f in ScenarioEngine(scenario, ORIGIN, speed).frames()
    ]
    b = [
        (f.wall, f.latitude, f.longitude, f.actions) for f in ScenarioEngine(scenario, ORIGIN, speed).frames()
    ]
    assert a == b
    assert a[0][0] == 0
    assert all(y[0] - x[0] == 1 for x, y in itertools.pairwise(a))


def test_acceleration_compresses_motion_not_realtime_phases() -> None:
    slow = ScenarioEngine("slow_drag", ORIGIN, 1).wall_duration
    fast = ScenarioEngine("slow_drag", ORIGIN, 60).wall_duration
    assert fast < slow / 5
    drop1 = ScenarioEngine("gps_dropout", ORIGIN, 1)
    drop60 = ScenarioEngine("gps_dropout", ORIGIN, 60)
    off1 = sum(1 for f in drop1.frames() if f.latitude is None)
    off60 = sum(1 for f in drop60.frames() if f.latitude is None)
    assert off1 == 90
    assert off60 == 65  # still crosses the 60 s critical deadline on the real clock


def test_drop_and_set_actions_order() -> None:
    actions = [a for f in ScenarioEngine("drop_and_set", ORIGIN, 10).frames() for a in f.actions]
    assert actions == ["drop", "set"]


def test_unknown() -> None:
    with pytest.raises(ValueError):
        ScenarioEngine("nope", ORIGIN)
    with pytest.raises(ValueError):
        ScenarioEngine("calm_swing", ORIGIN, 5)


def _ais_frames(scenario: str):
    return list(ScenarioEngine(scenario, ORIGIN, 60).frames())


def test_ais_scenarios_are_real_time_with_synthetic_targets() -> None:
    for scenario in AIS_SCENARIOS:
        frames = _ais_frames(scenario)
        assert [a for f in frames for a in f.actions] == ["drop", "set"]
        ais = [f for f in frames if f.state.ais]
        assert ais and all(f.realtime for f in ais), scenario
        for frame in ais:
            assert all(0 < sim.index < 1000 for sim in frame.state.ais)


def test_ais_crowded_has_200_targets_clear_of_us() -> None:
    frame = next(f for f in _ais_frames("ais_crowded") if f.state.ais)
    sims = frame.state.ais
    assert len(sims) == 200
    assert min(math.hypot(s.north, s.east + LIE) for s in sims) > 45


def test_ais_stale_goes_silent_then_unavailable_then_removed() -> None:
    by_phase: dict[str, list] = {}
    for frame in _ais_frames("ais_stale"):
        by_phase.setdefault(frame.phase, []).append(frame.state.ais)
    assert all(s.report for ais in by_phase["reporting"] for s in ais)
    assert len(by_phase["silent"]) > 10 * 60
    assert not any(s.report for ais in by_phase["silent"] for s in ais)
    assert not any(s.available for ais in by_phase["unavailable"] for s in ais)
    assert all(ais == () for ais in by_phase["removed"])


def test_ais_passing_comes_within_proximity_distance() -> None:
    closest = min(
        math.hypot(s.north, s.east + LIE)
        for f in _ais_frames("ais_passing")
        for s in f.state.ais
        if not s.own
    )
    assert closest == pytest.approx(15, abs=1)
