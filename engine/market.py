"""Pure-Python evidence-only conditional engine for Section 2: Market & Economy.

Strict boundary rule: ZERO streamlit, ZERO HTTP, ZERO AI SDK imports.
Strict Step 3 rule: Skip-If-Empty. Never fabricate rents, prices, costs, or returns.
"""

from __future__ import annotations

from schemas.market import (
    AssetClassEvidence,
    AssetFinancialResult,
    ExtrinsicMarketInput,
    IntrinsicMarketInput,
    LandPricingCheck,
    MarketAnalysisReport,
    MarketFrictionFlag,
    NBC_GROUP_LABELS,
)
from schemas.metadata import TrackedParam
from schemas.parcel import BaseSiteProfile
from schemas.urban import ApiServiceStatus, UrbanAnalysisReport

INR_PER_CRORE = 10_000_000.0
SQM_PER_SQYD = 0.83612736
STANDARD_LEASE_MONTHS = 36.0


def _num(param: TrackedParam | None) -> float | None:
    if param is None or param.value is None:
        return None
    try:
        return float(param.value)
    except (TypeError, ValueError):
        return None


def _compute_land_pricing_check(
    plot_area_sqm: float | None,
    intrinsic: IntrinsicMarketInput,
    data_gaps: list[str],
    friction_flags: list[MarketFrictionFlag],
) -> LandPricingCheck:
    asking_cr = _num(intrinsic.seller_asking_price_cr)
    circle_sqm = _num(intrinsic.guideline_circle_rate_inr_sqm)
    comp_sqm = _num(intrinsic.registered_comp_inr_sqm)

    skipped: list[str] = []
    asking_per_sqm: float | None = None
    asking_per_sqyd: float | None = None
    asking_to_circle: float | None = None
    asking_vs_comp_pct: float | None = None

    if asking_cr is None or plot_area_sqm is None or plot_area_sqm <= 0:
        msg = "Land Asking Rate (₹/m² & ₹/sq.yd): requires seller_asking_price_cr and plot_area_sqm."
        skipped.append(msg)
        data_gaps.append(msg)
    else:
        asking_per_sqm = round((asking_cr * INR_PER_CRORE) / plot_area_sqm, 2)
        asking_per_sqyd = round(asking_per_sqm * SQM_PER_SQYD, 2)

    if asking_per_sqm is not None and circle_sqm is not None and circle_sqm > 0:
        asking_to_circle = round(asking_per_sqm / circle_sqm, 2)
    else:
        msg = "Asking-to-Circle Ratio: requires seller asking rate and guideline_circle_rate_inr_sqm."
        skipped.append(msg)
        data_gaps.append(msg)

    if asking_per_sqm is not None and comp_sqm is not None and comp_sqm > 0:
        asking_vs_comp_pct = round(((asking_per_sqm - comp_sqm) / comp_sqm) * 100.0, 2)
        if asking_vs_comp_pct > 15.0:
            friction_flags.append(
                MarketFrictionFlag(
                    code="2.F1_ASKING_ABOVE_COMPS",
                    title="Asking Price Exceeds Registered Comps",
                    severity="High" if asking_vs_comp_pct > 30.0 else "Medium",
                    detail=(
                        f"Seller asking rate (₹{asking_per_sqm:,.0f}/m²) is "
                        f"{asking_vs_comp_pct:+.1f}% above registered comp (₹{comp_sqm:,.0f}/m²)."
                    ),
                )
            )
    else:
        msg = "Asking vs Registered Comp: requires seller asking rate and registered_comp_inr_sqm."
        skipped.append(msg)
        data_gaps.append(msg)

    if asking_per_sqm is None:
        status = "Skipped — No Evidence Provided"
    elif skipped:
        status = "Partial — Computed Available Checks"
    else:
        status = "Computed"

    return LandPricingCheck(
        status=status,
        asking_per_sqm=asking_per_sqm,
        asking_per_sqyd=asking_per_sqyd,
        asking_to_circle_ratio=asking_to_circle,
        asking_vs_comp_pct=asking_vs_comp_pct,
        skipped_checks=skipped,
    )


def _resolve_provisional_gfa(plot_area_sqm: float | None, intrinsic: IntrinsicMarketInput) -> float | None:
    gfa = _num(intrinsic.provisional_gfa_sqm)
    if gfa is not None and gfa > 0:
        return gfa
    far = _num(intrinsic.provisional_far)
    if far is not None and far > 0 and plot_area_sqm is not None and plot_area_sqm > 0:
        return far * plot_area_sqm
    return None


def _compute_effective_rent(
    asset: AssetClassEvidence,
) -> tuple[float | None, float | None, list[str]]:
    """Compute effective monthly rent from headline rent, rent-free months, and fitout/brokerage %."""
    headline = _num(asset.headline_rent_inr_sqm_mo)
    if headline is None or headline <= 0:
        return None, None, []

    notes: list[str] = []
    rent_free = _num(asset.rent_free_months)
    if rent_free is None:
        rf_factor = 1.0
        notes.append("Rent-free months blank (treated as 0 mo over 36-mo lease).")
    else:
        rf_factor = max(0.0, (STANDARD_LEASE_MONTHS - rent_free) / STANDARD_LEASE_MONTHS)

    fitout_pct = _num(asset.fitout_brokerage_pct)
    if fitout_pct is None:
        fo_factor = 1.0
        notes.append("Fitout/brokerage % blank (treated as 0%).")
    else:
        fo_factor = max(0.0, 1.0 - (fitout_pct / 100.0))

    effective = round(headline * rf_factor * fo_factor, 2)
    discount_pct = round(((headline - effective) / headline) * 100.0, 2) if headline > 0 else 0.0
    return effective, discount_pct, notes


def _evaluate_asset_group(
    asset: AssetClassEvidence,
    gfa_sqm: float | None,
    intrinsic: IntrinsicMarketInput,
    data_gaps: list[str],
    friction_flags: list[MarketFrictionFlag],
) -> AssetFinancialResult:
    label = NBC_GROUP_LABELS[asset.nbc_group_id]
    effective_rent, eff_discount_pct, rent_notes = _compute_effective_rent(asset)

    if effective_rent is not None and eff_discount_pct is not None and eff_discount_pct >= 12.0:
        friction_flags.append(
            MarketFrictionFlag(
                code=f"2.F2_EFF_RENT_GAP_{asset.nbc_group_id}",
                title=f"Effective Rent Below Headline ({label})",
                severity="Medium",
                detail=(
                    f"Effective rent (₹{effective_rent:,.0f}/m²/mo) is {eff_discount_pct:.1f}% below "
                    "headline rent after rent-free & fitout/brokerage deductions."
                ),
            )
        )

    missing: list[str] = []
    if gfa_sqm is None or gfa_sqm <= 0:
        missing.append("provisional_gfa_sqm (or provisional_far + plot_area_sqm)")

    hard_cost = _num(asset.hard_cost_inr_sqm)
    soft_pct = _num(asset.soft_cost_pct)
    cycle_mo = _num(asset.total_cycle_months)
    target_profit_pct = _num(intrinsic.target_profit_pct)
    hurdle_irr_pct = _num(intrinsic.client_hurdle_irr_pct)
    asking_cr = _num(intrinsic.seller_asking_price_cr)
    ltv_pct = _num(intrinsic.debt_ltv_pct)
    demo_cr = _num(asset.demolition_relocation_cr)

    for fname, val in (
        ("hard_cost_inr_sqm", hard_cost),
        ("soft_cost_pct", soft_pct),
        ("total_cycle_months", cycle_mo),
        ("target_profit_pct", target_profit_pct),
        ("client_hurdle_irr_pct", hurdle_irr_pct),
    ):
        if val is None or (fname in {"hard_cost_inr_sqm", "total_cycle_months"} and val <= 0):
            missing.append(fname)

    # Revenue-model-specific required fields (strict Skip-If-Empty)
    model = asset.revenue_model
    sale_price = _num(asset.sale_price_inr_sqm)
    occ_pct = _num(asset.stabilized_occupancy_pct)
    opex_pct = _num(asset.opex_ratio_pct)
    cap_pct = _num(asset.exit_cap_rate_pct)
    adr = _num(asset.hotel_adr_inr)
    keys = _num(asset.hotel_keys_count)

    if model == "for_sale":
        if sale_price is None or sale_price <= 0:
            missing.append("sale_price_inr_sqm")
    elif model == "leased_area":
        if effective_rent is None or effective_rent <= 0:
            missing.append("headline_rent_inr_sqm_mo")
        if occ_pct is None or occ_pct <= 0:
            missing.append("stabilized_occupancy_pct")
        if opex_pct is None:
            missing.append("opex_ratio_pct")
        if cap_pct is None or cap_pct <= 0:
            missing.append("exit_cap_rate_pct")
    elif model == "hospitality_keys":
        if adr is None or adr <= 0:
            missing.append("hotel_adr_inr")
        if keys is None or keys <= 0:
            missing.append("hotel_keys_count")
        if occ_pct is None or occ_pct <= 0:
            missing.append("stabilized_occupancy_pct")
        if opex_pct is None:
            missing.append("opex_ratio_pct")
        if cap_pct is None or cap_pct <= 0:
            missing.append("exit_cap_rate_pct")
    else:  # institutional_capacity
        has_sale = sale_price is not None and sale_price > 0
        has_lease = (
            effective_rent is not None
            and effective_rent > 0
            and occ_pct is not None
            and occ_pct > 0
            and opex_pct is not None
            and cap_pct is not None
            and cap_pct > 0
        )
        if not has_sale and not has_lease:
            missing.append("sale_price_inr_sqm OR (headline_rent_inr_sqm_mo + occupancy + opex + cap_rate)")

    if missing:
        msg = f"{label}: Skipped — Missing: {', '.join(missing)}"
        data_gaps.append(msg)
        return AssetFinancialResult(
            nbc_group_id=asset.nbc_group_id,
            label=label,
            revenue_model=model,
            calc_status=f"Skipped — Missing: {', '.join(missing)}",
            missing_fields=missing,
            effective_rent_inr_sqm_mo=effective_rent,
            effective_vs_headline_discount_pct=eff_discount_pct,
            provisional_gfa_used_sqm=round(gfa_sqm, 2) if gfa_sqm is not None else None,
            notes=rent_notes,
        )

    assert gfa_sqm is not None and hard_cost is not None and soft_pct is not None
    assert cycle_mo is not None and target_profit_pct is not None and hurdle_irr_pct is not None

    notes = list(rent_notes)
    annual_noi_cr: float | None = None
    if model == "for_sale" or (model == "institutional_capacity" and sale_price is not None and sale_price > 0):
        assert sale_price is not None
        gdv_cr = (gfa_sqm * sale_price) / INR_PER_CRORE
    elif model == "hospitality_keys":
        assert adr is not None and keys is not None and occ_pct is not None and opex_pct is not None and cap_pct is not None
        annual_noi_inr = (adr * 365.0 * keys) * (occ_pct / 100.0) * (1.0 - opex_pct / 100.0)
        annual_noi_cr = annual_noi_inr / INR_PER_CRORE
        gdv_cr = annual_noi_cr / (cap_pct / 100.0)
    else:
        assert effective_rent is not None and occ_pct is not None and opex_pct is not None and cap_pct is not None
        annual_noi_inr = (effective_rent * 12.0 * gfa_sqm) * (occ_pct / 100.0) * (1.0 - opex_pct / 100.0)
        annual_noi_cr = annual_noi_inr / INR_PER_CRORE
        gdv_cr = annual_noi_cr / (cap_pct / 100.0)

    demo_used_cr = demo_cr if demo_cr is not None else 0.0
    if demo_cr is None:
        notes.append("Demolition/relocation blank (treated as ₹0.00 Cr).")

    tdc_cr = ((gfa_sqm * hard_cost * (1.0 + soft_pct / 100.0)) / INR_PER_CRORE) + demo_used_cr
    cycle_yr = cycle_mo / 12.0
    discount_r = hurdle_irr_pct / 100.0
    gdv_pv_cr = gdv_cr / ((1.0 + discount_r) ** cycle_yr)
    target_profit_cr = tdc_cr * (target_profit_pct / 100.0)
    rlv_cr = gdv_pv_cr - tdc_cr - target_profit_cr

    dev_margin_pct = ((gdv_cr - tdc_cr) / tdc_cr) * 100.0 if tdc_cr > 0 else None
    rlv_spread_cr = (rlv_cr - asking_cr) if asking_cr is not None else None

    if asking_cr is not None:
        total_outlay_cr = tdc_cr + asking_cr
        npv_cr = gdv_pv_cr - total_outlay_cr
        npv_basis_note = "NPV incl. seller asking land price."
    else:
        total_outlay_cr = tdc_cr
        npv_cr = gdv_pv_cr - tdc_cr
        npv_basis_note = "NPV excl. land cost (seller asking price not provided)."
        notes.append(npv_basis_note)

    project_irr_pct: float | None = None
    if total_outlay_cr > 0 and gdv_cr > 0 and cycle_yr > 0:
        project_irr_pct = (((gdv_cr / total_outlay_cr) ** (1.0 / cycle_yr)) - 1.0) * 100.0

    if ltv_pct is not None:
        equity_req_cr = total_outlay_cr * max(0.0, 1.0 - (ltv_pct / 100.0))
    else:
        equity_req_cr = total_outlay_cr
        notes.append("Debt LTV blank (equity shown as 100% of outlay).")

    if annual_noi_cr is not None and annual_noi_cr > 0:
        payback_yr = cycle_yr + (total_outlay_cr / annual_noi_cr)
    elif gdv_cr > total_outlay_cr:
        payback_yr = cycle_yr
    else:
        payback_yr = None

    # Downside Stress: -15% revenue / +10% cost / +6 mo delay
    ds_gdv_cr = gdv_cr * 0.85
    ds_tdc_cr = tdc_cr * 1.10
    ds_cycle_yr = (cycle_mo + 6.0) / 12.0
    ds_gdv_pv_cr = ds_gdv_cr / ((1.0 + discount_r) ** ds_cycle_yr)
    ds_rlv_cr = ds_gdv_pv_cr - ds_tdc_cr - (ds_tdc_cr * (target_profit_pct / 100.0))

    # Evidence-based friction flags
    if rlv_spread_cr is not None and rlv_spread_cr < 0:
        friction_flags.append(
            MarketFrictionFlag(
                code=f"2.F3_ASKING_EXCEEDS_RLV_{asset.nbc_group_id}",
                title=f"Asking Price Exceeds Base RLV ({label})",
                severity="High",
                detail=(
                    f"Seller asking price (₹{asking_cr:.2f} Cr) exceeds indicative Base RLV "
                    f"(₹{rlv_cr:.2f} Cr) by ₹{abs(rlv_spread_cr):.2f} Cr."
                ),
            )
        )
    if ds_rlv_cr < 0:
        friction_flags.append(
            MarketFrictionFlag(
                code=f"2.F4_DOWNSIDE_RLV_NEG_{asset.nbc_group_id}",
                title=f"Downside RLV Turns Negative ({label})",
                severity="High",
                detail=(
                    f"Under -15% rev / +10% cost / +6 mo delay stress, RLV drops to "
                    f"₹{ds_rlv_cr:.2f} Cr."
                ),
            )
        )

    return AssetFinancialResult(
        nbc_group_id=asset.nbc_group_id,
        label=label,
        revenue_model=model,
        calc_status="Computed",
        missing_fields=[],
        effective_rent_inr_sqm_mo=effective_rent,
        effective_vs_headline_discount_pct=eff_discount_pct,
        provisional_gfa_used_sqm=round(gfa_sqm, 2),
        gdv_cr=round(gdv_cr, 2),
        tdc_cr=round(tdc_cr, 2),
        dev_margin_pct=round(dev_margin_pct, 2) if dev_margin_pct is not None else None,
        rlv_cr=round(rlv_cr, 2),
        rlv_vs_asking_spread_cr=round(rlv_spread_cr, 2) if rlv_spread_cr is not None else None,
        project_irr_pct=round(project_irr_pct, 2) if project_irr_pct is not None else None,
        npv_cr=round(npv_cr, 2),
        npv_basis_note=npv_basis_note,
        equity_req_cr=round(equity_req_cr, 2),
        payback_yr=round(payback_yr, 2) if payback_yr is not None else None,
        downside_gdv_cr=round(ds_gdv_cr, 2),
        downside_tdc_cr=round(ds_tdc_cr, 2),
        downside_rlv_cr=round(ds_rlv_cr, 2),
        notes=notes,
    )


def analyze_market_section(
    base_site: BaseSiteProfile,
    extrinsic: ExtrinsicMarketInput,
    intrinsic: IntrinsicMarketInput,
    assets: list[AssetClassEvidence],
    urban_report: UrbanAnalysisReport | None = None,
    api_health: list[ApiServiceStatus] | None = None,
) -> MarketAnalysisReport:
    """Run pure-Python evidence-only Section 2 analysis (strict Skip-If-Empty)."""
    data_gaps: list[str] = []
    friction_flags: list[MarketFrictionFlag] = []
    plot_area_sqm = _num(base_site.plot_area_sqm)

    # Read-only OSM stock context note from Step 2 (strictly NOT treated as RERA supply or absorption)
    osm_note = "Step 2 OSM stock proxy not yet loaded."
    if urban_report is not None:
        st_items = urban_report.trajectory.stock_and_anchors
        osm_note = (
            f"Read-only Step 2 OSM context (2.5 km): {st_items.housing_apartments.within_2500m} apartments, "
            f"{st_items.shops_retail.within_2500m} shops, {st_items.offices_it_parks.within_2500m} offices, "
            f"{st_items.hotels.within_2500m} hotels. (OSM stock ≠ RERA supply pipeline or absorption.)"
        )

    # Log missing extrinsic evidence cleanly
    if extrinsic.rera_pipeline_supply is None:
        data_gaps.append("RERA Pipeline Supply not provided (2.1 Supply).")
    if extrinsic.vacancy_rate_pct is None:
        data_gaps.append("Local Vacancy Rate (%) not provided (2.1 Absorption).")
    if extrinsic.quarterly_absorption_velocity is None:
        data_gaps.append("Quarterly Absorption Velocity not provided (2.1 Absorption).")

    land_check = _compute_land_pricing_check(plot_area_sqm, intrinsic, data_gaps, friction_flags)
    gfa_sqm = _resolve_provisional_gfa(plot_area_sqm, intrinsic)

    asset_results: list[AssetFinancialResult] = []
    if not assets:
        data_gaps.append("No NBC 2016 occupancy groups selected for financial screening (2.2).")
    else:
        for asset in assets:
            asset_results.append(_evaluate_asset_group(asset, gfa_sqm, intrinsic, data_gaps, friction_flags))

    # Flatten provided TrackedParams for audit table
    tracked: list[TrackedParam] = []
    for maybe_param in (
        extrinsic.gdp_growth_pct,
        extrinsic.cpi_inflation_pct,
        extrinsic.rbi_repo_rate_pct,
        extrinsic.debt_interest_rate_pct,
        extrinsic.rera_pipeline_supply,
        extrinsic.vacancy_rate_pct,
        extrinsic.quarterly_absorption_velocity,
        intrinsic.seller_asking_price_cr,
        intrinsic.guideline_circle_rate_inr_sqm,
        intrinsic.registered_comp_inr_sqm,
        intrinsic.provisional_far,
        intrinsic.provisional_gfa_sqm,
        intrinsic.target_profit_pct,
        intrinsic.client_hurdle_irr_pct,
        intrinsic.debt_ltv_pct,
    ):
        if maybe_param is not None:
            tracked.append(maybe_param)

    for asset in assets:
        for maybe_param in (
            asset.sale_price_inr_sqm,
            asset.headline_rent_inr_sqm_mo,
            asset.rent_free_months,
            asset.fitout_brokerage_pct,
            asset.stabilized_occupancy_pct,
            asset.opex_ratio_pct,
            asset.exit_cap_rate_pct,
            asset.hotel_adr_inr,
            asset.hotel_keys_count,
            asset.hard_cost_inr_sqm,
            asset.soft_cost_pct,
            asset.demolition_relocation_cr,
            asset.total_cycle_months,
        ):
            if maybe_param is not None:
                tracked.append(maybe_param)

    return MarketAnalysisReport(
        extrinsic=extrinsic,
        intrinsic=intrinsic,
        land_pricing_check=land_check,
        asset_results=asset_results,
        data_gaps=data_gaps,
        friction_flags=friction_flags,
        api_health=list(api_health or []),
        tracked_params=tracked,
        osm_stock_proxy_note=osm_note,
    )
