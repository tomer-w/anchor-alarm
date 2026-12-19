"""Effective safe-zone geometry: circle or sector unioned with an inner disk."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import math

from .geometry import angle_diff, normalize_bearing

SHAPE_CIRCLE = "circle"
SHAPE_WIND_SHAPED = "wind_shaped"


@dataclass(frozen=True, slots=True)
class ZoneDescriptor:
    """Parametric boundary used both for evaluation and rendering."""

    latitude: float
    longitude: float
    shape: str
    radius: float
    inner_radius: float = 0.0
    axis: float | None = None
    half_angle: float = 180.0
    warning_distance: float = 10.0

    @property
    def is_sector(self) -> bool:
        """True when the zone has sector edges."""
        return (
            self.shape == SHAPE_WIND_SHAPED
            and self.axis is not None
            and self.half_angle < 180.0
            and self.inner_radius < self.radius
        )

    @property
    def protected_radius(self) -> float:
        """Radius of the inner disk that suppresses position warnings."""
        if self.shape != SHAPE_WIND_SHAPED:
            return 0.0
        return min(self.inner_radius, self.radius)

    def as_dict(self) -> dict:
        """Serializable descriptor."""
        return asdict(self)

    def contains(self, rng: float, bearing: float | None) -> bool:
        """Return True if a point (range, bearing from center) is inside or on the zone."""
        if rng > self.radius:
            return False
        if not self.is_sector or bearing is None:
            return True
        if rng <= self.inner_radius:
            return True
        return angle_diff(bearing, self.axis) <= self.half_angle

    def distance_to_boundary(self, rng: float, bearing: float | None) -> float:
        """Distance (m) from the point to the nearest point of the actual exterior."""
        if not self.is_sector:
            return abs(self.radius - rng)
        b = 0.0 if bearing is None else bearing
        px = rng * math.sin(math.radians(b))
        py = rng * math.cos(math.radians(b))
        axis = self.axis
        lo = normalize_bearing(axis - self.half_angle)
        hi = normalize_bearing(axis + self.half_angle)
        candidates = [
            _arc_distance(px, py, rng, b, self.radius, axis, self.half_angle),
            _arc_distance(
                px,
                py,
                rng,
                b,
                self.inner_radius,
                normalize_bearing(axis + 180.0),
                180.0 - self.half_angle,
            ),
            _segment_distance(px, py, lo, self.inner_radius, self.radius),
            _segment_distance(px, py, hi, self.inner_radius, self.radius),
        ]
        return min(candidates)

    def in_warning(self, rng: float, bearing: float | None) -> bool:
        """Return True if the position is in the warning band or outside."""
        if not self.contains(rng, bearing):
            return True
        if rng <= self.protected_radius:
            return False
        return self.distance_to_boundary(rng, bearing) <= self.warning_distance


def _point(bearing: float, radius: float) -> tuple[float, float]:
    rad = math.radians(bearing)
    return radius * math.sin(rad), radius * math.cos(rad)


def _arc_distance(
    px: float, py: float, rng: float, b: float, radius: float, center: float, half: float
) -> float:
    if radius <= 0:
        return math.hypot(px, py)
    if rng > 0 and angle_diff(b, center) <= half:
        return abs(rng - radius)
    best = math.inf
    for edge in (center - half, center + half):
        ex, ey = _point(edge, radius)
        best = min(best, math.hypot(px - ex, py - ey))
    return best


def _segment_distance(px: float, py: float, bearing: float, r0: float, r1: float) -> float:
    ax, ay = _point(bearing, r0)
    bx, by = _point(bearing, r1)
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    if length2 == 0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))
