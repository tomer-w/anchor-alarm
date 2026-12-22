"""AIS nearby vessels: target index, range filter and in-memory history (pure, no HA imports)."""

from __future__ import annotations

from array import array
from dataclasses import dataclass
import math
import random

from . import const as c
from .ais_adapter import AisTarget
from .geometry import destination, haversine, initial_bearing

# History row layout in each boat's flat array: seq, t, lat, lon, heading, sog (NaN = unknown).
STRIDE = 6
NAN = math.nan

AGE_LIVE = "live"
AGE_STALE = "stale"
AGE_HIDDEN = "hidden"


def age_class(age: float) -> str:
    """Display class for seconds since a target's last report."""
    if age >= c.AIS_HIDE_S:
        return AGE_HIDDEN
    if age >= c.AIS_FADE_S:
        return AGE_STALE
    return AGE_LIVE


@dataclass(frozen=True, slots=True)
class Nearby:
    """A target within range, seen from our bow."""

    target: AisTarget
    distance: float
    bearing: float | None
    age: float

    @property
    def fresh(self) -> bool:
        """Reported recently enough to raise a warning."""
        return self.age < c.AIS_FADE_S


class AisIndex:
    """Latest report per AIS tracker entity."""

    def __init__(self) -> None:
        """Initialize."""
        self.targets: dict[str, AisTarget] = {}
        self.revision = 0

    def update(self, target: AisTarget) -> bool:
        """Store a report; True when it changed anything."""
        if self.targets.get(target.entity_id) == target:
            return False
        self.targets[target.entity_id] = target
        self.revision += 1
        return True

    def remove(self, entity_id: str) -> bool:
        """Forget a tracker; True when it was known."""
        if self.targets.pop(entity_id, None) is None:
            return False
        self.revision += 1
        return True

    def clear(self) -> None:
        """Forget everything."""
        self.targets.clear()
        self.revision += 1

    def nearby(
        self,
        lat: float,
        lon: float,
        now: float,
        range_m: float,
        limit: int | None = None,
        exclude_mmsi: set[str] | frozenset[str] = frozenset(),
        exclude_entities: set[str] | frozenset[str] = frozenset(),
    ) -> list[Nearby]:
        """Targets within range, not hidden: live ones nearest first, then stale ones; capped to ``limit``.

        Live boats rank first so boats that stopped reporting never crowd them out of a cap.
        """
        found: list[Nearby] = []
        for target in self.targets.values():
            if target.mmsi in exclude_mmsi or target.entity_id in exclude_entities:
                continue
            item = self._seen_from(target, lat, lon, now)
            if item is not None and item.distance <= range_m:
                found.append(item)
        found.sort(key=lambda n: (not n.fresh, n.distance))
        return found if limit is None else found[: max(0, limit)]

    def locate(self, entity_id: str, lat: float, lon: float, now: float) -> Nearby | None:
        """One indexed, not hidden target seen from (lat, lon), whatever its range."""
        target = self.targets.get(entity_id)
        return None if target is None else self._seen_from(target, lat, lon, now)

    @staticmethod
    def _seen_from(target: AisTarget, lat: float, lon: float, now: float) -> Nearby | None:
        age = max(0.0, now - target.last_seen)
        if age >= c.AIS_HIDE_S:
            return None
        distance = haversine(lat, lon, target.lat, target.lon)
        return Nearby(target, distance, initial_bearing(lat, lon, target.lat, target.lon), age)


class BoatTrack:
    """History of one tracked boat."""

    __slots__ = ("entity_id", "last_seen", "length", "mmsi", "name", "rows")

    def __init__(self, mmsi: str) -> None:
        """Initialize."""
        self.mmsi = mmsi
        self.entity_id: str | None = None
        self.name: str | None = None
        self.length: float | None = None
        self.last_seen = -math.inf
        self.rows = array("d")

    def __len__(self) -> int:
        """Number of rows."""
        return len(self.rows) // STRIDE

    @property
    def last_t(self) -> float | None:
        """Time of the newest row."""
        return self.rows[-STRIDE + 1] if self.rows else None

    def row(self, index: int) -> tuple[float, ...]:
        """One row as (seq, t, lat, lon, heading, sog)."""
        start = index * STRIDE
        return tuple(self.rows[start : start + STRIDE])

    def drop_front(self, count: int) -> None:
        """Remove the oldest ``count`` rows."""
        del self.rows[: count * STRIDE]


class AisHistory:
    """Bounded, session-scoped, in-memory history of the tracked boats (never persisted)."""

    def __init__(
        self,
        interval: float = c.AIS_SAMPLE_INTERVAL_S,
        max_age: float = c.AIS_HISTORY_MAX_AGE_S,
        max_per_boat: int = c.AIS_HISTORY_MAX_PER_BOAT,
    ) -> None:
        """Initialize."""
        self.interval = interval
        self.max_age = max_age
        self.max_per_boat = max_per_boat
        self.session_id: str | None = None
        self.tracks: dict[str, BoatTrack] = {}
        self.next_seq = 1
        # Bumped when rows disappear other than by age, so readers must start over. Seeded per
        # instance so a card that outlives a reload never mistakes a new history for its old one.
        self.epoch = random.randrange(1 << 30)

    def reset(self, session_id: str | None) -> None:
        """Clear for a new (or no) session."""
        self.session_id = session_id
        self.tracks.clear()
        self.epoch += 1

    @property
    def row_count(self) -> int:
        """Rows held across all boats."""
        return sum(len(track) for track in self.tracks.values())

    def record(self, target: AisTarget, nearest: set[str], max_boats: int) -> bool:
        """Add a row for a new report if the cadence allows; True when stored.

        ``nearest`` are the MMSIs currently among the nearest boats; when the history is full,
        the boat outside that set that has been unseen longest makes room.
        """
        track = self.tracks.get(target.mmsi)
        if track is None:
            if len(self.tracks) >= max_boats:
                idle = [t for t in self.tracks.values() if t.mmsi not in nearest]
                if not idle:
                    return False
                victim = min(idle, key=lambda t: t.last_seen)
                del self.tracks[victim.mmsi]
                self.epoch += 1
            track = self.tracks[target.mmsi] = BoatTrack(target.mmsi)
        track.entity_id = target.entity_id
        track.name = target.name or track.name
        track.length = target.length or track.length
        if target.last_seen <= track.last_seen:
            return False
        track.last_seen = target.last_seen
        last_t = track.last_t
        if last_t is not None and target.last_seen - last_t < self.interval:
            return False
        track.rows.extend(
            (
                float(self.next_seq),
                target.last_seen,
                target.lat,
                target.lon,
                NAN if target.heading is None else target.heading,
                NAN if target.sog is None else target.sog,
            )
        )
        self.next_seq += 1
        excess = len(track) - self.max_per_boat
        if excess > 0:
            track.drop_front(excess)
        self._trim(track, target.last_seen)
        return True

    def _trim(self, track: BoatTrack, now: float) -> None:
        count = 0
        rows = track.rows
        while count < len(track) and now - rows[count * STRIDE + 1] > self.max_age:
            count += 1
        if count:
            track.drop_front(count)

    def trim(self, now: float) -> None:
        """Drop rows older than the maximum age and boats left without rows."""
        for mmsi, track in list(self.tracks.items()):
            self._trim(track, now)
            if not len(track):
                del self.tracks[mmsi]

    def since(self, seq: int | None) -> list[list[float | str]]:
        """Rows ``[seq, t, mmsi, lat, lon]`` newer than ``seq`` (all when None), oldest first."""
        out: list[list[float | str]] = []
        floor = -1 if seq is None else seq
        for track in self.tracks.values():
            rows = track.rows
            index = len(track) - 1
            while index >= 0 and rows[index * STRIDE] > floor:
                start = index * STRIDE
                out.append(
                    [
                        int(rows[start]),
                        rows[start + 1],
                        track.mmsi,
                        round(rows[start + 2], 6),
                        round(rows[start + 3], 6),
                    ]
                )
                index -= 1
        out.sort(key=lambda row: row[0])
        return out

    def samples(self, mmsi: str, start: float, end: float) -> list[tuple[float, float, float, float, float]]:
        """``(t, lat, lon, heading, sog)`` of a boat with ``start <= t <= end``."""
        track = self.tracks.get(mmsi)
        if track is None:
            return []
        rows = track.rows
        out = []
        for index in range(len(track)):
            base = index * STRIDE
            t = rows[base + 1]
            if start <= t <= end:
                out.append((t, rows[base + 2], rows[base + 3], rows[base + 4], rows[base + 5]))
        return out


# ---------------------------------------------------------------------------- phase 2: swing circles

KIND_SWING = "swing"
KIND_FOOTPRINT = "footprint"  # lagged drag estimate without headings; never gates a warning
KIND_GUESS = "guess"

Sample = tuple[float, float, float, float, float]  # t, lat, lon, heading, sog (NaN = unknown)


@dataclass(frozen=True, slots=True)
class SwingEstimate:
    """Estimated anchor circle of a neighbour: ``swing`` (from headings) or observed ``footprint``."""

    lat: float
    lon: float
    radius: float
    kind: str


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    mid = len(ordered) // 2
    return ordered[mid] if len(ordered) % 2 else (ordered[mid - 1] + ordered[mid]) / 2


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, math.ceil(fraction * len(ordered)) - 1)]


def is_anchored(samples: list[Sample], nav_status: int | None, now: float) -> bool:
    """Reported at anchor or moored, or every known SOG of the last 10 min is near zero."""
    if nav_status in (c.AIS_NAV_AT_ANCHOR, c.AIS_NAV_MOORED):
        return True
    recent = [s[4] for s in samples if now - c.AIS_ANCHORED_WINDOW_S <= s[0] <= now and not math.isnan(s[4])]
    return bool(recent) and max(recent) <= c.AIS_ANCHORED_SOG_KN


def estimate_swing(
    samples: list[Sample],
    nav_status: int | None,
    length: float | None,
    rode: float,
    now: float,
    lag: float = 0.0,
) -> SwingEstimate | None:
    """Estimate where an anchored neighbour lies; None until there is enough history.

    ``lag`` ignores the newest samples so recent movement shows up as departure from the estimate.
    """
    if not is_anchored(samples, nav_status, now - lag):
        return None
    end = now - lag
    used = [s for s in samples if end - c.AIS_ESTIMATE_WINDOW_S <= s[0] <= end]
    if len(used) < c.AIS_ESTIMATE_MIN_SAMPLES or used[-1][0] - used[0][0] < c.AIS_ESTIMATE_MIN_SPAN_S:
        return None
    half = (length or 0.0) / 2
    headed = [s for s in used if not math.isnan(s[3])]
    if len(headed) >= c.AIS_ESTIMATE_MIN_SAMPLES:
        points = [destination(s[1], s[2], s[3], rode) for s in headed]
        return SwingEstimate(
            _median([p[0] for p in points]), _median([p[1] for p in points]), rode + half, KIND_SWING
        )
    lat, lon, radius = _spread_fit(used, half)
    return SwingEstimate(lat, lon, radius, KIND_FOOTPRINT)


def _spread_fit(used: list[Sample], half: float) -> tuple[float, float, float]:
    """Centroid of the observed positions and their 90th-percentile spread."""
    lat = sum(s[1] for s in used) / len(used)
    lon = sum(s[2] for s in used) / len(used)
    spread = _percentile([haversine(lat, lon, s[1], s[2]) for s in used], 0.9)
    return lat, lon, max(c.AIS_FOOTPRINT_MIN_M, spread + half)


def _is_candidate(samples: list[Sample], nav_status: int | None, sog: float | None, now: float) -> bool:
    """Reported at anchor or moored, or slow now and over every recent known SOG."""
    if nav_status in (c.AIS_NAV_AT_ANCHOR, c.AIS_NAV_MOORED):
        return True
    recent = [s[4] for s in samples if now - c.AIS_ANCHORED_WINDOW_S <= s[0] <= now and not math.isnan(s[4])]
    if sog is not None and not math.isnan(sog):
        recent.append(sog)
    return bool(recent) and max(recent) <= c.AIS_ANCHORED_SOG_KN


@dataclass(frozen=True, slots=True)
class DisplayCircle:
    """Swing circle shown on the map: a rode-based ``guess`` blending into a fitted ``swing``."""

    lat: float
    lon: float
    radius: float
    kind: str
    confidence: float


def display_swing(
    samples: list[Sample],
    nav_status: int | None,
    sog: float | None,
    heading: float | None,
    lat: float,
    lon: float,
    length: float | None,
    rode: float,
    now: float,
) -> DisplayCircle | None:
    """Circle to draw for an anchored or slow neighbour, from its first report on.

    It starts as a guess of radius ``rode`` from the boat's current position and heading,
    and blends toward a fit of its observed track as history builds up. Display only: the
    drag warning uses ``estimate_swing`` with a lag instead.
    """
    if not _is_candidate(samples, nav_status, sog, now):
        return None
    half = (length or 0.0) / 2
    if heading is not None and not math.isnan(heading):
        g_lat, g_lon = destination(lat, lon, heading, rode)
    else:
        g_lat, g_lon = lat, lon
    g_r = rode  # the guess is exactly our suggested rode; the fit adds the boat's half length
    used = [s for s in samples if now - c.AIS_ESTIMATE_WINDOW_S <= s[0] <= now]
    weight = 0.0
    if len(used) >= 2:
        span = used[-1][0] - used[0][0]
        weight = min(1.0, span / c.AIS_ESTIMATE_MIN_SPAN_S) * min(1.0, len(used) / c.AIS_ESTIMATE_MIN_SAMPLES)
    if weight <= 0:
        return DisplayCircle(g_lat, g_lon, g_r, KIND_GUESS, 0.0)
    headed = [s for s in used if not math.isnan(s[3])]
    if len(headed) >= 2 and 2 * len(headed) >= len(used):
        points = [destination(s[1], s[2], s[3], rode) for s in headed]
        f_lat, f_lon, f_r = _median([p[0] for p in points]), _median([p[1] for p in points]), rode + half
    else:
        f_lat, f_lon, f_r = _spread_fit(used, half)
    return DisplayCircle(
        g_lat + weight * (f_lat - g_lat),
        g_lon + weight * (f_lon - g_lon),
        g_r + weight * (f_r - g_r),
        KIND_SWING if weight >= 1 else KIND_GUESS,
        round(weight, 2),
    )


# ---------------------------------------------------------------------------- phase 3: warnings


@dataclass(slots=True)
class AisChange:
    """A warning raised or cleared for one target."""

    warning: str
    active: bool
    entity_id: str
    nearby: Nearby | None


@dataclass(slots=True)
class _Watch:
    """Per-target confirm/clear state."""

    near_since: float | None = None
    far_since: float | None = None
    last_seen: float = -math.inf
    reports: list[tuple[float, float]] | None = None
    closing_reports: int = 0
    last_closing: float | None = None


class AisWarningEvaluator:
    """Warning-only proximity and neighbour-drag checks; never part of the anchor alarm level."""

    def __init__(self) -> None:
        """Initialize."""
        self.active: dict[str, dict[str, Nearby]] = {w: {} for w in c.AIS_WARNINGS}
        self._state: dict[str, _Watch] = {}

    def is_on(self, warning: str) -> bool:
        """Whether any target has this warning active."""
        return bool(self.active[warning])

    def warned(self) -> set[str]:
        """Entity ids with any warning active."""
        return {entity_id for active in self.active.values() for entity_id in active}

    def reset(self) -> list[AisChange]:
        """Forget everything (not Anchored); returns the warnings that ended."""
        changes = [
            AisChange(warning, False, entity_id, item)
            for warning, active in self.active.items()
            for entity_id, item in active.items()
        ]
        for active in self.active.values():
            active.clear()
        self._state.clear()
        return changes

    def evaluate(
        self,
        now: float,
        view: list[Nearby],
        lagged: dict[str, SwingEstimate],
        proximity_m: float,
        margin_m: float,
    ) -> list[AisChange]:
        """Advance the confirm/clear timers; return raised and cleared warnings."""
        changes: list[AisChange] = []
        seen = {item.target.entity_id for item in view}
        for entity_id in list(self._state):
            if entity_id not in seen:
                # Hidden (silent ≥ 10 min, unavailable, gone): the warning ends. Its last distance
                # is no longer current, so the change carries none.
                del self._state[entity_id]
                for warning, active in self.active.items():
                    if active.pop(entity_id, None) is not None:
                        changes.append(AisChange(warning, False, entity_id, None))
        for item in view:
            state = self._state.setdefault(item.target.entity_id, _Watch())
            changes.extend(self._proximity(now, item, state, proximity_m))
            changes.extend(self._drag(item, state, lagged.get(item.target.mmsi), margin_m))
        return changes

    def _set(self, warning: str, item: Nearby, on: bool) -> list[AisChange]:
        active = self.active[warning]
        entity_id = item.target.entity_id
        if on:
            new = entity_id not in active
            active[entity_id] = item
            return [AisChange(warning, True, entity_id, item)] if new else []
        if active.pop(entity_id, None) is None:
            return []
        return [AisChange(warning, False, entity_id, item)]

    def _proximity(self, now: float, item: Nearby, state: _Watch, limit: float) -> list[AisChange]:
        active = item.target.entity_id in self.active[c.AIS_PROXIMITY]
        if not item.fresh:
            # Stale: an active warning stays latched, a new one cannot start.
            state.near_since = None
            return []
        if item.distance <= limit:
            state.far_since = None
            if state.near_since is None:
                state.near_since = now
            if active:
                self.active[c.AIS_PROXIMITY][item.target.entity_id] = item
                return []
            if now - state.near_since >= c.AIS_CONFIRM_S:
                return self._set(c.AIS_PROXIMITY, item, True)
            return []
        state.near_since = None
        if not active:
            return []
        if item.distance <= limit + c.AIS_CLEAR_MARGIN_M:
            state.far_since = None
            return []
        if state.far_since is None:
            state.far_since = now
        if now - state.far_since >= c.AIS_CLEAR_S:
            state.far_since = None
            return self._set(c.AIS_PROXIMITY, item, False)
        return []

    def _drag(
        self, item: Nearby, state: _Watch, estimate: SwingEstimate | None, margin: float
    ) -> list[AisChange]:
        t = item.target
        if not item.fresh or t.last_seen <= state.last_seen:
            return []
        state.last_seen = t.last_seen
        reports = state.reports if state.reports is not None else []
        reports.append((t.last_seen, item.distance))
        reports[:] = [r for r in reports if t.last_seen - r[0] <= c.AIS_DRAG_STALL_S]
        state.reports = reports
        window = [r for r in reports if t.last_seen - r[0] <= c.AIS_DRAG_CLOSING_WINDOW_S]
        closing = window[0][1] - item.distance >= c.AIS_DRAG_CLOSING_M
        if closing:
            state.last_closing = t.last_seen
        departure = None
        if estimate is not None and estimate.kind == KIND_SWING:
            departure = haversine(t.lat, t.lon, estimate.lat, estimate.lon) - estimate.radius
        if t.entity_id in self.active[c.AIS_NEIGHBOUR_DRAG]:
            back_inside = departure is not None and departure < margin / 2
            stalled = state.last_closing is None or t.last_seen - state.last_closing >= c.AIS_DRAG_STALL_S
            if back_inside or stalled:
                state.closing_reports = 0
                return self._set(c.AIS_NEIGHBOUR_DRAG, item, False)
            self.active[c.AIS_NEIGHBOUR_DRAG][t.entity_id] = item
            return []
        if departure is not None and departure >= margin and closing:
            state.closing_reports += 1
        else:
            state.closing_reports = 0
        if state.closing_reports >= c.AIS_DRAG_REPORTS:
            return self._set(c.AIS_NEIGHBOUR_DRAG, item, True)
        return []
