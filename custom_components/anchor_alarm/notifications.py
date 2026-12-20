"""Notification delivery: once per event per target, critical repeats and heartbeat."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import logging
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.translation import async_get_translations

from . import const as c
from .const import CONF_NOTIFY_TARGETS, CONF_REPEAT_MINUTES, DOMAIN

if TYPE_CHECKING:
    from .runtime import BoatRuntime

_LOGGER = logging.getLogger(__name__)
SEND_TIMEOUT = 30


def normalize_target(target: str) -> str:
    """Return the notify service name without the domain."""
    return target.removeprefix("notify.").strip()


def _missing_error(target: str) -> str:
    return f"notify.{target} is not available"


def critical_data() -> dict[str, Any]:
    """Companion-app payload for critical alerts (iOS and Android keys together)."""
    return {
        "push": {"sound": {"name": "default", "critical": 1, "volume": 1.0}},
        "ttl": 0,
        "priority": "high",
        "channel": "alarm_stream",
    }


class NotificationDispatcher:
    """Per-entry notification sender."""

    def __init__(self, hass: HomeAssistant, runtime: BoatRuntime) -> None:
        """Initialize."""
        self.hass = hass
        self.runtime = runtime
        self.failed: dict[str, str] = {}
        self.missing: list[str] = []
        self.no_targets = False
        self.last_error: str | None = None
        self._repeat_cancel: Callable[[], None] | None = None
        self._repeat_episode: int | None = None
        self._translations: dict[str, str] = {}
        self._language: str | None = None
        self._services_event = asyncio.Event()

    @property
    def targets(self) -> list[str]:
        """Configured notify targets."""
        raw = self.runtime.entry.options.get(CONF_NOTIFY_TARGETS) or []
        return [normalize_target(t) for t in raw if normalize_target(t)]

    @property
    def fault(self) -> bool:
        """True when a target is failing, missing or none is configured while armed."""
        return bool(self.failed or self.missing or self.no_targets)

    def missing_now(self) -> list[str]:
        """Configured targets that have no registered notify service."""
        missing = [t for t in self.targets if not self.hass.services.has_service("notify", t)]
        for target in list(self.failed):
            if target not in missing and self.failed[target] == _missing_error(target):
                self.failed.pop(target)
        return missing

    async def async_text(self, key: str, **placeholders: Any) -> str:
        """Translated message text."""
        language = self.hass.config.language
        if language != self._language or not self._translations:
            self._translations = await async_get_translations(self.hass, language, "exceptions", {DOMAIN})
            self._language = language
        template = self._translations.get(f"component.{DOMAIN}.exceptions.{key}.message", key)
        try:
            return template.format(**placeholders)
        except KeyError, IndexError, ValueError:
            return template

    async def async_send(self, message: str, critical: bool = False, *, event: str) -> None:
        """Send one message to every configured target independently."""
        targets = self.targets
        _LOGGER.debug("Notification dispatch: event=%s critical=%s targets=%d", event, critical, len(targets))
        if not targets:
            return
        title = await self.async_text("notify_title", boat=self.runtime.boat_name)
        await asyncio.gather(*(self._send_one(t, title, message, critical, event) for t in targets))
        self.runtime.notify_state_changed()

    async def _send_one(self, target: str, title: str, message: str, critical: bool, event: str) -> None:
        data: dict[str, Any] = {"title": title, "message": message}
        if critical:
            # Sent to every target: notify groups forward it to phones, other services ignore it.
            data["data"] = critical_data()
        missing = not self.hass.services.has_service("notify", target)
        try:
            if missing:
                raise LookupError(_missing_error(target))
            _LOGGER.debug("Calling notify service: event=%s", event)
            async with asyncio.timeout(SEND_TIMEOUT):
                await self.hass.services.async_call("notify", target, data, blocking=True)
        except Exception as err:
            reason = (
                "service_missing"
                if missing
                else "timeout"
                if isinstance(err, TimeoutError)
                else "service_failed"
            )
            if self.failed.get(target) != str(err):
                _LOGGER.warning("Notification failed: %s (%s)", event, reason)
            self.failed[target] = str(err)
            self.last_error = reason
            _LOGGER.debug("Notify service result: event=%s outcome=%s", event, reason)
        else:
            self.failed.pop(target, None)
            _LOGGER.debug("Notify service result: event=%s outcome=accepted", event)

    def dispatch(self, message: str, critical: bool = False, *, event: str) -> None:
        """Fire-and-forget delivery outside the evaluation path."""
        self.runtime.entry.async_create_background_task(
            self.hass, self.async_send(message, critical, event=event), f"{DOMAIN}_notify"
        )

    def services_changed(self) -> None:
        """A notify service was registered or removed."""
        self._services_event.set()

    async def async_send_when_available(self, message: str, critical: bool = False, *, event: str) -> None:
        """Send to each target once its notify service exists; flag targets still missing at the deadline."""
        pending = self.targets
        if not pending:
            return
        title = await self.async_text("notify_title", boat=self.runtime.boat_name)
        timed_out = False

        @callback
        def _expire(_now: Any) -> None:
            nonlocal timed_out
            timed_out = True
            self._services_event.set()

        cancel = async_call_later(self.hass, c.RESTART_NOTIFY_TIMEOUT_S, _expire)
        try:
            while pending:
                self._services_event.clear()
                ready = [t for t in pending if self.hass.services.has_service("notify", t)]
                if ready:
                    await asyncio.gather(*(self._send_one(t, title, message, critical, event) for t in ready))
                    pending = [t for t in pending if t not in ready]
                    self.runtime.notify_state_changed()
                    continue
                if timed_out:
                    break
                _LOGGER.debug("Waiting for notify services: event=%s targets=%d", event, len(pending))
                await self._services_event.wait()
        finally:
            cancel()
        for target in pending:
            _LOGGER.warning("Notification failed: %s (service_missing)", event)
            self.failed[target] = f"{event} notification not delivered: {_missing_error(target)}"
            self.last_error = "service_missing"
        if pending:
            self.runtime.notify_state_changed()

    # ------------------------------------------------------------------ repeats
    @property
    def repeat_interval(self) -> float:
        """Critical repeat interval in seconds (0 disables)."""
        try:
            minutes = float(self.runtime.entry.options.get(CONF_REPEAT_MINUTES, 2.0))
        except TypeError, ValueError:
            minutes = 2.0
        return max(0.0, minutes * 60.0)

    @callback
    def start_repeat(self, episode: int) -> None:
        """Begin repeating for a critical episode."""
        self.stop_repeat()
        if self.repeat_interval <= 0:
            _LOGGER.debug("Critical notification repeats disabled")
            return
        _LOGGER.debug("Critical notification repeats started: interval_s=%s", self.repeat_interval)
        self._repeat_episode = episode
        self._schedule()

    @callback
    def _schedule(self) -> None:
        self._repeat_cancel = async_call_later(self.hass, self.repeat_interval, self._async_repeat)

    async def _async_repeat(self, _now: Any) -> None:
        self._repeat_cancel = None
        episode = self._repeat_episode
        if episode is None or not self.runtime.critical_episode_active(episode):
            return
        message = await self.runtime.async_critical_message(repeat=True)
        if not self.runtime.critical_episode_active(episode):
            return
        self.dispatch(message, critical=True, event="critical_repeat")
        self._schedule()

    @callback
    def stop_repeat(self) -> None:
        """Stop critical repeats."""
        self._repeat_episode = None
        if self._repeat_cancel is not None:
            self._repeat_cancel()
            self._repeat_cancel = None
            _LOGGER.debug("Critical notification repeats stopped")
