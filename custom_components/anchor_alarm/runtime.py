"""Per-boat runtime: wires HA inputs, the pure engine, storage and notifications."""

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta
import logging
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EVENT_SERVICE_REGISTERED, EVENT_SERVICE_REMOVED, UnitOfLength
from homeassistant.core import Context, Event, HomeAssistant, State, callback
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_state_report_event,
    async_track_time_change,
    async_track_time_interval,
)
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from . import const as c
from .ais_watch import AisWatch
from .engine import CommandError, WatchEngine
from .inputs import is_unitless, numeric_reading, tracker_position, tracker_sog
from .models import Session, Settings, Snapshot
from .notifications import NotificationDispatcher
from .receiver_clock import (
    FRESH_VERDICTS,
    MISSING_FALLBACK_S,
    VERDICT_FELL_BACK,
    ReceiverClock,
    receiver_time,
)
from .samples import SampleBuffer
from .storage import CHECKPOINT_DELAY, CorruptStore, samples_store, session_store

_LOGGER = logging.getLogger(__name__)
_monotonic = time.monotonic
DECISION_HISTORY_SIZE = 32
DECISION_TRACE_INTERVAL = 10
FOOT_M = 0.3048


@callback
def _is_notify_event(event_data: Mapping[str, Any]) -> bool:
    return event_data.get("domain") == "notify"


DATA_FALLBACKS = {
    "direction_unavailable",
    "direction_stale",
    "speed_unavailable",
    "speed_stale",
    "low_wind",
}

type AnchorConfigEntry = ConfigEntry[BoatRuntime]


def _float(options: dict[str, Any], key: str) -> float:
    value = options.get(key, c.DEFAULTS.get(key))
    return float(value) if value is not None else 0.0


def settings_from_entry(entry: ConfigEntry) -> Settings:
    """Build engine settings from config entry data + options."""
    data = {**entry.data, **entry.options}
    decl = data.get(c.CONF_MANUAL_DECLINATION)
    return Settings(
        roller_height=_float(data, c.CONF_ROLLER_HEIGHT),
        bow_offset=_float(data, c.CONF_BOW_OFFSET),
        warning_margin=_float(data, c.CONF_WARNING_MARGIN),
        critical_margin=_float(data, c.CONF_CRITICAL_MARGIN),
        target_scope=_float(data, c.CONF_TARGET_SCOPE),
        sog_threshold=_float(data, c.CONF_SOG_THRESHOLD),
        awa_limit=_float(data, c.CONF_AWA_LIMIT),
        wind_shift_limit=_float(data, c.CONF_WIND_SHIFT_LIMIT),
        min_wind=_float(data, c.CONF_MIN_WIND),
        sustain=_float(data, c.CONF_SUSTAIN),
        accuracy_limit=_float(data, c.CONF_ACCURACY_LIMIT),
        stale_warn=_float(data, c.CONF_STALE_WARN),
        stale_crit=_float(data, c.CONF_STALE_CRIT),
        marina_radius=_float(data, c.CONF_MARINA_RADIUS),
        zone_shape=data.get(c.CONF_ZONE_SHAPE, c.SHAPE_CIRCLE),
        half_angle=_float(data, c.CONF_HALF_ANGLE),
        direction_mode=data.get(c.CONF_DIRECTION_MODE),
        smoothing_window=_float(data, c.CONF_SMOOTHING),
        inner_radius=_float(data, c.CONF_INNER_RADIUS),
        manual_declination=None if decl in (None, "") else float(decl),
        has_depth=bool(data.get(c.CONF_DEPTH)),
        has_wind_speed=bool(data.get(c.CONF_WIND_SPEED)),
        has_awa=bool(data.get(c.CONF_AWA)),
        has_wind_dir=bool(data.get(c.CONF_WIND_DIR)),
        has_sog=bool(data.get(c.CONF_SOG)),
        has_heading=bool(data.get(c.CONF_HEADING)),
        has_variation=bool(data.get(c.CONF_VARIATION)),
    )


def input_entities(entry: ConfigEntry) -> dict[str, str]:
    """Map engine input key -> entity_id for configured optional inputs."""
    data = {**entry.data, **entry.options}
    return {key: data[conf] for conf, key in c.INPUT_KEYS.items() if data.get(conf)}


def _fmt(value: float | None, digits: int = 0) -> str:
    if value is None:
        return "?"
    return f"{value:.{digits}f}"


def notification_reasons(reasons: list[str]) -> list[str]:
    """Drop reasons another active reason already implies, so a message names each problem once."""
    active = set(reasons)
    if c.REASON_POSITION_CRITICAL in active:
        active -= {c.REASON_POSITION_PENDING, c.REASON_POSITION_WARNING}
    if c.REASON_POSITION_PENDING in active:
        active.discard(c.REASON_POSITION_WARNING)
    if c.REASON_COMBINED in active:
        active -= {c.REASON_DRAG, c.REASON_AWA, c.REASON_WIND_SHIFT}
    if active & {c.REASON_GPS_LOST, c.REASON_GPS_UNAVAILABLE}:
        active.discard(c.REASON_GPS_STALE)
    if c.REASON_GPS_LOST in active:
        active.discard(c.REASON_GPS_UNAVAILABLE)
    return [r for r in reasons if r in active]


def _rounded(value: float | None) -> float | None:
    return round(value, 1) if value is not None else None


class BoatRuntime:
    """Runtime for one boat (config entry)."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialize."""
        self.hass = hass
        self.entry = entry
        self.engine = WatchEngine(settings_from_entry(entry))
        self.samples = SampleBuffer()
        self.receiver_clock = ReceiverClock()
        self.stale_reports = 0
        self.notifier = NotificationDispatcher(hass, self)
        self.signal = f"{c.DOMAIN}_update_{entry.entry_id}"
        self._store = session_store(hass, entry.entry_id)
        self._samples_store = samples_store(hass, entry.entry_id)
        self._unsubs: list[Callable[[], None]] = []
        self._prev: Snapshot = Snapshot()
        self._recent_decisions: deque[dict[str, Any]] = deque(maxlen=DECISION_HISTORY_SIZE)
        self._last_decision_trace = float("-inf")
        self._last_confirmation_counts: tuple[int | float | None, ...] = ()
        self._last_traced_freshness: str | None = None
        self._suppressed_evaluations = 0
        self._episode = 0
        self._critical_episode: int | None = None
        self._announced = c.LEVEL_OFF
        self.snoozed_until: datetime | None = None
        self._snooze_cancel: Callable[[], None] | None = None
        self._sampled_seq = -1
        self._fallback_notified = False
        self._startup_quiet = True
        self._heartbeat_date: str | None = None
        self.store_fault: str | None = None
        self.samples_fault: str | None = None
        self.unavailable_inputs: dict[str, str] = {}
        self.unitless_inputs: dict[str, str] = {}
        self.listeners_ready = False
        self.signature: tuple = ()
        self.clock: Callable[[], float] = _monotonic
        self.ais: AisWatch | None = None

    @property
    def ais_enabled(self) -> bool:
        """True when the AIS nearby-vessels layer is switched on."""
        return bool(self.entry.options.get(c.CONF_AIS_ENABLED))

    # ------------------------------------------------------------------ props
    @property
    def boat_name(self) -> str:
        """Boat name."""
        return self.entry.data.get(c.CONF_BOAT_NAME) or self.entry.title

    @property
    def tracker(self) -> str:
        """Selected tracker entity id."""
        return self.entry.data[c.CONF_TRACKER]

    @property
    def snapshot(self) -> Snapshot:
        """Latest snapshot."""
        return self.engine.snapshot

    @property
    def watch_fault(self) -> bool:
        """True when durable state or inputs have a problem."""
        return bool(self.store_fault or self.unavailable_inputs)

    def now(self) -> float:
        """Monotonic seconds."""
        return self.clock()

    def fmt_length(self, value: float | None) -> str:
        """Format a length in metres in Home Assistant's unit system (m or ft)."""
        if value is None:
            return "?"
        if self.hass.config.units.length_unit == UnitOfLength.MILES:
            return f"{value / FOOT_M:.0f} ft"
        return f"{value:.0f} m"

    @property
    def length_unit(self) -> str:
        """Length unit shown to the user: ``ft`` on US installs, else ``m``."""
        return (
            UnitOfLength.FEET
            if self.hass.config.units.length_unit == UnitOfLength.MILES
            else UnitOfLength.METERS
        )

    def length_value(self, value: float | None) -> int | None:
        """A length in metres as a whole number in ``length_unit``."""
        if value is None:
            return None
        return round(value / FOOT_M) if self.length_unit == UnitOfLength.FEET else round(value)

    # ------------------------------------------------------------------ setup
    async def async_setup(self) -> None:
        """Load state and subscribe to inputs."""
        try:
            data = await self._store.async_load()
            if data:
                self.engine.session = Session.from_dict(data)
            _LOGGER.debug("Session store load: outcome=%s", "loaded" if data else "empty")
            ir.async_delete_issue(self.hass, c.DOMAIN, f"corrupt_store_{self.entry.entry_id}")
        except (CorruptStore, ValueError, TypeError, HomeAssistantError) as err:
            self.store_fault = f"load: {type(err).__name__}"
            _LOGGER.error("Anchor watch session could not be loaded (%s)", type(err).__name__)
            ir.async_create_issue(
                self.hass,
                c.DOMAIN,
                f"corrupt_store_{self.entry.entry_id}",
                is_fixable=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key="corrupt_store",
                translation_placeholders={"boat": self.boat_name, "error": type(err).__name__},
            )
        now = self.now()
        utc = dt_util.utcnow()
        self.engine.restore(now, utc)
        _LOGGER.debug(
            "Session restore: mode=%s armed=%s latched=%s",
            self.engine.session.mode,
            self.engine.armed,
            self.engine.session.position_critical,
        )
        try:
            sample_data = await self._samples_store.async_load()
            _LOGGER.debug("Sample store load: outcome=%s", "loaded" if sample_data else "empty")
        except (CorruptStore, HomeAssistantError, ValueError) as err:
            self.samples_fault = f"load: {type(err).__name__}"
            _LOGGER.warning("Map history could not be loaded (%s)", type(err).__name__)
            sample_data = None
        if self.engine.armed:
            self.samples.load(sample_data or {}, self.engine.session.session_id, utc.timestamp())
        else:
            self.samples.reset(None)
        _LOGGER.debug("Map history restore: samples=%d", len(self.samples.samples))

        self._read_initial_states(now)
        self._subscribe()
        self._unsubs.append(
            async_track_time_interval(
                self.hass, self._async_tick, timedelta(seconds=1), name=f"{c.DOMAIN} tick"
            )
        )
        self._setup_heartbeat()
        self._unsubs.append(
            self.hass.bus.async_listen(
                EVENT_SERVICE_REGISTERED, self._notify_services_changed, event_filter=_is_notify_event
            )
        )
        self._unsubs.append(
            self.hass.bus.async_listen(
                EVENT_SERVICE_REMOVED, self._notify_services_changed, event_filter=_is_notify_event
            )
        )
        self.listeners_ready = True

        now = self.now()
        snap = self.engine.evaluate(now)
        self._trace_decision(self._prev, snap, now, "startup")
        self._prev = snap
        self._announced = snap.level
        self.check_notify_targets()
        if snap.level == c.LEVEL_CRITICAL:
            self._episode += 1
            self._critical_episode = self._episode
            self.notifier.start_repeat(self._episode)
        if snap.mode != c.MODE_IDLE:
            # Notify services may not be registered yet while Home Assistant is starting.
            self._unsubs.append(async_at_started(self.hass, self._async_restart_notify))
        self._unsubs.append(async_at_started(self.hass, self._start_input_grace))
        if self.ais_enabled:
            self.ais = AisWatch(self.hass, self)
            await self.ais.async_setup()

    @callback
    def _start_input_grace(self, _hass: HomeAssistant) -> None:
        self._unsubs.append(async_call_later(self.hass, c.STARTUP_INPUT_GRACE_S, self._end_input_grace))

    @callback
    def _end_input_grace(self, _now: datetime) -> None:
        _LOGGER.debug("Start-up input grace over: zone fallback notifications enabled")
        self._startup_quiet = False

    async def _async_restart_notify(self, _hass: HomeAssistant) -> None:
        snap = self.snapshot
        if snap.mode == c.MODE_IDLE:
            return
        message = await self.notifier.async_text(
            "notify_restart",
            mode=await self.notifier.async_text(f"mode_{snap.mode}"),
            gps=await self.notifier.async_text(f"gps_{snap.gps_status}"),
            level=await self.notifier.async_text(f"level_{snap.level}"),
        )
        self.entry.async_create_background_task(
            self.hass,
            self.notifier.async_send_when_available(message, snap.level == c.LEVEL_CRITICAL, event="restart"),
            f"{c.DOMAIN}_restart_notify",
        )

    def _read_initial_states(self, now: float) -> None:
        utc = dt_util.utcnow()
        self._read_tracker_state(now)
        for key, entity_id in input_entities(self.entry).items():
            st = self.hass.states.get(entity_id)
            age = 0.0 if st is None else max(0.0, (utc - st.last_reported).total_seconds())
            self._apply_reading(key, entity_id, st, now - age)

    @callback
    def _read_tracker_state(self, now: float) -> None:
        state = self.hass.states.get(self.tracker)
        if state is not None:
            age = max(0.0, (dt_util.utcnow() - state.last_reported).total_seconds())
            self._apply_tracker(state, now - age, state.last_reported)

    @callback
    def _subscribe(self) -> None:
        tracker = [self.tracker]
        self._unsubs.append(async_track_state_change_event(self.hass, tracker, self._tracker_changed))
        self._unsubs.append(async_track_state_report_event(self.hass, tracker, self._tracker_reported))
        inputs = input_entities(self.entry)
        if inputs:
            ids = list(set(inputs.values()))
            self._unsubs.append(async_track_state_change_event(self.hass, ids, self._input_event))
            self._unsubs.append(async_track_state_report_event(self.hass, ids, self._input_event))

    async def async_unload(self) -> None:
        """Tear down listeners and flush state."""
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self.ais is not None:
            self.ais.async_unload()
        self.notifier.stop_repeat()
        self._end_snooze()
        self.listeners_ready = False
        ir.async_delete_issue(self.hass, c.DOMAIN, self._targets_issue_id)
        await self._async_flush()

    @property
    def _targets_issue_id(self) -> str:
        return f"notify_targets_{self.entry.entry_id}"

    @callback
    def _notify_services_changed(self, _event: Event) -> None:
        self.notifier.services_changed()
        self.check_notify_targets()

    @callback
    def check_notify_targets(self) -> None:
        """While armed, flag notification targets that are missing or not configured."""
        notifier = self.notifier
        armed = self.engine.armed
        failed_before = len(notifier.failed)
        missing = notifier.missing_now() if armed else []
        no_targets = armed and not notifier.targets
        if (missing, no_targets) == (notifier.missing, notifier.no_targets):
            if len(notifier.failed) != failed_before:
                self.notify_state_changed()
            return
        notifier.missing = missing
        notifier.no_targets = no_targets
        _LOGGER.debug(
            "Notify target status changed: configured=%d missing=%d none_while_armed=%s",
            len(notifier.targets),
            len(missing),
            no_targets,
        )
        if missing or no_targets:
            ir.async_create_issue(
                self.hass,
                c.DOMAIN,
                self._targets_issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.ERROR,
                translation_key="notify_targets_missing" if missing else "notify_targets_none",
                translation_placeholders={
                    "boat": self.boat_name,
                    "targets": ", ".join(f"notify.{t}" for t in missing),
                },
            )
        else:
            ir.async_delete_issue(self.hass, c.DOMAIN, self._targets_issue_id)
        self.notify_state_changed()

    async def _targets_note(self) -> str:
        """Extra arm-notification line when some targets are missing."""
        if not self.notifier.missing:
            return ""
        targets = ", ".join(f"notify.{t}" for t in self.notifier.missing)
        return "\n" + await self.notifier.async_text("notify_targets_missing_note", targets=targets)

    async def _async_flush(self) -> None:
        _LOGGER.debug("Flushing anchor watch stores: armed=%s", self.engine.armed)
        try:
            await self._store.async_save(self.engine.session.as_dict())
            if self.engine.armed:
                await self._samples_store.async_save(self.samples.as_dict())
        except (HomeAssistantError, OSError) as err:  # pragma: no cover - disk failure
            _LOGGER.error("Failed to flush anchor watch state (%s)", type(err).__name__)
        else:
            _LOGGER.debug("Anchor watch stores flushed")

    def _session_checkpoint(self) -> dict[str, Any]:
        _LOGGER.debug("Writing scheduled session checkpoint")
        return self.engine.session.as_dict()

    def _sample_checkpoint(self) -> dict[str, Any]:
        _LOGGER.debug("Writing scheduled map history checkpoint: samples=%d", len(self.samples.samples))
        return self.samples.as_dict()

    # ------------------------------------------------------------------ inputs
    @callback
    def _apply_tracker(self, state: State | None, mono: float, reported: datetime) -> None:
        pos = tracker_position(state)
        if state is None or pos is None:
            self.receiver_clock.fix_lost()
            self.engine.on_gps_unavailable(mono)
            return
        verdict = self.receiver_clock.observe(receiver_time(state.attributes), self.now())
        if verdict == VERDICT_FELL_BACK:
            _LOGGER.info(
                "GPS receiver time missing for %.0f s while reports continue; using report time",
                MISSING_FALLBACK_S,
            )
        if verdict not in FRESH_VERDICTS:
            # Same fix replayed (or no receiver time any more): GPS age keeps growing.
            self.stale_reports += 1
            return
        lat, lon, acc = pos
        sog = None if self.engine.settings.has_sog else tracker_sog(state)
        if not self.engine.on_fix(mono, reported, lat, lon, acc, sog=sog):
            return
        if self.engine.armed:
            self._store.async_delay_save(self._session_checkpoint, CHECKPOINT_DELAY)

    @callback
    def _apply_reading(self, key: str, entity_id: str, state: State | None, mono: float) -> None:
        value = numeric_reading(key, state)
        if value is None:
            self.unavailable_inputs[key] = entity_id if state is None else state.state
            self.unitless_inputs.pop(key, None)
        else:
            self.unavailable_inputs.pop(key, None)
            if is_unitless(key, state):
                self.unitless_inputs[key] = entity_id
            else:
                self.unitless_inputs.pop(key, None)
        self.engine.on_reading(key, value, mono)

    @callback
    def _tracker_changed(self, event: Event) -> None:
        new_state: State | None = event.data.get("new_state")
        reported = new_state.last_updated if new_state is not None else dt_util.utcnow()
        self._apply_tracker(new_state, self.now(), reported)
        self.evaluate(trigger="tracker_change")

    @callback
    def _tracker_reported(self, event: Event) -> None:
        self._apply_tracker(event.data["new_state"], self.now(), event.data["last_reported"])
        self.evaluate(trigger="tracker_report")

    @callback
    def _input_event(self, event: Event) -> None:
        entity_id = event.data["entity_id"]
        state = event.data.get("new_state")
        now = self.now()
        for key, eid in input_entities(self.entry).items():
            if eid == entity_id:
                self._apply_reading(key, eid, state, now)
        self.evaluate(trigger="optional_input")

    async def _async_tick(self, _now: datetime) -> None:
        if self.receiver_clock.fallback_due(self.now()):
            # Switch before the GPS age reaches the lost threshold, not on the next report.
            self._read_tracker_state(self.now())
        self.evaluate(trigger="tick")

    # ------------------------------------------------------------------ evaluation
    def critical_episode_active(self, episode: int) -> bool:
        """True while the given critical episode continues."""
        return self._critical_episode == episode and self.snapshot.level == c.LEVEL_CRITICAL

    async def _reason_text(self, reasons: list[str]) -> str:
        labels = [await self.notifier.async_text(f"reason_{r}") for r in notification_reasons(reasons)]
        return ", ".join(labels) if labels else "-"

    async def async_critical_message(self, repeat: bool = False) -> str:
        """Compose a critical message for the current snapshot."""
        snap = self.snapshot
        key = "notify_critical_repeat" if repeat else "notify_critical"
        if not repeat and snap.gps_status != "ok":
            key = "notify_critical_no_fix"
        return await self.notifier.async_text(
            key,
            reasons=await self._reason_text(snap.reasons),
            distance=self.fmt_length(snap.distance),
            radius=self.fmt_length(snap.radius),
            accuracy=self.fmt_length(snap.accuracy),
            age=_fmt(snap.gps_age),
        )

    @callback
    def evaluate(self, context: Context | None = None, *, trigger: str = "runtime") -> Snapshot:
        """Evaluate and publish; schedule side effects for transitions."""
        prev = self._prev
        now = self.now()
        snap = self.engine.evaluate(now)
        self._trace_decision(prev, snap, now, trigger)
        self._prev = snap
        self._record_sample(snap)
        if snap.position_alarm != prev.position_alarm and snap.mode == prev.mode:
            self.hass.async_create_task(self._async_save_session(raise_errors=False), eager_start=True)
        if snap.level != prev.level:
            self._fire_level_event(prev, snap, context)
        if snap.mode == prev.mode and snap.mode in (c.MODE_ANCHORED, c.MODE_MARINA):
            self._handle_transitions(prev, snap)
        else:
            self._announced = snap.level
            if snap.level != c.LEVEL_CRITICAL:
                self.notifier.stop_repeat()
                self._critical_episode = None
                self._end_snooze()
        if snap.mode != prev.mode:
            self.check_notify_targets()
        async_dispatcher_send(self.hass, self.signal)
        return snap

    def recent_decisions(self) -> list[dict[str, Any]]:
        """Return the retained decisions, oldest first."""
        return list(self._recent_decisions)

    def _trace_decision(self, prev: Snapshot, snap: Snapshot, now: float, trigger: str) -> None:
        fields = (
            "mode",
            "level",
            "reasons",
            "gps_status",
            "gps_stale",
            "low_accuracy",
            "position_pending",
            "position_alarm",
            "requested_shape",
            "requested_direction_mode",
            "effective_shape",
            "effective_direction_mode",
            "fallback_reason",
            "offset_reason",
            "revision",
            "lift_armed",
            "center_overridden",
        )
        changes = [key for key in fields if getattr(prev, key) != getattr(snap, key)]
        progress = self.engine.decision_progress(now)
        confirmation_counts = (progress["pending_count"], progress["clear_count"])
        if self._last_confirmation_counts and confirmation_counts != self._last_confirmation_counts:
            changes.append("confirmation_counts")
        freshness = self.receiver_clock.source
        if self._last_traced_freshness is not None and freshness != self._last_traced_freshness:
            changes.append("gps_freshness")
        initial = trigger == "startup"
        if not initial and not changes and now - self._last_decision_trace < DECISION_TRACE_INTERVAL:
            self._suppressed_evaluations += 1
            return
        relative_axis = (
            (snap.bearing_to_anchor - snap.sector_axis) % 360 - 180
            if snap.bearing_to_anchor is not None and snap.sector_axis is not None
            else None
        )
        decision = {
            "time": dt_util.utcnow().isoformat(),
            "event": "startup" if initial else "transition" if changes else "evaluation",
            "trigger": trigger,
            "changes": changes,
            **{key: getattr(snap, key) for key in fields},
            "distance_m": _rounded(snap.distance),
            "boundary_m": _rounded(snap.distance_to_boundary),
            "radius_m": _rounded(snap.radius),
            "inner_radius_m": _rounded(snap.zone.inner_radius) if snap.zone else None,
            "sector_half_angle_deg": _rounded(snap.zone.half_angle) if snap.zone else None,
            "gps_age_s": _rounded(snap.gps_age),
            "gps_freshness": freshness,
            "receiver_clock_verdict": self.receiver_clock.last_verdict,
            "receiver_clock_fallbacks": self.receiver_clock.fallbacks,
            "accuracy_m": _rounded(snap.accuracy),
            "sog_kt": _rounded(snap.sog),
            "sog_source": snap.sog_source,
            "wind_speed_kt": _rounded(snap.wind_speed),
            "wind_shift_deg": _rounded(snap.wind_shift_delta),
            "awa_deg": _rounded(snap.awa),
            "wind_gate_open": snap.wind_gate_open,
            "sector_offset_deg": _rounded(relative_axis),
            "variation_source": snap.variation_source,
            "startup_store_fault": self.store_fault if initial else None,
            "startup_samples_fault": self.samples_fault if initial else None,
            "unavailable_inputs": sorted(self.unavailable_inputs),
            "unitless_inputs": sorted(self.unitless_inputs),
            **progress,
            "suppressed_evaluations": self._suppressed_evaluations,
        }
        self._recent_decisions.append(decision)
        self._last_confirmation_counts = confirmation_counts
        self._last_traced_freshness = freshness
        self._last_decision_trace = now
        self._suppressed_evaluations = 0
        _LOGGER.debug("Watch decision: %s", decision)

    @callback
    def notify_state_changed(self) -> None:
        """Republish entity states (e.g. notification fault changed)."""
        async_dispatcher_send(self.hass, self.signal)

    @callback
    def _record_sample(self, snap: Snapshot) -> None:
        fix = self.engine.fresh_fix(self.now())
        if not self.engine.armed or fix is None or fix.seq == self._sampled_seq:
            if self.engine.armed and snap.gps_stale:
                self.samples.mark_break()
            return
        self._sampled_seq = fix.seq
        if self.samples.session_id != snap.session_id:
            self.samples.reset(snap.session_id)
        if self.samples.add(
            fix.utc.timestamp(),
            snap.bow_lat,
            snap.bow_lon,
            fix.accuracy,
            snap.low_accuracy,
            snap.offset_unapplied,
        ):
            self._samples_store.async_delay_save(self._sample_checkpoint, CHECKPOINT_DELAY)

    @callback
    def _fire_level_event(self, prev: Snapshot, snap: Snapshot, context: Context | None) -> None:
        cause = "evaluation"
        if snap.mode == c.MODE_IDLE and prev.mode != c.MODE_IDLE:
            cause = "session_ended"
        elif prev.mode != snap.mode:
            cause = "session_started"
        self.hass.bus.async_fire(
            c.EVENT_LEVEL_CHANGED,
            {
                "entry_id": self.entry.entry_id,
                "device_id": self.device_id,
                "session_id": snap.session_id or prev.session_id,
                "previous_level": prev.level,
                "level": snap.level,
                "reasons": snap.reasons,
                "mode": snap.mode,
                "cause": cause,
                "timestamp": dt_util.utcnow().isoformat(),
                "low_accuracy": snap.low_accuracy,
                "gps_status": snap.gps_status,
            },
            context=context,
        )

    @property
    def device_id(self) -> str | None:
        """Device registry id for this boat."""
        from homeassistant.helpers import device_registry as dr

        device = dr.async_get(self.hass).async_get_device_by_identifier(
            (c.DOMAIN, self.entry.entry_id), self.entry.entry_id
        )
        return device.id if device else None

    def _announce_level(self, snap: Snapshot) -> str:
        """Level to tell the crew about; an unconfirmed excursion alone is not announced."""
        if snap.level == c.LEVEL_WARNING and set(snap.reasons) <= {c.REASON_POSITION_PENDING}:
            return c.LEVEL_WARNING if self._announced == c.LEVEL_WARNING else c.LEVEL_OK
        return snap.level

    @callback
    def _handle_transitions(self, prev: Snapshot, snap: Snapshot) -> None:
        keys: list[tuple[str, dict[str, Any]]] = []
        critical = False
        if snap.level != prev.level:
            if snap.level == c.LEVEL_CRITICAL:
                self._episode += 1
                self._critical_episode = self._episode
                self._end_snooze()
                self.notifier.start_repeat(self._episode)
                critical = True
                keys.append(("__critical__", {}))
            elif prev.level == c.LEVEL_CRITICAL:
                self.notifier.stop_repeat()
                self._critical_episode = None
                self._end_snooze()
        announce = self._announce_level(snap)
        if announce != self._announced:
            if announce == c.LEVEL_WARNING:
                keys.append(("notify_warning", {}))
            elif announce == c.LEVEL_OK and self._announced in (c.LEVEL_WARNING, c.LEVEL_CRITICAL):
                keys.append(("notify_all_clear", {}))
            self._announced = announce
        if snap.gps_stale and not prev.gps_stale:
            keys.append(("notify_gps_stale", {}))
        elif prev.gps_stale and not snap.gps_stale:
            keys.append(("notify_gps_recovered", {}))
        if snap.wind_shift_alarm and not prev.wind_shift_alarm:
            keys.append(("notify_wind_shift", {"delta": _fmt(snap.wind_shift_delta)}))
        in_fallback = snap.fallback_reason in DATA_FALLBACKS
        if (
            not self._startup_quiet
            and snap.mode == c.MODE_ANCHORED
            and in_fallback != self._fallback_notified
        ):
            self._fallback_notified = in_fallback
            reason = snap.fallback_reason or prev.fallback_reason or ""
            keys.append(
                ("notify_fallback" if in_fallback else "notify_fallback_recovered", {"reason": reason})
            )
        if keys:
            self.entry.async_create_background_task(
                self.hass, self._async_compose_and_send(keys, critical), f"{c.DOMAIN}_compose"
            )

    async def _async_compose_and_send(self, keys: list[tuple[str, dict[str, Any]]], critical: bool) -> None:
        snap = self.snapshot
        parts = []
        for key, extra in keys:
            if key == "__critical__":
                parts.append(await self.async_critical_message())
                continue
            if extra.get("reason"):
                extra = {**extra, "reason": await self.notifier.async_text(f"fallback_{extra['reason']}")}
            parts.append(
                await self.notifier.async_text(
                    key,
                    reasons=await self._reason_text(snap.reasons),
                    distance=self.fmt_length(snap.distance),
                    radius=self.fmt_length(snap.radius),
                    age=_fmt(snap.gps_age),
                    **extra,
                )
            )
        message = "\n".join(parts)
        event = ",".join(key for key, _ in keys)
        if not self.hass.is_running:
            # Starting up: notify services may not be registered yet.
            await self.notifier.async_send_when_available(message, critical, event=event)
            return
        await self.notifier.async_send(message, critical, event=event)

    async def _async_save_session(self, raise_errors: bool = True) -> None:
        _LOGGER.debug("Saving anchor watch session: mode=%s", self.engine.session.mode)
        try:
            await self._store.async_save(self.engine.session.as_dict())
            _LOGGER.debug("Anchor watch session saved")
            if self.store_fault and not self.store_fault.startswith("load:"):
                self.store_fault = None
        except (HomeAssistantError, OSError) as err:
            self.store_fault = f"save: {type(err).__name__}"
            _LOGGER.error("Failed to save anchor watch session (%s)", type(err).__name__)
            if raise_errors:
                raise HomeAssistantError(self.store_fault) from None

    # ------------------------------------------------------------------ heartbeat
    def _setup_heartbeat(self) -> None:
        value = self.entry.options.get(c.CONF_HEARTBEAT) or ""
        if not value:
            return
        try:
            hour, minute = (int(x) for x in str(value).split(":")[:2])
        except ValueError:
            return
        self._unsubs.append(
            async_track_time_change(self.hass, self._async_heartbeat, hour=hour, minute=minute, second=0)
        )

    async def _async_heartbeat(self, now: datetime) -> None:
        date = dt_util.as_local(now).date().isoformat()
        if date == self._heartbeat_date or not self.engine.armed:
            return
        self._heartbeat_date = date
        snap = self.snapshot
        message = await self.notifier.async_text(
            "notify_heartbeat",
            level=await self.notifier.async_text(f"level_{snap.level}"),
            distance=self.fmt_length(snap.distance),
            radius=self.fmt_length(snap.radius),
            age=_fmt(snap.gps_age),
            lat=_fmt(snap.bow_lat, 5),
            lon=_fmt(snap.bow_lon, 5),
        )
        await self.notifier.async_send(message, event="heartbeat")

    # ------------------------------------------------------------------ commands
    async def _async_command(self, func: Callable[[], Any], context: Context | None = None) -> Any:
        try:
            result = func()
        except CommandError as err:
            _LOGGER.debug("Watch command rejected: reason=%s", err.key)
            raise ServiceValidationError(
                translation_domain=c.DOMAIN,
                translation_key=err.key,
                translation_placeholders=err.placeholders or None,
            ) from err
        self.evaluate(context, trigger="command")
        try:
            await self._async_save_session()
        except HomeAssistantError as err:
            raise HomeAssistantError(
                translation_domain=c.DOMAIN, translation_key="persistence_failed"
            ) from err
        return result

    async def async_drop(self, depth: float | None = None, context: Context | None = None) -> None:
        """Drop anchor."""
        await self._async_command(lambda: self.engine.drop(self.now(), dt_util.utcnow(), depth), context)

    async def async_anchor_set(self, context: Context | None = None) -> None:
        """Arm the anchor watch."""
        await self._async_command(lambda: self.engine.anchor_set(self.now(), dt_util.utcnow()), context)
        self.samples.reset(self.engine.session.session_id)
        self._sampled_seq = -1
        self._fallback_notified = False
        self._record_sample(self.snapshot)
        snap = self.snapshot
        shape = await self.notifier.async_text(f"shape_{snap.effective_shape or c.SHAPE_CIRCLE}")
        message = await self.notifier.async_text(
            "notify_anchor_set",
            radius=self.fmt_length(snap.radius),
            rode=self.fmt_length(snap.rode),
            scope=_fmt(snap.scope, 1),
            shape=shape,
        )
        if self.engine.session.set_method == "gps" and self.engine.settings.bow_offset > 0:
            message += "\n" + await self.notifier.async_text("notify_offset_unapplied")
        message += await self._targets_note()
        self.notifier.dispatch(message, event="anchor_set")

    async def async_marina(self, context: Context | None = None) -> None:
        """Arm marina mode."""
        await self._async_command(lambda: self.engine.marina(self.now(), dt_util.utcnow()), context)
        self.samples.reset(self.engine.session.session_id)
        self._sampled_seq = -1
        self._record_sample(self.snapshot)
        message = await self.notifier.async_text(
            "notify_marina_on", radius=self.fmt_length(self.snapshot.radius)
        )
        self.notifier.dispatch(message + await self._targets_note(), event="marina_on")

    async def async_lift_press(self, context: Context | None = None) -> bool:
        """Two-press lift via button."""
        was_marina = self.engine.session.mode == c.MODE_MARINA
        lifted = await self._async_command(lambda: self.engine.lift_press(self.now()), context)
        if lifted:
            await self._after_lift(was_marina)
        return lifted

    async def async_lift(self, context: Context | None = None) -> None:
        """Confirmed lift via service."""
        was_marina = self.engine.session.mode == c.MODE_MARINA
        await self._async_command(self.engine.lift, context)
        await self._after_lift(was_marina)

    async def _after_lift(self, was_marina: bool) -> None:
        self.notifier.stop_repeat()
        self._critical_episode = None
        self._end_snooze()
        self.samples.reset(None)
        self._sampled_seq = -1
        try:
            await self._samples_store.async_remove()
        except HomeAssistantError as err:  # pragma: no cover - disk failure
            self.samples_fault = f"remove: {type(err).__name__}"
            _LOGGER.warning("Map history could not be removed (%s)", type(err).__name__)
        else:
            _LOGGER.debug("Map history removed")
        key = "notify_marina_off" if was_marina else "notify_lifted"
        self.notifier.dispatch(await self.notifier.async_text(key), event=key)

    async def async_set_anchor(self, context: Context | None = None, **kwargs: Any) -> None:
        """Manual anchor/radius set."""
        await self._async_command(
            lambda: self.engine.set_anchor(self.now(), dt_util.utcnow(), **kwargs), context
        )

    async def async_rebaseline(self, context: Context | None = None) -> None:
        """Re-baseline wind reference."""
        await self._async_command(lambda: self.engine.rebaseline_wind(self.now(), dt_util.utcnow()), context)

    # ------------------------------------------------------------------ snooze
    async def async_snooze(self, minutes: float | None = None) -> None:
        """Silence critical repeat notifications for a while; the alarm itself stays active."""
        episode = self._critical_episode
        if episode is None or not self.critical_episode_active(episode):
            raise ServiceValidationError(translation_domain=c.DOMAIN, translation_key="not_critical")
        minutes = float(minutes or c.SNOOZE_DEFAULT_MIN)
        self.notifier.stop_repeat()
        self._end_snooze()
        self.snoozed_until = dt_util.utcnow() + timedelta(minutes=minutes)
        self._snooze_cancel = async_call_later(self.hass, minutes * 60.0, self._async_snooze_expired)
        _LOGGER.debug("Critical repeats snoozed: minutes=%s", minutes)
        self.notify_state_changed()
        message = await self.notifier.async_text("notify_snoozed", minutes=_fmt(minutes))
        self.notifier.dispatch(message, event="snoozed")

    async def _async_snooze_expired(self, _now: datetime) -> None:
        self._snooze_cancel = None
        self.snoozed_until = None
        self.notify_state_changed()
        episode = self._critical_episode
        if episode is None or not self.critical_episode_active(episode):
            return
        _LOGGER.debug("Critical repeat snooze ended")
        if self.notifier.repeat_interval > 0:
            message = await self.async_critical_message(repeat=True)
            self.notifier.dispatch(message, critical=True, event="critical_repeat")
            self.notifier.start_repeat(episode)

    @callback
    def _end_snooze(self) -> None:
        if self._snooze_cancel is not None:
            self._snooze_cancel()
            self._snooze_cancel = None
        self.snoozed_until = None

    async def async_set_radius_override(self, value: float | None) -> None:
        """Session radius override (0/None clears)."""
        await self._async_command(lambda: self.engine.set_radius_override(value))

    async def async_set_fixed_bearing(self, value: float | None) -> None:
        """Explicit fixed sector bearing (None resets to the Set bearing)."""
        await self._async_command(lambda: self.engine.set_fixed_bearing(value))

    async def async_test_notification(self) -> None:
        """Send a test notification and report failures."""
        if not self.notifier.targets:
            raise ServiceValidationError(translation_domain=c.DOMAIN, translation_key="no_notify_targets")
        await self.notifier.async_send(await self.notifier.async_text("notify_test"), event="test")
        if self.notifier.failed:
            raise HomeAssistantError(
                translation_domain=c.DOMAIN,
                translation_key="notify_failed",
                translation_placeholders={"targets": ", ".join(sorted(self.notifier.failed))},
            )

    @callback
    def async_set_option(self, key: str, value: Any) -> None:
        """Persist a runtime-adjustable entry option (applied live by the update listener)."""
        options = {**self.entry.options, key: value}
        self.hass.config_entries.async_update_entry(self.entry, options=options)

    @callback
    def apply_settings(self) -> None:
        """Apply changed options without reloading."""
        self.engine.update_settings(settings_from_entry(self.entry))
        self.evaluate(trigger="settings")
        self.check_notify_targets()
