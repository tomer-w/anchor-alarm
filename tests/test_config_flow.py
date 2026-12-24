"""Config and options flow tests."""

from __future__ import annotations

from homeassistant import config_entries
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
import voluptuous as vol

from custom_components.anchor_alarm import const as c

from .conftest import TRACKER, set_fix, setup_boat


async def test_user_flow(hass: HomeAssistant) -> None:
    set_fix(hass, 36, -5)
    result = await hass.config_entries.flow.async_init(
        c.DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {c.CONF_BOAT_NAME: "Test Boat", c.CONF_TRACKER: TRACKER}
    )
    assert result["step_id"] == "inputs"
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {c.CONF_WIND_DIR: "sensor.twd", c.CONF_BOW_OFFSET: 5, c.CONF_NOTIFY_TARGETS: []}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["description"] == "dashboard"
    assert result["description_placeholders"]["dashboards_url"].startswith("https://my.home-assistant.io/")
    assert result["options"][c.CONF_DIRECTION_MODE] == c.DIRECTION_FOLLOW_WIND
    assert result["options"][c.CONF_BOW_OFFSET] == 5


async def test_user_flow_tracker_picker_skips_ais_and_preselects_own_ship(hass: HomeAssistant) -> None:
    own = "device_tracker.sim_own_ship"
    hass.states.async_set(own, "not_home", {"latitude": 36, "longitude": -5, "vessel_role": "own_ship"})
    hass.states.async_set("device_tracker.phone", "home", {"latitude": 36, "longitude": -5})
    for i in (1, 2):
        hass.states.async_set(
            f"device_tracker.sim_ais_{i}",
            "not_home",
            {"latitude": 36, "longitude": -5, "vessel_role": "ais_target", "mmsi": f"99900000{i}"},
        )
    result = await hass.config_entries.flow.async_init(
        c.DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    field = next(k for k in result["data_schema"].schema if k == c.CONF_TRACKER)
    assert field.default() == own
    config = result["data_schema"].schema[field].config
    assert sorted(config["exclude_entities"]) == ["device_tracker.sim_ais_1", "device_tracker.sim_ais_2"]

    # Two own-ship trackers: nothing is guessed.
    hass.states.async_set(
        "device_tracker.sim_own_2", "not_home", {"latitude": 36, "longitude": -5, "vessel_role": "own_ship"}
    )
    result = await hass.config_entries.flow.async_init(
        c.DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    field = next(k for k in result["data_schema"].schema if k == c.CONF_TRACKER)
    assert field.default is vol.UNDEFINED

    # ha-nmea2000's full-fix tracker (PGN 129029) reports last_fix_at; it wins over the rapid one.
    fix = "device_tracker.sim_own_fix"
    hass.states.async_set(
        fix,
        "not_home",
        {
            "latitude": 36,
            "longitude": -5,
            "vessel_role": "own_ship",
            "last_fix_at": "2026-12-23T09:00:00+00:00",
        },
    )
    result = await hass.config_entries.flow.async_init(
        c.DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    field = next(k for k in result["data_schema"].schema if k == c.CONF_TRACKER)
    assert field.default() == fix


async def test_user_flow_rejects_presence_tracker(hass: HomeAssistant) -> None:
    hass.states.async_set("device_tracker.router", "home", {"source_type": "router"})
    result = await hass.config_entries.flow.async_init(
        c.DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {c.CONF_BOAT_NAME: "X", c.CONF_TRACKER: "device_tracker.router"}
    )
    assert result["errors"] == {c.CONF_TRACKER: "not_gps"}


async def test_user_flow_accepts_victron_tracker(hass: HomeAssistant, victron_tracker) -> None:
    tracker, attrs = victron_tracker
    hass.states.async_set(tracker, "not_home", attrs)
    result = await hass.config_entries.flow.async_init(
        c.DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {c.CONF_BOAT_NAME: "Victron boat", c.CONF_TRACKER: tracker}
    )
    assert result["step_id"] == "inputs"


async def test_tracker_in_use_warning(hass: HomeAssistant) -> None:
    entry = await setup_boat(hass)
    result = await hass.config_entries.flow.async_init(
        c.DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {c.CONF_BOAT_NAME: "Second", c.CONF_TRACKER: TRACKER}
    )
    assert result["step_id"] == "tracker_in_use"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["step_id"] == "inputs"
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_slow_tracker_warning(hass: HomeAssistant, freezer) -> None:
    from datetime import timedelta

    set_fix(hass, 36, -5)
    freezer.tick(timedelta(minutes=5))
    result = await hass.config_entries.flow.async_init(
        c.DOMAIN, context={"source": config_entries.SOURCE_USER}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"], {c.CONF_BOAT_NAME: "Slow", c.CONF_TRACKER: TRACKER}
    )
    assert result["step_id"] == "tracker_slow"
    assert result["description_placeholders"]["age"] == "300"
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["step_id"] == "inputs"


async def test_options_flow(hass: HomeAssistant) -> None:
    entry = await setup_boat(hass)
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {c.CONF_NOTIFY_TARGETS: []})
    assert result["step_id"] == "thresholds"
    values = {
        key: c.DEFAULTS[key]
        for key in (
            c.CONF_WARNING_MARGIN,
            c.CONF_CRITICAL_MARGIN,
            c.CONF_TARGET_SCOPE,
            c.CONF_REPEAT_MINUTES,
        )
    }
    bad = {**values, c.CONF_WARNING_MARGIN: 15}
    result2 = await hass.config_entries.options.async_configure(result["flow_id"], bad)
    assert result2["errors"] == {c.CONF_CRITICAL_MARGIN: "margin_order"}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**values, c.CONF_CRITICAL_MARGIN: 20}
    )
    assert result["step_id"] == "ais"
    assert result["description_placeholders"] == {"count": "0"}
    ais = {c.CONF_AIS_ENABLED: True, c.CONF_AIS_MAX_TARGETS: 10, c.CONF_AIS_PROXIMITY: 40}
    result = await hass.config_entries.options.async_configure(result["flow_id"], ais)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.runtime_data.engine.settings.critical_margin == 20
    assert entry.options[c.CONF_AIS_PROXIMITY] == 40
    assert entry.options[c.CONF_AIS_MAX_TARGETS] == 10
    # Switching AIS on reloads the boat with the AIS layer.
    assert entry.runtime_data.ais is not None
    assert await hass.config_entries.async_unload(entry.entry_id)


async def test_options_flow_lengths_in_feet_on_us_installs(hass: HomeAssistant) -> None:
    from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM

    hass.config.units = US_CUSTOMARY_SYSTEM
    entry = await setup_boat(hass, options={c.CONF_ROLLER_HEIGHT: 1.0, c.CONF_BOW_OFFSET: 2.0})
    result = await hass.config_entries.options.async_init(entry.entry_id)
    schema = result["data_schema"].schema
    defaults = {str(k): k.default() for k in schema if callable(getattr(k, "default", None))}
    assert defaults[c.CONF_ROLLER_HEIGHT] == 3.3 and defaults[c.CONF_BOW_OFFSET] == 6.6
    roller_selector = next(v for k, v in schema.items() if str(k) == c.CONF_ROLLER_HEIGHT)
    assert roller_selector.config["unit_of_measurement"] == "ft"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {c.CONF_ROLLER_HEIGHT: 3.3, c.CONF_BOW_OFFSET: 10, c.CONF_NOTIFY_TARGETS: []}
    )
    thresholds = {str(k): k.default() for k in result["data_schema"].schema if str(k) != c.CONF_HEARTBEAT}
    assert thresholds[c.CONF_WARNING_MARGIN] == round(c.DEFAULTS[c.CONF_WARNING_MARGIN] / 0.3048, 1)
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**thresholds, c.CONF_CRITICAL_MARGIN: 50}
    )
    ais = {str(k): k.default() for k in result["data_schema"].schema if callable(getattr(k, "default", None))}
    proximity = c.DEFAULTS[c.CONF_AIS_PROXIMITY]
    assert ais[c.CONF_AIS_PROXIMITY] == round(proximity / 0.3048, 1)
    result = await hass.config_entries.options.async_configure(result["flow_id"], ais)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options[c.CONF_AIS_PROXIMITY] == proximity  # unchanged: kept exactly
    assert entry.options[c.CONF_WARNING_MARGIN] == c.DEFAULTS[c.CONF_WARNING_MARGIN]
    assert entry.options[c.CONF_ROLLER_HEIGHT] == 1.0  # unchanged: kept exactly
    assert entry.options[c.CONF_BOW_OFFSET] == 3.048
    assert entry.options[c.CONF_CRITICAL_MARGIN] == 15.24
    await hass.async_block_till_done()
    assert await hass.config_entries.async_unload(entry.entry_id)
