"""GPS freshness from the receiver's own clock, when the tracker reports one (no HA imports).

A tracker state can be rewritten without a new fix: a bridge may replay cached values, and a
report alone says nothing about the GPS. When the tracker exposes the receiver's time of fix,
only a new distinct receiver time counts as a fresh fix.
"""

from __future__ import annotations

from datetime import datetime
import math
from typing import Any

DAY_MS = 86_400_000
# A utc_time this much lower than the previous one wrapped past UTC midnight.
ROLLOVER_MIN_DROP_MS = DAY_MS // 2
# Reports without a receiver time for this long switch freshness back to report time.
MISSING_FALLBACK_S = 60.0

SOURCE_RECEIVER = "receiver_clock"
SOURCE_REPORT = "report_time"

VERDICT_ADVANCED = "advanced"
VERDICT_FIRST = "first"
VERDICT_REPEATED = "repeated"
VERDICT_BACKWARDS = "backwards"
VERDICT_MISSING = "missing"
VERDICT_FELL_BACK = "fell_back_to_report_time"
VERDICT_NONE = "no_receiver_clock"
FRESH_VERDICTS = {VERDICT_ADVANCED, VERDICT_FIRST, VERDICT_NONE, VERDICT_FELL_BACK}


def receiver_time(attributes: dict[str, Any]) -> tuple[str, float] | None:
    """Return (kind, value) of the receiver time in a tracker's attributes, or None.

    `utc_time` (Victron): milliseconds since UTC midnight; 0 is valid.
    `last_fix_at` (NMEA 2000 PGN 129029): ISO 8601 UTC time of the fix.
    """
    utc = attributes.get("utc_time")
    if (
        isinstance(utc, int | float)
        and not isinstance(utc, bool)
        and math.isfinite(utc)
        and 0 <= utc < DAY_MS
    ):
        return "utc_time", float(utc)
    fix = attributes.get("last_fix_at")
    if isinstance(fix, str):
        try:
            parsed = datetime.fromisoformat(fix)
        except ValueError:
            return None
        if parsed.tzinfo is not None:
            return "last_fix_at", parsed.timestamp()
    return None


class ReceiverClock:
    """Decide whether a tracker report carries a new fix, from its receiver time."""

    def __init__(self) -> None:
        """Initialize."""
        self._last: tuple[str, float] | None = None
        self._last_seen: float | None = None
        self.active = False
        self.last_verdict: str | None = None
        self.fallbacks = 0
        self.returns = 0

    @property
    def source(self) -> str:
        """Freshness source currently in use."""
        return SOURCE_RECEIVER if self.active else SOURCE_REPORT

    def fix_lost(self) -> None:
        """The tracker has no position; the next report decides the source again.

        The last receiver time is kept, so a replay of it after a reconnect is still a repeat.
        """
        self.active = False

    def fallback_due(self, now: float) -> bool:
        """True when the receiver time has been missing long enough to use report time."""
        return (
            self.active
            and self.last_verdict == VERDICT_MISSING
            and self._last_seen is not None
            and now - self._last_seen >= MISSING_FALLBACK_S
        )

    def observe(self, value: tuple[str, float] | None, now: float) -> str:
        """Classify one tracker report that has a position (`now` in monotonic seconds)."""
        if value is None:
            if not self.active:
                verdict = VERDICT_NONE
            elif self._last_seen is not None and now - self._last_seen >= MISSING_FALLBACK_S:
                # Reports keep coming without a receiver time: trust report time again.
                self.active = False
                self.fallbacks += 1
                verdict = VERDICT_FELL_BACK
            else:
                # A receiver time that vanished while the fix stays is not evidence of a new fix.
                verdict = VERDICT_MISSING
            self.last_verdict = verdict
            return verdict
        if not self.active and self.fallbacks > self.returns:
            self.returns += 1
        self.active = True
        self._last_seen = now
        last = self._last
        self._last = value
        if last is None or last[0] != value[0]:
            # Nothing to compare with (start-up or another kind): accept this one sample only.
            verdict = VERDICT_FIRST
        elif value[1] > last[1]:
            verdict = VERDICT_ADVANCED
        elif value[1] == last[1]:
            verdict = VERDICT_REPEATED
        elif value[0] == "utc_time" and last[1] - value[1] >= ROLLOVER_MIN_DROP_MS:
            verdict = VERDICT_ADVANCED
        else:
            verdict = VERDICT_BACKWARDS
        self.last_verdict = verdict
        return verdict
