"""End-to-end Streamlit AppTest regression suite covering ALL Sections 1–4 populated & empty."""

from __future__ import annotations

import ast
from collections import Counter
from pathlib import Path

from streamlit.testing.v1 import AppTest

from schemas.metadata import TrackedParam
from schemas.site_infra import ClimateDailyRecord, ElevationRingSignal, FloodDischargeSignal, SiteInfraBundle
from schemas.urban import (
    ApiServiceStatus,
    CatchmentZone,
    CatchmentZones,
    LiveTrafficMetrics,
    STOCK_CATEGORY_LABELS,
    StockAndAnchors,
    StockCategoryCount,
    UrbanContextBundle,
    WorldPopDemographics,
)

APP_PATH = Path(__file__).resolve().parent.parent / "app.py"


def _mock_urban_context() -> UrbanContextBundle:
    stock = StockAndAnchors(
        **{
            k: StockCategoryCount(key=k, label=lbl, within_500m=2, within_2500m=15)
            for k, lbl in STOCK_CATEGORY_LABELS.items()
        }
    )
    cz = CatchmentZones(
        walk_5m=CatchmentZone(label="5-Min Walk", mode="walk", minutes=5, area_sqkm=0.25, is_measured=True),
        walk_10m=CatchmentZone(label="10-Min Walk", mode="walk", minutes=10, area_sqkm=0.9, is_measured=True),
        drive_15m=CatchmentZone(label="15-Min Drive", mode="drive", minutes=15, area_sqkm=50.0, is_measured=True),
        drive_30m=CatchmentZone(label="30-Min Drive", mode="drive", minutes=30, area_sqkm=200.0, is_measured=True),
        routing_mode="Measured (HeiGIT ORS)",
        peak_vs_offpeak_penalty_pct=TrackedParam(
            parameter_id="1.2_peak_vs_offpeak_penalty",
            owner="1.Urban",
            value=30.0,
            unit="%",
            epistemic_status="Uncertain",
            control_status="External",
            confidence="Low",
            source="Baseline",
            date="2026-12-22",
        ),
    )
    return UrbanContextBundle(
        lat=17.7185,
        lon=83.3315,
        catchments=cz,
        stock_and_anchors=stock,
        worldpop=WorldPopDemographics(status="live", total_population=450000.0, population_density=9000.0, data_year=2026, median_age=32.0, dependency_ratio_total=38.0),
        live_traffic=LiveTrafficMetrics(status="live", current_speed_kmh=28.0, free_flow_speed_kmh=32.0, congestion_ratio=0.12, congestion_label="Free Flow"),
        osm_status="live",
        osm_total_pois_2500m=165,
        api_health=[ApiServiceStatus(service="Mock API", status="live", latency_ms=10)],
    )


def _mock_site_infra_with_partial_nones() -> SiteInfraBundle:
    """Deliberately include None values inside live climate rows to guard against format crashes."""
    return SiteInfraBundle(
        lat=17.7185,
        lon=83.3315,
        climate_status="live",
        climate_start_date="2026-12-01",
        climate_end_date="2026-12-02",
        climate_daily=[
            ClimateDailyRecord(date="2026-12-01", temp_mean_c=26.5, temp_max_c=None, rh_mean_pct=None, wind_gust_max_kmh=None, precipitation_mm=None, sunshine_hours=None, solar_radiation_mj_m2=None),
        ],
        elevation=ElevationRingSignal(status="live", pin_elevation_m=15.0, ring_mean_m=14.0, pin_minus_ring_mean_m=1.0, relief_range_m=3.0),
        flood=FloodDischargeSignal(status="fallback", error_message="coastal grid"),
        api_health=[ApiServiceStatus(service="Mock Climate", status="live", latency_ms=12)],
    )


def test_app_has_no_duplicate_top_level_defs() -> None:
    tree = ast.parse(APP_PATH.read_text(encoding="utf-8"))
    defs = [n.name for n in tree.body if isinstance(n, (ast.FunctionDef, ast.ClassDef))]
    dups = {k: v for k, v in Counter(defs).items() if v > 1}
    assert not dups, f"Duplicate definitions in app.py: {dups}"


def test_app_cold_start_and_all_sections_populated() -> None:
    at = AppTest.from_file(str(APP_PATH), default_timeout=45)
    at.run()
    assert not at.exception, f"Cold start exception: {at.exception}"

    # Populate Section 1, Section 2, Section 3, and Section 4 simultaneously (guards unpack/format bugs!)
    at.session_state["lat"] = 17.7185
    at.session_state["lon"] = 83.3315
    at.session_state["is_default_pin"] = False
    at.session_state["plot_area_value"] = 1200.0
    at.session_state["urban_context"] = _mock_urban_context()
    at.session_state["urban_context_coord"] = (17.7185, 83.3315)
    at.session_state["mkt_selected_nbc"] = ["nbc_a4_residential"]
    at.session_state["site_infra_bundle"] = _mock_site_infra_with_partial_nones()
    at.session_state["site_infra_coord"] = (17.7185, 83.3315)
    at.session_state["bl_plot_width_m"] = 30.0
    at.session_state["bl_plot_depth_m"] = 40.0
    at.session_state["bl_road_width_m"] = 18.0
    at.session_state["bl_front_sb"] = 4.0
    at.session_state["bl_rear_sb"] = 6.0
    at.session_state["bl_side1_sb"] = 6.0
    at.session_state["bl_side2_sb"] = 6.0
    at.session_state["bl_zoning_h"] = 18.0
    at.run()

    assert not at.exception, f"Populated run exception: {at.exception}"
    assert not at.error, f"Populated run error: {[e.value for e in at.error]}"
