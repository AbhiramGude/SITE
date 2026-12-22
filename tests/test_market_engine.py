"""Pure-Python evidence-only tests for engine/market.py and AST purity."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest

from engine.market import analyze_market_section
from schemas.market import AssetClassEvidence, ExtrinsicMarketInput, IntrinsicMarketInput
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


def _tp(pid: str, value: float, unit: str = "") -> TrackedParam:
    return TrackedParam(
        parameter_id=pid,
        owner="2.Market",
        value=value,
        unit=unit or None,
        epistemic_status="Known",
        control_status="External",
        confidence="High",
        source="Test Verified Evidence",
        date="2026-12-22",
    )


def _base_site(area_sqm: float | None = 1000.0) -> BaseSiteProfile:
    return BaseSiteProfile(
        site_label="Test Plot",
        latitude=TrackedParam(
            parameter_id="0.1_latitude",
            owner="0.Base",
            value=17.7185,
            unit="deg",
            epistemic_status="Known",
            control_status="Controllable",
            confidence="High",
            source="Pin",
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
            source="Pin",
            date="2026-12-22",
        ),
        plot_area_sqm=TrackedParam(
            parameter_id="0.2_plot_area",
            owner="0.Base",
            value=area_sqm,
            unit="sq.m",
            epistemic_status="Known" if area_sqm else "Uncertain",
            control_status="Controllable",
            confidence="High" if area_sqm else "Low",
            source="Manual",
            date="2026-12-22",
        ),
        place_details=PlaceDetails(state="Andhra Pradesh", geocode_status="live"),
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


def test_skip_if_empty_produces_no_fabricated_numbers() -> None:
    report = analyze_market_section(
        base_site=_base_site(area_sqm=None),
        extrinsic=ExtrinsicMarketInput(),
        intrinsic=IntrinsicMarketInput(),
        assets=[
            AssetClassEvidence(nbc_group_id="nbc_a4_residential", revenue_model="for_sale"),
        ],
    )
    assert report.land_pricing_check.status == "Skipped — No Evidence Provided"
    assert report.land_pricing_check.asking_per_sqm is None
    assert len(report.asset_results) == 1
    res = report.asset_results[0]
    assert res.calc_status.startswith("Skipped — Missing:")
    assert res.gdv_cr is None
    assert res.rlv_cr is None
    assert res.project_irr_pct is None
    assert len(report.data_gaps) >= 5
    assert not report.friction_flags


def test_evidence_provided_residential_and_retail_math_and_flags() -> None:
    intrinsic = IntrinsicMarketInput(
        seller_asking_price_cr=_tp("2.2_ask", 12.0, "₹ Cr"),
        guideline_circle_rate_inr_sqm=_tp("2.2_circle", 60000.0, "₹/m²"),
        registered_comp_inr_sqm=_tp("2.2_comp", 80000.0, "₹/m²"),
        provisional_far=_tp("2.2_far", 3.0, "ratio"),
        target_profit_pct=_tp("2.2_prof", 20.0, "%"),
        client_hurdle_irr_pct=_tp("2.2_irr", 15.0, "%"),
        debt_ltv_pct=_tp("2.2_ltv", 50.0, "%"),
    )
    res_asset = AssetClassEvidence(
        nbc_group_id="nbc_a4_residential",
        revenue_model="for_sale",
        sale_price_inr_sqm=_tp("sale", 90000.0, "₹/m²"),
        hard_cost_inr_sqm=_tp("hc", 30000.0, "₹/m²"),
        soft_cost_pct=_tp("sc", 20.0, "%"),
        total_cycle_months=_tp("cyc", 24.0, "months"),
    )
    retail_asset = AssetClassEvidence(
        nbc_group_id="nbc_f1_mercantile_retail",
        revenue_model="leased_area",
        headline_rent_inr_sqm_mo=_tp("rent", 1200.0, "₹/m²/mo"),
        rent_free_months=_tp("rf", 3.0, "months"),
        fitout_brokerage_pct=_tp("fo", 10.0, "%"),
        stabilized_occupancy_pct=_tp("occ", 90.0, "%"),
        opex_ratio_pct=_tp("opex", 15.0, "%"),
        exit_cap_rate_pct=_tp("cap", 8.5, "%"),
        hard_cost_inr_sqm=_tp("hc", 28000.0, "₹/m²"),
        soft_cost_pct=_tp("sc", 20.0, "%"),
        total_cycle_months=_tp("cyc", 24.0, "months"),
    )

    report = analyze_market_section(
        base_site=_base_site(area_sqm=1000.0),
        extrinsic=ExtrinsicMarketInput(),
        intrinsic=intrinsic,
        assets=[res_asset, retail_asset],
    )

    # Land pricing checks: 12 Cr / 1000 sqm = 120,000/sqm (+50% vs 80k comp)
    assert report.land_pricing_check.status == "Computed"
    assert report.land_pricing_check.asking_per_sqm == 120000.0
    assert report.land_pricing_check.asking_to_circle_ratio == 2.0
    assert report.land_pricing_check.asking_vs_comp_pct == 50.0

    # Residential: GFA = 3000, GDV = 27 Cr, TDC = 10.8 Cr, cycle = 2 yrs, r = 15%
    r_res = report.asset_results[0]
    assert r_res.calc_status == "Computed"
    assert r_res.gdv_cr == 27.0
    assert r_res.tdc_cr == 10.8
    assert r_res.rlv_cr == pytest.approx(27.0 / (1.15 ** 2) - 10.8 - 2.16, abs=0.05)
    assert r_res.rlv_vs_asking_spread_cr is not None and r_res.rlv_vs_asking_spread_cr < 0
    assert r_res.downside_rlv_cr is not None and r_res.downside_rlv_cr < r_res.rlv_cr

    # Retail: effective rent = 1200 * (33/36) * 0.9 = 990.0 (17.5% discount)
    r_ret = report.asset_results[1]
    assert r_ret.calc_status == "Computed"
    assert r_ret.effective_rent_inr_sqm_mo == 990.0
    assert r_ret.effective_vs_headline_discount_pct == 17.5

    flag_codes = {f.code for f in report.friction_flags}
    assert "2.F1_ASKING_ABOVE_COMPS" in flag_codes
    assert "2.F2_EFF_RENT_GAP_nbc_f1_mercantile_retail" in flag_codes
    assert "2.F3_ASKING_EXCEEDS_RLV_nbc_a4_residential" in flag_codes
    assert all(p.owner == "2.Market" for p in report.tracked_params)
