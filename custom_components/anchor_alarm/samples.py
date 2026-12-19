"""Bounded per-session position sample buffer (pure)."""

from __future__ import annotations

from collections import deque
from typing import Any

from .const import SAMPLE_INTERVAL_S, SAMPLE_MAX_AGE_S, SAMPLE_MAX_COUNT


class SampleBuffer:
    """Cadence-limited, age- and count-bounded list of position samples.

    Each sample is ``[seq, ts, lat, lon, accuracy, flags]`` where ``ts`` is a UNIX
    timestamp and ``flags`` is a string of markers: ``b`` break before this sample
    (gap/restart), ``l`` low accuracy, ``g`` GPS used instead of bow.
    """

    def __init__(
        self,
        session_id: str | None = None,
        interval: float = SAMPLE_INTERVAL_S,
        max_age: float = SAMPLE_MAX_AGE_S,
        max_count: int = SAMPLE_MAX_COUNT,
    ) -> None:
        """Initialize."""
        self.session_id = session_id
        self.interval = interval
        self.max_age = max_age
        self.max_count = max_count
        self.samples: deque[list[Any]] = deque()
        self.next_seq = 1
        self._pending_break = True
        self.dirty = False

    def reset(self, session_id: str | None) -> None:
        """Clear for a new (or no) session."""
        self.session_id = session_id
        self.samples.clear()
        self._pending_break = True
        self.dirty = True

    def mark_break(self) -> None:
        """Next sample starts a new track segment."""
        self._pending_break = True

    def add(
        self,
        ts: float,
        lat: float,
        lon: float,
        accuracy: float | None = None,
        low_accuracy: bool = False,
        gps_fallback: bool = False,
    ) -> bool:
        """Add a sample if the cadence allows; return True if stored."""
        if self.samples and ts - self.samples[-1][1] < self.interval:
            return False
        flags = ""
        if self._pending_break:
            flags += "b"
        if low_accuracy:
            flags += "l"
        if gps_fallback:
            flags += "g"
        acc = None if accuracy is None else round(float(accuracy), 1)
        self.samples.append([self.next_seq, ts, round(lat, 7), round(lon, 7), acc, flags])
        self.next_seq += 1
        self._pending_break = False
        self.trim(ts)
        self.dirty = True
        return True

    def trim(self, now_ts: float) -> None:
        """Drop samples older than max age or beyond max count."""
        while self.samples and (
            len(self.samples) > self.max_count or now_ts - self.samples[0][1] > self.max_age
        ):
            self.samples.popleft()

    @property
    def oldest_seq(self) -> int | None:
        """Oldest retained sequence number."""
        return self.samples[0][0] if self.samples else None

    def since(self, seq: int | None) -> list[list[Any]]:
        """Samples newer than seq (all when None)."""
        if seq is None:
            return list(self.samples)
        return [s for s in self.samples if s[0] > seq]

    def as_dict(self) -> dict[str, Any]:
        """Serialize."""
        return {
            "session_id": self.session_id,
            "next_seq": self.next_seq,
            "samples": list(self.samples),
        }

    def load(self, data: dict[str, Any], session_id: str | None, now_ts: float) -> None:
        """Restore if the stored session matches; otherwise start empty."""
        self.reset(session_id)
        self.dirty = False
        if not data or session_id is None or data.get("session_id") != session_id:
            return
        self.next_seq = int(data.get("next_seq", 1))
        for item in data.get("samples", []):
            if isinstance(item, list) and len(item) == 6:
                self.samples.append(item)
        self.trim(now_ts)
        self._pending_break = True
