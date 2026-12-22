"""Pure-Python validation and analytical engines for SiteScope v2."""

from engine.byelaws import (
    analyze_byelaws,
    default_clearances,
    get_opt_in_baseline_envelope,
    load_byelaw_rules,
    suggest_jurisdiction,
)
from engine.market import analyze_market_section
from engine.site_infra import (
    analyze_site_infra,
    compute_sun_path,
    default_field_checklist,
    degrees_to_compass,
    lookup_seismic_zone,
    summarize_climate,
)
from engine.urban import (
    analyze_urban_section,
    classify_permeability,
    compute_connectivity_index,
    split_pipeline_projects,
)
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
    "analyze_byelaws",
    "analyze_market_section",
    "analyze_site_infra",
    "analyze_urban_section",
    "classify_permeability",
    "compute_connectivity_index",
    "compute_sun_path",
    "convert_from_sqm",
    "convert_to_sqm",
    "default_clearances",
    "default_field_checklist",
    "degrees_to_compass",
    "derive_site_label",
    "get_opt_in_baseline_envelope",
    "is_within_india_bbox",
    "load_byelaw_rules",
    "lookup_seismic_zone",
    "split_pipeline_projects",
    "suggest_jurisdiction",
    "validate_base_site",
    "validate_coordinates",
    "validate_plot_area",
    "validate_tracked_param",
]
