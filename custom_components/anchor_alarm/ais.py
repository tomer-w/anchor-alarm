"""AIS nearby vessels: target index, range filter and in-memory history (pure, no HA imports)."""

from __future__ import annotations

from array import array
from dataclasses import dataclass
import math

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
        limit: int,
        exclude_mmsi: set[str] | frozenset[str] = frozenset(),
        exclude_entities: set[str] | frozenset[str] = frozenset(),
    ) -> list[Nearby]:
        """Targets within range, not hidden, nearest first, capped to ``limit``."""
        found: list[Nearby] = []
        for target in self.targets.values():
            if target.mmsi in exclude_mmsi or target.entity_id in exclude_entities:
                continue
            age = max(0.0, now - target.last_seen)
            if age >= c.AIS_HIDE_S:
                continue
            distance = haversine(lat, lon, target.lat, target.lon)
            if distance > range_m:
                continue
            found.append(Nearby(target, distance, initial_bearing(lat, lon, target.lat, target.lon), age))
        found.sort(key=lambda n: n.distance)
        return found[: max(0, limit)]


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
        # Bumped when rows disappear other than by age, so readers must start over.
        self.epoch = 0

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
KIND_FOOTPRINT = "footprint"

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
    recent = [s[4] for s in samples if s[0] >= now - c.AIS_ANCHORED_WINDOW_S and not math.isnan(s[4])]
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
    if not is_anchored(samples, nav_status, now):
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
    lat = sum(s[1] for s in used) / len(used)
    lon = sum(s[2] for s in used) / len(used)
    spread = _percentile([haversine(lat, lon, s[1], s[2]) for s in used], 0.9)
    return SwingEstimate(lat, lon, max(c.AIS_FOOTPRINT_MIN_M, spread + half), KIND_FOOTPRINT)
