"""Pure-Python coordinate, plot area, unit conversion, and metadata validators.

Strict boundary rule: this module must NEVER import streamlit, requests, or any
HTTP client library.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from datetime import date as dt_date
from typing import Literal

from schemas.metadata import TrackedParam
from schemas.parcel import PlaceDetails

PlotAreaUnit = Literal["sq.m", "sq.ft", "sq.yd", "acres"]

INDIA_LAT_MIN = 6.5
INDIA_LAT_MAX = 37.5
INDIA_LON_MIN = 68.0
INDIA_LON_MAX = 97.5

# Exact international conversion factors to square meters.
SQM_PER_UNIT: dict[str, float] = {
    "sq.m": 1.0,
    "sq.ft": 0.09290304,
    "sq.yd": 0.83612736,
    "acres": 4046.8564224,
}


@dataclass
class ValidationResult:
    """Structured validation outcome containing blocking errors and non-blocking warnings."""

    is_valid: bool
    warnings: list[str] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)


def convert_to_sqm(value: float, unit: PlotAreaUnit) -> float:
    """Convert a plot area value from sq.m, sq.ft, sq.yd, or acres to square meters."""
    if unit not in SQM_PER_UNIT:
        raise ValueError(f"Unsupported area unit: {unit!r}. Expected one of {list(SQM_PER_UNIT)}.")
    numeric = float(value)
    if not math.isfinite(numeric):
        raise ValueError("Plot area must be a finite number.")
    if numeric < 0:
        raise ValueError("Plot area cannot be negative.")
    return numeric * SQM_PER_UNIT[unit]


def convert_from_sqm(value_sqm: float, unit: PlotAreaUnit) -> float:
    """Convert a plot area value in square meters to the requested unit."""
    if unit not in SQM_PER_UNIT:
        raise ValueError(f"Unsupported area unit: {unit!r}. Expected one of {list(SQM_PER_UNIT)}.")
    numeric = float(value_sqm)
    if not math.isfinite(numeric):
        raise ValueError("Plot area must be a finite number.")
    if numeric < 0:
        raise ValueError("Plot area cannot be negative.")
    return numeric / SQM_PER_UNIT[unit]


def is_within_india_bbox(lat: float, lon: float) -> bool:
    """Return True if (lat, lon) lies within the India bounding box."""
    return (
        INDIA_LAT_MIN <= lat <= INDIA_LAT_MAX
        and INDIA_LON_MIN <= lon <= INDIA_LON_MAX
    )


def validate_coordinates(lat: float, lon: float) -> ValidationResult:
    """Validate geographic coordinates; warn (do not block) outside India bounds."""
    errors: list[str] = []
    warnings: list[str] = []

    if not math.isfinite(lat):
        errors.append("Latitude must be a finite number.")
    elif not (-90.0 <= lat <= 90.0):
        errors.append(f"Latitude {lat} is out of valid range [-90, 90].")

    if not math.isfinite(lon):
        errors.append("Longitude must be a finite number.")
    elif not (-180.0 <= lon <= 180.0):
        errors.append(f"Longitude {lon} is out of valid range [-180, 180].")

    if not errors and not is_within_india_bbox(lat, lon):
        warnings.append(
            f"Coordinates ({lat:.5f}, {lon:.5f}) are outside the India bounding box "
            f"({INDIA_LAT_MIN}–{INDIA_LAT_MAX} N, {INDIA_LON_MIN}–{INDIA_LON_MAX} E)."
        )

    return ValidationResult(is_valid=len(errors) == 0, warnings=warnings, errors=errors)


def validate_plot_area(plot_area_sqm: float | None) -> ValidationResult:
    """Validate plot area in square meters.

    A value of None is allowed (unset, zero silent defaults) with a warning.
    When provided, plot_area_sqm must be finite and strictly greater than 0.
    """
    errors: list[str] = []
    warnings: list[str] = []

    if plot_area_sqm is None:
        warnings.append("Plot area has not been entered yet.")
    elif not math.isfinite(plot_area_sqm):
        errors.append("Plot area must be a finite number.")
    elif plot_area_sqm <= 0:
        errors.append("Plot area must be greater than 0 sq.m.")

    return ValidationResult(is_valid=len(errors) == 0, warnings=warnings, errors=errors)


def validate_tracked_param(param: TrackedParam) -> ValidationResult:
    """Validate metadata completeness and ISO date format for a TrackedParam."""
    errors: list[str] = []
    warnings: list[str] = []

    if not param.parameter_id.strip():
        errors.append("parameter_id cannot be empty.")
    if not param.source.strip():
        errors.append("source cannot be empty.")

    try:
        dt_date.fromisoformat(param.date)
        if len(param.date) != 10:
            errors.append(f"date {param.date!r} must be formatted as YYYY-MM-DD.")
    except ValueError:
        errors.append(f"date {param.date!r} is not a valid ISO YYYY-MM-DD date.")

    if param.value is None:
        warnings.append(f"Parameter '{param.parameter_id}' currently has no value.")

    return ValidationResult(is_valid=len(errors) == 0, warnings=warnings, errors=errors)


def validate_base_site(
    lat: float,
    lon: float,
    plot_area_sqm: float | None,
) -> ValidationResult:
    """Combine coordinate and plot area validations into one ValidationResult."""
    coord_res = validate_coordinates(lat, lon)
    area_res = validate_plot_area(plot_area_sqm)
    errors = [*coord_res.errors, *area_res.errors]
    warnings = [*coord_res.warnings, *area_res.warnings]
    return ValidationResult(is_valid=len(errors) == 0, warnings=warnings, errors=errors)


def derive_site_label(place: PlaceDetails) -> str:
    """Build a concise default site label from resolved place details."""
    parts: list[str] = []
    for candidate in (
        place.suburb_or_locality,
        place.road_or_street,
        place.city_or_town,
        place.district,
        place.state,
    ):
        cleaned = candidate.strip()
        if cleaned and cleaned not in parts:
            parts.append(cleaned)
        if len(parts) == 2:
            break
    return ", ".join(parts)
