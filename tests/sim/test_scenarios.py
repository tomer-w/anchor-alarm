"""Pure scenario engine tests."""

from __future__ import annotations

import itertools

import pytest

from custom_components.anchor_alarm_sim.scenarios import SCENARIOS, ScenarioEngine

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
