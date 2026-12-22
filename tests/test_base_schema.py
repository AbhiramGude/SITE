"""Schema, validation, unit conversion, and engine AST purity tests for Step 1."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from pydantic import ValidationError

from engine.validation import (
    convert_from_sqm,
    convert_to_sqm,
    derive_site_label,
    validate_base_site,
    validate_coordinates,
    validate_plot_area,
    validate_tracked_param,
)
from schemas.metadata import TrackedParam
from schemas.parcel import BaseSiteProfile, PlaceDetails, SiteWorkspaceState

ROOT = Path(__file__).resolve().parent.parent
ENGINE_DIR = ROOT / "engine"

FORBIDDEN_IMPORTS = {
    "streamlit",
    "requests",
    "httpx",
    "urllib",
    "http",
    "aiohttp",
}


def test_engine_ast_purity() -> None:
    """engine/ must stay 100% pure Python (zero streamlit or HTTP imports)."""
    py_files = list(ENGINE_DIR.glob("*.py"))
    assert py_files, "Expected at least one Python file in engine/"

    violations: list[str] = []
    for file_path in py_files:
        tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    top_level = alias.name.split(".")[0]
                    if top_level in FORBIDDEN_IMPORTS:
                        violations.append(f"{file_path.name}:{node.lineno} imports {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                top_level = node.module.split(".")[0]
                if top_level in FORBIDDEN_IMPORTS:
                    violations.append(
                        f"{file_path.name}:{node.lineno} imports from {node.module}"
                    )

    assert not violations, f"Engine purity violations: {violations}"


@pytest.mark.parametrize(
    ("value", "unit", "expected_sqm"),
    [
        (100.0, "sq.m", 100.0),
        (1000.0, "sq.ft", 92.90304),
        (100.0, "sq.yd", 83.612736),
        (1.0, "acres", 4046.8564224),
    ],
)
def test_convert_to_sqm_and_roundtrip(value: float, unit: str, expected_sqm: float) -> None:
    sqm = convert_to_sqm(value, unit)  # type: ignore[arg-type]
    assert sqm == pytest.approx(expected_sqm, rel=1e-9)
    assert convert_from_sqm(sqm, unit) == pytest.approx(value, rel=1e-9)  # type: ignore[arg-type]


def test_convert_to_sqm_rejects_invalid_inputs() -> None:
    with pytest.raises(ValueError, match="Unsupported area unit"):
        convert_to_sqm(10.0, "hectares")  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="negative"):
        convert_to_sqm(-5.0, "sq.m")
    with pytest.raises(ValueError, match="finite"):
        convert_to_sqm(float("nan"), "sq.m")


def test_validate_coordinates_bounds_and_india_warning() -> None:
    inside = validate_coordinates(17.7231, 83.3012)
    assert inside.is_valid
    assert not inside.errors
    assert not inside.warnings

    outside_india = validate_coordinates(51.5074, -0.1278)
    assert outside_india.is_valid
    assert not outside_india.errors
    assert any("India bounding box" in w for w in outside_india.warnings)

    bad_lat = validate_coordinates(95.0, 80.0)
    assert not bad_lat.is_valid
    assert bad_lat.errors

    bad_lon = validate_coordinates(17.0, -190.0)
    assert not bad_lon.is_valid
    assert bad_lon.errors

    nan_coord = validate_coordinates(float("nan"), 80.0)
    assert not nan_coord.is_valid


def test_validate_plot_area() -> None:
    unset = validate_plot_area(None)
    assert unset.is_valid
    assert unset.warnings

    zero = validate_plot_area(0.0)
    assert not zero.is_valid
    assert zero.errors

    negative = validate_plot_area(-100.0)
    assert not negative.is_valid
    assert negative.errors

    valid = validate_plot_area(500.0)
    assert valid.is_valid
    assert not valid.errors
    assert not valid.warnings


def test_tracked_param_and_workspace_placeholders() -> None:
    param = TrackedParam(
        parameter_id="0.2_plot_area",
        owner="0.Base",
        value=450.5,
        unit="sq.m",
        epistemic_status="Known",
        control_status="Controllable",
        confidence="High",
        source="User Manual Entry",
        date="2026-12-22",
    )
    assert validate_tracked_param(param).is_valid

    with pytest.raises(ValidationError):
        TrackedParam(
            parameter_id="0.2_plot_area",
            owner="0.Base",
            value=450.5,
            epistemic_status="Known",
            control_status="Controllable",
            confidence="High",
            source="User Manual Entry",
            date="22-12-2026",
        )

    profile = BaseSiteProfile(
        site_label="Test Plot",
        latitude=TrackedParam(
            parameter_id="0.1_latitude",
            owner="0.Base",
            value=17.7231,
            unit="deg",
            epistemic_status="Known",
            control_status="Controllable",
            confidence="High",
            source="User Map Pin",
            date="2026-12-22",
        ),
        longitude=TrackedParam(
            parameter_id="0.1_longitude",
            owner="0.Base",
            value=83.3012,
            unit="deg",
            epistemic_status="Known",
            control_status="Controllable",
            confidence="High",
            source="User Map Pin",
            date="2026-12-22",
        ),
        plot_area_sqm=param,
        place_details=PlaceDetails(
            suburb_or_locality="Dwaraka Nagar",
            city_or_town="Visakhapatnam",
            state="Andhra Pradesh",
            geocode_status="live",
        ),
    )
    state = SiteWorkspaceState(base_site=profile)
    assert state.urban_analysis is None
    assert state.market_analysis is None
    assert state.site_infra is None
    assert state.byelaws is None
    assert state.cross_analysis is None
    assert state.hbu is None
    assert state.risks is None
    assert state.guidance is None
    assert derive_site_label(profile.place_details) == "Dwaraka Nagar, Visakhapatnam"


def test_validate_base_site_aggregates_results() -> None:
    res = validate_base_site(51.5, -0.1, None)
    assert res.is_valid
    assert len(res.warnings) == 2

    invalid = validate_base_site(100.0, 80.0, -10.0)
    assert not invalid.is_valid
    assert len(invalid.errors) == 2
