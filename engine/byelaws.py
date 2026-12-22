"""Pure-Python Section 4 engine: dual-regime 4-Layer Envelope (AP/Vizag & KMC/Kolkata), gates & flags.

Strict boundary rule: ZERO streamlit, ZERO HTTP, ZERO AI SDK imports.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from schemas.byelaws import (
    ByelawsFrictionFlag,
    ByelawsReport,
    ClearanceGateItem,
    EnvelopeInputs,
    FourLayerEnvelope,
    JurisdictionId,
    RegimeType,
    TitleGovernanceInput,
    ZoningOverlaysInput,
)
from schemas.metadata import TrackedParam, today_iso
from schemas.parcel import BaseSiteProfile

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def load_byelaw_rules(jurisdiction_id: JurisdictionId) -> dict[str, Any]:
    """Load bundled opt-in AP/Vizag or KMC/Kolkata rule JSON."""
    filename = "byelaws_ap_vizag.json" if jurisdiction_id == "ap_vizag" else "byelaws_wb_kolkata.json"
    with (DATA_DIR / filename).open("r", encoding="utf-8") as fh:
        return json.load(fh)


def default_clearances() -> list[ClearanceGateItem]:
    """Return the exact 7 statutory clearances initialized to Required — Pending."""
    return [
        ClearanceGateItem(clearance_name="Fire Services NOC", trigger_note="High-rise / assembly / commercial threshold"),
        ClearanceGateItem(clearance_name="AAI Height NOC", trigger_note="Airport funnel / radar / height clearance"),
        ClearanceGateItem(clearance_name="CRZ / Coastal Authority NOC", trigger_note="Required if inside CRZ coastal belt"),
        ClearanceGateItem(clearance_name="SEIAA / Environmental Clearance (EC)", trigger_note="Typically required for BUA > 20,000 m²"),
        ClearanceGateItem(clearance_name="Pollution Control Board (CTE/CTO)", trigger_note="STP / DG / hospital / industrial uses"),
        ClearanceGateItem(clearance_name="Traffic / Police NOC", trigger_note="Large commercial / mall / multiplex / high-rise"),
        ClearanceGateItem(clearance_name="Municipal Utility NOCs", trigger_note="Water, sewer/drain & power connection"),
    ]


def suggest_jurisdiction(state: str, city: str = "") -> JurisdictionId:
    """Suggest AP/Vizag or KMC/Kolkata from Step 1 location without hardcoding bias."""
    combo = f"{state} {city}".lower()
    if "west bengal" in combo or "kolkata" in combo or "new town" in combo or "howrah" in combo:
        return "wb_kolkata"
    return "ap_vizag"


def _kmc_far_from_table(rules: dict[str, Any], road_width_m: float, nbc_group_id: str) -> float:
    rows = rules.get("rule_69_table_3_far_by_access_width", [])
    bucket = "commercial_mixed"
    if nbc_group_id == "nbc_a4_residential":
        bucket = "residential"
    elif nbc_group_id == "nbc_b_educational":
        bucket = "educational"
    elif nbc_group_id == "nbc_h_storage":
        bucket = "industrial_storage"
    for row in rows:
        if road_width_m <= float(row["max_width_m"]):
            return float(row.get(bucket, 0.0))
    return 0.0


def _kmc_gc_pct_interpolated(rules: dict[str, Any], plot_sqm: float, nbc_group_id: str) -> float:
    entry = rules.get("rule_70_table_4_ground_coverage_pct", {}).get(nbc_group_id, {"up_to_200": 40.0, "500_or_more": 40.0})
    gc_200 = float(entry["up_to_200"])
    gc_500 = float(entry["500_or_more"])
    if plot_sqm <= 200.0:
        return gc_200
    if plot_sqm >= 500.0:
        return gc_500
    # Rule 70(2): linear interpolation between 200 m² and 500 m².
    return round(gc_200 + (gc_500 - gc_200) * ((plot_sqm - 200.0) / 300.0), 2)


def get_opt_in_baseline_envelope(
    jurisdiction_id: JurisdictionId,
    nbc_group_id: str,
    gross_plot_sqm: float | None,
    road_width_m: float | None,
) -> dict[str, Any]:
    """Build opt-in baseline inputs from bundled AP or KMC JSON (always tagged Uncertain)."""
    rules = load_byelaw_rules(jurisdiction_id)
    rw = road_width_m if road_width_m is not None and road_width_m > 0 else 12.0
    plot = gross_plot_sqm if gross_plot_sqm is not None and gross_plot_sqm > 0 else 1000.0

    if jurisdiction_id == "wb_kolkata":
        base_far = _kmc_far_from_table(rules, rw, nbc_group_id)
        gc_pct = _kmc_gc_pct_interpolated(rules, plot, nbc_group_id)
        os_def = rules["default_open_spaces_m"]
        return {
            "base_far": base_far,
            "max_ground_coverage_pct": gc_pct,
            "front_setback_m": float(os_def["front"]),
            "rear_setback_m": float(os_def["rear"]),
            "side_1_setback_m": float(os_def["side_1"]),
            "side_2_setback_m": float(os_def["side_2"]),
            "tot_lot_open_space_pct": 0.0,
            "zoning_height_cap_m": 24.0 if rw >= 15.0 else 15.5,
            "fire_threshold_cap_m": float(rules["fire_high_rise_threshold_m"]),
            "stilt_or_plinth_m": float(rules["default_stilt_plinth_m"]),
            "floor_to_floor_m": float(rules["default_floor_to_floor_m"]),
            "efficiency_factor": float(rules["default_efficiency_factor"]),
            "rules_epistemic": "Uncertain",
            "source_citation": rules["source_citation"],
        }

    # AP / Visakhapatnam setback-and-height regime (Rule 57 Table-17 / Table-18)
    front_m = 3.0
    for row in rules["rule_57_table_17_front_setback_by_road_width_m"]:
        if rw <= float(row["max_road_width_m"]):
            front_m = float(row["front_setback_m"])
            break

    side_m = 6.0
    max_h = 18.0
    for row in rules["rule_57_table_17_non_high_rise_side_rear_m"]:
        if float(row["min_plot_sqm"]) <= plot <= float(row["max_plot_sqm"]):
            side_m = float(row["side_rear_m"])
            max_h = float(row["max_height_m"])
            break

    tot_lot = float(rules["default_tot_lot_pct_above_4000_sqm"]) if plot >= 4000.0 else 0.0
    return {
        "base_far": None,  # No rigid base FAR cap under AP setback-and-height regime.
        "max_ground_coverage_pct": None,
        "front_setback_m": front_m,
        "rear_setback_m": side_m,
        "side_1_setback_m": side_m,
        "side_2_setback_m": side_m,
        "tot_lot_open_space_pct": tot_lot,
        "zoning_height_cap_m": max_h,
        "fire_threshold_cap_m": float(rules["fire_high_rise_threshold_m"]),
        "stilt_or_plinth_m": float(rules["default_stilt_plinth_m"]),
        "floor_to_floor_m": float(rules["default_floor_to_floor_m"]),
        "efficiency_factor": float(rules["default_efficiency_factor"]),
        "rules_epistemic": "Uncertain",
        "source_citation": rules["source_citation"],
    }


def _compute_four_layer_envelope(
    gross_plot_sqm: float | None,
    zoning: ZoningOverlaysInput,
    env_in: EnvelopeInputs,
    data_gaps: list[str],
    friction_flags: list[ByelawsFrictionFlag],
) -> FourLayerEnvelope:
    regime: RegimeType = "AP_Setback_Height" if env_in.jurisdiction_id == "ap_vizag" else "KMC_FAR_GC"
    notes: list[str] = []

    if gross_plot_sqm is None or gross_plot_sqm <= 0:
        data_gaps.append("Gross plot area missing (enter in Step 1 Base Site) — 4-layer envelope skipped.")
        return FourLayerEnvelope(
            status="Skipped — Missing Plot Area (Step 1)",
            regime=regime,
            notes=["Enter plot area in Step 1 to run the 4-layer envelope."],
        )

    # Layer 1 — Statutory Development Rights
    rw_ded = max(0.0, float(env_in.road_widening_deduction_sqm))
    ov_ded = max(0.0, float(zoning.overlay_deduction_sqm))
    recognized_sqm = max(0.0, gross_plot_sqm - rw_ded - ov_ded)
    if rw_ded > 0 and env_in.tdr_surrender_credit:
        notes.append(f"Road-widening area ({rw_ded:,.1f} m²) deducted; flagged as TDR surrender credit eligible.")
    if ov_ded > 0:
        friction_flags.append(
            ByelawsFrictionFlag(
                code="4.F1_OVERLAY_BUFFER_DEDUCTION",
                title="CRZ / Waterbody / Overlay Buffer Deduction",
                severity="High",
                detail=f"{ov_ded:,.1f} m² deducted from net buildable plot due to statutory overlay buffers.",
            )
        )

    max_far_bua: float | None = None
    if regime == "KMC_FAR_GC":
        if env_in.base_far is not None and env_in.base_far > 0:
            total_far = float(env_in.base_far) + max(0.0, float(env_in.bonus_tdr_far))
            max_far_bua = round(recognized_sqm * total_far, 2)
        else:
            data_gaps.append("Base FAR missing for KMC FAR-GC regime (Layer 1).")
    else:
        notes.append("AP Setback-and-Height regime: no rigid base FAR cap; buildable area governed by setbacks, height & parking.")

    # Layer 2 — Ground-Level Geometry
    setback_poly_sqm: float | None = None
    if all(
        v is not None
        for v in (
            env_in.plot_width_m,
            env_in.plot_depth_m,
            env_in.front_setback_m,
            env_in.rear_setback_m,
            env_in.side_1_setback_m,
            env_in.side_2_setback_m,
        )
    ):
        net_w = max(0.0, float(env_in.plot_width_m) - float(env_in.side_1_setback_m) - float(env_in.side_2_setback_m))  # type: ignore[arg-type]
        net_d = max(0.0, float(env_in.plot_depth_m) - float(env_in.front_setback_m) - float(env_in.rear_setback_m))  # type: ignore[arg-type]
        setback_poly_sqm = round(net_w * net_d, 2)
    else:
        data_gaps.append("Plot width/depth or mandatory setbacks missing — Layer 2 setback polygon skipped.")

    gc_cap_sqm: float | None = None
    if env_in.max_ground_coverage_pct is not None and env_in.max_ground_coverage_pct > 0:
        gc_cap_sqm = round(recognized_sqm * (float(env_in.max_ground_coverage_pct) / 100.0), 2)

    tot_lot_sqm = round(recognized_sqm * (max(0.0, float(env_in.tot_lot_open_space_pct)) / 100.0), 2)

    footprint_candidates = [v for v in (setback_poly_sqm, gc_cap_sqm) if v is not None]
    if footprint_candidates:
        footprint_sqm = round(min(footprint_candidates), 2)
        if tot_lot_sqm > 0 and (recognized_sqm - tot_lot_sqm) < footprint_sqm:
            footprint_sqm = round(max(0.0, recognized_sqm - tot_lot_sqm), 2)
            notes.append(f"Footprint trimmed to preserve {tot_lot_sqm:,.1f} m² open-space/TOT-lot.")
    else:
        footprint_sqm = None

    # Layer 3 — Vertical & Parking Limits
    height_caps = [
        (lbl, float(val))
        for lbl, val in (
            ("Zoning Height Cap", env_in.zoning_height_cap_m),
            ("AAI Aviation Cap", env_in.aai_aviation_cap_m),
            ("Fire Threshold Cap", env_in.fire_threshold_cap_m),
        )
        if val is not None and val > 0
    ]
    if env_in.zoning_height_cap_m is None:
        data_gaps.append("Zoning height cap missing (Layer 3).")
    if env_in.aai_aviation_cap_m is None and zoning.aai_aviation_funnel_overlay:
        data_gaps.append("AAI aviation overlay active but AAI height cap not entered (Layer 3).")

    eff_height_m: float | None = None
    max_storeys: int | None = None
    vertical_cap_bua: float | None = None
    height_cap_label = "Height Cap"

    if height_caps:
        height_cap_label, eff_height_m = min(height_caps, key=lambda pair: pair[1])
        f2f = max(2.4, float(env_in.floor_to_floor_m))
        usable_h = max(0.0, eff_height_m - max(0.0, float(env_in.stilt_or_plinth_m)))
        max_storeys = max(0, int(math.floor(usable_h / f2f)))
        if footprint_sqm is not None:
            vertical_cap_bua = round(footprint_sqm * max_storeys, 2)

        fire_cliff = 18.0 if regime == "AP_Setback_Height" else 15.5
        if eff_height_m > fire_cliff:
            friction_flags.append(
                ByelawsFrictionFlag(
                    code="4.F2_HIGH_RISE_FIRE_CLIFF",
                    title=f"High-Rise Fire Cliff Crossed (>{fire_cliff:.1f} m)",
                    severity="Medium",
                    detail=f"Effective height {eff_height_m:.1f} m exceeds {fire_cliff:.1f} m threshold — full high-rise Fire NOC & wider setbacks apply.",
                )
            )

    # Parking check
    parking_deficit: int | None = None
    parking_cap_bua: float | None = None
    if env_in.required_ecs is not None and env_in.achievable_ecs is not None:
        parking_deficit = max(0, env_in.required_ecs - env_in.achievable_ecs)
        if parking_deficit > 0:
            friction_flags.append(
                ByelawsFrictionFlag(
                    code="4.F3_PARKING_DEFICIT",
                    title="Statutory Parking Deficit",
                    severity="High",
                    detail=f"Achievable parking ({env_in.achievable_ecs} ECS) is {parking_deficit} ECS short of required ({env_in.required_ecs} ECS).",
                )
            )
            if vertical_cap_bua is not None and env_in.required_ecs > 0:
                parking_cap_bua = round(vertical_cap_bua * (env_in.achievable_ecs / env_in.required_ecs), 2)
    elif env_in.required_ecs is None:
        data_gaps.append("Statutory parking ECS requirement not entered (Layer 3).")

    # Layer 4 — Realizable Development & Binding Constraint
    bua_candidates: list[tuple[str, float]] = []
    if max_far_bua is not None:
        bua_candidates.append(("FAR Cap (Layer 1)", max_far_bua))
    if vertical_cap_bua is not None:
        bua_candidates.append((f"{height_cap_label} × Footprint (Layers 2–3)", vertical_cap_bua))
    if parking_cap_bua is not None:
        bua_candidates.append(("Parking Capacity (Layer 3)", parking_cap_bua))

    if not bua_candidates:
        return FourLayerEnvelope(
            status="Skipped — Missing Plot Dimensions/Setbacks or FAR/Height",
            regime=regime,
            gross_plot_sqm=round(gross_plot_sqm, 2),
            road_widening_deduction_sqm=round(rw_ded, 2),
            overlay_deduction_sqm=round(ov_ded, 2),
            recognized_plot_sqm=round(recognized_sqm, 2),
            tdr_credit_eligible=bool(rw_ded > 0 and env_in.tdr_surrender_credit),
            max_far_bua_sqm=max_far_bua,
            setback_polygon_sqm=setback_poly_sqm,
            gc_footprint_cap_sqm=gc_cap_sqm,
            tot_lot_sqm=tot_lot_sqm,
            footprint_sqm=footprint_sqm,
            effective_max_height_m=round(eff_height_m, 2) if eff_height_m is not None else None,
            max_storeys=max_storeys,
            required_ecs=env_in.required_ecs,
            achievable_ecs=env_in.achievable_ecs,
            parking_deficit_ecs=parking_deficit,
            binding_constraint="Pending Inputs",
            notes=notes,
        )

    binding_label, realizable_bua = min(bua_candidates, key=lambda pair: pair[1])
    if max_far_bua is not None and vertical_cap_bua is not None and vertical_cap_bua < max_far_bua * 0.95:
        friction_flags.append(
            ByelawsFrictionFlag(
                code="4.F4_FAR_VS_GEOMETRY_CLASH",
                title="FAR vs. Setback/Height Cap Clash",
                severity="Medium",
                detail=(
                    f"Setback/Height envelope ({vertical_cap_bua:,.0f} m²) cannot consume full "
                    f"statutory FAR ({max_far_bua:,.0f} m²). Check podium/transfer/TDR options."
                ),
            )
        )

    eff = max(0.3, min(1.0, float(env_in.efficiency_factor)))
    carpet_sqm = round(realizable_bua * eff, 2)
    saleable_factor = min(1.0, eff + 0.12)
    saleable_sqm = round(realizable_bua * saleable_factor, 2)
    notes.append(f"Carpet factor: {eff:.2f} · Saleable/leasable loading proxy: {saleable_factor:.2f} (+0.12 common-area share).")

    return FourLayerEnvelope(
        status="Computed",
        regime=regime,
        gross_plot_sqm=round(gross_plot_sqm, 2),
        road_widening_deduction_sqm=round(rw_ded, 2),
        overlay_deduction_sqm=round(ov_ded, 2),
        recognized_plot_sqm=round(recognized_sqm, 2),
        tdr_credit_eligible=bool(rw_ded > 0 and env_in.tdr_surrender_credit),
        max_far_bua_sqm=max_far_bua,
        setback_polygon_sqm=setback_poly_sqm,
        gc_footprint_cap_sqm=gc_cap_sqm,
        tot_lot_sqm=tot_lot_sqm,
        footprint_sqm=footprint_sqm,
        effective_max_height_m=round(eff_height_m, 2) if eff_height_m is not None else None,
        max_storeys=max_storeys,
        vertical_cap_bua_sqm=vertical_cap_bua,
        required_ecs=env_in.required_ecs,
        achievable_ecs=env_in.achievable_ecs,
        parking_deficit_ecs=parking_deficit,
        far_countable_bua_sqm=round(realizable_bua, 2),
        gross_built_up_area_sqm=round(realizable_bua, 2),
        estimated_carpet_area_sqm=carpet_sqm,
        saleable_or_leasable_area_sqm=saleable_sqm,
        realizable_gfa_sqm=round(realizable_bua, 2),
        binding_constraint=binding_label,
        notes=notes,
    )


def analyze_byelaws(
    base_site: BaseSiteProfile,
    zoning: ZoningOverlaysInput,
    envelope_inputs: EnvelopeInputs,
    clearances: list[ClearanceGateItem] | None = None,
    title_gov: TitleGovernanceInput | None = None,
) -> ByelawsReport:
    """Run pure-Python Section 4 analysis across 4.1 Zoning, 4.2 Envelope, 4.3 Clearances & 4.4 Title Gate."""
    today = today_iso()
    clr_list = clearances if clearances is not None else default_clearances()
    tg = title_gov or TitleGovernanceInput()

    data_gaps: list[str] = []
    friction_flags: list[ByelawsFrictionFlag] = []

    raw_area = base_site.plot_area_sqm.value
    gross_plot_sqm = float(raw_area) if raw_area is not None else None

    if not zoning.master_plan_zone.strip():
        data_gaps.append("Master-plan land-use zone not entered (4.1).")
    if zoning.permissibility_status == "Pending Verification":
        data_gaps.append("NBC 2016 occupancy permissibility not yet verified (4.1).")
    elif zoning.permissibility_status == "Prohibited":
        friction_flags.append(
            ByelawsFrictionFlag(
                code="4.F0_USE_PROHIBITED",
                title="Proposed Occupancy Prohibited in Zone",
                severity="High",
                detail=f"{zoning.nbc_group_id} marked Prohibited in master-plan zone '{zoning.master_plan_zone or 'unset'}'.",
            )
        )

    envelope = _compute_four_layer_envelope(gross_plot_sqm, zoning, envelope_inputs, data_gaps, friction_flags)

    # Hard Title Gate (NEVER assumes clear title)
    title_gate_passed = (
        tg.encumbrance_certificate_clear == "Pass"
        and tg.nala_conversion_status == "Pass"
        and not tg.litigation_or_easement_flag
    )
    if tg.encumbrance_certificate_clear == "Fail":
        friction_flags.append(
            ByelawsFrictionFlag(
                code="4.F5_TITLE_EC_FAIL",
                title="Title / Encumbrance Certificate BLOCKER",
                severity="High",
                detail="Encumbrance Certificate check failed — hard legal gate blocked.",
            )
        )
    elif tg.encumbrance_certificate_clear == "Pending":
        friction_flags.append(
            ByelawsFrictionFlag(
                code="4.F5_TITLE_EC_PENDING",
                title="Title / EC Unverified Blocker",
                severity="High",
                detail="Encumbrance Certificate is still Pending — NEVER assume clear title.",
            )
        )

    if tg.litigation_or_easement_flag:
        friction_flags.append(
            ByelawsFrictionFlag(
                code="4.F5_LITIGATION_FLAG",
                title="Litigation / Easement Dispute Flagged",
                severity="High",
                detail="Active litigation or third-party easement flagged on plot.",
            )
        )
    if tg.approval_route == "CLU / Variance Required":
        friction_flags.append(
            ByelawsFrictionFlag(
                code="4.F6_CLU_VARIANCE_RISK",
                title="CLU / Variance Delay Risk",
                severity="Medium",
                detail="Approval route requires Change of Land Use or variance — expect extended timeline & policy risk.",
            )
        )

    pending_clr = [c.clearance_name for c in clr_list if c.status == "Required — Pending"]
    if pending_clr:
        data_gaps.append(f"{len(pending_clr)} statutory clearance(s) pending: {', '.join(pending_clr[:3])}{'...' if len(pending_clr) > 3 else ''}.")

    ep = envelope_inputs.rules_epistemic
    cf = "High" if ep == "Known" else "Medium"
    tracked: list[TrackedParam] = [
        TrackedParam(parameter_id="4.1_jurisdiction_regime", owner="4.Byelaws", value=envelope.regime, unit=None, epistemic_status="Known", control_status="External", confidence="High", source="Jurisdiction Selection", date=today),
        TrackedParam(parameter_id="4.1_permissibility_status", owner="4.Byelaws", value=zoning.permissibility_status, unit=None, epistemic_status="Known" if zoning.permissibility_status != "Pending Verification" else "Uncertain", control_status="External", confidence="High" if zoning.permissibility_status != "Pending Verification" else "Low", source="Master Plan / Zoning Check", date=today),
        TrackedParam(parameter_id="4.2_recognized_plot_sqm", owner="4.Byelaws", value=envelope.recognized_plot_sqm, unit="sq.m", epistemic_status=ep, control_status="External", confidence=cf, source=envelope_inputs.source_citation, date=today),
        TrackedParam(parameter_id="4.2_footprint_sqm", owner="4.Byelaws", value=envelope.footprint_sqm, unit="sq.m", epistemic_status=ep, control_status="Controllable", confidence=cf, source=envelope_inputs.source_citation, date=today),
        TrackedParam(parameter_id="4.2_effective_max_height_m", owner="4.Byelaws", value=envelope.effective_max_height_m, unit="m", epistemic_status=ep, control_status="External", confidence=cf, source=envelope_inputs.source_citation, date=today),
        TrackedParam(parameter_id="4.2_realizable_gfa_sqm", owner="4.Byelaws", value=envelope.realizable_gfa_sqm, unit="sq.m", epistemic_status=ep, control_status="Controllable", confidence=cf, source=envelope_inputs.source_citation, date=today),
        TrackedParam(parameter_id="4.2_binding_constraint", owner="4.Byelaws", value=envelope.binding_constraint, unit=None, epistemic_status=ep, control_status="External", confidence=cf, source="Pure-Python 4-Layer Envelope Engine", date=today),
        TrackedParam(parameter_id="4.4_title_gate_passed", owner="4.Byelaws", value=title_gate_passed, unit=None, epistemic_status="Known" if tg.encumbrance_certificate_clear != "Pending" else "Uncertain", control_status="External", confidence="High" if tg.encumbrance_certificate_clear != "Pending" else "Low", source="Title & EC Gate", date=today),
    ]

    return ByelawsReport(
        jurisdiction_id=zoning.jurisdiction_id,
        regime=envelope.regime,
        zoning=zoning,
        envelope_inputs=envelope_inputs,
        envelope=envelope,
        clearances=clr_list,
        title_governance=tg,
        title_gate_passed=title_gate_passed,
        data_gaps=data_gaps,
        friction_flags=friction_flags,
        tracked_params=tracked,
    )
