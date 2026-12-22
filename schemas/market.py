"""Evidence-only Pydantic v2 schemas for Section 2: Market & Economy.

Strict Step 3 rule: every financial, pricing, and absorption input defaults to None.
Zero silent defaults, zero fabricated rents/prices, official NBC 2016 occupancy groups only.
"""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from schemas.metadata import TrackedParam
from schemas.urban import ApiServiceStatus, ServiceHealthState, UrbanResearchCitation

NbcOccupancyGroup = Literal[
    "nbc_a4_residential",
    "nbc_a5_hotel",
    "nbc_b_educational",
    "nbc_c1_institutional",
    "nbc_d_assembly",
    "nbc_e_business",
    "nbc_f1_mercantile_retail",
    "nbc_f3_mercantile_mall",
    "nbc_h_storage",
]
RevenueModelType = Literal[
    "for_sale",
    "leased_area",
    "hospitality_keys",
    "institutional_capacity",
]

NBC_GROUP_LABELS: dict[NbcOccupancyGroup, str] = {
    "nbc_a4_residential": "Group A-4 · Residential (Apartments)",
    "nbc_a5_hotel": "Group A-5 · Hotel / Hospitality",
    "nbc_b_educational": "Group B · Educational",
    "nbc_c1_institutional": "Group C-1 · Institutional (Hospital)",
    "nbc_d_assembly": "Group D · Assembly",
    "nbc_e_business": "Group E · Business (Office / IT)",
    "nbc_f1_mercantile_retail": "Group F-1/F-2 · Mercantile Retail",
    "nbc_f3_mercantile_mall": "Group F-3 · Mercantile Mall",
    "nbc_h_storage": "Group H · Storage / Warehouse",
}

DEFAULT_REVENUE_MODEL_BY_GROUP: dict[NbcOccupancyGroup, RevenueModelType] = {
    "nbc_a4_residential": "for_sale",
    "nbc_a5_hotel": "hospitality_keys",
    "nbc_b_educational": "institutional_capacity",
    "nbc_c1_institutional": "institutional_capacity",
    "nbc_d_assembly": "leased_area",
    "nbc_e_business": "leased_area",
    "nbc_f1_mercantile_retail": "leased_area",
    "nbc_f3_mercantile_mall": "leased_area",
    "nbc_h_storage": "leased_area",
}


class MacroIndicator(BaseModel):
    """Single macro indicator fetched from World Bank API v2 (or fallback None)."""

    indicator_code: str
    label: str
    status: ServiceHealthState = "fallback"
    value: float | None = None
    unit: str = "%"
    data_year: str | None = None
    param: TrackedParam | None = None
    error_message: str | None = None


class IndiaMacroBundle(BaseModel):
    """India macro backdrop fetched from free World Bank Open Data API v2."""

    gdp_growth: MacroIndicator
    cpi_inflation: MacroIndicator
    api_health: list[ApiServiceStatus] = Field(default_factory=list)


class ExtrinsicMarketInput(BaseModel):
    """2.1 Extrinsic market evidence (all user-entered fields default to None)."""

    gdp_growth_pct: TrackedParam | None = None
    cpi_inflation_pct: TrackedParam | None = None
    rbi_repo_rate_pct: TrackedParam | None = None
    debt_interest_rate_pct: TrackedParam | None = None
    nhb_residex_note: str = ""
    employment_drivers_note: str = ""
    tourism_seasonality_note: str = ""
    # Supply & absorption (kept strictly separate from OSM stock proxy)
    rera_pipeline_supply: TrackedParam | None = None
    vacancy_rate_pct: TrackedParam | None = None
    quarterly_absorption_velocity: TrackedParam | None = None
    differentiation_gap_note: str = ""
    why_missing_classes_absent_note: str = ""


class IntrinsicMarketInput(BaseModel):
    """2.2 Intrinsic land pricing, provisional area & client hurdle inputs (all optional)."""

    seller_asking_price_cr: TrackedParam | None = None
    guideline_circle_rate_inr_sqm: TrackedParam | None = None
    registered_comp_inr_sqm: TrackedParam | None = None
    land_pricing_source_note: str = ""
    provisional_far: TrackedParam | None = None
    provisional_gfa_sqm: TrackedParam | None = None
    target_profit_pct: TrackedParam | None = None
    client_hurdle_irr_pct: TrackedParam | None = None
    debt_ltv_pct: TrackedParam | None = None


class AssetClassEvidence(BaseModel):
    """Per-NBC-2016 occupancy group evidence entry (all numeric inputs default to None)."""

    nbc_group_id: NbcOccupancyGroup
    revenue_model: RevenueModelType
    sale_price_inr_sqm: TrackedParam | None = None
    headline_rent_inr_sqm_mo: TrackedParam | None = None
    rent_free_months: TrackedParam | None = None
    fitout_brokerage_pct: TrackedParam | None = None
    stabilized_occupancy_pct: TrackedParam | None = None
    opex_ratio_pct: TrackedParam | None = None
    exit_cap_rate_pct: TrackedParam | None = None
    hotel_adr_inr: TrackedParam | None = None
    hotel_keys_count: TrackedParam | None = None
    hard_cost_inr_sqm: TrackedParam | None = None
    soft_cost_pct: TrackedParam | None = None
    demolition_relocation_cr: TrackedParam | None = None
    total_cycle_months: TrackedParam | None = None
    source_note: str = ""


class LandPricingCheck(BaseModel):
    """Conditional land pricing reality check (skipped whenever evidence is missing)."""

    status: str = "Skipped — No Evidence Provided"
    asking_per_sqm: float | None = None
    asking_per_sqyd: float | None = None
    asking_to_circle_ratio: float | None = None
    asking_vs_comp_pct: float | None = None
    skipped_checks: list[str] = Field(default_factory=list)


class AssetFinancialResult(BaseModel):
    """Conditional financial screen for one NBC 2016 occupancy group."""

    nbc_group_id: NbcOccupancyGroup
    label: str
    revenue_model: RevenueModelType
    calc_status: str
    missing_fields: list[str] = Field(default_factory=list)
    effective_rent_inr_sqm_mo: float | None = None
    effective_vs_headline_discount_pct: float | None = None
    provisional_gfa_used_sqm: float | None = None
    gdv_cr: float | None = None
    tdc_cr: float | None = None
    dev_margin_pct: float | None = None
    rlv_cr: float | None = None
    rlv_vs_asking_spread_cr: float | None = None
    project_irr_pct: float | None = None
    npv_cr: float | None = None
    npv_basis_note: str = ""
    equity_req_cr: float | None = None
    payback_yr: float | None = None
    downside_gdv_cr: float | None = None
    downside_tdc_cr: float | None = None
    downside_rlv_cr: float | None = None
    notes: list[str] = Field(default_factory=list)


class MarketFrictionFlag(BaseModel):
    """Section 2 evidence-based friction flag (emitted ONLY from real computed values)."""

    code: str
    title: str
    severity: Literal["High", "Medium", "Low"]
    detail: str


class MarketResearchResult(BaseModel):
    """Read-only cited market evidence notes from Gemini Search (NEVER auto-populates math)."""

    status: ServiceHealthState
    summary_notes: str = ""
    citations: list[UrbanResearchCitation] = Field(default_factory=list)
    error_message: str | None = None


class MarketAnalysisReport(BaseModel):
    """Complete evidence-only Section 2 analytical report."""

    extrinsic: ExtrinsicMarketInput
    intrinsic: IntrinsicMarketInput
    land_pricing_check: LandPricingCheck
    asset_results: list[AssetFinancialResult] = Field(default_factory=list)
    data_gaps: list[str] = Field(default_factory=list)
    friction_flags: list[MarketFrictionFlag] = Field(default_factory=list)
    api_health: list[ApiServiceStatus] = Field(default_factory=list)
    tracked_params: list[TrackedParam] = Field(default_factory=list)
    osm_stock_proxy_note: str = ""
