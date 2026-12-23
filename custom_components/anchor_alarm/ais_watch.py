"""AIS nearby vessels: Home Assistant glue for one boat (see docs/design-ais.md)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import Event, EventStateChangedData, HomeAssistant, State, callback
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    TrackStates,
    async_track_state_change_filtered,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

from . import const as c
from .ais import (
    AGE_STALE,
    STRIDE,
    AisChange,
    AisHistory,
    AisIndex,
    AisWarningEvaluator,
    DisplayCircle,
    Nearby,
    SwingEstimate,
    age_class,
    display_swing,
    estimate_swing,
)
from .ais_adapter import is_ais_tracker, parse_mmsi, parse_target

if TYPE_CHECKING:
    from .runtime import BoatRuntime

_LOGGER = logging.getLogger(__name__)

STATUS_NONE = "none"
STATUS_OK = "ok"
STATUS_STALE = "stale"


def _round(value: float | None, digits: int = 0) -> float | None:
    if value is None:
        return None
    return round(value, digits) if digits else round(value)


class AisWatch:
    """AIS targets around one boat: index, range filter, history and map payload."""

    def __init__(self, hass: HomeAssistant, runtime: BoatRuntime) -> None:
        """Initialize."""
        self.hass = hass
        self.runtime = runtime
        self.signal = f"{c.DOMAIN}_ais_{runtime.entry.entry_id}"
        self.index = AisIndex()
        self.history = AisHistory()
        self.view: list[Nearby] = []
        self.tracked: list[Nearby] = []
        self.in_range = 0
        self.view_revision = 0
        self.now_ts = 0.0
        self._view_key: tuple = ()
        # mmsi -> estimate for display (all samples) and lagged for drag detection, with cache keys.
        self.circles: dict[str, DisplayCircle] = {}
        self.lagged: dict[str, SwingEstimate] = {}
        self._circle_keys: dict[str, tuple] = {}
        self.warnings = AisWarningEvaluator()
        # Set by the AIS notifications switch; warnings and the event still work when muted.
        self.notify_enabled = True
        self._announced: set[tuple[str, str]] = set()
        self._cleared_at: dict[str, float] = {}
        self._unsubs: list[Callable[[], None]] = []

    # ------------------------------------------------------------------ options
    def _option(self, key: str) -> Any:
        return self.runtime.entry.options.get(key, c.DEFAULTS.get(key))

    @property
    def range_m(self) -> float:
        """Display range in metres."""
        return float(self._option(c.CONF_AIS_RANGE))

    @property
    def max_targets(self) -> int:
        """Number of nearest boats shown and tracked."""
        return int(self._option(c.CONF_AIS_MAX_TARGETS))

    def own_mmsi(self) -> set[str]:
        """Our own MMSI, when the own tracker reports an ``mmsi`` attribute."""
        own: set[str] = set()
        state = self.hass.states.get(self.runtime.tracker)
        if state is not None and (mmsi := parse_mmsi(state.attributes.get("mmsi"))):
            own.add(mmsi)
        return own

    # ------------------------------------------------------------------ lifecycle
    async def async_setup(self) -> None:
        """Index current AIS trackers and follow their changes."""
        for state in self.hass.states.async_all("device_tracker"):
            self._apply_state(state.entity_id, state)
        tracker = async_track_state_change_filtered(
            self.hass, TrackStates(False, set(), {"device_tracker"}), self._state_changed
        )
        self._unsubs.append(tracker.async_remove)
        self._unsubs.append(
            async_track_time_interval(
                self.hass, self._async_tick, timedelta(seconds=c.AIS_TICK_S), name=f"{c.DOMAIN} AIS"
            )
        )
        _LOGGER.debug("AIS watch started: targets=%d", len(self.index.targets))
        self.tick()

    def async_unload(self) -> None:
        """Stop following trackers and drop all in-memory AIS data."""
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        self.index.clear()
        self.history.reset(None)
        self.warnings.reset()

    @callback
    def _state_changed(self, event: Event[EventStateChangedData]) -> None:
        self._apply_state(event.data["entity_id"], event.data["new_state"])

    @callback
    def _apply_state(self, entity_id: str, state: State | None) -> None:
        if entity_id == self.runtime.tracker:
            return
        if state is None or not is_ais_tracker(state.attributes):
            self.index.remove(entity_id)
            return
        target = parse_target(state)
        if target is None:
            self.index.remove(entity_id)
        else:
            self.index.update(target)

    async def _async_tick(self, _now: datetime) -> None:
        self.tick()

    # ------------------------------------------------------------------ evaluation
    @callback
    def tick(self, now: float | None = None) -> None:
        """Refresh the nearby view and history; publish when something changed."""
        self.now_ts = dt_util.utcnow().timestamp() if now is None else now
        snap = self.runtime.snapshot
        own = self.own_mmsi()
        if snap.bow_lat is None or snap.bow_lon is None:
            in_range: list[Nearby] = []
        else:
            in_range = self.index.nearby(
                snap.bow_lat,
                snap.bow_lon,
                self.now_ts,
                self.range_m,
                exclude_mmsi=own,
                exclude_entities={self.runtime.tracker},
            )
        self.in_range = len(in_range)
        # Tracked boats get history, estimates and warnings; the nearest of them are shown.
        tracked = in_range[: c.AIS_TRACKED_MAX]
        view = tracked[: self.max_targets]
        self.view = view
        self.tracked = tracked
        self._record_history(tracked)
        self._estimate(tracked)
        key = tuple((n.target, round(n.distance), self.circles.get(n.target.mmsi)) for n in view)
        if key != self._view_key:
            self._view_key = key
            self.view_revision += 1
        self._warn(self._warning_candidates(tracked))
        async_dispatcher_send(self.hass, self.signal)

    def _warning_candidates(self, tracked: list[Nearby]) -> list[Nearby]:
        """Tracked boats plus warned boats that left them, seen at their current position.

        A warned boat that drifts out of range or out of the tracked set keeps its clear hold;
        only a hidden one (silent ≥ 10 min, unavailable, gone) ends the warning at once.
        """
        snap = self.runtime.snapshot
        if snap.bow_lat is None or snap.bow_lon is None:
            return tracked
        present = {n.target.entity_id for n in tracked}
        extra = []
        for entity_id in sorted(self.warnings.warned() - present):
            if (item := self.index.locate(entity_id, snap.bow_lat, snap.bow_lon, self.now_ts)) is not None:
                extra.append(item)
        return tracked + extra

    # ------------------------------------------------------------------ warnings (phase 3)
    def _warn(self, view: list[Nearby]) -> None:
        """Warning-only checks while Anchored; never touches the anchor alarm level."""
        if self.runtime.snapshot.mode == c.MODE_ANCHORED:
            changes = self.warnings.evaluate(
                self.now_ts,
                view,
                self.lagged,
                float(self._option(c.CONF_AIS_PROXIMITY)),
                float(self._option(c.CONF_AIS_DRAG_MARGIN)),
            )
            self._handle_changes(changes, notify=True)
        else:
            self._handle_changes(self.warnings.reset(), notify=False)
            self._announced.clear()
        horizon = self.now_ts - c.AIS_NOTIFY_COOLDOWN_S
        self._cleared_at = {k: v for k, v in self._cleared_at.items() if v > horizon}

    def _handle_changes(self, changes: list[AisChange], notify: bool) -> None:
        raised: list[AisChange] = []
        cleared_announced = False
        for change in changes:
            _LOGGER.debug("AIS warning %s %s", change.warning, "raised" if change.active else "cleared")
            self.hass.bus.async_fire(
                c.EVENT_AIS_WARNING,
                {
                    "entry_id": self.runtime.entry.entry_id,
                    "warning": change.warning,
                    "active": change.active,
                    "target_entity_id": change.entity_id,
                    # In the user's length unit; None when the boat was lost (no current position).
                    "distance": self.runtime.length_value(change.nearby.distance) if change.nearby else None,
                    "distance_unit": self.runtime.length_unit,
                },
            )
            key = (change.warning, change.entity_id)
            if change.active:
                cooled = (
                    self.now_ts - self._cleared_at.get(change.entity_id, -1e18) >= c.AIS_NOTIFY_COOLDOWN_S
                )
                if notify and self.notify_enabled and cooled:
                    raised.append(change)
                    self._announced.add(key)
            else:
                self._cleared_at[change.entity_id] = self.now_ts
                if key in self._announced:
                    self._announced.discard(key)
                    cleared_announced = True
        all_clear = not any(self.warnings.is_on(w) for w in c.AIS_WARNINGS)
        if notify and (raised or (cleared_announced and all_clear and not self._announced)):
            self.runtime.entry.async_create_background_task(
                self.hass, self._async_notify(raised, all_clear and not raised), f"{c.DOMAIN}_ais_notify"
            )

    def vessel_text(self, item: Nearby) -> str:
        """Name for notifications: broadcast name, else the MMSI."""
        return item.target.name or f"MMSI {item.target.mmsi}"

    async def _async_notify(self, raised: list[AisChange], all_clear: bool) -> None:
        notifier = self.runtime.notifier
        parts: list[str] = []
        for change in raised:
            item = change.nearby
            assert item is not None
            if change.warning == c.AIS_PROXIMITY:
                parts.append(
                    await notifier.async_text(
                        "notify_ais_proximity",
                        vessel=self.vessel_text(item),
                        distance=self.runtime.fmt_length(item.distance),
                        bearing=_round(item.bearing) if item.bearing is not None else "?",
                    )
                )
            else:
                parts.append(
                    await notifier.async_text(
                        "notify_ais_drag",
                        vessel=self.vessel_text(item),
                        distance=self.runtime.fmt_length(item.distance),
                    )
                )
        if all_clear:
            parts.append(await notifier.async_text("notify_ais_clear"))
        if not parts:
            return
        event = ",".join(sorted({c.warning for c in raised})) or "ais_clear"
        # Warning level only: never the critical payload, repeats or snooze.
        await notifier.async_send("\n".join(parts), False, event=event)

    def warning_attrs(self, warning: str) -> dict[str, Any]:
        """Binary sensor attributes: triggering targets and the nearest distance."""
        active = self.warnings.active[warning]
        distances = [item.distance for item in active.values()]
        return {
            "targets": sorted(active),
            "nearest_distance": self.runtime.length_value(min(distances)) if distances else None,
            "distance_unit": self.runtime.length_unit,
        }

    def _record_history(self, tracked: list[Nearby]) -> None:
        engine = self.runtime.engine
        session_id = self.runtime.snapshot.session_id if engine.armed else None
        if session_id != self.history.session_id:
            self.history.reset(session_id)
        if session_id is None:
            return
        nearest = {n.target.mmsi for n in tracked}
        for item in tracked:
            self.history.record(item.target, nearest, c.AIS_TRACKED_MAX)
        self.history.trim(self.now_ts)

    def reference_rode(self) -> float:
        """Rode assumed for neighbours: our suggested rode (as the sensor shows), else ours, else a default."""
        snap = self.runtime.snapshot
        if snap.suggested_rode:
            return float(snap.suggested_rode)
        if snap.mode == c.MODE_ANCHORED and snap.rode:
            return float(snap.rode)
        return c.AIS_DEFAULT_RODE_M

    def _estimate(self, view: list[Nearby]) -> None:
        """Swing circles of the tracked boats, recomputed only when their inputs changed."""
        rode = round(self.reference_rode(), 1)
        circles: dict[str, DisplayCircle] = {}
        lagged: dict[str, SwingEstimate] = {}
        keys: dict[str, tuple] = {}
        # The lag window slides with time, so cached estimates also expire every sample interval.
        bucket = int(self.now_ts // c.AIS_SAMPLE_INTERVAL_S)
        for item in view:
            t = item.target
            track = self.history.tracks.get(t.mmsi)
            size = len(track) if track is not None else 0
            last = track.rows[-STRIDE] if size else None
            key = (last, size, rode, t.nav_status, t.length, t.sog, t.heading, t.lat, t.lon, bucket)
            if self._circle_keys.get(t.mmsi) == key:
                if t.mmsi in self.circles:
                    circles[t.mmsi] = self.circles[t.mmsi]
                if t.mmsi in self.lagged:
                    lagged[t.mmsi] = self.lagged[t.mmsi]
            else:
                samples = (
                    self.history.samples(
                        t.mmsi, self.now_ts - c.AIS_ESTIMATE_WINDOW_S - c.AIS_ESTIMATE_LAG_S, self.now_ts
                    )
                    if size
                    else []
                )
                est = display_swing(
                    samples, t.nav_status, t.sog, t.heading, t.lat, t.lon, t.length, rode, self.now_ts
                )
                if est is not None:
                    circles[t.mmsi] = est
                lag = estimate_swing(samples, t.nav_status, t.length, rode, self.now_ts, c.AIS_ESTIMATE_LAG_S)
                if lag is not None:
                    lagged[t.mmsi] = lag
            keys[t.mmsi] = key
        self.circles, self.lagged, self._circle_keys = circles, lagged, keys

    # ------------------------------------------------------------------ outputs
    @property
    def nearest(self) -> Nearby | None:
        """Closest target in range, if any, including one that has gone quiet but is not hidden."""
        return min(self.tracked, key=lambda n: n.distance) if self.tracked else None

    @property
    def status(self) -> str:
        """``none``, ``ok`` or ``stale`` (every shown target is faded)."""
        if not self.view:
            return STATUS_NONE
        if all(age_class(n.age) == AGE_STALE for n in self.view):
            return STATUS_STALE
        return STATUS_OK

    def target_payload(self, item: Nearby) -> dict[str, Any]:
        """One target for the map card."""
        t = item.target
        return {
            "id": t.entity_id,
            "mmsi": t.mmsi,
            "lat": round(t.lat, 6),
            "lon": round(t.lon, 6),
            "hdg": _round(t.heading),
            "cog": _round(t.cog),
            "sog": _round(t.sog, 1),
            "seen": round(t.last_seen, 1),
            "name": t.name,
            "len": _round(t.length, 1),
            "nav": t.nav_status,
            "dist": _round(item.distance),
            "brg": _round(item.bearing),
            "circle": self._circle_payload(t.mmsi),
        }

    def _circle_payload(self, mmsi: str) -> dict[str, Any] | None:
        est = self.circles.get(mmsi)
        if est is None:
            return None
        return {
            "lat": round(est.lat, 6),
            "lon": round(est.lon, 6),
            "r": round(est.radius, 1),
            "kind": est.kind,
            "conf": est.confidence,
        }

    def map_payload(
        self,
        can_read: Callable[[str], bool],
        rev: int | None,
        since_seq: int | None,
        epoch: int | None,
    ) -> dict[str, Any]:
        """AIS part of the ``map_positions`` response."""
        history = self.history
        replace = epoch != history.epoch or since_seq is None or since_seq >= history.next_seq
        rows = history.since(None if replace else since_seq)
        readable: dict[str, bool] = {}
        names: dict[str, str | None] = {}
        for mmsi, track in history.tracks.items():
            readable[mmsi] = track.entity_id is not None and can_read(track.entity_id)
            if readable[mmsi]:
                names[mmsi] = track.name
        result: dict[str, Any] = {
            "ais_enabled": True,
            # AIS trackers currently known; with none, the card shows no AIS controls at all.
            "ais_sources": len(self.index.targets),
            "ais_status": self.status,
            "ais_rev": self.view_revision,
            "ais_now": round(self.now_ts, 1),
            "ais_epoch": history.epoch,
            "ais_replace": replace,
            "ais_samples": [row for row in rows if readable.get(str(row[2]))],
            "ais_names": names,
            "ais_max_age": history.max_age,
            "ais_in_range": self.in_range,
            # Tracked for history and warnings but hidden by the display cap: the card skips their history.
            "ais_capped": sorted({n.target.mmsi for n in self.tracked} - {n.target.mmsi for n in self.view}),
            "ais_warnings": {w: len(self.warnings.active[w]) for w in c.AIS_WARNINGS},
        }
        if rev != self.view_revision:
            result["ais"] = [self.target_payload(n) for n in self.view if can_read(n.target.entity_id)]
        return result

    def diagnostics(self) -> dict[str, Any]:
        """Counts only: no MMSIs, names or positions."""
        return {
            "indexed": len(self.index.targets),
            "in_range": self.in_range,
            "tracked": len(self.tracked),
            "shown": len(self.view),
            "stale": sum(1 for n in self.view if age_class(n.age) == AGE_STALE),
            "history_boats": len(self.history.tracks),
            "history_rows": self.history.row_count,
            "circles": len(self.circles),
            "proximity_active": len(self.warnings.active[c.AIS_PROXIMITY]),
            "neighbour_drag_active": len(self.warnings.active[c.AIS_NEIGHBOUR_DRAG]),
            "notifications": self.notify_enabled,
        }
