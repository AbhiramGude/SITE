"""Evidence-only Pydantic v2 schemas for Section 4: Bye-Laws & 4-Layer Envelope."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from schemas.market import NbcOccupancyGroup
from schemas.metadata import TrackedParam

JurisdictionId = Literal["ap_vizag", "wb_kolkata"]
RegimeType = Literal["AP_Setback_Height", "KMC_FAR_GC"]
PermissibilityStatus = Literal["Permissible", "Conditional / Special Sanction", "Prohibited", "Pending Verification"]
ClearanceStatus = Literal["Required — Pending", "Obtained", "Not Applicable"]
TitleGateStatus = Literal["Pass", "Fail", "Pending"]
ApprovalRoute = Literal["As-of-Right", "CLU / Variance Required", "Pending"]


class ZoningOverlaysInput(BaseModel):
    """4.1 Zoning, NBC 2016 occupancy permissibility & statutory overlays."""

    jurisdiction_id: JurisdictionId = "ap_vizag"
    master_plan_zone: str = ""
    nbc_group_id: NbcOccupancyGroup = "nbc_a4_residential"
    permissibility_status: PermissibilityStatus = "Pending Verification"
    crz_coastal_overlay: bool = False
    waterbody_nala_buffer_overlay: bool = False
    heritage_overlay: bool = False
    ht_line_corridor_overlay: bool = False
    aai_aviation_funnel_overlay: bool = False
    overlay_deduction_sqm: float = 0.0
    notes: str = ""


class EnvelopeInputs(BaseModel):
    """4.2 Editable inputs for the 4-layer statutory envelope (defaults None / unset)."""

    jurisdiction_id: JurisdictionId = "ap_vizag"
    plot_width_m: float | None = None
    plot_depth_m: float | None = None
    road_width_m: float | None = None
    road_widening_deduction_sqm: float = 0.0
    tdr_surrender_credit: bool = False
    base_far: float | None = None
    bonus_tdr_far: float = 0.0
    max_ground_coverage_pct: float | None = None
    front_setback_m: float | None = None
    rear_setback_m: float | None = None
    side_1_setback_m: float | None = None
    side_2_setback_m: float | None = None
    tot_lot_open_space_pct: float = 0.0
    zoning_height_cap_m: float | None = None
    aai_aviation_cap_m: float | None = None
    fire_threshold_cap_m: float | None = None
    stilt_or_plinth_m: float = 2.5
    floor_to_floor_m: float = 3.2
    required_ecs: int | None = None
    achievable_ecs: int | None = None
    efficiency_factor: float = 0.72
    rules_epistemic: Literal["Known", "Uncertain"] = "Uncertain"
    source_citation: str = "User Manual / Pending PDF Verification"


class FourLayerEnvelope(BaseModel):
    """Transparent 4-layer statutory envelope calculation output."""

    status: str = "Skipped — Missing Required Inputs"
    regime: RegimeType
    # Layer 1 — Statutory Rights
    gross_plot_sqm: float | None = None
    road_widening_deduction_sqm: float = 0.0
    overlay_deduction_sqm: float = 0.0
    recognized_plot_sqm: float | None = None
    tdr_credit_eligible: bool = False
    max_far_bua_sqm: float | None = None
    # Layer 2 — Ground-Level Geometry
    setback_polygon_sqm: float | None = None
    gc_footprint_cap_sqm: float | None = None
    tot_lot_sqm: float = 0.0
    footprint_sqm: float | None = None
    # Layer 3 — Vertical & Parking Limits
    effective_max_height_m: float | None = None
    max_storeys: int | None = None
    vertical_cap_bua_sqm: float | None = None
    required_ecs: int | None = None
    achievable_ecs: int | None = None
    parking_deficit_ecs: int | None = None
    # Layer 4 — Realizable Development
    far_countable_bua_sqm: float | None = None
    gross_built_up_area_sqm: float | None = None
    estimated_carpet_area_sqm: float | None = None
    saleable_or_leasable_area_sqm: float | None = None
    realizable_gfa_sqm: float | None = None
    binding_constraint: str = "Pending Inputs"
    notes: list[str] = Field(default_factory=list)


class ClearanceGateItem(BaseModel):
    """4.3 Single statutory clearance / NOC status item."""

    clearance_name: str
    trigger_note: str
    status: ClearanceStatus = "Required — Pending"
    reference_note: str = ""


class TitleGovernanceInput(BaseModel):
    """4.4 Hard Pass/Fail/Pending title, tenure & governance gate."""

    ownership_tenure: str = ""
    encumbrance_certificate_clear: TitleGateStatus = "Pending"
    nala_conversion_status: TitleGateStatus = "Pending"
    litigation_or_easement_flag: bool = False
    approval_route: ApprovalRoute = "Pending"
    estimated_approval_months: float | None = None
    notes: str = ""


class ByelawsFrictionFlag(BaseModel):
    """Section 4 intra-pillar regulatory friction / hard-gate flag."""

    code: str
    title: str
    severity: Literal["High", "Medium", "Low"]
    detail: str


class ByelawsReport(BaseModel):
    """Complete Section 4 analytical report (Bye-Laws, 4-Layer Envelope & Gates)."""

    jurisdiction_id: JurisdictionId
    regime: RegimeType
    zoning: ZoningOverlaysInput
    envelope_inputs: EnvelopeInputs
    envelope: FourLayerEnvelope
    clearances: list[ClearanceGateItem] = Field(default_factory=list)
    title_governance: TitleGovernanceInput
    title_gate_passed: bool = False
    data_gaps: list[str] = Field(default_factory=list)
    friction_flags: list[ByelawsFrictionFlag] = Field(default_factory=list)
    tracked_params: list[TrackedParam] = Field(default_factory=list)
