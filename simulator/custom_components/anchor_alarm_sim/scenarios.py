"""Deterministic scenario engine for the Smart Anchor Alarm simulator (pure Python).

A scenario is a list of phases. Each phase lasts ``duration`` model seconds and produces a
state for every model time inside it. The runner advances wall time in 1 s ticks; in
accelerated phases each tick advances model time by ``speed`` seconds, in real-time phases
(sustain/staleness checks that must run on the watch's real clock) by 1 second.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from dataclasses import dataclass, field
import math
import random
from typing import Any

from .geo import destination

SCENARIOS = [
    "calm_swing",
    "wind_shift_swing",
    "slow_drag",
    "fast_drag",
    "gps_dropout",
    "gps_noise",
    "drop_and_set",
    "marina_drift",
    "ais_anchorage",
    "ais_neighbour_drag",
    "ais_passing",
    "ais_stale",
    "ais_crowded",
    "ais_showcase",
]
SPEEDS = [1, 10, 60]
REQUIRES_BINDING = set(SCENARIOS)  # every scenario drops/sets or enters marina mode
KNOT = 1852.0 / 3600.0

WIND_FROM = 90.0  # wind from the east; the boat lies to the west of the anchor
DOWNWIND = 270.0
DEPTH = 5.0
LIE = 26.0  # comfortable lying distance (radius is ~40 m with 5 m depth, 1 m roller)


@dataclass
class SimState:
    """Simulated instruments at one instant (relative to the scenario origin)."""

    bearing: float = DOWNWIND
    distance: float = LIE
    gps: bool = True
    accuracy: float = 5.0
    depth: float = DEPTH
    wind_speed: float = 12.0
    wind_dir: float = WIND_FROM
    awa: float = 0.0
    sog: float = 0.0
    heading_mag: float = 80.0
    variation: float = 10.0
    heading_on: bool = True
    ais: tuple[AisSim, ...] = ()


@dataclass(frozen=True)
class AisSim:
    """A synthetic AIS vessel at one instant, in metres north/east of the scenario origin.

    MMSIs are ``999000000 + index``: no valid country code, so never a real vessel.
    """

    index: int
    north: float = 0.0
    east: float = 0.0
    heading: float | None = None
    sog: float = 0.0  # knots
    cog: float | None = None
    nav: int | None = None
    length: float = 12.0
    report: bool = True  # transmitting; the runtime applies the AIS reporting interval
    available: bool = True  # False: tracker unavailable with cleared coordinates
    own: bool = False  # our own transponder: at the simulated boat's position


AIS_SCENARIOS = [
    "ais_anchorage",
    "ais_neighbour_drag",
    "ais_passing",
    "ais_stale",
    "ais_crowded",
    "ais_showcase",
]
# AIS scenarios play out in a real, popular anchorage instead of the Home Assistant home location, so
# every boat is on water with room to swing: Admiralty Bay, Bequia (St Vincent and the Grenadines),
# open water off Port Elizabeth, ~500 m from shore to the north and east. Easterly trade winds match
# WIND_FROM, so the boats lie west of their anchors, bows to the east.
AIS_ANCHORAGE_ORIGIN = (13.0060, -61.2460)
# ais_showcase: the inner bay off the Belmont waterfront, ~165 m west of the beach, so a default map
# view shows the shoreline with four neighbours; every anchor is at least 75 m off the shore.
AIS_SHOWCASE_ORIGIN = (13.0072, -61.2396)
SHOWCASE_HOURS = 12
AIS_OWN_INDEX = 99
NAV_UNDERWAY = 0
NAV_AT_ANCHOR = 1


@dataclass
class Phase:
    """A scenario phase."""

    name: str
    duration: float
    state: Callable[[float, random.Random], dict[str, Any]]
    realtime: bool = False
    actions: list[str] = field(default_factory=list)
    one_shot: bool = False


@dataclass
class Frame:
    """One runner tick."""

    wall: float
    model: float
    phase: str
    latitude: float | None
    longitude: float | None
    state: SimState
    actions: list[str]
    realtime: bool


def _steady(**values: Any) -> Callable[[float, random.Random], dict[str, Any]]:
    return lambda _t, _rng: dict(values)


def _noisy(sigma: float, **values: Any) -> Callable[[float, random.Random], dict[str, Any]]:
    def fn(_t: float, rng: random.Random) -> dict[str, Any]:
        out = dict(values)
        out["noise"] = (rng.gauss(0, sigma), rng.gauss(0, sigma))
        return out

    return fn


def _anchored_prelude() -> list[Phase]:
    """Drop at the origin, fall back downwind and set (actions only with a bound watch)."""
    return [
        Phase("drop", 1, _steady(distance=0.0, bearing=DOWNWIND), actions=["drop"], one_shot=True),
        Phase("fall_back", 1, _steady(distance=LIE, bearing=DOWNWIND), one_shot=True),
        Phase("set", 1, _steady(distance=LIE, bearing=DOWNWIND), actions=["set"], one_shot=True),
    ]


def build(scenario: str, speed: int) -> list[Phase]:
    """Phases for a named scenario."""
    if scenario not in SCENARIOS:
        raise ValueError(f"unknown scenario {scenario}")
    accelerated = speed > 1
    phases: list[Phase] = []
    if scenario == "calm_swing":
        phases = _anchored_prelude()

        def swing(t: float, rng: random.Random) -> dict[str, Any]:
            angle = 25.0 * math.sin(2 * math.pi * t / 120.0)
            return {
                "bearing": DOWNWIND + angle,
                "distance": LIE - 2 + 1.5 * math.sin(2 * math.pi * t / 47.0),
                "wind_dir": WIND_FROM + angle * 0.4,
                "awa": angle * 0.6,
                "sog": abs(0.3 * math.cos(2 * math.pi * t / 120.0)),
                "noise": (rng.gauss(0, 1.0), rng.gauss(0, 1.0)),
            }

        phases.append(Phase("swing", 600, swing))
    elif scenario == "wind_shift_swing":
        phases = _anchored_prelude()
        shift = 240.0

        def rotate(t: float, rng: random.Random) -> dict[str, Any]:
            frac = min(1.0, t / shift)
            wind = WIND_FROM - 180.0 * frac  # backs from east through north to west
            return {
                "wind_dir": wind % 360,
                "bearing": (wind + 180.0) % 360,
                "distance": 20.0,
                "awa": 20.0 if frac < 1 else 0.0,
                "sog": 0.4,
                "noise": (rng.gauss(0, 0.5), rng.gauss(0, 0.5)),
            }

        phases.append(Phase("wind_shift", shift, rotate, realtime=True))
        after = {"wind_dir": (WIND_FROM + 180) % 360, "bearing": WIND_FROM, "distance": 20.0, "sog": 0.1}
        phases.append(Phase("hold_shifted", 45, _steady(**after), realtime=True))
        phases.append(Phase("light_air", 20, _steady(**after, wind_speed=2.0), realtime=True))
        phases.append(Phase("wind_returns", 20, _steady(**after, wind_speed=12.0), realtime=True))
    elif scenario == "slow_drag":
        phases = _anchored_prelude()
        kn = 0.75
        length = 40.0

        def drag(t: float, rng: random.Random) -> dict[str, Any]:
            return {
                "distance": LIE + kn * KNOT * t,
                "sog": kn,
                "noise": (rng.gauss(0, 0.5), rng.gauss(0, 0.5)),
            }

        phases.append(Phase("drag", length / (kn * KNOT), drag))
        phases.append(Phase("hold_outside", 10, _steady(distance=LIE + length, sog=kn), realtime=True))
    elif scenario == "fast_drag":
        phases = _anchored_prelude()
        phases.append(Phase("swing_upwind", 5, _steady(bearing=WIND_FROM, distance=20.0), one_shot=True))
        kn = 2.5
        start = 20.0

        def drag(t: float, _rng: random.Random) -> dict[str, Any]:
            pos = start - kn * KNOT * t  # crosses the anchor and continues west
            return {
                "bearing": WIND_FROM if pos >= 0 else DOWNWIND,
                "distance": abs(pos),
                "sog": kn,
                "awa": 85.0,
            }

        phases.append(Phase("drag_beam_on", 60, drag, realtime=True))
    elif scenario == "gps_dropout":
        phases = _anchored_prelude()
        phases.append(Phase("steady", 10, _noisy(0.5)))
        phases.append(Phase("dropout", 65 if accelerated else 90, _steady(gps=False), realtime=True))
        phases.append(Phase("recovered", 15, _noisy(0.5), realtime=True))
    elif scenario == "gps_noise":
        phases = _anchored_prelude()
        for idx in range(3):
            phases.append(Phase(f"steady_{idx}", 20, _noisy(1.0), realtime=True))
            phases.append(
                Phase(
                    f"outlier_{idx}",
                    1,
                    _steady(bearing=DOWNWIND + 40 * (idx - 1), distance=85.0, accuracy=150.0),
                    realtime=True,
                    one_shot=True,
                )
            )
        phases.append(Phase("steady_end", 20, _noisy(1.0), realtime=True))
    elif scenario == "drop_and_set":
        phases = [
            Phase(
                "drop",
                1,
                _steady(distance=0.0, heading_mag=80.0, variation=10.0),
                actions=["drop"],
                one_shot=True,
            ),
            Phase(
                "back_down",
                60,
                lambda t, _rng: {"distance": 30.0 * min(1.0, t / 60.0), "bearing": DOWNWIND, "sog": 1.0},
            ),
            Phase("settle", 3, _steady(distance=30.0, sog=0.0), realtime=True),
            Phase("set", 1, _steady(distance=30.0), actions=["set"], one_shot=True),
            Phase("heading_off", 15, _steady(distance=30.0, heading_on=False), realtime=True),
            Phase("heading_restored", 10, _steady(distance=30.0), realtime=True),
        ]
    elif scenario == "marina_drift":
        phases = [
            Phase("marina", 1, _steady(distance=0.0, bearing=0.0), actions=["marina"], one_shot=True),
            Phase(
                "drift",
                120,
                lambda t, _rng: {"distance": 25.0 * min(1.0, t / 120.0), "bearing": 0.0, "sog": 0.4},
            ),
            Phase("outside", 10, _steady(distance=25.0, bearing=0.0, sog=0.0), realtime=True),
        ]
    else:
        phases = _anchored_prelude() + _ais_phases(scenario)
    return phases


def _lying(
    index: int, anchor_n: float, anchor_e: float, t: float, rode: float = 25.0, **extra: Any
) -> AisSim:
    """An anchored neighbour swinging downwind of its anchor, bow to the wind."""
    angle = 20.0 * math.sin(2 * math.pi * t / 300.0 + index)
    bearing = (DOWNWIND + angle) % 360
    rad = math.radians(bearing)
    return AisSim(
        index,
        anchor_n + rode * math.cos(rad),
        anchor_e + rode * math.sin(rad),
        heading=(bearing + 180) % 360,
        sog=0.1,
        cog=None,
        nav=NAV_AT_ANCHOR,
        **extra,
    )


def showcase_wind(t: float) -> float:
    """Wind shift in degrees for the showcase: a 10 min oscillation with a slower wander.

    Every boat in the anchorage swings to the same wind, so the tracks are arcs that line up and the
    heatmap is hottest at the ends of each arc, where the boats linger.
    """
    return 35.0 * math.sin(2 * math.pi * t / 600.0) + 12.0 * math.sin(2 * math.pi * t / 2300.0 + 1.0)


# Showcase neighbours: (north, east) anchor offsets from our anchor, rode in metres, boat length.
SHOWCASE = [
    (60.0, 70.0, 32.0, 14.0),
    (-50.0, 90.0, 26.0, 11.0),
    (-80.0, -60.0, 35.0, 16.0),
    (90.0, -40.0, 28.0, 12.0),
]


def _showcase_boat(
    index: int, anchor_n: float, anchor_e: float, rode: float, length: float, t: float
) -> AisSim:
    """A neighbour lying to the shared wind with its own small lag, so the arcs differ a little."""
    shift = showcase_wind(t - 20.0 * index)
    bearing = (DOWNWIND + shift) % 360
    rad = math.radians(bearing)
    reach = rode * (0.92 + 0.08 * math.sin(2 * math.pi * t / 170.0 + index))
    return AisSim(
        index,
        anchor_n + reach * math.cos(rad),
        anchor_e + reach * math.sin(rad),
        heading=(bearing + 180) % 360,
        sog=0.2,
        nav=NAV_AT_ANCHOR,
        length=length,
    )


def showcase_state(t: float, rng: random.Random | None = None) -> dict[str, Any]:
    """Our own boat and instruments in the showcase at time ``t`` (seconds; negative is before the start)."""
    shift = showcase_wind(t)
    state: dict[str, Any] = {
        "bearing": DOWNWIND + shift,
        "distance": LIE - 1.5 + 1.5 * math.sin(2 * math.pi * t / 170.0),
        "wind_dir": (WIND_FROM + shift) % 360,
        "awa": 8.0 * math.cos(2 * math.pi * t / 600.0),
        "sog": abs(0.25 * math.cos(2 * math.pi * t / 600.0)),
        "heading_mag": (WIND_FROM + shift - 10.0) % 360,
    }
    if rng is not None:
        state["noise"] = (rng.gauss(0, 0.8), rng.gauss(0, 0.8))
    return state


def showcase_boats(t: float) -> tuple[AisSim, ...]:
    """The showcase neighbours at time ``t``."""
    return tuple(_showcase_boat(i + 1, *spec, t) for i, spec in enumerate(SHOWCASE))


SHOWCASE_HISTORY_STEP_S = 60.0


def showcase_history(
    hours: float = SHOWCASE_HOURS, step: float = SHOWCASE_HISTORY_STEP_S, seed: int = 7
) -> list[tuple[float, dict[str, Any], tuple[AisSim, ...]]]:
    """The showcase model over the ``hours`` before it starts: ``(t, own state, boats)``, oldest first.

    ``t`` is negative (seconds before the start) and ends one ``step`` before it, so the first live
    report is the next sample.
    """
    rng = random.Random(f"ais_showcase_history:{seed}")
    count = int(hours * 3600 / step)
    out = []
    for k in range(count, 0, -1):
        t = -k * step
        out.append((t, showcase_state(t, rng), showcase_boats(t)))
    return out


# Anchors of the anchorage neighbours (north, east metres from our anchor).
ANCHORAGE = [(90, 20), (70, 110), (-10, 140), (-90, 80), (-110, -40), (-60, -150), (60, -130), (160, -60)]


def _ais_phases(scenario: str) -> list[Phase]:
    """AIS scenarios; real time because AIS freshness follows the wall clock."""
    own = AisSim(AIS_OWN_INDEX, own=True, nav=NAV_AT_ANCHOR)
    if scenario == "ais_anchorage":

        def anchorage(t: float, _rng: random.Random) -> dict[str, Any]:
            boats = tuple(_lying(i + 1, n, e, t) for i, (n, e) in enumerate(ANCHORAGE))
            return {"ais": (*boats, own)}

        return [Phase("anchorage", 30 * 60, anchorage, realtime=True)]
    if scenario == "ais_showcase":

        def showcase(t: float, rng: random.Random) -> dict[str, Any]:
            return {**showcase_state(t, rng), "ais": (*showcase_boats(t), own)}

        # The first frame warms the bound watch's history up with the previous hours of this same
        # model, so the track and heatmap are meaningful at once instead of after a long wait.
        return [Phase("showcase", SHOWCASE_HOURS * 3600, showcase, realtime=True, actions=["warm_up"])]
    if scenario == "ais_neighbour_drag":
        anchor_e = 100.0  # upwind of us: dragging brings it down onto our bow

        def lying(t: float, _rng: random.Random) -> dict[str, Any]:
            return {"ais": (_lying(1, 0.0, anchor_e, t), own)}

        def drags(t: float, _rng: random.Random) -> dict[str, Any]:
            boat = _lying(1, 0.0, anchor_e - 0.5 * KNOT * t, 0.0)
            return {
                "ais": (AisSim(1, boat.north, boat.east, heading=WIND_FROM, sog=0.5, nav=NAV_AT_ANCHOR), own)
            }

        return [
            Phase("neighbour_lying", 27 * 60, lying, realtime=True),
            Phase("neighbour_drags", 300, drags, realtime=True),
        ]
    if scenario == "ais_passing":
        kn = 1.0
        track_e = -LIE + 15.0  # passes 15 m east of our boat

        def passing(t: float, _rng: random.Random) -> dict[str, Any]:
            north = -200.0 + kn * KNOT * t
            return {"ais": (AisSim(1, north, track_e, heading=0.0, sog=kn, cog=0.0, nav=NAV_UNDERWAY), own)}

        return [Phase("passing", 400 / (kn * KNOT), passing, realtime=True)]
    if scenario == "ais_stale":

        def boats(report: bool, available: bool = True) -> Callable[[float, random.Random], dict[str, Any]]:
            def fn(t: float, _rng: random.Random) -> dict[str, Any]:
                return {
                    "ais": (
                        _lying(1, 60.0, 40.0, t, report=report, available=available),
                        _lying(2, -50.0, 60.0, t, report=report, available=available),
                    )
                }

            return fn

        return [
            Phase("reporting", 90, boats(True), realtime=True),
            Phase("silent", 11 * 60, boats(False), realtime=True),
            Phase("unavailable", 30, boats(False, available=False), realtime=True),
            Phase("removed", 10, _steady(ais=()), realtime=True),
        ]
    # ais_crowded: 200 static targets on a 40 m grid around us (the retained-target cap), none on top of us.
    cells = [(40.0 * (r - 7), 40.0 * (k - 7)) for r in range(15) for k in range(15)]
    cells = [(n, e) for n, e in cells if math.hypot(n, e + LIE) > 45.0][:200]
    grid = tuple(AisSim(i + 1, n, e, heading=WIND_FROM, nav=NAV_AT_ANCHOR) for i, (n, e) in enumerate(cells))
    return [Phase("crowded", 180, _steady(ais=grid), realtime=True)]


def scenario_origin(scenario: str, default: tuple[float, float]) -> tuple[float, float]:
    """Where a scenario drops the anchor: the fixed anchorage for AIS scenarios, else the configured origin."""
    if scenario == "ais_showcase":
        return AIS_SHOWCASE_ORIGIN
    return AIS_ANCHORAGE_ORIGIN if scenario in AIS_SCENARIOS else default


class ScenarioEngine:
    """Generates deterministic frames for a scenario."""

    def __init__(self, scenario: str, origin: tuple[float, float], speed: int = 1, seed: int = 7) -> None:
        """Initialize."""
        if speed not in SPEEDS:
            raise ValueError(f"unsupported speed {speed}")
        self.scenario = scenario
        self.origin = origin
        self.speed = speed
        self.seed = seed
        self.phases = build(scenario, speed)

    def frames(self) -> Iterator[Frame]:
        """Yield one frame per wall second."""
        rng = random.Random(f"{self.scenario}:{self.seed}")
        wall = 0.0
        model = 0.0
        for phase in self.phases:
            step = 1.0 if (phase.realtime or phase.one_shot) else float(self.speed)
            t = 0.0
            first = True
            while first or t < phase.duration:
                values = phase.state(t, rng)
                state = SimState()
                noise = values.pop("noise", (0.0, 0.0))
                for key, value in values.items():
                    setattr(state, key, value)
                lat, lon = destination(
                    self.origin[0], self.origin[1], state.bearing % 360, max(0.0, state.distance)
                )
                if noise != (0.0, 0.0):
                    north, east = noise
                    lat, lon = (
                        destination(lat, lon, 0.0, north)
                        if north >= 0
                        else destination(lat, lon, 180.0, -north)
                    )
                    lat, lon = (
                        destination(lat, lon, 90.0, east)
                        if east >= 0
                        else destination(lat, lon, 270.0, -east)
                    )
                yield Frame(
                    wall=wall,
                    model=model,
                    phase=phase.name,
                    latitude=lat if state.gps else None,
                    longitude=lon if state.gps else None,
                    state=state,
                    actions=list(phase.actions) if first else [],
                    realtime=phase.realtime or phase.one_shot,
                )
                first = False
                wall += 1.0
                model += step
                t += step
                if phase.one_shot:
                    break

    @property
    def wall_duration(self) -> float:
        """Total wall seconds."""
        return sum(1 for _ in self.frames())
