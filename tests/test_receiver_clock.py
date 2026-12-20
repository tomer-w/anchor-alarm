"""Receiver-clock GPS freshness: pure classifier tests."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from custom_components.anchor_alarm.receiver_clock import (
    SOURCE_RECEIVER,
    SOURCE_REPORT,
    VERDICT_ADVANCED,
    VERDICT_BACKWARDS,
    VERDICT_FIRST,
    VERDICT_MISSING,
    VERDICT_NONE,
    VERDICT_REPEATED,
    ReceiverClock,
    receiver_time,
)


@pytest.mark.parametrize(
    ("attrs", "expected"),
    [
        ({"utc_time": 0}, ("utc_time", 0.0)),
        ({"utc_time": 86_399_999}, ("utc_time", 86_399_999.0)),
        ({"utc_time": None}, None),  # Core: unsupported receivers report null
        ({}, None),  # custom integration: attribute absent
        ({"utc_time": True}, None),
        ({"utc_time": -1}, None),
        ({"utc_time": 86_400_000}, None),
        (
            {"last_fix_at": "2026-12-20T10:00:01+00:00"},
            ("last_fix_at", datetime(2026, 12, 20, 10, 0, 1, tzinfo=UTC).timestamp()),
        ),
        ({"last_fix_at": "2026-12-20T10:00:01"}, None),  # no timezone: not a UTC fix time
        ({"last_fix_at": "soon"}, None),
    ],
)
def test_receiver_time_parsing(attrs: dict, expected) -> None:
    assert receiver_time(attrs) == expected


def test_advancing_repeated_and_backwards() -> None:
    clock = ReceiverClock()
    assert clock.source == SOURCE_REPORT
    assert clock.observe(("utc_time", 1000.0)) == VERDICT_FIRST
    assert clock.source == SOURCE_RECEIVER
    assert clock.observe(("utc_time", 2000.0)) == VERDICT_ADVANCED
    assert clock.observe(("utc_time", 2000.0)) == VERDICT_REPEATED  # replayed cache
    assert clock.observe(("utc_time", 1500.0)) == VERDICT_BACKWARDS
    assert clock.observe(("utc_time", 1600.0)) == VERDICT_ADVANCED  # baseline moved with the jump


def test_midnight_rollover_counts_as_advancing() -> None:
    clock = ReceiverClock()
    clock.observe(("utc_time", 86_399_000.0))
    assert clock.observe(("utc_time", 0.0)) == VERDICT_ADVANCED
    assert clock.observe(("utc_time", 1000.0)) == VERDICT_ADVANCED


def test_absent_present_absent() -> None:
    clock = ReceiverClock()
    assert clock.observe(None) == VERDICT_NONE  # never seen: report time, as before
    assert clock.observe(("utc_time", 5.0)) == VERDICT_FIRST
    assert clock.observe(None) == VERDICT_MISSING  # vanished while the fix stays: not fresh
    assert clock.source == SOURCE_RECEIVER
    clock.fix_lost()  # tracker lost its position
    assert clock.observe(None) == VERDICT_NONE
    assert clock.source == SOURCE_REPORT
    assert clock.observe(("utc_time", 5.0)) == VERDICT_REPEATED  # replay after reconnect


def test_last_fix_at_is_strictly_advancing() -> None:
    clock = ReceiverClock()
    clock.observe(("last_fix_at", 100.0))
    assert clock.observe(("last_fix_at", 100.0)) == VERDICT_REPEATED
    assert clock.observe(("last_fix_at", 101.0)) == VERDICT_ADVANCED
    assert clock.observe(("last_fix_at", 10.0)) == VERDICT_BACKWARDS
