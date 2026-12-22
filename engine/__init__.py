"""Pure-Python validation and unit conversion engine for SiteScope v2."""

from engine.validation import (
    INDIA_LAT_MAX,
    INDIA_LAT_MIN,
    INDIA_LON_MAX,
    INDIA_LON_MIN,
    SQM_PER_UNIT,
    ValidationResult,
    convert_from_sqm,
    convert_to_sqm,
    derive_site_label,
    is_within_india_bbox,
    validate_base_site,
    validate_coordinates,
    validate_plot_area,
    validate_tracked_param,
)

__all__ = [
    "INDIA_LAT_MAX",
    "INDIA_LAT_MIN",
    "INDIA_LON_MAX",
    "INDIA_LON_MIN",
    "SQM_PER_UNIT",
    "ValidationResult",
    "convert_from_sqm",
    "convert_to_sqm",
    "derive_site_label",
    "is_within_india_bbox",
    "validate_base_site",
    "validate_coordinates",
    "validate_plot_area",
    "validate_tracked_param",
]
