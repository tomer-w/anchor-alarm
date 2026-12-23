"""AIS nearby vessels through Home Assistant (synthetic targets only)."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import async_capture_events, async_mock_service

from custom_components.anchor_alarm import const as c
from custom_components.anchor_alarm.geometry import destination, haversine

from .conftest import LAT, LON, TRACKER, FakeClock, set_fix, setup_boat
from .test_init import anchor

AIS_ON = {c.CONF_AIS_ENABLED: True}


def ais_target(
    hass: HomeAssistant,
    i: int,
    distance: float,
    bearing: float = 0.0,
    age: float = 10.0,
    origin: tuple[float, float] = (LAT, LON),
    **attrs,
) -> str:
    """Write a synthetic AIS tracker following ha-nmea2000's contract."""
    entity_id = f"device_tracker.sim_ais_{i}"
    lat, lon = destination(origin[0], origin[1], bearing, distance)
    seen = dt_util.utcnow().timestamp() - age
    hass.states.async_set(
        entity_id,
        "not_home",
        {
            "vessel_role": "ais_target",
            "mmsi": f"9990000{i:02d}",
            "latitude": lat,
            "longitude": lon,
            "gps_accuracy": None,
            "last_seen": dt_util.utc_from_timestamp(seen).isoformat(),
            "vessel_name": f"SIM {i}",
            "navigation_status_code": 1,
            "heading": 90,
            "length": 12,
            **attrs,
        },
    )
    return entity_id


def _entity(hass: HomeAssistant, platform: str, entry, key: str) -> str | None:
    return er.async_get(hass).async_get_entity_id(platform, c.DOMAIN, f"{entry.entry_id}:{key}")


async def _map(hass: HomeAssistant, client, entry, **extra) -> dict:
    await client.send_json_auto_id({"type": f"{c.DOMAIN}/map_positions", "entry_id": entry.entry_id, **extra})
    msg = await client.receive_json()
    assert msg["success"], msg
    return msg["result"]


async def test_explicit_off_stays_off(hass: HomeAssistant, hass_ws_client) -> None:
    entry = await setup_boat(hass, options={c.CONF_AIS_ENABLED: False})
    ais_target(hass, 1, 50)
    assert entry.runtime_data.ais is None
    assert _entity(hass, "sensor", entry, "nearest_ais_vessel") is None
    result = await _map(hass, await hass_ws_client(hass), entry)
    assert result["ais_enabled"] is False
    assert "ais" not in result


async def test_on_by_default_and_quiet_without_ais_trackers(
    hass: HomeAssistant, clock: FakeClock, hass_ws_client
) -> None:
    from homeassistant.helpers import issue_registry as ir

    from custom_components.anchor_alarm.diagnostics import async_get_config_entry_diagnostics

    events = async_capture_events(hass, c.EVENT_AIS_WARNING)
    # An entry from before AIS existed has no ais_enabled at all: that means on.
    from homeassistant.setup import async_setup_component
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    await async_setup_component(hass, "http", {})
    set_fix(hass, LAT, LON)
    entry = MockConfigEntry(
        domain=c.DOMAIN,
        title="Legacy boat",
        minor_version=4,
        data={c.CONF_BOAT_NAME: "Legacy boat", c.CONF_TRACKER: TRACKER},
        options={k: v for k, v in c.DEFAULTS.items() if k != c.CONF_AIS_ENABLED},
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert c.CONF_AIS_ENABLED not in entry.options
    assert c.DEFAULTS[c.CONF_AIS_ENABLED] is True
    runtime = entry.runtime_data
    assert runtime.ais is not None
    # No AIS trackers anywhere (only our own GPS and an unrelated tracker): nothing to show or warn.
    hass.states.async_set("device_tracker.phone", "home", {"latitude": LAT, "longitude": LON})
    await anchor(hass, clock, entry)
    level = runtime.snapshot.level
    for _ in range(5):
        clock.tick(5)
        await hass.async_block_till_done()
        runtime.ais.tick()
    await hass.async_block_till_done()
    result = await _map(hass, await hass_ws_client(hass), entry)
    assert result["ais_enabled"] is True
    assert result["ais_sources"] == 0
    assert result["ais"] == [] and result["ais_samples"] == []
    assert result["ais_warnings"] == {c.AIS_PROXIMITY: 0, c.AIS_NEIGHBOUR_DRAG: 0}
    assert hass.states.get(_entity(hass, "sensor", entry, "nearest_ais_vessel")).state == "unknown"
    for key in ("ais_proximity", "ais_neighbour_drag"):
        assert hass.states.get(_entity(hass, "binary_sensor", entry, key)).state == "off"
    assert events == []
    # (A boat without notify targets has its usual notify_targets_none repair; nothing about AIS.)
    assert not [
        i
        for i in ir.async_get(hass).issues.values()
        if i.domain == c.DOMAIN and "ais" in (i.translation_key or "")
    ]
    assert runtime.snapshot.mode == c.MODE_ANCHORED
    assert runtime.snapshot.level == level  # AIS never touches the anchor alarm
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["ais_enabled"] is True
    # The options form shows it on too.
    flow = await hass.config_entries.options.async_init(entry.entry_id)
    for _step in range(3):
        if flow["step_id"] == "ais":
            break
        flow = await hass.config_entries.options.async_configure(
            flow["flow_id"], {k: v for k, v in _form_defaults(flow).items()}
        )
    assert _form_defaults(flow)[c.CONF_AIS_ENABLED] is True


def _form_defaults(flow) -> dict:
    out = {}
    for key in flow["data_schema"].schema:
        default = key.default() if callable(key.default) else None
        if default is not None:
            out[str(key)] = default
    return out


async def test_nearby_targets_sensor_and_map(hass: HomeAssistant, clock: FakeClock, hass_ws_client) -> None:
    entry = await setup_boat(hass, options=AIS_ON)
    hass.states.async_set(TRACKER, "not_home", {"latitude": LAT, "longitude": LON, "mmsi": "999000099"})
    near = ais_target(hass, 1, 60, bearing=90, speed=0.0)
    ais_target(hass, 2, 120)
    ais_target(hass, 3, 900)  # beyond the 500 m range
    ais_target(hass, 4, 200, age=c.AIS_HIDE_S + 5)  # silent for 10 min
    ais_target(hass, 99, 0)  # our own transponder
    hass.states.async_set("device_tracker.phone", "home", {"latitude": LAT, "longitude": LON})
    await hass.async_block_till_done()
    runtime = entry.runtime_data
    runtime.ais.tick()
    await hass.async_block_till_done()

    sensor = hass.states.get(_entity(hass, "sensor", entry, "nearest_ais_vessel"))
    assert float(sensor.state) == pytest.approx(60, abs=0.5)
    assert sensor.attributes["mmsi"] == "999000001"
    assert sensor.attributes["name"] == "SIM 1"
    assert sensor.attributes["bearing"] == 90
    assert sensor.attributes["target_count"] == 2

    client = await hass_ws_client(hass)
    result = await _map(hass, client, entry)
    assert result["ais_enabled"] is True
    assert result["ais_status"] == "ok"
    # The header chip reads these (frontend/ais.js statusChip).
    assert result["ais_in_range"] == 2
    assert result["ais_warnings"] == {"ais_proximity": 0, "ais_neighbour_drag": 0}
    assert [t["mmsi"] for t in result["ais"]] == ["999000001", "999000002"]
    first = result["ais"][0]
    assert first["id"] == near
    assert (first["name"], first["nav"], first["hdg"], first["len"], first["sog"]) == (
        "SIM 1",
        1,
        90,
        12,
        0.0,
    )
    assert result["ais_samples"] == []  # not armed: no history
    # Unchanged view: the list is not sent again.
    again = await _map(hass, client, entry, ais_rev=result["ais_rev"])
    assert "ais" not in again

    # Disconnect clears coordinates: the target disappears.
    hass.states.async_set(near, "not_home", {"vessel_role": "ais_target", "mmsi": "999000001"})
    await hass.async_block_till_done()
    runtime.ais.tick()
    await hass.async_block_till_done()
    assert (
        hass.states.get(_entity(hass, "sensor", entry, "nearest_ais_vessel")).attributes["mmsi"]
        == "999000002"
    )


async def test_history_while_armed_only(hass: HomeAssistant, clock: FakeClock, hass_ws_client) -> None:
    entry = await setup_boat(hass, options=AIS_ON)
    runtime = entry.runtime_data
    await runtime.async_marina()
    await hass.async_block_till_done()
    for step in range(3):
        set_fix(hass, LAT, LON)
        ais_target(hass, 1, 60 + step, age=0)
        ais_target(hass, 2, 100, age=0)
        await hass.async_block_till_done()
        runtime.ais.tick()
        clock.tick(61)
    client = await hass_ws_client(hass)
    result = await _map(hass, client, entry)
    assert result["ais_replace"] is True
    assert len(result["ais_samples"]) == 6
    assert result["ais_names"] == {"999000001": "SIM 1", "999000002": "SIM 2"}
    last = result["ais_samples"][-1][0]
    more = await _map(hass, client, entry, ais_since_seq=last, ais_epoch=result["ais_epoch"])
    assert more["ais_replace"] is False
    assert more["ais_samples"] == []
    # A card that outlived a reload is ahead of this history: it starts over.
    ahead = await _map(hass, client, entry, ais_since_seq=last + 1000, ais_epoch=result["ais_epoch"])
    assert ahead["ais_replace"] is True
    assert len(ahead["ais_samples"]) == 6
    await runtime.async_lift()
    await hass.async_block_till_done()
    runtime.ais.tick()
    result = await _map(hass, client, entry, ais_since_seq=last, ais_epoch=result["ais_epoch"])
    assert result["ais_replace"] is True
    assert result["ais_samples"] == []


async def test_disabling_removes_ais_entities(hass: HomeAssistant) -> None:
    entry = await setup_boat(hass, options=AIS_ON)
    assert _entity(hass, "sensor", entry, "nearest_ais_vessel")
    hass.config_entries.async_update_entry(entry, options={**entry.options, c.CONF_AIS_ENABLED: False})
    await hass.async_block_till_done()
    assert entry.runtime_data.ais is None
    assert _entity(hass, "sensor", entry, "nearest_ais_vessel") is None


async def test_diagnostics_hold_counts_only(hass: HomeAssistant) -> None:
    from custom_components.anchor_alarm.diagnostics import async_get_config_entry_diagnostics

    # A pre-release build stored an own-MMSI option; it is dropped without errors.
    entry = await setup_boat(hass, options={**AIS_ON, "ais_own_mmsi": "999000099"})
    assert "ais_own_mmsi" not in entry.options
    ais_target(hass, 1, 50)
    await hass.async_block_till_done()
    entry.runtime_data.ais.tick()
    diag = await async_get_config_entry_diagnostics(hass, entry)
    assert diag["ais"]["shown"] == 1
    text = repr(diag)
    assert "999000001" not in text and "SIM 1" not in text and "999000099" not in text


async def test_swing_circle_on_map(hass: HomeAssistant, clock: FakeClock, hass_ws_client) -> None:
    entry = await setup_boat(hass, options=AIS_ON)
    runtime = entry.runtime_data
    await runtime.async_marina()
    await hass.async_block_till_done()
    anchor = destination(LAT, LON, 0, 120)
    for step in range(17):
        heading = (80, 90, 100)[step % 3]
        set_fix(hass, LAT, LON)
        # Bow 30 m downwind of its anchor, pointing at it.
        ais_target(hass, 1, 30, bearing=(heading + 180) % 360, age=0, origin=anchor, heading=heading)
        await hass.async_block_till_done()
        runtime.ais.tick()
        if step == 0:
            # Shown at once as a guess from our rode, before any history builds up.
            first = runtime.ais.circles["999000001"]
            assert first.kind == "guess" and first.radius == pytest.approx(c.AIS_DEFAULT_RODE_M)
            assert not runtime.ais.lagged
        clock.tick(61)
    client = await hass_ws_client(hass)
    result = await _map(hass, client, entry)
    circle = result["ais"][0]["circle"]
    assert circle["kind"] == "swing" and circle["conf"] == 1
    assert circle["r"] == pytest.approx(c.AIS_DEFAULT_RODE_M + 6)
    assert haversine(circle["lat"], circle["lon"], *anchor) < 2
    assert runtime.ais.diagnostics()["circles"] == 1


async def test_ais_warnings_notify_without_touching_the_alarm(hass: HomeAssistant, clock: FakeClock) -> None:
    calls = async_mock_service(hass, "notify", "phone")
    events = async_capture_events(hass, c.EVENT_AIS_WARNING)
    entry = await setup_boat(hass, options={**AIS_ON, c.CONF_NOTIFY_TARGETS: ["notify.phone"]})
    await anchor(hass, clock, entry)
    runtime = entry.runtime_data
    bow = destination(LAT, LON, 270, 20)
    calls.clear()

    async def step(i: int, distance: float, dt: float = 61) -> None:
        set_fix(hass, *bow)
        ais_target(hass, i, distance, age=0, origin=bow, speed=0.0)
        await hass.async_block_till_done()
        runtime.ais.tick()
        await hass.async_block_till_done(wait_background_tasks=True)
        clock.tick(dt)

    proximity = _entity(hass, "binary_sensor", entry, "ais_proximity")
    await step(1, 15)
    assert hass.states.get(proximity).state == "off"  # not confirmed yet
    await step(1, 15)
    state = hass.states.get(proximity)
    assert state.state == "on"
    assert state.attributes["targets"] == ["device_tracker.sim_ais_1"]
    assert hass.states.get(_entity(hass, "sensor", entry, "alarm_level")).state == c.LEVEL_OK
    assert [(e.data["warning"], e.data["active"]) for e in events] == [(c.AIS_PROXIMITY, True)]
    assert "mmsi" not in events[0].data
    assert len(calls) == 1
    assert "SIM 1" in calls[0].data["message"]
    assert "data" not in calls[0].data  # never the critical payload

    await step(1, 100)
    await step(1, 100)
    assert hass.states.get(proximity).state == "off"
    assert len(calls) == 2
    assert "no vessels" in calls[1].data["message"]

    # Within the cool-down the same boat raises the sensor again but does not notify.
    await step(1, 15)
    await step(1, 15)
    assert hass.states.get(proximity).state == "on"
    assert len(calls) == 2

    # Muted: another boat raises the sensor, no notification.
    await hass.services.async_call(
        "switch",
        "turn_off",
        {"entity_id": _entity(hass, "switch", entry, "ais_notifications")},
        blocking=True,
    )
    await step(2, 10)
    await step(2, 10)
    assert hass.states.get(proximity).attributes["targets"] == [
        "device_tracker.sim_ais_1",
        "device_tracker.sim_ais_2",
    ]
    assert len(calls) == 2
    assert hass.states.get(_entity(hass, "sensor", entry, "alarm_level")).state == c.LEVEL_OK

    # Lifting the anchor ends the warnings without an AIS notification.
    await runtime.async_lift()
    await hass.async_block_till_done()
    runtime.ais.tick()
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(proximity).state == "off"
    assert sum("AIS" in call.data["message"] for call in calls) == 2


async def test_live_boats_rank_first_and_all_in_range_are_tracked(
    hass: HomeAssistant, clock: FakeClock
) -> None:
    entry = await setup_boat(hass, options={**AIS_ON, c.CONF_AIS_MAX_TARGETS: 5})
    runtime = entry.runtime_data
    await runtime.async_marina()
    await hass.async_block_till_done()
    set_fix(hass, LAT, LON)
    for i in range(1, 7):
        ais_target(hass, i, 20 + i, age=c.AIS_FADE_S + 30)  # close but silent for 6.5 min
    for i in range(7, 10):
        ais_target(hass, i, 300 + i, age=0)
    await hass.async_block_till_done()
    runtime.ais.tick()
    await hass.async_block_till_done()

    shown = [n.target.mmsi for n in runtime.ais.view]
    assert shown[:3] == ["999000007", "999000008", "999000009"]  # live first, despite being farther
    assert len(shown) == 5
    sensor = hass.states.get(_entity(hass, "sensor", entry, "nearest_ais_vessel"))
    assert sensor.attributes["mmsi"] == "999000001"  # the closest boat, even though it went quiet
    assert sensor.attributes["target_count"] == 9  # every boat in range, not the shown five
    assert len(runtime.ais.history.tracks) == 9  # history is kept beyond the display cap
    # The card is told which boats the cap hides, so it draws no history without a marker.
    payload = runtime.ais.map_payload(lambda _e: True, None, None, None)
    assert payload["ais_capped"] == sorted({f"99900000{i}" for i in range(1, 10)} - set(shown))


async def test_us_units_and_warning_clear_hold(hass: HomeAssistant, clock: FakeClock) -> None:
    from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM

    hass.config.units = US_CUSTOMARY_SYSTEM
    events = async_capture_events(hass, c.EVENT_AIS_WARNING)
    entry = await setup_boat(hass, options=AIS_ON)
    await anchor(hass, clock, entry)
    runtime = entry.runtime_data
    bow = destination(LAT, LON, 270, 20)

    async def step(distance: float, dt: float = 61, **attrs) -> None:
        set_fix(hass, *bow)
        ais_target(hass, 1, distance, age=0, origin=bow, speed=0.0, **attrs)
        await hass.async_block_till_done()
        runtime.ais.tick()
        await hass.async_block_till_done(wait_background_tasks=True)
        clock.tick(dt)

    await step(15)
    await step(15)
    proximity = hass.states.get(_entity(hass, "binary_sensor", entry, "ais_proximity"))
    assert proximity.state == "on"
    assert proximity.attributes["nearest_distance"] == round(15 / 0.3048)
    assert proximity.attributes["distance_unit"] == "ft"
    assert (events[-1].data["distance"], events[-1].data["distance_unit"]) == (round(15 / 0.3048), "ft")
    nearest = hass.states.get(_entity(hass, "sensor", entry, "nearest_ais_vessel"))
    assert nearest.state == str(round(15 / 0.3048))  # whole number, no long float

    # Drifting out of range does not end the warning at once: the clear hold still applies.
    await step(700, dt=30)
    assert hass.states.get(_entity(hass, "binary_sensor", entry, "ais_proximity")).state == "on"
    await step(700, dt=40)
    await step(700)
    assert hass.states.get(_entity(hass, "binary_sensor", entry, "ais_proximity")).state == "off"
    assert events[-1].data["active"] is False
    assert events[-1].data["distance"] == pytest.approx(700 / 0.3048, abs=2)  # current, not stale

    # A boat that is lost (no position) clears at once, with no distance.
    await step(15)
    await step(15)
    assert events[-1].data["active"] is True
    hass.states.async_set("device_tracker.sim_ais_1", "unavailable", {"vessel_role": "ais_target"})
    await hass.async_block_till_done()
    runtime.ais.tick()
    await hass.async_block_till_done()
    assert (events[-1].data["active"], events[-1].data["distance"]) == (False, None)
