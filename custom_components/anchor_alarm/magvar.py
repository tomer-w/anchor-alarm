"""Magnetic variation from the World Magnetic Model (WMM2025, via pygeomag)."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
import logging
from typing import TYPE_CHECKING, Any

from pygeomag import GeoMag

from .const import DOMAIN
from .geometry import haversine

if TYPE_CHECKING:
    from homeassistant.core import HomeAssistant

_LOGGER = logging.getLogger(__name__)

COEFFICIENTS_FILE = "wmm/WMM_2025.COF"
DATA_MODEL = f"{DOMAIN}_magvar_model"
REFRESH_DISTANCE_M = 10_000.0
REFRESH_AGE_S = 24 * 3600.0


def load_model() -> GeoMag:
    """Build the model and read its coefficients file (blocking I/O)."""
    model = GeoMag(coefficients_file=COEFFICIENTS_FILE)
    model.life_span  # noqa: B018 - loads the coefficients now rather than on the event loop
    return model


async def async_get_model(hass: HomeAssistant) -> GeoMag:
    """The shared model for this Home Assistant instance, loaded once in the executor."""
    model = hass.data.get(DATA_MODEL)
    if model is None:
        model = await hass.async_add_executor_job(load_model)
        model = hass.data.setdefault(DATA_MODEL, model)
    return model


def decimal_year(utc: datetime) -> float:
    """The time as a decimal year (2026.5 is mid-2026)."""
    if utc.tzinfo is None:
        utc = utc.replace(tzinfo=UTC)
    start = datetime(utc.year, 1, 1, tzinfo=UTC)
    end = datetime(utc.year + 1, 1, 1, tzinfo=UTC)
    return utc.year + (utc - start).total_seconds() / (end - start).total_seconds()


def declination(model: GeoMag, latitude: float, longitude: float, utc: datetime) -> float:
    """Magnetic variation in degrees at sea level (east positive). Raises outside the model."""
    return float(model.calculate(glat=latitude, glon=longitude, alt=0.0, time=decimal_year(utc)).d)


class VariationCache:
    """Per-boat variation, recalculated only after a long move or once a day.

    Any model error (for example a date outside the model's validity) makes the variation
    unknown; it is logged once.
    """

    def __init__(self, compute: Callable[[float, float, datetime], float]) -> None:
        """Initialize with a ``(latitude, longitude, utc) -> degrees`` function."""
        self._compute = compute
        self._at: tuple[float, float, datetime] | None = None
        self._value: float | None = None
        self._warned = False

    @classmethod
    def for_model(cls, model: GeoMag) -> VariationCache:
        """Cache backed by a WMM model."""
        return cls(lambda lat, lon, utc: declination(model, lat, lon, utc))

    def __call__(self, latitude: float, longitude: float, utc: datetime) -> float | None:
        """Variation at this position and time, or None when unknown."""
        if self._at is not None:
            lat, lon, when = self._at
            if (
                abs((utc - when).total_seconds()) < REFRESH_AGE_S
                and haversine(lat, lon, latitude, longitude) <= REFRESH_DISTANCE_M
            ):
                return self._value
        self._at = (latitude, longitude, utc)
        try:
            self._value = self._compute(latitude, longitude, utc)
        except Exception as err:
            self._value = None
            if not self._warned:
                self._warned = True
                _LOGGER.warning("Magnetic variation unavailable from the World Magnetic Model: %s", err)
        return self._value

    def diagnostics(self) -> dict[str, Any]:
        """The last calculation, with the position rounded to whole degrees for privacy."""
        if self._at is None:
            return {"variation_deg": None, "computed_for_time": None, "computed_near": None}
        lat, lon, when = self._at
        return {
            "variation_deg": None if self._value is None else round(self._value, 1),
            "computed_for_time": when.isoformat(timespec="minutes"),
            # Whole degrees (about 100 km) are enough to check the model value.
            "computed_near": {"lat_deg": round(lat), "lon_deg": round(lon)},
        }
