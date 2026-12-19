"""Time-weighted circular smoothing of wind direction."""

from __future__ import annotations

from collections import deque

from .geometry import normalize_bearing


def _shortest_turn(prev: float, new: float) -> float:
    """Signed turn from prev to new in (-180, 180]; an exact reversal turns clockwise."""
    delta = (new - prev) % 360.0
    if delta > 180.0:
        delta -= 360.0
    return delta


class WindSmoother:
    """Trailing time-weighted average of unwrapped wind directions."""

    def __init__(self, window: float = 120.0) -> None:
        """Initialize."""
        self.window = max(1.0, float(window))
        self._samples: deque[tuple[float, float]] = deque()

    def reset(self) -> None:
        """Forget history."""
        self._samples.clear()

    @property
    def has_data(self) -> bool:
        """True when at least one sample is known."""
        return bool(self._samples)

    def add(self, now: float, direction: float) -> None:
        """Add a valid direction observed at monotonic time now."""
        direction = normalize_bearing(direction)
        if self._samples:
            last_t, last_v = self._samples[-1]
            unwrapped = last_v + _shortest_turn(normalize_bearing(last_v), direction)
            if now <= last_t:
                self._samples[-1] = (last_t, unwrapped)
                return
        else:
            unwrapped = direction
        self._samples.append((now, unwrapped))

    def value(self, now: float) -> float | None:
        """Time-weighted mean over the trailing window, normalized to [0, 360)."""
        if not self._samples:
            return None
        start = now - self.window
        while len(self._samples) > 1 and self._samples[1][0] <= start:
            self._samples.popleft()
        total = 0.0
        weight = 0.0
        items = list(self._samples)
        for idx, (t, v) in enumerate(items):
            seg_start = max(t, start)
            seg_end = items[idx + 1][0] if idx + 1 < len(items) else now
            dur = seg_end - seg_start
            if dur > 0:
                total += v * dur
                weight += dur
        if weight <= 0:
            return normalize_bearing(items[-1][1])
        return normalize_bearing(total / weight)
