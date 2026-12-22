"""Pure-Python tests for Step 5: engine/byelaws.py (AP & KMC 4-layer envelope, gates & AST purity)."""

from __future__ import annotations

import ast
from pathlib import Path

from engine.byelaws import (
    analyze_byelaws,
    get_opt_in_baseline_envelope,
    suggest_jurisdiction,
)
from schemas.byelaws import EnvelopeInputs, TitleGovernanceInput, ZoningOverlaysInput
from schemas.metadata import TrackedParam
from schemas.parcel import BaseSiteProfile, PlaceDetails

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


def _base_site(area_sqm: float | None = 1000.0, state: str = "Andhra Pradesh", city: str = "Visakhapatnam") -> BaseSiteProfile:
    return BaseSiteProfile(
        site_label="Test Plot",
        latitude=TrackedParam(parameter_id="0.1_lat", owner="0.Base", value=17.7185, unit="deg", epistemic_status="Known", control_status="Controllable", confidence="High", source="Pin", date="2026-12-22"),
        longitude=TrackedParam(parameter_id="0.1_lon", owner="0.Base", value=83.3315, unit="deg", epistemic_status="Known", control_status="Controllable", confidence="High", source="Pin", date="2026-12-22"),
        plot_area_sqm=TrackedParam(parameter_id="0.2_area", owner="0.Base", value=area_sqm, unit="sq.m", epistemic_status="Known" if area_sqm else "Uncertain", control_status="Controllable", confidence="High" if area_sqm else "Low", source="Manual", date="2026-12-22"),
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


def test_jurisdiction_suggestion_and_opt_in_baselines() -> None:
    assert suggest_jurisdiction("Andhra Pradesh", "Visakhapatnam") == "ap_vizag"
    assert suggest_jurisdiction("West Bengal", "Kolkata") == "wb_kolkata"

    ap_preset = get_opt_in_baseline_envelope("ap_vizag", "nbc_a4_residential", 1200.0, 18.0)
    assert ap_preset["base_far"] is None  # AP setback-height regime
    assert ap_preset["front_setback_m"] == 4.0
    assert ap_preset["rules_epistemic"] == "Uncertain"

    kmc_preset = get_opt_in_baseline_envelope("wb_kolkata", "nbc_a4_residential", 1000.0, 18.0)
    assert kmc_preset["base_far"] == 2.5
    assert kmc_preset["max_ground_coverage_pct"] == 50.0
    assert kmc_preset["rules_epistemic"] == "Uncertain"


def test_ap_vizag_setback_height_envelope_and_gates() -> None:
    base = _base_site(area_sqm=2000.0, state="Andhra Pradesh", city="Visakhapatnam")
    zoning = ZoningOverlaysInput(
        jurisdiction_id="ap_vizag",
        master_plan_zone="Residential",
        nbc_group_id="nbc_a4_residential",
        permissibility_status="Permissible",
        crz_coastal_overlay=True,
        overlay_deduction_sqm=100.0,
    )
    env_in = EnvelopeInputs(
        jurisdiction_id="ap_vizag",
        plot_width_m=40.0,
        plot_depth_m=50.0,
        road_width_m=18.0,
        road_widening_deduction_sqm=150.0,
        tdr_surrender_credit=True,
        front_setback_m=4.0,
        rear_setback_m=6.0,
        side_1_setback_m=6.0,
        side_2_setback_m=6.0,
        zoning_height_cap_m=24.0,
        aai_aviation_cap_m=21.0,
        stilt_or_plinth_m=2.5,
        floor_to_floor_m=3.2,
        required_ecs=40,
        achievable_ecs=30,
    )
    report = analyze_byelaws(base, zoning, env_in, title_gov=TitleGovernanceInput())
    ev = report.envelope
    assert report.regime == "AP_Setback_Height"
    assert ev.status == "Computed"
    assert ev.recognized_plot_sqm == 1750.0  # 2000 - 150 - 100
    assert ev.tdr_credit_eligible is True
    assert ev.setback_polygon_sqm == (40.0 - 12.0) * (50.0 - 10.0)  # 1120 m²
    assert ev.effective_max_height_m == 21.0  # AAI cap binds over 24 m zoning
    assert ev.max_storeys == 5  # floor((21 - 2.5)/3.2) = 5
    assert ev.parking_deficit_ecs == 10
    assert "Parking Capacity" in ev.binding_constraint
    assert report.title_gate_passed is False  # Pending EC never passes!

    codes = {f.code for f in report.friction_flags}
    assert "4.F1_OVERLAY_BUFFER_DEDUCTION" in codes
    assert "4.F2_HIGH_RISE_FIRE_CLIFF" in codes
    assert "4.F3_PARKING_DEFICIT" in codes
    assert "4.F5_TITLE_EC_PENDING" in codes
    assert all(p.owner == "4.Byelaws" for p in report.tracked_params)


def test_kmc_kolkata_far_gc_regime_and_verified_title() -> None:
    base = _base_site(area_sqm=1000.0, state="West Bengal", city="Kolkata")
    zoning = ZoningOverlaysInput(
        jurisdiction_id="wb_kolkata",
        master_plan_zone="Mixed Residential",
        nbc_group_id="nbc_a4_residential",
        permissibility_status="Permissible",
    )
    env_in = EnvelopeInputs(
        jurisdiction_id="wb_kolkata",
        plot_width_m=25.0,
        plot_depth_m=40.0,
        road_width_m=18.0,
        base_far=2.5,
        bonus_tdr_far=0.25,
        max_ground_coverage_pct=50.0,
        front_setback_m=2.0,
        rear_setback_m=3.0,
        side_1_setback_m=1.2,
        side_2_setback_m=2.5,
        zoning_height_cap_m=30.0,
        stilt_or_plinth_m=2.4,
        floor_to_floor_m=3.15,
    )
    tg = TitleGovernanceInput(
        ownership_tenure="Freehold",
        encumbrance_certificate_clear="Pass",
        nala_conversion_status="Pass",
        litigation_or_easement_flag=False,
        approval_route="As-of-Right",
    )
    report = analyze_byelaws(base, zoning, env_in, title_gov=tg)
    ev = report.envelope
    assert report.regime == "KMC_FAR_GC"
    assert ev.max_far_bua_sqm == 2750.0  # 1000 * 2.75
    assert ev.gc_footprint_cap_sqm == 500.0  # 50% of 1000
    assert ev.footprint_sqm == 500.0  # GC binds over setback polygon (21.3 * 35 = 745.5)
    assert ev.binding_constraint == "FAR Cap (Layer 1)"
    assert ev.realizable_gfa_sqm == 2750.0
    assert report.title_gate_passed is True
