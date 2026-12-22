"""Pure-Python tests for Step 4 (Redone) engine/site_infra.py & AST purity."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from engine.site_infra import (
    analyze_site_infra,
    compute_sun_path,
    default_field_checklist,
    degrees_to_compass,
    summarize_climate,
)
from schemas.metadata import TrackedParam
from schemas.parcel import BaseSiteProfile, PlaceDetails
from schemas.site_infra import (
    ClimateDailyRecord,
    ElevationRingSignal,
    FieldChecklistItem,
    FloodDischargeSignal,
    SiteInfraBundle,
)

ENGINE_DIR = Path(__file__).resolve().parent.parent / "engine"
FORBIDDEN_IMPORTS = {
    "streamlit",
    "requests",
    "httpx",
    "httpx2",
    "urllib",
    "http",
    "aiohttp",
    "google",
    "openai",
    "anthropic",
}


def _base_site(city: str = "Visakhapatnam", state: str = "Andhra Pradesh") -> BaseSiteProfile:
    return BaseSiteProfile(
        site_label="Test Plot",
        latitude=TrackedParam(parameter_id="0.1_lat", owner="0.Base", value=17.7185, unit="deg", epistemic_status="Known", control_status="Controllable", confidence="High", source="Pin", date="2026-12-22"),
        longitude=TrackedParam(parameter_id="0.1_lon", owner="0.Base", value=83.3315, unit="deg", epistemic_status="Known", control_status="Controllable", confidence="High", source="Pin", date="2026-12-22"),
        plot_area_sqm=TrackedParam(parameter_id="0.2_area", owner="0.Base", value=1000.0, unit="sq.m", epistemic_status="Known", control_status="Controllable", confidence="High", source="Manual", date="2026-12-22"),
        place_details=PlaceDetails(city_or_town=city, state=state, geocode_status="live"),
    )


def test_engine_ast_purity_all_modules() -> None:
    violations: list[str] = []
    for file_path in ENGINE_DIR.glob("*.py"):
        tree = ast.parse(file_path.read_text(encoding="utf-8"), filename=str(file_path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if alias.name.split(".")[0] in FORBIDDEN_IMPORTS:
                        violations.append(f"{file_path.name}:{node.lineno} imports {alias.name}")
            elif isinstance(node, ast.ImportFrom) and node.module:
                if node.module.split(".")[0] in FORBIDDEN_IMPORTS:
                    violations.append(f"{file_path.name}:{node.lineno} imports from {node.module}")
    assert not violations, f"Engine purity violations: {violations}"


def test_sun_path_visakhapatnam_and_kolkata() -> None:
    vizag = compute_sun_path(17.7185, 83.3315)
    assert len(vizag.entries) == 3
    summer_v, eq_v, winter_v = vizag.entries
    assert summer_v.solar_noon_altitude_deg == pytest.approx(84.3, abs=0.2)
    assert summer_v.noon_direction == "North"
    assert eq_v.sunrise_azimuth_deg == pytest.approx(90.0, abs=0.2)
    assert eq_v.sunset_azimuth_deg == pytest.approx(270.0, abs=0.2)
    assert winter_v.solar_noon_altitude_deg == pytest.approx(48.8, abs=0.2)

    kol = compute_sun_path(22.5726, 88.3639)
    summer_k, _, winter_k = kol.entries
    assert summer_k.solar_noon_altitude_deg == pytest.approx(89.1, abs=0.2)
    assert winter_k.solar_noon_altitude_deg == pytest.approx(44.0, abs=0.2)


def test_degrees_to_compass_and_climate_aggregation() -> None:
    assert degrees_to_compass(0) == "N"
    assert degrees_to_compass(90) == "E"
    assert degrees_to_compass(225) == "SW"
    assert degrees_to_compass(355) == "N"

    daily = [
        ClimateDailyRecord(date="2026-06-01", temp_mean_c=30.0, temp_max_c=36.0, temp_min_c=26.0, rh_mean_pct=78.0, rh_max_pct=92.0, wind_speed_max_kmh=24.0, wind_gust_max_kmh=72.0, wind_dir_dominant_deg=220.0, precipitation_mm=120.0, solar_radiation_mj_m2=18.0, sunshine_hours=7.5),
        ClimateDailyRecord(date="2026-06-02", temp_mean_c=29.0, temp_max_c=35.0, temp_min_c=25.0, rh_mean_pct=74.0, rh_max_pct=88.0, wind_speed_max_kmh=20.0, wind_gust_max_kmh=50.0, wind_dir_dominant_deg=230.0, precipitation_mm=15.0, solar_radiation_mj_m2=20.0, sunshine_hours=8.5),
    ]
    cs = summarize_climate(daily, status="live", start_date="2026-06-01", end_date="2026-06-02")
    assert cs.dominant_wind_sector == "SW"
    assert cs.annual_rainfall_mm == 135.0
    assert cs.max_daily_rain_mm == 120.0
    assert cs.peak_wind_gust_kmh == 72.0
    assert cs.mean_daily_sunshine_hrs == 8.0
    assert len(cs.monthly) == 1


def test_analyze_site_infra_flags_and_10_item_checklist() -> None:
    assert len(default_field_checklist()) == 10
    daily = [
        ClimateDailyRecord(date="2026-07-01", temp_mean_c=29.0, temp_max_c=35.0, temp_min_c=25.0, rh_mean_pct=80.0, rh_max_pct=95.0, wind_speed_max_kmh=28.0, wind_gust_max_kmh=95.0, wind_dir_dominant_deg=225.0, precipitation_mm=160.0, solar_radiation_mj_m2=16.0, sunshine_hours=6.0),
    ]
    bundle = SiteInfraBundle(
        lat=17.7185,
        lon=83.3315,
        climate_status="live",
        climate_start_date="2026-07-01",
        climate_end_date="2026-07-01",
        climate_daily=daily,
        elevation=ElevationRingSignal(status="live", pin_elevation_m=10.0, ring_mean_m=15.0, pin_minus_ring_mean_m=-5.0, relief_range_m=8.0, depression_flag=True),
        flood=FloodDischargeSignal(status="live", latest_discharge_m3s=20.0, peak_30d_discharge_m3s=75.0, mean_30d_discharge_m3s=22.0, peak_7d_forecast_m3s=30.0),
    )
    checklist = default_field_checklist()
    checklist[0] = FieldChecklistItem(item=checklist[0].item, status="Issue Flagged", note_or_value="Boundary mismatch")

    report = analyze_site_infra(_base_site(city="Delhi", state="Delhi"), bundle, checklist)
    codes = {f.code for f in report.friction_flags}
    assert "3.F1_HUMID_HEAT_STRESS" in codes
    assert "3.F1_HIGH_WIND_GUST" in codes
    assert "3.F1_EXTREME_RAIN_EVENT" in codes
    assert "3.F2_LOW_LYING_DEPRESSION" in codes
    assert "3.F2_RIVERINE_DISCHARGE_SPIKE" in codes
    assert "3.F2_HIGH_SEISMIC_ZONE" in codes
    assert "3.F3_FIELD_ISSUES_FLAGGED" in codes
    assert any("9/10 Field" in g for g in report.data_gaps)
    assert all(p.owner == "3.Physical" for p in report.tracked_params)
