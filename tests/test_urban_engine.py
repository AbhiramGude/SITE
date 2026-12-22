"""Pure-Python tests for engine/urban.py and AST purity across all engine modules."""

from __future__ import annotations

import ast
from pathlib import Path

from engine.urban import (
    analyze_urban_section,
    classify_permeability,
    compute_connectivity_index,
    split_pipeline_projects,
)
from schemas.metadata import TrackedParam
from schemas.parcel import BaseSiteProfile, PlaceDetails
from schemas.urban import (
    ApiServiceStatus,
    BarrierItem,
    CatchmentZone,
    CatchmentZones,
    LiveTrafficMetrics,
    PipelineProject,
    PopulationTrendPoint,
    RoadHierarchyCounts,
    STOCK_CATEGORY_LABELS,
    StockAndAnchors,
    StockCategoryCount,
    UrbanContextBundle,
    UrbanManualOverrides,
    WorldPopDemographics,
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


def _sample_base_site() -> BaseSiteProfile:
    return BaseSiteProfile(
        site_label="Sample Site",
        latitude=TrackedParam(
            parameter_id="0.1_latitude",
            owner="0.Base",
            value=17.7185,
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
            value=83.3315,
            unit="deg",
            epistemic_status="Known",
            control_status="Controllable",
            confidence="High",
            source="User Map Pin",
            date="2026-12-22",
        ),
        plot_area_sqm=TrackedParam(
            parameter_id="0.2_plot_area",
            owner="0.Base",
            value=1200.0,
            unit="sq.m",
            epistemic_status="Known",
            control_status="Controllable",
            confidence="High",
            source="User Manual Entry",
            date="2026-12-22",
        ),
        place_details=PlaceDetails(city_or_town="Sample City", geocode_status="live"),
    )


def _sample_context(*, is_measured: bool = True, osm_status: str = "live", pois_2500: int = 120) -> UrbanContextBundle:
    stock = StockAndAnchors(
        **{
            k: StockCategoryCount(key=k, label=lbl, within_500m=2 if k == "shops_retail" else 0, within_2500m=10)
            for k, lbl in STOCK_CATEGORY_LABELS.items()
        }
    )
    cz = CatchmentZones(
        walk_5m=CatchmentZone(label="5-Min Walk", mode="walk", minutes=5, area_sqkm=0.25, is_measured=is_measured),
        walk_10m=CatchmentZone(label="10-Min Walk", mode="walk", minutes=10, area_sqkm=1.0, is_measured=is_measured),
        drive_15m=CatchmentZone(label="15-Min Drive", mode="drive", minutes=15, area_sqkm=20.0, is_measured=is_measured),
        drive_30m=CatchmentZone(label="30-Min Drive", mode="drive", minutes=30, area_sqkm=80.0, is_measured=is_measured),
        routing_mode="Measured (HeiGIT ORS)" if is_measured else "Estimated (Radial Fallback)",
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
        road_hierarchy=RoadHierarchyCounts(trunk=2, primary=3, secondary=5, tertiary=8, residential=40),
        nearest_mapped_road_name="Main Arterial",
        nearest_mapped_road_class="primary",
        intersection_count_1km=108,
        barrier_severances=[
            BarrierItem(barrier_type="High-Speed Highway", name="NH-16", distance_m=220.0, severity="High", lat=17.72, lon=83.33),
            BarrierItem(barrier_type="Railway Track", name="Main Line", distance_m=310.0, severity="High", lat=17.721, lon=83.332),
        ],
        traffic_signals_1km=4,
        railway_level_crossings_2km=1,
        nearest_bus_stop_m=950.0,
        transit_stops_800m=0,
        transit_stops_2500m=12,
        city_tier_key="tier2_city",
        suggested_density_per_sqkm=6500.0,
        suggested_daytime_multiplier=1.15,
        density_source_note="Tier-2 preset",
        osm_total_pois_2500m=pois_2500,
        osm_status=osm_status,  # type: ignore[arg-type]
        api_health=[ApiServiceStatus(service="OSM", status=osm_status)],  # type: ignore[arg-type]
    )


def test_engine_ast_purity_no_http_or_ai_sdks() -> None:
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


def test_connectivity_index_and_permeability() -> None:
    assert compute_connectivity_index(0) == 0.0
    assert compute_connectivity_index(90) == 50.0
    assert compute_connectivity_index(500) == 100.0
    assert classify_permeability(70.0, True) == "High"
    assert classify_permeability(45.0, True) == "Moderate"
    assert classify_permeability(15.0, True) == "Low"
    assert classify_permeability(80.0, False) == "Unknown"


def test_pipeline_base_case_filter_strict() -> None:
    projects = [
        PipelineProject(project_name="Funded Flyover", status_tier="Sanctioned & Funded", enters_base_case=False),
        PipelineProject(project_name="Metro Phase 1 DPR", status_tier="DPR / Alignment Notified", enters_base_case=True),
        PipelineProject(project_name="Rumor Ring Road", status_tier="Proposal / Rumor", enters_base_case=True),
    ]
    all_u, base_u, spec_u = split_pipeline_projects(projects)
    assert len(all_u) == 3
    assert [p.project_name for p in base_u] == ["Funded Flyover"]
    assert all(p.enters_base_case for p in base_u)
    assert len(spec_u) == 2
    assert all(not p.enters_base_case for p in spec_u)


def test_analyze_urban_section_pop_math_and_friction_flags() -> None:
    base = _sample_base_site()
    ctx = _sample_context(is_measured=False, osm_status="live", pois_2500=120)
    overrides = UrbanManualOverrides(
        density_per_sqkm=None,
        pipeline_projects=[
            PipelineProject(project_name="Funded Road", status_tier="Sanctioned & Funded"),
            PipelineProject(project_name="DPR Metro", status_tier="DPR / Alignment Notified"),
            PipelineProject(project_name="Rumored Sea Link", status_tier="Proposal / Rumor"),
        ],
    )
    report = analyze_urban_section(base, ctx, overrides)
    assert report.trajectory.population.resident_pop_15m.value == 130000
    assert report.trajectory.population.daytime_floating_pop_est.value >= 149500
    assert report.trajectory.population.daytime_floating_pop_est.epistemic_status == "Uncertain"
    assert report.trajectory.population.resident_pop_15m.epistemic_status == "Uncertain"
    assert report.accessibility.walkability.approach_quality.shade_rating is None
    assert report.accessibility.walkability.approach_quality.lighting_rating is None
    assert report.accessibility.walkability.approach_quality.crossing_safety is None
    assert len(report.base_case_projects) == 1
    assert len(report.speculative_projects) == 2

    codes = {f.code for f in report.friction_flags}
    assert "1.F1_MACRO_MICRO_GAP" in codes
    assert "1.F2_PIPELINE_CREDIBILITY" in codes
    assert "1.F3_TRANSIT_LAST_MILE" in codes
    assert "1.F5_RADIAL_FALLBACK" in codes
    assert "1.F6_LEVEL_CROSSING" in codes
    assert all(p.owner == "1.Urban" for p in report.tracked_params)


def test_known_density_override_updates_epistemic_status() -> None:
    base = _sample_base_site()
    ctx = _sample_context(is_measured=True)
    ov = UrbanManualOverrides(density_per_sqkm=10000.0, density_is_known=True)
    report = analyze_urban_section(base, ctx, ov)
    assert report.trajectory.population.resident_pop_15m.value == 200000
    assert report.trajectory.population.resident_pop_15m.epistemic_status == "Known"
    assert report.trajectory.population.pop_density_per_sqkm.epistemic_status == "Known"


def test_worldpop_live_and_heavy_traffic_friction_flag() -> None:
    base = _sample_base_site()
    ctx = _sample_context(is_measured=True)
    ctx = ctx.model_copy(
        update={
            "worldpop": WorldPopDemographics(
                status="live",
                data_year=2026,
                data_source="WorldPop Global2 R2025A, 100 m",
                area_km2=20.0,
                total_population=185000.0,
                population_density=9250.0,
                median_age=32.3,
                sex_ratio=100.8,
                dependency_ratio_total=38.4,
                youth_share_pct=19.5,
                working_age_share_pct=72.3,
                senior_share_pct=8.2,
                annual_growth_rate_pct=1.42,
                trend_points=[
                    PopulationTrendPoint(year=2015, total_population=158000.0, population_density=7900.0),
                    PopulationTrendPoint(year=2026, total_population=185000.0, population_density=9250.0),
                ],
            ),
            "live_traffic": LiveTrafficMetrics(
                status="live",
                current_speed_kmh=18.0,
                free_flow_speed_kmh=40.0,
                congestion_ratio=0.55,
                congestion_label="Heavy Congestion",
                source="TomTom Traffic Flow Segment API v4",
            ),
        }
    )
    report = analyze_urban_section(base, ctx, UrbanManualOverrides())
    assert report.trajectory.population.resident_pop_15m.value == 185000
    assert report.trajectory.population.resident_pop_15m.epistemic_status == "Known"
    assert report.trajectory.population.daytime_floating_pop_est.epistemic_status == "Uncertain"
    assert report.trajectory.population.annual_growth_rate_pct.value == 1.42
    assert any(f.code == "1.F7_LIVE_CONGESTION" for f in report.friction_flags)
