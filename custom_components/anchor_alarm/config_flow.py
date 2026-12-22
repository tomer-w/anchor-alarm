"""Config and options flows for Smart Anchor Alarm."""

from __future__ import annotations

import math
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.const import UnitOfLength
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util
import voluptuous as vol

from . import const as c
from .ais_adapter import is_ais_tracker, parse_mmsi

INPUT_FIELDS = [
    c.CONF_DEPTH,
    c.CONF_WIND_SPEED,
    c.CONF_AWA,
    c.CONF_WIND_DIR,
    c.CONF_SOG,
    c.CONF_HEADING,
    c.CONF_VARIATION,
]
SENSOR_SELECTOR = selector.EntitySelector(
    selector.EntitySelectorConfig(domain=["sensor", "number", "input_number"])
)
FOOT_M = 0.3048
# Lengths stored in metres but entered in feet on installs that use US customary units.
LENGTH_KEYS = {
    c.CONF_ROLLER_HEIGHT,
    c.CONF_BOW_OFFSET,
    c.CONF_WARNING_MARGIN,
    c.CONF_CRITICAL_MARGIN,
    c.CONF_MARINA_RADIUS,
    c.CONF_INNER_RADIUS,
    c.CONF_AIS_RANGE,
    c.CONF_AIS_PROXIMITY,
    c.CONF_AIS_DRAG_MARGIN,
}

DASHBOARDS_URL = "https://my.home-assistant.io/redirect/lovelace_dashboards/"


def _num(min_v: float, max_v: float, step: float, unit: str | None = None) -> selector.NumberSelector:
    config = selector.NumberSelectorConfig(
        min=min_v, max=max_v, step=step, mode=selector.NumberSelectorMode.BOX
    )
    if unit:
        config["unit_of_measurement"] = unit
    return selector.NumberSelector(config)


def _feet(hass: HomeAssistant, key: str) -> bool:
    return key in LENGTH_KEYS and hass.config.units.length_unit == UnitOfLength.MILES


def _shown(hass: HomeAssistant, key: str, metres: Any) -> Any:
    """Value to show in the form: feet for lengths on US installs."""
    if metres is None or not _feet(hass, key):
        return metres
    return round(float(metres) / FOOT_M, 1)


def _stored(hass: HomeAssistant, key: str, shown: Any, previous: Any = None) -> float:
    """Value to store in metres; an unchanged length keeps its exact previous value."""
    value = float(shown)
    if not _feet(hass, key):
        return value
    if previous is not None and _shown(hass, key, previous) == value:
        return float(previous)
    return round(value * FOOT_M, 3)


def _length_num(hass: HomeAssistant, key: str, min_v: float, max_v: float, step: float, unit: str | None):
    if not _feet(hass, key):
        return _num(min_v, max_v, step, unit)
    return _num(math.ceil(min_v / FOOT_M), math.floor(max_v / FOOT_M), step, "ft")


def _notify_selector(hass: HomeAssistant) -> selector.SelectSelector:
    services = sorted(hass.services.async_services_for_domain("notify"))
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[s for s in services if s not in ("send_message", "persistent_notification")],
            multiple=True,
            custom_value=True,
            mode=selector.SelectSelectorMode.DROPDOWN,
        )
    )


def _inputs_schema(hass: HomeAssistant, values: dict[str, Any]) -> vol.Schema:
    schema: dict[Any, Any] = {}
    for key in INPUT_FIELDS:
        schema[vol.Optional(key, description={"suggested_value": values.get(key)})] = SENSOR_SELECTOR
    for key, default, max_v in ((c.CONF_ROLLER_HEIGHT, 1.0, 20), (c.CONF_BOW_OFFSET, 0.0, 100)):
        schema[vol.Optional(key, default=_shown(hass, key, values.get(key, default)))] = _length_num(
            hass, key, 0, max_v, 0.1, "m"
        )
    schema[
        vol.Optional(
            c.CONF_MANUAL_DECLINATION,
            description={"suggested_value": values.get(c.CONF_MANUAL_DECLINATION)},
        )
    ] = _num(-180, 180, 0.1, "°")
    schema[vol.Optional(c.CONF_NOTIFY_TARGETS, default=values.get(c.CONF_NOTIFY_TARGETS, []))] = (
        _notify_selector(hass)
    )
    return vol.Schema(schema)


def _tracker_problem(hass: HomeAssistant, entity_id: str) -> str | None:
    state = hass.states.get(entity_id)
    if state is None:
        return None
    if state.state in ("unavailable", "unknown"):
        return None
    if state.attributes.get("latitude") is None or state.attributes.get("longitude") is None:
        return "not_gps"
    return None


def _tracker_age(hass: HomeAssistant, entity_id: str) -> float | None:
    """Seconds since the tracker last reported, or None when unknown."""
    state = hass.states.get(entity_id)
    if state is None or state.state in ("unavailable", "unknown"):
        return None
    return max(0.0, (dt_util.utcnow() - state.last_reported).total_seconds())


def _tracker_in_use(hass: HomeAssistant, entity_id: str, skip: str | None = None) -> bool:
    return any(
        e.data.get(c.CONF_TRACKER) == entity_id and e.entry_id != skip
        for e in hass.config_entries.async_entries(c.DOMAIN)
    )


def _tracker_selector(hass: HomeAssistant, keep: str | None = None) -> selector.EntitySelector:
    """Device trackers that can be our boat: AIS targets (other vessels) are left out."""
    config = selector.EntitySelectorConfig(domain="device_tracker")
    others = [s.entity_id for s in hass.states.async_all("device_tracker") if is_ais_tracker(s.attributes)]
    if others:
        config["exclude_entities"] = [e for e in others if e != keep]
    return selector.EntitySelector(config)


def _own_ship_default(hass: HomeAssistant) -> str | None:
    """The tracker to pre-select: the only one that declares itself our own ship, if any."""
    own = [
        s.entity_id
        for s in hass.states.async_all("device_tracker")
        if s.attributes.get("vessel_role") == "own_ship"
    ]
    return own[0] if len(own) == 1 else None


def _clean(data: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in data.items() if v not in (None, "")}


class AnchorAlarmConfigFlow(ConfigFlow, domain=c.DOMAIN):
    """Set up a boat."""

    VERSION = 1
    MINOR_VERSION = 3

    def __init__(self) -> None:
        """Initialize."""
        self._data: dict[str, Any] = {}

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> AnchorAlarmOptionsFlow:
        """Options flow."""
        return AnchorAlarmOptionsFlow()

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Boat name and GPS tracker."""
        errors: dict[str, str] = {}
        if user_input is not None:
            problem = _tracker_problem(self.hass, user_input[c.CONF_TRACKER])
            if problem:
                errors[c.CONF_TRACKER] = problem
            else:
                self._data = dict(user_input)
                if _tracker_in_use(self.hass, user_input[c.CONF_TRACKER]):
                    return await self.async_step_tracker_in_use()
                return await self._async_check_tracker_age()
        own = _own_ship_default(self.hass)
        schema = vol.Schema(
            {
                vol.Required(c.CONF_BOAT_NAME, default="My boat"): str,
                (
                    vol.Required(c.CONF_TRACKER, default=own) if own else vol.Required(c.CONF_TRACKER)
                ): _tracker_selector(self.hass),
            }
        )
        return self.async_show_form(step_id="user", data_schema=schema, errors=errors)

    async def async_step_tracker_in_use(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Warn that another boat already uses this tracker."""
        if user_input is not None:
            return await self._async_check_tracker_age()
        return self.async_show_form(
            step_id="tracker_in_use",
            data_schema=vol.Schema({}),
            description_placeholders={"tracker": self._data[c.CONF_TRACKER]},
        )

    async def _async_check_tracker_age(self) -> ConfigFlowResult:
        age = _tracker_age(self.hass, self._data[c.CONF_TRACKER])
        if age is not None and age > float(c.DEFAULTS[c.CONF_STALE_WARN]):
            return await self.async_step_tracker_slow()
        return await self.async_step_inputs()

    async def async_step_tracker_slow(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Warn that the tracker does not report often enough for the default staleness alarms."""
        if user_input is not None:
            return await self.async_step_inputs()
        age = _tracker_age(self.hass, self._data[c.CONF_TRACKER]) or 0.0
        return self.async_show_form(
            step_id="tracker_slow",
            data_schema=vol.Schema({}),
            description_placeholders={
                "tracker": self._data[c.CONF_TRACKER],
                "age": f"{age:.0f}",
                "stale": f"{float(c.DEFAULTS[c.CONF_STALE_WARN]):.0f}",
                "lost": f"{float(c.DEFAULTS[c.CONF_STALE_CRIT]):.0f}",
            },
        )

    async def async_step_inputs(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Optional instruments, bow geometry and notification targets."""
        if user_input is not None:
            user_input = _clean(user_input)
            data = {
                c.CONF_BOAT_NAME: self._data[c.CONF_BOAT_NAME],
                c.CONF_TRACKER: self._data[c.CONF_TRACKER],
            }
            options: dict[str, Any] = {**c.DEFAULTS}
            for key in INPUT_FIELDS:
                if key in user_input:
                    options[key] = user_input[key]
            for key in (c.CONF_ROLLER_HEIGHT, c.CONF_BOW_OFFSET, c.CONF_MANUAL_DECLINATION):
                if key in user_input:
                    options[key] = _stored(self.hass, key, user_input[key], options.get(key))
            options[c.CONF_NOTIFY_TARGETS] = list(user_input.get(c.CONF_NOTIFY_TARGETS, []))
            options[c.CONF_DIRECTION_MODE] = (
                c.DIRECTION_FOLLOW_WIND if options.get(c.CONF_WIND_DIR) else c.DIRECTION_FIXED
            )
            return self.async_create_entry(
                title=data[c.CONF_BOAT_NAME],
                data=data,
                options=options,
                description="dashboard",
                description_placeholders={"dashboards_url": DASHBOARDS_URL},
            )
        return self.async_show_form(step_id="inputs", data_schema=_inputs_schema(self.hass, {}))

    async def async_step_reconfigure(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Change boat name or tracker (requires the watch to be lifted)."""
        entry = self._get_reconfigure_entry()
        errors: dict[str, str] = {}
        if user_input is not None:
            runtime = getattr(entry, "runtime_data", None)
            changed = user_input[c.CONF_TRACKER] != entry.data[c.CONF_TRACKER]
            if changed and runtime is not None and runtime.engine.session.mode != c.MODE_IDLE:
                errors["base"] = "lift_first"
            elif problem := _tracker_problem(self.hass, user_input[c.CONF_TRACKER]):
                errors[c.CONF_TRACKER] = problem
            else:
                return self.async_update_reload_and_abort(
                    entry, title=user_input[c.CONF_BOAT_NAME], data_updates=user_input
                )
        schema = vol.Schema(
            {
                vol.Required(c.CONF_BOAT_NAME, default=entry.data[c.CONF_BOAT_NAME]): str,
                vol.Required(c.CONF_TRACKER, default=entry.data[c.CONF_TRACKER]): _tracker_selector(
                    self.hass, keep=entry.data[c.CONF_TRACKER]
                ),
            }
        )
        return self.async_show_form(step_id="reconfigure", data_schema=schema, errors=errors)


THRESHOLDS = [
    (c.CONF_WARNING_MARGIN, 0, 200, 1, "m"),
    (c.CONF_CRITICAL_MARGIN, 1, 300, 1, "m"),
    (c.CONF_TARGET_SCOPE, 3, 10, 0.5, None),
    (c.CONF_MARINA_RADIUS, 1, 500, 1, "m"),
    (c.CONF_SOG_THRESHOLD, 0.1, 10, 0.1, "kn"),
    (c.CONF_AWA_LIMIT, 5, 180, 1, "°"),
    (c.CONF_WIND_SHIFT_LIMIT, 5, 180, 1, "°"),
    (c.CONF_MIN_WIND, 0, 60, 0.5, "kn"),
    (c.CONF_SUSTAIN, 1, 600, 1, "s"),
    (c.CONF_ACCURACY_LIMIT, 1, 1000, 1, "m"),
    (c.CONF_STALE_WARN, 5, 3600, 1, "s"),
    (c.CONF_STALE_CRIT, 10, 7200, 1, "s"),
    (c.CONF_REPEAT_MINUTES, 0, 120, 0.5, "min"),
]
ZONE = [
    (c.CONF_HALF_ANGLE, 20, 180, 5, "°"),
    (c.CONF_SMOOTHING, 10, 1800, 10, "s"),
    (c.CONF_INNER_RADIUS, 0, 1000, 1, "m"),
]
AIS_LENGTHS = [
    (c.CONF_AIS_RANGE, 100, 5000, 10, "m"),
    (c.CONF_AIS_PROXIMITY, 10, 200, 1, "m"),
    (c.CONF_AIS_DRAG_MARGIN, 5, 100, 1, "m"),
]


class AnchorAlarmOptionsFlow(OptionsFlow):
    """Change inputs, thresholds and zone preferences."""

    def __init__(self) -> None:
        """Initialize."""
        self._options: dict[str, Any] = {}

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Inputs and notifications."""
        current = {**self.config_entry.options}
        if user_input is not None:
            user_input = _clean(user_input)
            for key in (c.CONF_ROLLER_HEIGHT, c.CONF_BOW_OFFSET):
                if key in user_input:
                    user_input[key] = _stored(self.hass, key, user_input[key], current.get(key))
            options = {
                k: v for k, v in current.items() if k not in INPUT_FIELDS and k != c.CONF_MANUAL_DECLINATION
            }
            options.update(user_input)
            if (
                not options.get(c.CONF_WIND_DIR)
                and options.get(c.CONF_DIRECTION_MODE) == c.DIRECTION_FOLLOW_WIND
            ):
                options[c.CONF_DIRECTION_MODE] = c.DIRECTION_FIXED
            self._options = options
            return await self.async_step_thresholds()
        return self.async_show_form(step_id="init", data_schema=_inputs_schema(self.hass, current))

    async def async_step_thresholds(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Alarm thresholds."""
        errors: dict[str, str] = {}
        if user_input is not None:
            if float(user_input[c.CONF_STALE_CRIT]) <= float(user_input[c.CONF_STALE_WARN]):
                errors[c.CONF_STALE_CRIT] = "stale_order"
            elif float(user_input[c.CONF_CRITICAL_MARGIN]) <= float(user_input[c.CONF_WARNING_MARGIN]):
                errors[c.CONF_CRITICAL_MARGIN] = "margin_order"
            else:
                self._options.update(
                    {
                        k: _stored(self.hass, k, v, self._options.get(k, c.DEFAULTS.get(k)))
                        for k, v in user_input.items()
                        if k != c.CONF_HEARTBEAT
                    }
                )
                self._options[c.CONF_HEARTBEAT] = user_input.get(c.CONF_HEARTBEAT) or ""
                return await self.async_step_zone()
        schema: dict[Any, Any] = {}
        for key, lo, hi, step, unit in THRESHOLDS:
            default = _shown(self.hass, key, self._options.get(key, c.DEFAULTS[key]))
            schema[vol.Required(key, default=default)] = _length_num(self.hass, key, lo, hi, step, unit)
        schema[
            vol.Optional(
                c.CONF_HEARTBEAT, description={"suggested_value": self._options.get(c.CONF_HEARTBEAT) or None}
            )
        ] = selector.TimeSelector()
        return self.async_show_form(step_id="thresholds", data_schema=vol.Schema(schema), errors=errors)

    async def async_step_zone(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """Zone shape preferences."""
        if user_input is not None:
            self._options[c.CONF_ZONE_SHAPE] = user_input[c.CONF_ZONE_SHAPE]
            self._options[c.CONF_DIRECTION_MODE] = user_input[c.CONF_DIRECTION_MODE]
            for key, *_ in ZONE:
                self._options[key] = _stored(
                    self.hass, key, user_input[key], self._options.get(key, c.DEFAULTS[key])
                )
            return await self.async_step_ais()
        opts = self._options
        default_mode = opts.get(c.CONF_DIRECTION_MODE) or (
            c.DIRECTION_FOLLOW_WIND if opts.get(c.CONF_WIND_DIR) else c.DIRECTION_FIXED
        )
        schema: dict[Any, Any] = {
            vol.Required(
                c.CONF_ZONE_SHAPE, default=opts.get(c.CONF_ZONE_SHAPE, c.SHAPE_CIRCLE)
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(options=c.SHAPES, translation_key="zone_shape")
            ),
            vol.Required(c.CONF_DIRECTION_MODE, default=default_mode): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=c.DIRECTION_MODES, translation_key="sector_direction_mode"
                )
            ),
        }
        for key, lo, hi, step, unit in ZONE:
            default = _shown(self.hass, key, opts.get(key, c.DEFAULTS[key]))
            schema[vol.Required(key, default=default)] = _length_num(self.hass, key, lo, hi, step, unit)
        return self.async_show_form(step_id="zone", data_schema=vol.Schema(schema))

    async def async_step_ais(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """AIS nearby vessels."""
        errors: dict[str, str] = {}
        opts = self._options
        if user_input is not None:
            own = str(user_input.get(c.CONF_AIS_OWN_MMSI) or "").strip()
            if own and parse_mmsi(own) is None:
                errors[c.CONF_AIS_OWN_MMSI] = "invalid_mmsi"
            else:
                opts[c.CONF_AIS_ENABLED] = bool(user_input[c.CONF_AIS_ENABLED])
                opts[c.CONF_AIS_OWN_MMSI] = own
                opts[c.CONF_AIS_MAX_TARGETS] = int(user_input[c.CONF_AIS_MAX_TARGETS])
                for key, *_ in AIS_LENGTHS:
                    opts[key] = _stored(self.hass, key, user_input[key], opts.get(key, c.DEFAULTS[key]))
                return self.async_create_entry(data=opts)
        own_default = opts.get(c.CONF_AIS_OWN_MMSI)
        if own_default is None:
            tracker = self.hass.states.get(self.config_entry.data[c.CONF_TRACKER])
            own_default = (tracker and parse_mmsi(tracker.attributes.get("mmsi"))) or ""
        schema: dict[Any, Any] = {
            vol.Required(c.CONF_AIS_ENABLED, default=bool(opts.get(c.CONF_AIS_ENABLED, False))): bool,
            vol.Optional(c.CONF_AIS_OWN_MMSI, description={"suggested_value": own_default or None}): str,
            vol.Required(c.CONF_AIS_MAX_TARGETS, default=int(opts.get(c.CONF_AIS_MAX_TARGETS, 20))): _num(
                5, 50, 1
            ),
        }
        for key, lo, hi, step, unit in AIS_LENGTHS:
            default = _shown(self.hass, key, opts.get(key, c.DEFAULTS[key]))
            schema[vol.Required(key, default=default)] = _length_num(self.hass, key, lo, hi, step, unit)
        found = sum(1 for s in self.hass.states.async_all("device_tracker") if is_ais_tracker(s.attributes))
        return self.async_show_form(
            step_id="ais",
            data_schema=vol.Schema(schema),
            errors=errors,
            description_placeholders={"count": str(found)},
        )
