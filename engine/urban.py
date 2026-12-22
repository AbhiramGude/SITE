"""Pure-Python analytical engine for Section 1: Urban Infrastructure & Accessibility.

Strict boundary rule: ZERO streamlit, ZERO requests, ZERO HTTP, ZERO AI SDK imports.
"""

from __future__ import annotations

from schemas.metadata import ConfidenceLevel, EpistemicStatus, TrackedParam, today_iso
from schemas.parcel import BaseSiteProfile
from schemas.urban import (
    AccessibilityProfile,
    ApproachQualityAudit,
    DevelopmentTrajectory,
    FrictionFlag,
    PastTrajectory,
    PipelineProject,
    PopulationProfile,
    TrafficProfile,
    TransitProfile,
    UrbanAnalysisReport,
    UrbanContextBundle,
    UrbanManualOverrides,
    WalkabilityProfile,
)

# Reference road way count inside a 1 km radius (~3.14 km²) corresponding to a 100/100 score.
_CONNECTIVITY_REF_INTERSECTIONS = 180.0


def compute_connectivity_index(intersection_count_1km: int) -> float:
    """Compute a normalized 0–100 street network connectivity index within 1 km."""
    if intersection_count_1km <= 0:
        return 0.0
    score = (float(intersection_count_1km) / _CONNECTIVITY_REF_INTERSECTIONS) * 100.0
    return round(min(100.0, max(0.0, score)), 1)


def classify_permeability(connectivity_index: float, osm_available: bool) -> str:
    """Classify micro-block permeability from connectivity score."""
    if not osm_available:
        return "Unknown"
    if connectivity_index >= 60.0:
        return "High"
    if connectivity_index >= 30.0:
        return "Moderate"
    return "Low"


def split_pipeline_projects(
    projects: list[PipelineProject],
) -> tuple[list[PipelineProject], list[PipelineProject], list[PipelineProject]]:
    """Enforce strict Base-Case rule: ONLY 'Sanctioned & Funded' enters base case.

    Returns (all_updated, base_case, speculative).
    """
    updated: list[PipelineProject] = []
    base_case: list[PipelineProject] = []
    speculative: list[PipelineProject] = []
    for proj in projects:
        is_base = proj.status_tier == "Sanctioned & Funded"
        copied = proj.model_copy(update={"enters_base_case": is_base})
        updated.append(copied)
        if is_base:
            base_case.append(copied)
        else:
            speculative.append(copied)
    return updated, base_case, speculative


def _build_friction_flags(
    context: UrbanContextBundle,
    connectivity_index: float,
    walk_amenity_categories: int,
    all_projects: list[PipelineProject],
    base_projects: list[PipelineProject],
    overrides: UrbanManualOverrides,
) -> list[FrictionFlag]:
    """Generate intra-pillar Section 1 friction & caveat flags (preview of 5.1)."""
    flags: list[FrictionFlag] = []

    high_barriers = [b for b in context.barrier_severances if b.severity == "High"]
    major_roads = context.road_hierarchy.trunk + context.road_hierarchy.primary
    if (major_roads >= 3 or context.catchments.drive_15m.area_sqkm >= 15.0) and (
        len(high_barriers) >= 1 or walk_amenity_categories < 3
    ):
        flags.append(
            FrictionFlag(
                code="1.F1_MACRO_MICRO_GAP",
                title="Macro vs. Micro Walkability Gap",
                severity="High" if len(high_barriers) >= 2 else "Medium",
                detail=(
                    f"Strong macro road/drive reach ({context.catchments.drive_15m.area_sqkm:.1f} km² 15-min drive), "
                    f"but {len(high_barriers)} high-severity physical barrier(s) within 1 km and "
                    f"{walk_amenity_categories} distinct daily amenity categories within 500 m."
                ),
            )
        )

    if all_projects:
        spec_count = len(all_projects) - len(base_projects)
        if spec_count > len(base_projects):
            flags.append(
                FrictionFlag(
                    code="1.F2_PIPELINE_CREDIBILITY",
                    title="Pipeline Credibility Gap",
                    severity="Medium",
                    detail=(
                        f"{spec_count} of {len(all_projects)} corridor projects are DPR/Proposal/Rumor "
                        f"and excluded from the Base Case. Only {len(base_projects)} Sanctioned & Funded "
                        "project(s) enter committed assumptions."
                    ),
                )
            )

    nearest_hub_dists = [
        d
        for d in (context.nearest_metro_station_m, context.nearest_rail_station_m, context.nearest_bus_stop_m)
        if d is not None
    ]
    feeder_unknown = "unknown" in overrides.last_mile_feeder_availability.lower()
    if (not nearest_hub_dists or min(nearest_hub_dists) > 800.0) and feeder_unknown:
        nearest_desc = f"{min(nearest_hub_dists):.0f} m" if nearest_hub_dists else "none mapped within 2.5 km"
        flags.append(
            FrictionFlag(
                code="1.F3_TRANSIT_LAST_MILE",
                title="Transit Last-Mile Gap",
                severity="Medium",
                detail=(
                    f"Nearest mapped transit stop/station is {nearest_desc} (> 800 m walkable threshold) "
                    "and last-mile feeder availability is still unverified."
                ),
            )
        )

    if context.osm_status != "live":
        flags.append(
            FrictionFlag(
                code="1.F4_OSM_DEGRADED",
                title="Incomplete Live OSM Coverage",
                severity="High" if context.osm_status == "error" else "Medium",
                detail=f"Overpass returned status '{context.osm_status}'. Treat zero/low counts as missing data pending field verification.",
            )
        )
    elif context.osm_total_pois_2500m < 15:
        flags.append(
            FrictionFlag(
                code="1.F4_OSM_UNDERMAPPING",
                title="Possible OSM Under-Mapping",
                severity="Low",
                detail=(
                    f"Only {context.osm_total_pois_2500m} POIs mapped within 2.5 km on OpenStreetMap. "
                    "Low counts may reflect sparse mapping rather than lack of local demand — verify on site."
                ),
            )
        )

    if not context.catchments.drive_15m.is_measured:
        flags.append(
            FrictionFlag(
                code="1.F5_RADIAL_FALLBACK",
                title="Estimated Radial Catchments Active",
                severity="Low",
                detail=(
                    "Walk/drive catchments currently use the network-adjusted radial fallback (0.65 factor) "
                    "instead of measured HeiGIT ORS road-network isochrones."
                ),
            )
        )

    if context.railway_level_crossings_2km > 0:
        flags.append(
            FrictionFlag(
                code="1.F6_LEVEL_CROSSING",
                title="Railway Level-Crossing Friction",
                severity="Medium",
                detail=f"{context.railway_level_crossings_2km} railway level crossing(s) detected within 2 km — verify peak gate-closure delays.",
            )
        )

    lt = context.live_traffic
    if lt.status == "live" and lt.congestion_label == "Heavy Congestion":
        ratio_pct = f"{lt.congestion_ratio * 100:.0f}%" if lt.congestion_ratio is not None else "high"
        flags.append(
            FrictionFlag(
                code="1.F7_LIVE_CONGESTION",
                title="Heavy Live Traffic Congestion at Pin",
                severity="High",
                detail=(
                    f"TomTom live flow reports {lt.current_speed_kmh} km/h vs "
                    f"{lt.free_flow_speed_kmh} km/h free-flow ({ratio_pct} delay)."
                ),
            )
        )
    elif lt.status == "live" and lt.road_closure:
        flags.append(
            FrictionFlag(
                code="1.F7_ROAD_CLOSURE",
                title="Active Road Closure Reported at Pin",
                severity="High",
                detail="TomTom live Traffic Flow API flags an active road closure at the site coordinates.",
            )
        )

    return flags


def _compute_anchor_daytime_multiplier(context: UrbanContextBundle) -> float:
    """Compute a transparent anchor-weighted daytime multiplier (strictly Uncertain)."""
    stock = context.stock_and_anchors
    offices = stock.offices_it_parks.within_2500m
    schools = stock.schools_colleges.within_2500m
    hotels = stock.hotels.within_2500m
    transit = context.transit_stops_2500m
    anchor_bonus = min(0.55, (offices * 0.0012) + (schools * 0.0015) + (hotels * 0.0010) + (transit * 0.0008))
    return round(max(context.suggested_daytime_multiplier, 1.0 + anchor_bonus), 2)


def analyze_urban_section(
    base_site: BaseSiteProfile,
    context: UrbanContextBundle,
    overrides: UrbanManualOverrides | None = None,
) -> UrbanAnalysisReport:
    """Run pure-Python Section 1 analysis and return UrbanAnalysisReport."""
    ov = overrides or UrbanManualOverrides()
    today = today_iso()

    # 1. Population estimates: User override -> WorldPop API v3 live -> density preset fallback
    wp = context.worldpop
    wp_has_live = wp.status in {"live", "partial"} and wp.total_population is not None and wp.population_density is not None
    drive_15m_area = max(0.0, float(context.catchments.drive_15m.area_sqkm))

    if ov.density_per_sqkm is not None and ov.density_per_sqkm > 0:
        density_val = float(ov.density_per_sqkm)
        density_epistemic: EpistemicStatus = "Known" if ov.density_is_known else "Uncertain"
        density_conf: ConfidenceLevel = "High" if ov.density_is_known else "Medium"
        density_source = "User Census / Ward Entry" if ov.density_is_known else "User Density Override (Estimate)"
        resident_pop = int(round(drive_15m_area * density_val))
        pop_epistemic: EpistemicStatus = "Known" if (ov.density_is_known and context.catchments.drive_15m.is_measured) else "Uncertain"
        pop_conf: ConfidenceLevel = "Medium" if pop_epistemic == "Known" else "Low"
        pop_source = f"15-min drive area ({drive_15m_area:.2f} km²) × density ({density_val:,.0f}/km²)"
    elif wp_has_live:
        density_val = float(wp.population_density or 0.0)
        density_epistemic = "Known"
        density_conf = "High" if wp.status == "live" else "Medium"
        density_source = f"{wp.data_source} (WorldPop API v3, {wp.data_year})"
        resident_pop = int(round(float(wp.total_population or 0.0)))
        pop_epistemic = "Known"
        pop_conf = "High" if (wp.status == "live" and context.catchments.drive_15m.is_measured) else "Medium"
        pop_source = f"WorldPop API v3 gridded count inside 15-min drive polygon ({wp.data_year})"
    else:
        density_val = float(context.suggested_density_per_sqkm)
        density_epistemic = "Uncertain"
        density_conf = "Low"
        density_source = context.density_source_note or "City-tier density preset (FALLBACK)"
        resident_pop = int(round(drive_15m_area * density_val))
        pop_epistemic = "Uncertain"
        pop_conf = "Low"
        pop_source = f"FALLBACK: 15-min drive area ({drive_15m_area:.2f} km²) × preset ({density_val:,.0f}/km²)"

    daytime_mult = _compute_anchor_daytime_multiplier(context)
    daytime_pop = int(round(resident_pop * daytime_mult))

    growth_val = ov.annual_growth_rate_pct if ov.annual_growth_rate_pct is not None else wp.annual_growth_rate_pct
    if ov.annual_growth_rate_pct is not None:
        growth_epistemic: EpistemicStatus = "Known"
        growth_conf: ConfidenceLevel = "Medium"
        growth_src = "User Census / Manual Entry"
    elif wp.annual_growth_rate_pct is not None:
        growth_epistemic = "Known"
        growth_conf = "Medium"
        growth_src = f"WorldPop API v3 2015–{wp.data_year or 2026} CAGR"
    else:
        growth_epistemic = "Uncertain"
        growth_conf = "Low"
        growth_src = "Not Available"

    age_profile_val = ov.age_bracket_profile.strip()
    if not age_profile_val and wp.youth_share_pct is not None and wp.working_age_share_pct is not None and wp.senior_share_pct is not None:
        age_profile_val = (
            f"Youth <15: {wp.youth_share_pct:.1f}% · Working 15–64: {wp.working_age_share_pct:.1f}% "
            f"· Senior 65+: {wp.senior_share_pct:.1f}% (Median age {wp.median_age})"
        )
        age_epistemic: EpistemicStatus = "Known"
        age_conf: ConfidenceLevel = "Medium"
        age_src = f"WorldPop API v3 /indicators ({wp.data_year})"
    elif age_profile_val:
        age_epistemic = "Known"
        age_conf = "Medium"
        age_src = "User Census / Manual Entry"
    else:
        age_epistemic = "Uncertain"
        age_conf = "Low"
        age_src = "Not Entered"

    population = PopulationProfile(
        resident_pop_15m=TrackedParam(
            parameter_id="1.1_resident_pop_15m",
            owner="1.Urban",
            value=resident_pop,
            unit="persons",
            epistemic_status=pop_epistemic,
            control_status="External",
            confidence=pop_conf,
            source=pop_source,
            date=today,
        ),
        pop_density_per_sqkm=TrackedParam(
            parameter_id="1.1_pop_density",
            owner="1.Urban",
            value=round(density_val, 1),
            unit="persons/km²",
            epistemic_status=density_epistemic,
            control_status="External",
            confidence=density_conf,
            source=density_source,
            date=today,
        ),
        daytime_floating_pop_est=TrackedParam(
            parameter_id="1.1_daytime_floating_pop",
            owner="1.Urban",
            value=daytime_pop,
            unit="persons",
            epistemic_status="Uncertain",
            control_status="External",
            confidence="Low",
            source=f"Resident pop × {daytime_mult:.2f} OSM anchor multiplier (offices/schools/hotels/transit)",
            date=today,
        ),
        age_bracket_profile=TrackedParam(
            parameter_id="1.1_age_bracket_profile",
            owner="1.Urban",
            value=age_profile_val or None,
            unit=None,
            epistemic_status=age_epistemic,
            control_status="External",
            confidence=age_conf,
            source=age_src,
            date=today,
        ),
        household_size_avg=TrackedParam(
            parameter_id="1.1_household_size_avg",
            owner="1.Urban",
            value=ov.household_size_avg,
            unit="persons/hh",
            epistemic_status="Known" if ov.household_size_avg is not None else "Uncertain",
            control_status="External",
            confidence="Medium" if ov.household_size_avg is not None else "Low",
            source="User Census / Manual Entry" if ov.household_size_avg is not None else "Not Entered",
            date=today,
        ),
        annual_growth_rate_pct=TrackedParam(
            parameter_id="1.1_annual_growth_rate",
            owner="1.Urban",
            value=growth_val,
            unit="%/yr",
            epistemic_status=growth_epistemic,
            control_status="External",
            confidence=growth_conf,
            source=growth_src,
            date=today,
        ),
        demographics=wp,
    )

    # 2. Stock & trajectory
    stock = context.stock_and_anchors.model_copy(
        update={"stakeholder_context": ov.stakeholder_context.strip()}
    )
    past = ov.past or PastTrajectory()
    intrinsic_assets = (
        [a for a in ov.intrinsic_assets if a.strip()]
        if ov.intrinsic_assets is not None
        else list(context.intrinsic_osm_assets)
    )
    spillover_drivers = [d for d in (ov.regional_spillover_drivers or []) if d.strip()]
    all_projects, base_projects, spec_projects = split_pipeline_projects(ov.pipeline_projects or [])

    trajectory = DevelopmentTrajectory(
        past=past,
        population=population,
        stock_and_anchors=stock,
        intrinsic_assets=intrinsic_assets,
        regional_spillover_drivers=spillover_drivers,
        pipeline_projects=all_projects,
    )

    # 3. Connectivity, walkability, transit, traffic
    osm_ok = context.osm_status in {"live", "partial"}
    conn_score = compute_connectivity_index(context.intersection_count_1km) if osm_ok else 0.0
    permeability = classify_permeability(conn_score, osm_ok)

    walkable_500m_dict = {item.label: item.within_500m for item in stock.as_list()}
    daily_keys = {
        "shops_retail",
        "hospitals_clinics",
        "schools_colleges",
        "parks_beaches_waterfronts",
        "civic_public_facilities",
    }
    walk_amenity_mix = sum(1 for item in stock.as_list() if item.key in daily_keys and item.within_500m > 0)

    conn_param = TrackedParam(
        parameter_id="1.2_network_connectivity_index",
        owner="1.Urban",
        value=conn_score if osm_ok else None,
        unit="0-100",
        epistemic_status="Known" if context.osm_status == "live" else "Uncertain",
        control_status="External",
        confidence="Medium" if osm_ok else "Low",
        source=f"OSM 1 km road-way intersection proxy ({context.intersection_count_1km} est. junctions)",
        date=today,
    )

    updated_catchments = context.catchments.model_copy(
        update={
            "peak_vs_offpeak_penalty_pct": context.catchments.peak_vs_offpeak_penalty_pct.model_copy(
                update={"value": round(float(ov.peak_penalty_pct), 1)}
            )
        }
    )

    walkability = WalkabilityProfile(
        block_permeability_level=permeability,  # type: ignore[arg-type]
        intersection_count_1km=context.intersection_count_1km,
        barrier_severances=context.barrier_severances,
        approach_quality=ApproachQualityAudit(
            shade_rating=ov.shade_rating,
            lighting_rating=ov.lighting_rating,
            crossing_safety=ov.crossing_safety,
        ),
        walkable_amenities_500m=walkable_500m_dict,
    )

    transit = TransitProfile(
        nearest_bus_stop_m=context.nearest_bus_stop_m,
        nearest_metro_station_m=context.nearest_metro_station_m,
        nearest_rail_station_m=context.nearest_rail_station_m,
        nearest_taxi_auto_stand_m=context.nearest_taxi_auto_stand_m,
        transit_stops_800m=context.transit_stops_800m,
        transit_stops_2500m=context.transit_stops_2500m,
        route_frequency=ov.route_frequency.strip() or "Unknown / Field Check Required",
        last_mile_feeder_availability=ov.last_mile_feeder_availability.strip() or "Unknown / Field Check Required",
    )

    unsignalized_est = max(0, (context.road_hierarchy.trunk + context.road_hierarchy.primary + context.road_hierarchy.secondary) - context.traffic_signals_1km)
    traffic = TrafficProfile(
        traffic_signals_1km=context.traffic_signals_1km,
        railway_level_crossings_2km=context.railway_level_crossings_2km,
        unsignalized_major_junctions_est=unsignalized_est,
        choke_points_notes=ov.choke_points_notes.strip(),
        freight_commuter_conflict=ov.freight_commuter_conflict,
        peak_weekend_seasonal_pattern=ov.peak_weekend_seasonal_pattern.strip(),
        live_traffic=context.live_traffic,
    )

    accessibility = AccessibilityProfile(
        road_hierarchy_counts=context.road_hierarchy,
        nearest_mapped_road_name=context.nearest_mapped_road_name,
        nearest_mapped_road_class=context.nearest_mapped_road_class,
        multimodal_hubs=context.multimodal_hubs,
        freight_corridor_proximity=context.road_hierarchy.trunk > 0,
        network_connectivity_index=conn_param,
        catchments=updated_catchments,
        walkability=walkability,
        transit=transit,
        traffic=traffic,
    )

    friction_flags = _build_friction_flags(
        context=context,
        connectivity_index=conn_score,
        walk_amenity_categories=walk_amenity_mix,
        all_projects=all_projects,
        base_projects=base_projects,
        overrides=ov,
    )

    # 4. Flattened Section 1 TrackedParams for audit table
    iso_epistemic: EpistemicStatus = "Known" if updated_catchments.walk_5m.is_measured else "Uncertain"
    iso_conf: ConfidenceLevel = "High" if updated_catchments.walk_5m.is_measured else "Low"
    iso_src = (
        "HeiGIT ORS v2 Isochrone API"
        if updated_catchments.walk_5m.is_measured
        else "Network-Adjusted Radial Fallback (0.65 factor)"
    )

    osm_epistemic: EpistemicStatus = "Known" if context.osm_status == "live" else "Uncertain"
    osm_conf: ConfidenceLevel = "Medium" if osm_ok else "Low"

    tracked: list[TrackedParam] = [
        population.resident_pop_15m,
        population.pop_density_per_sqkm,
        population.daytime_floating_pop_est,
        population.age_bracket_profile,
        population.household_size_avg,
        population.annual_growth_rate_pct,
        TrackedParam(
            parameter_id="1.1_pipeline_base_case_count",
            owner="1.Urban",
            value=len(base_projects),
            unit="projects",
            epistemic_status="Uncertain" if any(p.source_note.startswith("Gemini") for p in base_projects) else "Known",
            control_status="External",
            confidence="Medium" if base_projects else "Low",
            source="Strict Base-Case Filter (Sanctioned & Funded only)",
            date=today,
        ),
        TrackedParam(
            parameter_id="1.1_pipeline_speculative_count",
            owner="1.Urban",
            value=len(spec_projects),
            unit="projects",
            epistemic_status="Uncertain",
            control_status="External",
            confidence="Low",
            source="DPR / Proposal / Rumor (Excluded from Base Case)",
            date=today,
        ),
        TrackedParam(
            parameter_id="1.2_walk_5m_area",
            owner="1.Urban",
            value=updated_catchments.walk_5m.area_sqkm,
            unit="km²",
            epistemic_status=iso_epistemic,
            control_status="External",
            confidence=iso_conf,
            source=iso_src,
            date=today,
        ),
        TrackedParam(
            parameter_id="1.2_walk_10m_area",
            owner="1.Urban",
            value=updated_catchments.walk_10m.area_sqkm,
            unit="km²",
            epistemic_status=iso_epistemic,
            control_status="External",
            confidence=iso_conf,
            source=iso_src,
            date=today,
        ),
        TrackedParam(
            parameter_id="1.2_drive_15m_area",
            owner="1.Urban",
            value=updated_catchments.drive_15m.area_sqkm,
            unit="km²",
            epistemic_status=iso_epistemic,
            control_status="External",
            confidence=iso_conf,
            source=iso_src,
            date=today,
        ),
        TrackedParam(
            parameter_id="1.2_drive_30m_area",
            owner="1.Urban",
            value=updated_catchments.drive_30m.area_sqkm,
            unit="km²",
            epistemic_status=iso_epistemic,
            control_status="External",
            confidence=iso_conf,
            source=iso_src,
            date=today,
        ),
        updated_catchments.peak_vs_offpeak_penalty_pct,
        conn_param,
        TrackedParam(
            parameter_id="1.2_nearest_mapped_road_macro",
            owner="1.Urban",
            value=f"{context.nearest_mapped_road_name} ({context.nearest_mapped_road_class})"
            if context.nearest_mapped_road_name
            else None,
            unit=None,
            epistemic_status=osm_epistemic if context.nearest_mapped_road_name else "Uncertain",
            control_status="External",
            confidence=osm_conf,
            source="OSM Overpass Macro Network (Cross-ref 3.3 for abutting edge)",
            date=today,
        ),
        TrackedParam(
            parameter_id="1.2_barrier_severances_1km",
            owner="1.Urban",
            value=len(context.barrier_severances),
            unit="barriers",
            epistemic_status=osm_epistemic,
            control_status="External",
            confidence=osm_conf,
            source="OSM Overpass 1 km Barrier Scan",
            date=today,
        ),
        TrackedParam(
            parameter_id="1.2_transit_stops_800m",
            owner="1.Urban",
            value=context.transit_stops_800m,
            unit="stops",
            epistemic_status=osm_epistemic,
            control_status="External",
            confidence=osm_conf,
            source="OSM Overpass 800 m Transit Scan",
            date=today,
        ),
        TrackedParam(
            parameter_id="1.2_traffic_signals_1km",
            owner="1.Urban",
            value=context.traffic_signals_1km,
            unit="signals",
            epistemic_status=osm_epistemic,
            control_status="External",
            confidence=osm_conf,
            source="OSM Overpass 1 km Signal Scan",
            date=today,
        ),
        TrackedParam(
            parameter_id="1.2_level_crossings_2km",
            owner="1.Urban",
            value=context.railway_level_crossings_2km,
            unit="crossings",
            epistemic_status=osm_epistemic,
            control_status="External",
            confidence=osm_conf,
            source="OSM Overpass 2 km Crossing Scan",
            date=today,
        ),
        TrackedParam(
            parameter_id="1.2_live_congestion_ratio",
            owner="1.Urban",
            value=context.live_traffic.congestion_ratio,
            unit="ratio 0-1",
            epistemic_status="Known" if context.live_traffic.status == "live" else "Uncertain",
            control_status="External",
            confidence="High" if context.live_traffic.status == "live" else "Low",
            source=context.live_traffic.source,
            date=today,
        ),
        TrackedParam(
            parameter_id="1.1_worldpop_median_age",
            owner="1.Urban",
            value=wp.median_age,
            unit="years",
            epistemic_status="Known" if wp.median_age is not None else "Uncertain",
            control_status="External",
            confidence="High" if wp.status == "live" else "Low",
            source=f"WorldPop API v3 /indicators ({wp.data_year})" if wp.median_age is not None else "Unavailable",
            date=today,
        ),
        TrackedParam(
            parameter_id="1.1_worldpop_dependency_ratio",
            owner="1.Urban",
            value=wp.dependency_ratio_total,
            unit="ratio",
            epistemic_status="Known" if wp.dependency_ratio_total is not None else "Uncertain",
            control_status="External",
            confidence="High" if wp.status == "live" else "Low",
            source=f"WorldPop API v3 /indicators ({wp.data_year})" if wp.dependency_ratio_total is not None else "Unavailable",
            date=today,
        ),
    ]

    site_name = base_site.site_label or f"{base_site.latitude.value}, {base_site.longitude.value}"
    summary_notes = [
        f"Site '{site_name}' analyzed under {updated_catchments.routing_mode}.",
        f"Nearest mapped macro road: {context.nearest_mapped_road_name or 'N/A'} ({context.nearest_mapped_road_class or 'N/A'}) — verify legal abutting paved carriageway in Section 3.3.",
        f"Pipeline split: {len(base_projects)} Sanctioned & Funded (Base Case) vs. {len(spec_projects)} DPR/Proposal/Rumor (Speculative Only).",
    ]

    return UrbanAnalysisReport(
        trajectory=trajectory,
        accessibility=accessibility,
        base_case_projects=base_projects,
        speculative_projects=spec_projects,
        friction_flags=friction_flags,
        api_health=context.api_health,
        tracked_params=tracked,
        summary_notes=summary_notes,
    )
