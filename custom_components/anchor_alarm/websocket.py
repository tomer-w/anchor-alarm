"""Authenticated WebSocket read API for the zone map card."""

from __future__ import annotations

from typing import Any

from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
import voluptuous as vol

from .const import DOMAIN, MODE_IDLE


@callback
def async_setup(hass: HomeAssistant) -> None:
    """Register websocket commands."""
    websocket_api.async_register_command(hass, ws_map_positions)


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/map_positions",
        vol.Required("entry_id"): str,
        vol.Optional("since_seq"): vol.Any(None, int),
        vol.Optional("session_id"): vol.Any(None, str),
        vol.Optional("ais_rev"): vol.Any(None, int),
        vol.Optional("ais_since_seq"): vol.Any(None, int),
        vol.Optional("ais_epoch"): vol.Any(None, int),
    }
)
@callback
def ws_map_positions(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Return the current bow position and session samples."""
    entry = hass.config_entries.async_get_entry(msg["entry_id"])
    if entry is None or entry.domain != DOMAIN or entry.state is not ConfigEntryState.LOADED:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Boat not found")
        return
    runtime = entry.runtime_data
    anchor_entity = er.async_get(hass).async_get_entity_id(
        "sensor", DOMAIN, f"{entry.entry_id}:anchor_location"
    )
    user = connection.user
    # The tracker is always checked; the anchor sensor too unless it was deleted from the registry.
    for entity_id in (anchor_entity, runtime.tracker):
        if entity_id is not None and not user.permissions.check_entity(entity_id, POLICY_READ):
            connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, "Unauthorized")
            return
    snap = runtime.snapshot
    samples = runtime.samples
    session_id = snap.session_id if snap.mode != MODE_IDLE else None
    since = msg.get("since_seq")
    if msg.get("session_id") != session_id or session_id != samples.session_id:
        since = None
    rows = samples.since(since) if session_id and samples.session_id == session_id else []
    bow = None
    if snap.bow_lat is not None:
        bow = {
            "latitude": snap.bow_lat,
            "longitude": snap.bow_lon,
            "heading": snap.true_heading,
            "accuracy": snap.accuracy,
            "last_known": snap.last_known,
            "offset_unapplied": snap.offset_unapplied,
        }
    ais: dict[str, Any] = {"ais_enabled": False}
    if runtime.ais is not None:
        ais = runtime.ais.map_payload(
            lambda entity_id: user.permissions.check_entity(entity_id, POLICY_READ),
            msg.get("ais_rev"),
            msg.get("ais_since_seq"),
            msg.get("ais_epoch"),
        )
    connection.send_result(
        msg["id"],
        {
            "session_id": session_id,
            "mode": snap.mode,
            "level": snap.level,
            "revision": snap.revision,
            "replace": since is None,
            "oldest_seq": samples.oldest_seq if session_id else None,
            "samples": rows,
            "bow": bow,
            "zone": snap.zone.as_dict() if snap.zone else None,
            "anchor": None
            if snap.anchor_lat is None
            else {"latitude": snap.anchor_lat, "longitude": snap.anchor_lon},
            "wind_direction": snap.wind_dir,
            "effective_shape": snap.effective_shape,
            "fallback_reason": snap.fallback_reason,
            "max_age": samples.max_age,
            **ais,
        },
    )
