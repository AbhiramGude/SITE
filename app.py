"""SiteScope v2 — Step 2 Upgraded: Base Website + Full Section 1 (WorldPop v3, TomTom, Gemini Site Memory).

Run locally with:
    streamlit run app.py
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import folium
import pandas as pd
import streamlit as st
from streamlit_folium import st_folium

from engine.byelaws import (
    analyze_byelaws,
    default_clearances,
    get_opt_in_baseline_envelope,
    suggest_jurisdiction,
)
from engine.market import analyze_market_section
from engine.site_infra import analyze_site_infra, default_field_checklist
from engine.urban import analyze_urban_section
from engine.validation import (
    PlotAreaUnit,
    convert_from_sqm,
    convert_to_sqm,
    derive_site_label,
    validate_base_site,
    validate_coordinates,
)
from schemas.byelaws import (
    ByelawsReport,
    ClearanceGateItem,
    EnvelopeInputs,
    JurisdictionId,
    TitleGovernanceInput,
    ZoningOverlaysInput,
)
from schemas.market import (
    AssetClassEvidence,
    DEFAULT_REVENUE_MODEL_BY_GROUP,
    ExtrinsicMarketInput,
    IndiaMacroBundle,
    IntrinsicMarketInput,
    MarketAnalysisReport,
    MarketResearchResult,
    NBC_GROUP_LABELS,
    NbcOccupancyGroup,
)
from schemas.metadata import ConfidenceLevel, EpistemicStatus, TrackedParam, today_iso
from schemas.parcel import (
    BaseSiteProfile,
    PlaceDetails,
    PlaceSearchResult,
    SiteWorkspaceState,
)
from schemas.site_infra import (
    FieldChecklistItem,
    SiteInfraBundle,
    SiteInfraReport,
)
from schemas.urban import (
    PastTrajectory,
    PipelineProject,
    UrbanAnalysisReport,
    UrbanContextBundle,
    UrbanManualOverrides,
    UrbanResearchResult,
)
from services.geocoding import reverse_geocode, search_place
from services.macro_wb import fetch_india_macro
from services.market_research import research_market_evidence
from services.site_infra import fetch_site_infra_signals
from services.traffic import tomtom_traffic_tile_url
from services.urban_fetcher import fetch_urban_context
from services.urban_research import DEFAULT_GEMINI_MODEL, research_area_trajectory

# Neutral India geographic center to avoid demo-city bias on initial load.
DEFAULT_LAT = 20.5937
DEFAULT_LON = 78.9629
DEFAULT_ZOOM = 5
SELECTED_ZOOM = 15
COORD_EPSILON = 1e-6

BASEMAPS: dict[str, dict[str, str]] = {
    "Standard · OpenStreetMap": {
        "tiles": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
        "attr": "&copy; OpenStreetMap contributors",
        "max_native_zoom": "19",
    },
    "Light · Esri Light Gray": {
        "tiles": "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Base/MapServer/tile/{z}/{y}/{x}",
        "overlay": "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Light_Gray_Reference/MapServer/tile/{z}/{y}/{x}",
        "attr": "Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ",
        "max_native_zoom": "16",
    },
    "Dark · Esri Dark Gray": {
        "tiles": "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Base/MapServer/tile/{z}/{y}/{x}",
        "overlay": "https://server.arcgisonline.com/ArcGIS/rest/services/Canvas/World_Dark_Gray_Reference/MapServer/tile/{z}/{y}/{x}",
        "attr": "Tiles &copy; Esri &mdash; Esri, DeLorme, NAVTEQ",
        "max_native_zoom": "16",
    },
    "Satellite · Esri WorldImagery": {
        "tiles": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        "attr": "Tiles &copy; Esri &mdash; Source: Esri, Maxar, Earthstar Geographics",
        "max_native_zoom": "18",
    },
}

DATA_DIR = Path(__file__).resolve().parent / "data"

ROADMAP_STEPS: list[tuple[int, str, str]] = [
    (1, "Base Website", "Complete"),
    (2, "Urban & OSM", "Complete"),
    (3, "Market & Economy", "Complete"),
    (4, "Site Infra", "Complete"),
    (5, "Bye-Laws", "Complete"),
    (6, "Cross-Analysis", "Pending"),
    (7, "HBU", "Pending"),
    (8, "Risks", "Pending"),
    (9, "Guidance", "Pending"),
    (10, "Integration", "Pending"),
    (11, "Polish & Export", "Pending"),
]

AUDIT_RATING_OPTIONS: list[str] = ["Unaudited", "1", "2", "3", "4", "5"]


def _resolve_secret(key_name: str, override_val: str = "") -> tuple[str, str]:
    """Resolve API key/setting from sidebar override -> st.secrets -> env var."""
    if override_val.strip():
        return override_val.strip(), "Sidebar"
    try:
        secret_val = st.secrets.get(key_name, "")
        if isinstance(secret_val, str) and secret_val.strip():
            return secret_val.strip(), "Secrets"
    except Exception:
        pass
    env_val = os.environ.get(key_name, "").strip()
    if env_val:
        return env_val, "Env"
    return "", "None"


@st.cache_data(ttl=3600, show_spinner=False)
def cached_reverse_geocode(lat_key: float, lon_key: float) -> PlaceDetails:
    """Cache Nominatim reverse-geocode results keyed on 5-decimal rounded coords."""
    return reverse_geocode(lat_key, lon_key)


@st.cache_data(ttl=3600, show_spinner=False)
def cached_search_place(query: str) -> list[PlaceSearchResult]:
    """Cache Nominatim forward search results for 1 hour."""
    return search_place(query, limit=5)


@st.cache_data(ttl=1800, show_spinner=False)
def cached_fetch_urban_context(
    lat_key: float,
    lon_key: float,
    has_ors_key: bool,
    has_tomtom_key: bool,
    ors_api_key: str,
    tomtom_api_key: str,
    worldpop_api_key: str,
    nonce: int,
) -> UrbanContextBundle:
    """Cache Section 1 GIS bundle per rounded pin & key flags; nonce forces refresh."""
    _ = (has_ors_key, has_tomtom_key, nonce)
    return fetch_urban_context(
        lat=lat_key,
        lon=lon_key,
        ors_api_key=ors_api_key or None,
        tomtom_api_key=tomtom_api_key or None,
        worldpop_api_key=worldpop_api_key or None,
        include_45m=True,
    )


@st.cache_data(ttl=3600, show_spinner=False)
def cached_research_area(
    road_or_street: str,
    locality: str,
    city: str,
    district: str,
    state: str,
    lat_key: float,
    lon_key: float,
    gemini_api_key: str,
    gemini_model: str,
) -> UrbanResearchResult:
    """Cache Site Memory research per pin/locality/model."""
    return research_area_trajectory(
        road_or_street=road_or_street,
        locality=locality,
        city=city,
        district=district,
        state=state,
        lat=lat_key,
        lon=lon_key,
        gemini_api_key=gemini_api_key or None,
        gemini_model=gemini_model or DEFAULT_GEMINI_MODEL,
    )


@st.cache_data(ttl=86400, show_spinner=False)
def cached_fetch_india_macro() -> IndiaMacroBundle:
    """Cache World Bank API v2 India macro indicators for 24 hours."""
    return fetch_india_macro()


@st.cache_data(ttl=3600, show_spinner=False)
def cached_market_research(
    locality: str,
    city: str,
    state: str,
    gemini_api_key: str,
    gemini_model: str,
) -> MarketResearchResult:
    """Cache read-only Gemini market evidence notes."""
    return research_market_evidence(
        locality=locality,
        city=city,
        state=state,
        gemini_api_key=gemini_api_key or None,
        gemini_model=gemini_model or DEFAULT_GEMINI_MODEL,
    )


@st.cache_data(ttl=3600, show_spinner=False)
def cached_fetch_site_infra_signals(lat_key: float, lon_key: float, nonce: int) -> SiteInfraBundle:
    """Cache Section 3 ERA5 climate, elevation ring & GloFAS flood signals per rounded pin."""
    _ = nonce
    return fetch_site_infra_signals(lat_key, lon_key)


@st.cache_data(ttl=3600, show_spinner=False)
def _load_json_ref(filename: str) -> dict[str, Any]:
    path = DATA_DIR / filename
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def _init_session_state() -> None:
    """Initialize required session-state keys without silent plot/audit defaults."""
    defaults: dict[str, Any] = {
        "lat": DEFAULT_LAT,
        "lon": DEFAULT_LON,
        "zoom": DEFAULT_ZOOM,
        "is_default_pin": True,
        "coord_source": "Initial Default Pin (India Center)",
        "place_details": PlaceDetails(geocode_status="manual"),
        "last_geocoded_coord": None,
        "last_handled_click": None,
        "search_results": [],
        "last_search_query": "",
        "search_performed": False,
        "site_label": "",
        "site_label_user_edited": False,
        "plot_area_value": None,
        "plot_area_unit": "sq.m",
        "plot_area_epistemic": "Uncertain",
        "plot_area_confidence": "Low",
        "site_notes": "",
        "manual_lat_input": DEFAULT_LAT,
        "manual_lon_input": DEFAULT_LON,
        # API key / model overrides
        "ors_key_override": "",
        "gemini_key_override": "",
        "gemini_model_override": "",
        "tomtom_key_override": "",
        "worldpop_key_override": "",
        "auto_fetch_site_memory": False,
        # Section 1 state
        "urban_context": None,
        "urban_context_coord": None,
        "urban_refresh_nonce": 0,
        "urban_research": None,
        "density_override": None,
        "density_is_known": False,
        "peak_penalty_pct": 30.0,
        "age_bracket_profile": "",
        "household_size_avg": None,
        "annual_growth_rate_pct": None,
        "stakeholder_context": "",
        "shade_rating": "Unaudited",
        "lighting_rating": "Unaudited",
        "crossing_safety": "Unaudited",
        "route_frequency": "Unknown / Field Check Required",
        "last_mile_feeder": "Unknown / Field Check Required",
        "choke_points_notes": "",
        "freight_conflict": "Unknown",
        "peak_weekend_pattern": "",
        "past_transitions": "",
        "past_legacy": "",
        "past_heritage": "",
        "past_redev": "",
        "past_master_plan": "",
        "past_social_dna": "",
        "past_sensitivities": "",
        "past_rhythms": "",
        "past_source": "Not Researched / Manual Entry",
        "past_epistemic": "Uncertain",
        "past_confidence": "Low",
        "intrinsic_assets_text": "",
        "intrinsic_user_edited": False,
        "spillover_drivers_text": "",
        "pipeline_rows": [],
        # Section 2 (Evidence-Only — every numeric input defaults to None)
        "market_research_res": None,
        "mkt_rbi_repo_rate": None,
        "mkt_debt_interest_rate": None,
        "mkt_nhb_note": "",
        "mkt_employment_note": "",
        "mkt_tourism_note": "",
        "mkt_rera_supply": None,
        "mkt_vacancy_pct": None,
        "mkt_absorption": None,
        "mkt_diff_gap_note": "",
        "mkt_missing_classes_note": "",
        "mkt_asking_cr": None,
        "mkt_circle_rate": None,
        "mkt_registered_comp": None,
        "mkt_land_source_note": "",
        "mkt_provisional_far": None,
        "mkt_provisional_gfa": None,
        "mkt_target_profit_pct": None,
        "mkt_hurdle_irr_pct": None,
        "mkt_debt_ltv_pct": None,
        "mkt_selected_nbc": [],
        "mkt_asset_inputs": {},
        # Section 3 (Site Infrastructure — Auto-fetched Climate/Sun/Hazards + 10-item Checklist)
        "site_infra_bundle": None,
        "site_infra_coord": None,
        "site_infra_nonce": 0,
        "si_checklist_rows": [c.model_dump() for c in default_field_checklist()],
        # Section 4 (Bye-Laws & 4-Layer Envelope — Vizag & Kolkata)
        "bl_jurisdiction": None,
        "bl_master_plan_zone": "",
        "bl_nbc_group": "nbc_a4_residential",
        "bl_permissibility": "Pending Verification",
        "bl_crz": False,
        "bl_waterbody": False,
        "bl_heritage": False,
        "bl_ht": False,
        "bl_aai": False,
        "bl_overlay_ded_sqm": 0.0,
        "bl_plot_width_m": None,
        "bl_plot_depth_m": None,
        "bl_road_width_m": None,
        "bl_rw_ded_sqm": 0.0,
        "bl_tdr_credit": False,
        "bl_base_far": None,
        "bl_bonus_far": 0.0,
        "bl_max_gc_pct": None,
        "bl_front_sb": None,
        "bl_rear_sb": None,
        "bl_side1_sb": None,
        "bl_side2_sb": None,
        "bl_tot_lot_pct": 0.0,
        "bl_zoning_h": None,
        "bl_aai_h": None,
        "bl_fire_h": None,
        "bl_stilt_m": 2.5,
        "bl_f2f_m": 3.2,
        "bl_req_ecs": None,
        "bl_ach_ecs": None,
        "bl_eff_factor": 0.72,
        "bl_epistemic": "Uncertain",
        "bl_source_citation": "User Manual / Pending PDF Verification",
        "bl_clearances_rows": [c.model_dump() for c in default_clearances()],
        "bl_tenure": "",
        "bl_ec_clear": "Pending",
        "bl_nala_status": "Pending",
        "bl_litigation": False,
        "bl_approval_route": "Pending",
        "bl_approval_months": None,
        "bl_title_notes": "",
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def _clear_pin_bound_section1_state() -> None:
    """Reset all pin-bound Section 1 state so stale city data never bleeds across pins."""
    st.session_state.urban_context = None
    st.session_state.urban_context_coord = None
    st.session_state.urban_research = None
    st.session_state.density_override = None
    st.session_state.density_is_known = False
    st.session_state.age_bracket_profile = ""
    st.session_state.household_size_avg = None
    st.session_state.annual_growth_rate_pct = None
    st.session_state.stakeholder_context = ""
    st.session_state.past_transitions = ""
    st.session_state.past_legacy = ""
    st.session_state.past_heritage = ""
    st.session_state.past_redev = ""
    st.session_state.past_master_plan = ""
    st.session_state.past_social_dna = ""
    st.session_state.past_sensitivities = ""
    st.session_state.past_rhythms = ""
    st.session_state.past_source = "Not Researched / Manual Entry"
    st.session_state.past_epistemic = "Uncertain"
    st.session_state.past_confidence = "Low"
    st.session_state.spillover_drivers_text = ""
    st.session_state.pipeline_rows = []
    st.session_state.market_research_res = None
    st.session_state.site_infra_bundle = None
    st.session_state.site_infra_coord = None
    st.session_state.si_checklist_rows = [c.model_dump() for c in default_field_checklist()]
    st.session_state.bl_jurisdiction = None
    st.session_state.bl_base_far = None
    st.session_state.bl_max_gc_pct = None
    st.session_state.bl_front_sb = None
    st.session_state.bl_rear_sb = None
    st.session_state.bl_side1_sb = None
    st.session_state.bl_side2_sb = None
    st.session_state.bl_zoning_h = None
    st.session_state.bl_fire_h = None
    st.session_state.bl_epistemic = "Uncertain"
    st.session_state.bl_source_citation = "User Manual / Pending PDF Verification"
    if not st.session_state.intrinsic_user_edited:
        st.session_state.intrinsic_assets_text = ""


def _apply_research_to_state(research: UrbanResearchResult, osm_intrinsic: list[str]) -> None:
    """Populate Site Memory & Pipeline fields from Gemini research (tagged Uncertain)."""
    st.session_state.urban_research = research
    if research.status in {"live", "partial"}:
        st.session_state.past_transitions = research.past.historical_transitions
        st.session_state.past_legacy = research.past.legacy_identity
        st.session_state.past_heritage = research.past.heritage_cultural_significance
        st.session_state.past_redev = research.past.redevelopment_waves
        st.session_state.past_master_plan = research.past.master_plan_evolution
        st.session_state.past_social_dna = research.past.social_dna_profile
        st.session_state.past_sensitivities = research.past.community_sensitivities
        st.session_state.past_rhythms = research.past.seasonal_festival_rhythms
        st.session_state.past_source = research.past.source
        st.session_state.past_epistemic = "Uncertain"
        st.session_state.past_confidence = "Medium"
        if research.intrinsic_assets:
            merged = list(dict.fromkeys([*osm_intrinsic, *research.intrinsic_assets]))
            st.session_state.intrinsic_assets_text = "\n".join(merged)
            st.session_state.intrinsic_user_edited = True
        if research.regional_spillover_drivers:
            st.session_state.spillover_drivers_text = "\n".join(research.regional_spillover_drivers)
        if research.pipeline_projects:
            st.session_state.pipeline_rows = [
                p.model_dump(exclude={"enters_base_case"}) for p in research.pipeline_projects
            ]


def _run_site_memory_research(gemini_key: str, gemini_model: str) -> None:
    """Run cached Gemini Search Site Memory & Pipeline brief for the current pin."""
    place: PlaceDetails = st.session_state.place_details
    lat_key = round(float(st.session_state.lat), 5)
    lon_key = round(float(st.session_state.lon), 5)
    urban_ctx: UrbanContextBundle | None = st.session_state.urban_context
    osm_intrinsic = urban_ctx.intrinsic_osm_assets if urban_ctx is not None else []
    with st.spinner(f"Loading Site Memory & History ({gemini_model})..."):
        research = cached_research_area(
            road_or_street=place.road_or_street,
            locality=place.suburb_or_locality,
            city=place.city_or_town,
            district=place.district,
            state=place.state,
            lat_key=lat_key,
            lon_key=lon_key,
            gemini_api_key=gemini_key,
            gemini_model=gemini_model,
        )
    _apply_research_to_state(research, osm_intrinsic)


def _apply_pin_update(
    new_lat: float,
    new_lon: float,
    source: str,
    zoom: int | None = None,
) -> None:
    """Update active coordinates, clear stale Section 1 state, and reverse geocode."""
    rounded = (round(new_lat, 5), round(new_lon, 5))
    prev_rounded = st.session_state.last_geocoded_coord
    st.session_state.lat = float(new_lat)
    st.session_state.lon = float(new_lon)
    st.session_state.manual_lat_input = float(new_lat)
    st.session_state.manual_lon_input = float(new_lon)
    st.session_state.is_default_pin = False
    st.session_state.coord_source = source
    if zoom is not None:
        st.session_state.zoom = zoom

    if prev_rounded != rounded:
        _clear_pin_bound_section1_state()
        with st.spinner("Resolving place details..."):
            details = cached_reverse_geocode(rounded[0], rounded[1])
        st.session_state.place_details = details
        st.session_state.last_geocoded_coord = rounded
        if not st.session_state.site_label_user_edited:
            auto_label = derive_site_label(details)
            if auto_label:
                st.session_state.site_label = auto_label

        if st.session_state.auto_fetch_site_memory:
            gem_key, _ = _resolve_secret("GEMINI_API_KEY", st.session_state.gemini_key_override)
            gem_model, _ = _resolve_secret("GEMINI_MODEL", st.session_state.gemini_model_override)
            if gem_key:
                _run_site_memory_research(gem_key, gem_model or DEFAULT_GEMINI_MODEL)


def _run_urban_fetch(
    ors_key: str,
    tomtom_key: str,
    worldpop_key: str,
    force_refresh: bool = False,
) -> None:
    """Fetch live UrbanContextBundle concurrently for the current pin."""
    if force_refresh:
        st.session_state.urban_refresh_nonce += 1
    lat_key = round(float(st.session_state.lat), 5)
    lon_key = round(float(st.session_state.lon), 5)
    with st.spinner("Fetching HeiGIT ORS, WorldPop v3, TomTom Traffic & OSM Overpass..."):
        bundle = cached_fetch_urban_context(
            lat_key=lat_key,
            lon_key=lon_key,
            has_ors_key=bool(ors_key),
            has_tomtom_key=bool(tomtom_key),
            ors_api_key=ors_key,
            tomtom_api_key=tomtom_key,
            worldpop_api_key=worldpop_key,
            nonce=int(st.session_state.urban_refresh_nonce),
        )
    st.session_state.urban_context = bundle
    st.session_state.urban_context_coord = (lat_key, lon_key)
    if not st.session_state.intrinsic_user_edited and bundle.intrinsic_osm_assets:
        st.session_state.intrinsic_assets_text = "\n".join(bundle.intrinsic_osm_assets)


def _fmt_num(val: float | int | None, spec: str = ",.1f", suffix: str = "") -> str:
    """Safely format optional numeric metrics without crashing on None."""
    if val is None:
        return "—"
    return f"{val:{spec}}{suffix}"


def _health_badge(status: str) -> str:
    if status == "live":
        return ":green-badge[LIVE]"
    if status in {"partial", "fallback"}:
        return f":orange-badge[{status.upper()}]"
    if status == "error":
        return ":red-badge[ERROR]"
    return f":gray-badge[{status.upper()}]"


def _build_map(
    lat: float,
    lon: float,
    zoom: int,
    basemap_label: str,
    urban_ctx: UrbanContextBundle | None,
    tomtom_key: str,
) -> folium.Map:
    """Create a Folium map with LayerControl overlays (toggles stay client-side, zero reruns)."""
    basemap = BASEMAPS[basemap_label]
    max_native = int(basemap.get("max_native_zoom", "19"))
    m = folium.Map(
        location=[lat, lon],
        zoom_start=zoom,
        tiles=None,
        control_scale=True,
    )
    folium.TileLayer(
        tiles=basemap["tiles"],
        attr=basemap["attr"],
        name=basemap_label,
        max_zoom=19,
        max_native_zoom=max_native,
    ).add_to(m)
    if "overlay" in basemap:
        folium.TileLayer(
            tiles=basemap["overlay"],
            attr=basemap["attr"],
            name="Labels",
            overlay=True,
            max_zoom=19,
            max_native_zoom=max_native,
        ).add_to(m)

    if tomtom_key:
        folium.TileLayer(
            tiles=tomtom_traffic_tile_url(tomtom_key),
            attr="&copy; TomTom Traffic Flow",
            name="Live Traffic Flow (TomTom)",
            overlay=True,
            opacity=0.75,
            show=True,
        ).add_to(m)

    if urban_ctx is not None:
        cz = urban_ctx.catchments
        zone_specs = [
            (cz.drive_30m, "#6366f1", 0.08, "6, 6", False),
            (cz.drive_15m, "#0ea5e9", 0.12, None, True),
            (cz.walk_10m, "#14b8a6", 0.18, None, True),
            (cz.walk_5m, "#10b981", 0.24, None, True),
        ]
        for zone, color, fill_op, dash, show_default in zone_specs:
            if not zone.geojson:
                continue
            fg = folium.FeatureGroup(name=f"{zone.label} ({zone.area_sqkm:.2f} km²)", show=show_default)
            folium.GeoJson(
                data=zone.geojson,
                style_function=lambda _f, c=color, fo=fill_op, d=dash: {
                    "color": c,
                    "weight": 2,
                    "fillColor": c,
                    "fillOpacity": fo,
                    "dashArray": d or "",
                },
                tooltip=f"{zone.label}: {zone.area_sqkm:.2f} km² ({'Measured' if zone.is_measured else 'Radial est.'})",
            ).add_to(fg)
            fg.add_to(m)

        fg_am = folium.FeatureGroup(name="Nearby Amenities & Anchors", show=True)
        for mk in urban_ctx.markers:
            if mk.group == "amenity":
                folium.CircleMarker(
                    location=[mk.lat, mk.lon],
                    radius=5,
                    color="#0284c7",
                    fill=True,
                    fill_opacity=0.8,
                    tooltip=f"{mk.name} ({mk.category})",
                ).add_to(fg_am)
        fg_am.add_to(m)

        fg_tr = folium.FeatureGroup(name="Transit Nodes", show=True)
        for mk in urban_ctx.markers:
            if mk.group == "transit":
                folium.CircleMarker(
                    location=[mk.lat, mk.lon],
                    radius=6,
                    color="#9333ea",
                    fill=True,
                    fill_opacity=0.85,
                    tooltip=mk.name,
                ).add_to(fg_tr)
        fg_tr.add_to(m)

        fg_br = folium.FeatureGroup(name="Physical Barriers / Severances", show=True)
        for mk in urban_ctx.markers:
            if mk.group == "barrier":
                folium.CircleMarker(
                    location=[mk.lat, mk.lon],
                    radius=6,
                    color="#dc2626",
                    fill=True,
                    fill_color="#f59e0b",
                    fill_opacity=0.85,
                    tooltip=mk.name,
                ).add_to(fg_br)
        fg_br.add_to(m)

    tooltip_text = "Initial default pin — click anywhere to set site"
    if not st.session_state.is_default_pin:
        tooltip_text = f"Site Pin ({lat:.5f}, {lon:.5f})"
    folium.Marker(
        location=[lat, lon],
        tooltip=tooltip_text,
        popup=folium.Popup(f"<b>Lat:</b> {lat:.6f}<br><b>Lon:</b> {lon:.6f}", max_width=240),
        icon=folium.Icon(color="red", icon="map-marker", prefix="fa"),
    ).add_to(m)
    folium.LayerControl(collapsed=True).add_to(m)
    return m


def _build_base_profile_and_params(
    lat: float,
    lon: float,
    is_default_pin: bool,
    coord_source: str,
    place: PlaceDetails,
    area_sqm: float | None,
    area_unit: PlotAreaUnit,
    area_epistemic: EpistemicStatus,
    area_confidence: ConfidenceLevel,
) -> tuple[BaseSiteProfile, list[TrackedParam]]:
    """Build BaseSiteProfile and ordered Step 1 TrackedParams."""
    today = today_iso()
    coord_epistemic: EpistemicStatus = "Uncertain" if is_default_pin else "Known"
    coord_confidence: ConfidenceLevel = "Low" if is_default_pin else "High"

    lat_param = TrackedParam(
        parameter_id="0.1_latitude",
        owner="0.Base",
        value=round(lat, 6),
        unit="deg",
        epistemic_status=coord_epistemic,
        control_status="Controllable",
        confidence=coord_confidence,
        source=coord_source,
        date=today,
    )
    lon_param = TrackedParam(
        parameter_id="0.1_longitude",
        owner="0.Base",
        value=round(lon, 6),
        unit="deg",
        epistemic_status=coord_epistemic,
        control_status="Controllable",
        confidence=coord_confidence,
        source=coord_source,
        date=today,
    )
    if area_sqm is None:
        area_param = TrackedParam(
            parameter_id="0.2_plot_area",
            owner="0.Base",
            value=None,
            unit="sq.m",
            epistemic_status="Uncertain",
            control_status="Controllable",
            confidence="Low",
            source="Not Entered",
            date=today,
        )
    else:
        area_param = TrackedParam(
            parameter_id="0.2_plot_area",
            owner="0.Base",
            value=round(area_sqm, 2),
            unit="sq.m",
            epistemic_status=area_epistemic,
            control_status="Controllable",
            confidence=area_confidence,
            source=f"User Manual Entry ({area_unit})",
            date=today,
        )

    if place.geocode_status == "live":
        geo_source = "Nominatim OSM Reverse Geocode"
        geo_epistemic: EpistemicStatus = "Known"
        geo_confidence: ConfidenceLevel = "High"
    elif place.geocode_status == "fallback":
        geo_source = "Nominatim Fallback (Unavailable)"
        geo_epistemic = "Uncertain"
        geo_confidence = "Low"
    else:
        geo_source = "Pending Location Selection"
        geo_epistemic = "Uncertain"
        geo_confidence = "Low"

    place_params = [
        TrackedParam(
            parameter_id="0.3_locality",
            owner="0.Base",
            value=place.suburb_or_locality or None,
            unit=None,
            epistemic_status=geo_epistemic if place.suburb_or_locality else "Uncertain",
            control_status="External",
            confidence=geo_confidence if place.suburb_or_locality else "Low",
            source=geo_source,
            date=today,
        ),
        TrackedParam(
            parameter_id="0.4_street_or_road",
            owner="0.Base",
            value=place.road_or_street or None,
            unit=None,
            epistemic_status=geo_epistemic if place.road_or_street else "Uncertain",
            control_status="External",
            confidence=geo_confidence if place.road_or_street else "Low",
            source=geo_source,
            date=today,
        ),
        TrackedParam(
            parameter_id="0.5_city_or_town",
            owner="0.Base",
            value=place.city_or_town or None,
            unit=None,
            epistemic_status=geo_epistemic if place.city_or_town else "Uncertain",
            control_status="External",
            confidence=geo_confidence if place.city_or_town else "Low",
            source=geo_source,
            date=today,
        ),
        TrackedParam(
            parameter_id="0.6_district",
            owner="0.Base",
            value=place.district or None,
            unit=None,
            epistemic_status=geo_epistemic if place.district else "Uncertain",
            control_status="External",
            confidence=geo_confidence if place.district else "Low",
            source=geo_source,
            date=today,
        ),
        TrackedParam(
            parameter_id="0.7_state",
            owner="0.Base",
            value=place.state or None,
            unit=None,
            epistemic_status=geo_epistemic if place.state else "Uncertain",
            control_status="External",
            confidence=geo_confidence if place.state else "Low",
            source=geo_source,
            date=today,
        ),
        TrackedParam(
            parameter_id="0.8_postcode",
            owner="0.Base",
            value=place.postcode or None,
            unit=None,
            epistemic_status=geo_epistemic if place.postcode else "Uncertain",
            control_status="External",
            confidence=geo_confidence if place.postcode else "Low",
            source=geo_source,
            date=today,
        ),
    ]

    profile = BaseSiteProfile(
        site_label=st.session_state.site_label.strip(),
        latitude=lat_param,
        longitude=lon_param,
        plot_area_sqm=area_param,
        place_details=place,
        notes=st.session_state.site_notes.strip(),
    )
    return profile, [lat_param, lon_param, area_param, *place_params]


def _render_sidebar() -> tuple[str, str, str, str, str, str]:
    """Render sidebar controls and return (basemap, ors_key, gemini_key, gemini_model, tomtom_key, worldpop_key)."""
    with st.sidebar:
        st.header("Map & Coordinates")
        basemap_label = st.selectbox(
            "Basemap Layer",
            options=list(BASEMAPS.keys()),
            index=0,
            key="basemap_selector",
        )

        st.divider()
        st.subheader("Manual Coordinate Entry")
        lat_val = st.number_input(
            "Latitude",
            min_value=-90.0,
            max_value=90.0,
            value=float(st.session_state.manual_lat_input),
            format="%.6f",
            step=0.0005,
        )
        lon_val = st.number_input(
            "Longitude",
            min_value=-180.0,
            max_value=180.0,
            value=float(st.session_state.manual_lon_input),
            format="%.6f",
            step=0.0005,
        )
        if st.button("Go to Coordinates", width="stretch", type="primary"):
            coord_check = validate_coordinates(lat_val, lon_val)
            if not coord_check.is_valid:
                for err in coord_check.errors:
                    st.error(err)
            else:
                st.session_state.last_handled_click = None
                _apply_pin_update(
                    lat_val,
                    lon_val,
                    source="User Manual Coordinates",
                    zoom=SELECTED_ZOOM,
                )
                st.rerun()

        st.divider()
        with st.expander("API Keys & Model (Optional)", expanded=False):
            ors_val, ors_src = _resolve_secret("ORS_API_KEY", st.session_state.ors_key_override)
            gem_val, gem_src = _resolve_secret("GEMINI_API_KEY", st.session_state.gemini_key_override)
            tt_val, tt_src = _resolve_secret("TOMTOM_API_KEY", st.session_state.tomtom_key_override)
            wp_val, wp_src = _resolve_secret("WORLDPOP_API_KEY", st.session_state.worldpop_key_override)
            gm_val, gm_src = _resolve_secret("GEMINI_MODEL", st.session_state.gemini_model_override)
            active_model = gm_val or DEFAULT_GEMINI_MODEL

            st.markdown(f"HeiGIT ORS: {':green-badge[Loaded · ' + ors_src + ']' if ors_val else ':gray-badge[Not Set]'}")
            st.session_state.ors_key_override = st.text_input("Override ORS_API_KEY", value=st.session_state.ors_key_override, type="password")

            st.markdown(f"TomTom Traffic: {':green-badge[Loaded · ' + tt_src + ']' if tt_val else ':orange-badge[OSM Proxy]'}")
            st.session_state.tomtom_key_override = st.text_input("Override TOMTOM_API_KEY", value=st.session_state.tomtom_key_override, type="password")

            st.markdown(f"WorldPop v3: {':green-badge[Key · ' + wp_src + ']' if wp_val else ':green-badge[Public Anonymous]'}")
            st.session_state.worldpop_key_override = st.text_input("Override WORLDPOP_API_KEY", value=st.session_state.worldpop_key_override, type="password")

            st.markdown(f"Gemini Search: {':green-badge[Loaded · ' + gem_src + ']' if gem_val else ':gray-badge[Not Set]'}")
            st.session_state.gemini_key_override = st.text_input("Override GEMINI_API_KEY", value=st.session_state.gemini_key_override, type="password")

            st.session_state.gemini_model_override = st.text_input(
                f"GEMINI_MODEL (default: {DEFAULT_GEMINI_MODEL})",
                value=st.session_state.gemini_model_override,
                placeholder=active_model,
            )

            ors_key, _ = _resolve_secret("ORS_API_KEY", st.session_state.ors_key_override)
            gemini_key, _ = _resolve_secret("GEMINI_API_KEY", st.session_state.gemini_key_override)
            tomtom_key, _ = _resolve_secret("TOMTOM_API_KEY", st.session_state.tomtom_key_override)
            worldpop_key, _ = _resolve_secret("WORLDPOP_API_KEY", st.session_state.worldpop_key_override)
            gemini_model = _resolve_secret("GEMINI_MODEL", st.session_state.gemini_model_override)[0] or DEFAULT_GEMINI_MODEL

        st.divider()
        st.subheader("Section 1 Analysis")
        st.session_state.auto_fetch_site_memory = st.checkbox(
            "Auto-fetch Site Memory on new pin",
            value=bool(st.session_state.auto_fetch_site_memory),
            help="Off by default to save Gemini quota.",
        )
        run_btn = st.button("Run Section 1: Urban & Accessibility", width="stretch", type="primary")
        refresh_btn = st.button("Force Refresh Live GIS Data", width="stretch")

        if run_btn:
            _run_urban_fetch(ors_key, tomtom_key, worldpop_key, force_refresh=False)
            st.rerun()
        if refresh_btn:
            _run_urban_fetch(ors_key, tomtom_key, worldpop_key, force_refresh=True)
            st.rerun()

        st.divider()
        st.caption(
            "Step 2 of 11 · Base + Section 1 (Urban)\n\n"
            "Nominatim · HeiGIT ORS v2 · WorldPop v3 · TomTom · OSM Overpass · Gemini Search."
        )
    return basemap_label, ors_key, gemini_key, gemini_model, tomtom_key, worldpop_key


def _render_search_bar() -> None:
    """Render forward place search bar above the map."""
    with st.form("place_search_form", border=False):
        col_q, col_btn = st.columns([5, 1], vertical_alignment="bottom")
        with col_q:
            query = st.text_input(
                "Search Place in India",
                placeholder="Search any place, street, or locality in India...",
                label_visibility="collapsed",
            )
        with col_btn:
            submitted = st.form_submit_button("Search", width="stretch", type="primary")

    if submitted:
        cleaned = query.strip()
        st.session_state.last_search_query = cleaned
        st.session_state.search_performed = True
        if cleaned:
            with st.spinner("Searching Nominatim..."):
                st.session_state.search_results = cached_search_place(cleaned)
        else:
            st.session_state.search_results = []

    results: list[PlaceSearchResult] = st.session_state.search_results
    if results:
        options = [
            f"{idx + 1}. {item.display_name} ({item.lat:.5f}, {item.lon:.5f})"
            for idx, item in enumerate(results)
        ]
        col_sel, col_jump = st.columns([5, 1], vertical_alignment="bottom")
        with col_sel:
            selected_idx = st.selectbox(
                "Matching Places",
                options=range(len(options)),
                format_func=lambda i: options[i],
                label_visibility="collapsed",
                key="search_result_picker",
            )
        with col_jump:
            if st.button("Jump to Pin", width="stretch"):
                chosen = results[selected_idx]
                st.session_state.last_handled_click = None
                st.session_state.search_results = []
                st.session_state.search_performed = False
                _apply_pin_update(
                    chosen.lat,
                    chosen.lon,
                    source="Nominatim OSM Place Search",
                    zoom=SELECTED_ZOOM,
                )
                st.rerun()
    elif st.session_state.search_performed and st.session_state.last_search_query:
        st.caption(
            f"No matching places returned for **{st.session_state.last_search_query}** "
            "(try a broader locality, city, or check network connectivity)."
        )


def _render_location_card(place: PlaceDetails) -> None:
    """Display resolved place details and exact coordinates."""
    with st.container(border=True):
        header_col, badge_col = st.columns([3, 1.4], vertical_alignment="center")
        with header_col:
            st.markdown("#### Resolved Location")
        with badge_col:
            if place.geocode_status == "live":
                st.markdown(":green-badge[LIVE GEOCODE]")
            elif place.geocode_status == "fallback":
                st.markdown(":orange-badge[FALLBACK]")
            else:
                st.markdown(
                    ":gray-badge[DEFAULT PIN]" if st.session_state.is_default_pin else ":gray-badge[MANUAL]"
                )

        if st.session_state.is_default_pin:
            st.info(
                "Showing the neutral initial default pin (India center). "
                "Click the map, search a place above, or enter coordinates in the sidebar."
            )
        if place.geocode_status == "fallback" and place.error_message:
            st.warning(f"Reverse geocoding fallback: {place.error_message}")

        st.code(f"{st.session_state.lat:.6f}, {st.session_state.lon:.6f}", language=None)
        c1, c2 = st.columns(2)
        with c1:
            st.markdown(f"**Locality / Suburb:** {place.suburb_or_locality or '—'}")
            st.markdown(f"**Street / Road:** {place.road_or_street or '—'}")
            st.markdown(f"**City / Town:** {place.city_or_town or '—'}")
        with c2:
            st.markdown(f"**District:** {place.district or '—'}")
            st.markdown(f"**State:** {place.state or '—'}")
            st.markdown(f"**PIN Code:** {place.postcode or '—'}")
        st.markdown(f"**Country:** {place.country or '—'}")
        st.caption(place.display_name or "Full address will appear after selecting a site pin.")


def _render_plot_input_card() -> float | None:
    """Render core plot inputs with live unit conversions and return plot_area_sqm."""
    with st.container(border=True):
        st.markdown("#### Core Plot Requirements")
        new_label = st.text_input(
            "Site Name / Project Label",
            value=st.session_state.site_label,
            placeholder="Auto-filled from locality/city after pin selection",
        )
        if new_label != st.session_state.site_label:
            st.session_state.site_label = new_label
            st.session_state.site_label_user_edited = True

        area_col, unit_col = st.columns([3, 2])
        with area_col:
            raw_area = st.number_input(
                "Plot Area",
                min_value=0.0,
                value=st.session_state.plot_area_value,
                step=10.0,
                format="%.2f",
                placeholder="Enter plot area...",
            )
            st.session_state.plot_area_value = raw_area
        with unit_col:
            area_unit: PlotAreaUnit = st.selectbox(
                "Unit",
                options=["sq.m", "sq.ft", "sq.yd", "acres"],
                index=["sq.m", "sq.ft", "sq.yd", "acres"].index(st.session_state.plot_area_unit),
            )
            st.session_state.plot_area_unit = area_unit

        area_sqm: float | None = None
        if raw_area is not None:
            area_sqm = convert_to_sqm(raw_area, area_unit)
            if area_sqm > 0:
                m1, m2, m3 = st.columns(3)
                m1.metric("sq.m", f"{area_sqm:,.2f}", border=True)
                m2.metric("sq.yd", f"{convert_from_sqm(area_sqm, 'sq.yd'):,.2f}", border=True)
                m3.metric("acres", f"{convert_from_sqm(area_sqm, 'acres'):,.4f}", border=True)
            else:
                st.error("Plot area must be greater than 0.")
        else:
            st.caption("No plot area entered yet (left unset — zero silent defaults).")

        meta_c1, meta_c2 = st.columns(2)
        with meta_c1:
            st.session_state.plot_area_epistemic = st.selectbox(
                "Epistemic Status (Plot Area)",
                options=["Known", "Uncertain"],
                index=["Known", "Uncertain"].index(st.session_state.plot_area_epistemic),
            )
        with meta_c2:
            st.session_state.plot_area_confidence = st.selectbox(
                "Confidence (Plot Area)",
                options=["High", "Medium", "Low"],
                index=["High", "Medium", "Low"].index(st.session_state.plot_area_confidence),
            )

        st.session_state.site_notes = st.text_area(
            "Site Notes (optional)",
            value=st.session_state.site_notes,
            placeholder="Survey number, corner plot notes, site observations...",
            height=70,
        )
    return area_sqm


def _pipeline_rows_to_models(rows: list[dict[str, Any]]) -> list[PipelineProject]:
    projects: list[PipelineProject] = []
    valid_types = {"Road", "Metro", "Rail", "Flyover", "Airport/Port", "Corridor/SEZ", "Other"}
    valid_tiers = {"Sanctioned & Funded", "DPR / Alignment Notified", "Proposal / Rumor"}
    valid_row = {"Acquired", "In Progress", "Pending / Disputed", "Unknown"}
    valid_cred = {"High", "Medium", "Low"}
    for r in rows:
        name = str(r.get("project_name") or "").strip()
        if not name:
            continue
        ptype = str(r.get("project_type") or "Other")
        tier = str(r.get("status_tier") or "Proposal / Rumor")
        row_st = str(r.get("row_acquisition_status") or "Unknown")
        cred = str(r.get("execution_credibility") or "Low")
        projects.append(
            PipelineProject(
                project_name=name,
                project_type=ptype if ptype in valid_types else "Other",  # type: ignore[arg-type]
                status_tier=tier if tier in valid_tiers else "Proposal / Rumor",  # type: ignore[arg-type]
                row_acquisition_status=row_st if row_st in valid_row else "Unknown",  # type: ignore[arg-type]
                agency=str(r.get("agency") or "").strip(),
                target_opening_year=str(r.get("target_opening_year") or "").strip(),
                execution_credibility=cred if cred in valid_cred else "Low",  # type: ignore[arg-type]
                source_note=str(r.get("source_note") or "User Manual Entry").strip(),
                enters_base_case=False,
            )
        )
    return projects


def _build_overrides_from_state() -> UrbanManualOverrides:
    def _parse_rating(val: str) -> int | None:
        return int(val) if val in {"1", "2", "3", "4", "5"} else None

    past = PastTrajectory(
        historical_transitions=st.session_state.past_transitions,
        legacy_identity=st.session_state.past_legacy,
        heritage_cultural_significance=st.session_state.past_heritage,
        redevelopment_waves=st.session_state.past_redev,
        master_plan_evolution=st.session_state.past_master_plan,
        social_dna_profile=st.session_state.past_social_dna,
        community_sensitivities=st.session_state.past_sensitivities,
        seasonal_festival_rhythms=st.session_state.past_rhythms,
        epistemic_status=st.session_state.past_epistemic,
        confidence=st.session_state.past_confidence,
        source=st.session_state.past_source,
    )
    intrinsic = [line.strip() for line in st.session_state.intrinsic_assets_text.splitlines() if line.strip()]
    spillover = [line.strip() for line in st.session_state.spillover_drivers_text.splitlines() if line.strip()]

    return UrbanManualOverrides(
        density_per_sqkm=st.session_state.density_override,
        density_is_known=bool(st.session_state.density_is_known),
        peak_penalty_pct=float(st.session_state.peak_penalty_pct),
        age_bracket_profile=st.session_state.age_bracket_profile,
        household_size_avg=st.session_state.household_size_avg,
        annual_growth_rate_pct=st.session_state.annual_growth_rate_pct,
        stakeholder_context=st.session_state.stakeholder_context,
        shade_rating=_parse_rating(st.session_state.shade_rating),
        lighting_rating=_parse_rating(st.session_state.lighting_rating),
        crossing_safety=_parse_rating(st.session_state.crossing_safety),
        route_frequency=st.session_state.route_frequency,
        last_mile_feeder_availability=st.session_state.last_mile_feeder,
        choke_points_notes=st.session_state.choke_points_notes,
        freight_commuter_conflict=st.session_state.freight_conflict,
        peak_weekend_seasonal_pattern=st.session_state.peak_weekend_pattern,
        past=past,
        intrinsic_assets=intrinsic if intrinsic else None,
        regional_spillover_drivers=spillover,
        pipeline_projects=_pipeline_rows_to_models(st.session_state.pipeline_rows),
    )


def _render_section1_workspace(
    base_profile: BaseSiteProfile,
    base_params: list[TrackedParam],
    ors_key: str,
    gemini_key: str,
    gemini_model: str,
    tomtom_key: str,
    worldpop_key: str,
) -> tuple[UrbanAnalysisReport | None, list[TrackedParam]]:
    """Render the upgraded 4-subtab Section 1 Urban & Accessibility workspace."""
    st.divider()
    hdr_c1, hdr_c2, hdr_c3 = st.columns([2.6, 1.2, 1.3], vertical_alignment="center")
    with hdr_c1:
        st.subheader("Section 1 — Urban Infrastructure & Accessibility")
    with hdr_c2:
        if st.button("Analyze Current Pin", width="stretch", type="primary"):
            _run_urban_fetch(ors_key, tomtom_key, worldpop_key, force_refresh=False)
            st.rerun()
    with hdr_c3:
        if st.button("Load Site Memory", width="stretch", help="Gemini Google-Search-grounded Site Memory & Pipeline"):
            _run_site_memory_research(gemini_key, gemini_model)
            st.rerun()

    urban_ctx: UrbanContextBundle | None = st.session_state.urban_context
    cur_coord = (round(float(st.session_state.lat), 5), round(float(st.session_state.lon), 5))
    if urban_ctx is None:
        st.info(
            "Click **Analyze Current Pin** to fetch live HeiGIT ORS isochrones, WorldPop v3 demographics, "
            "TomTom live traffic (or OSM proxy), and OSM Overpass context concurrently."
        )
        return None, base_params

    # Compact API health strip
    pills = "  ".join(f"**{h.service}:** {_health_badge(h.status)} ({h.latency_ms} ms)" for h in urban_ctx.api_health)
    st.markdown(pills)

    overrides = _build_overrides_from_state()
    report = analyze_urban_section(base_profile, urban_ctx, overrides)

    tab_a, tab_b, tab_c, tab_d = st.tabs(
        [
            "1A · Catchments & WorldPop",
            "1B · Traffic & Walkability",
            "1C · Site Memory & Pipeline",
            "1D · Summary & Audit",
        ]
    )

    with tab_a:
        cz = report.accessibility.catchments
        pop = report.trajectory.population
        wp = pop.demographics
        route_badge = ":green-badge[Measured · HeiGIT ORS]" if cz.walk_5m.is_measured else ":orange-badge[Estimated · Radial Fallback]"
        wp_badge = _health_badge(wp.status)
        st.markdown(f"**Routing:** {route_badge}   **WorldPop v3:** {wp_badge}")

        k1, k2, k3, k4 = st.columns(4)
        k1.metric("5-Min Walk", f"{cz.walk_5m.area_sqkm:.2f} km²", border=True)
        k2.metric("15-Min Drive", f"{cz.drive_15m.area_sqkm:.2f} km²", border=True)
        k3.metric(
            f"Resident Pop ({'WorldPop' if wp.status in {'live', 'partial'} else 'Est.'})",
            f"{pop.resident_pop_15m.value:,}",
            border=True,
        )
        k4.metric("Est. Daytime Pop (Uncertain)", f"{pop.daytime_floating_pop_est.value:,}", border=True)

        with st.container(border=True):
            st.markdown("##### WorldPop API v3 Demographic Dynamics")
            if wp.status in {"live", "partial"}:
                d1, d2, d3, d4, d5 = st.columns(5)
                d1.metric("Density / km²", f"{wp.population_density:,.0f}" if wp.population_density is not None else "—", border=True)
                d2.metric("Median Age", f"{wp.median_age:.1f}" if wp.median_age is not None else "—", border=True)
                d3.metric("Dependency", f"{wp.dependency_ratio_total:.1f}" if wp.dependency_ratio_total is not None else "—", border=True)
                d4.metric("Sex Ratio", f"{wp.sex_ratio:.1f}" if wp.sex_ratio is not None else "—", border=True)
                d5.metric("CAGR (15–26)", f"{wp.annual_growth_rate_pct:+.2f}%" if wp.annual_growth_rate_pct is not None else "—", border=True)

                if wp.youth_share_pct is not None and wp.working_age_share_pct is not None and wp.senior_share_pct is not None:
                    st.caption(
                        f"**Age Structure ({wp.data_year}):** Youth `<15`: **{wp.youth_share_pct:.1f}%** · "
                        f"Working `15–64`: **{wp.working_age_share_pct:.1f}%** · "
                        f"Senior `65+`: **{wp.senior_share_pct:.1f}%** · Source: {wp.data_source}"
                    )

                if wp.trend_points:
                    trend_df = pd.DataFrame(
                        [{"Year": str(pt.year), "Total Population": pt.total_population} for pt in wp.trend_points]
                    ).set_index("Year")
                    st.line_chart(trend_df, height=220)
            else:
                st.warning(f"WorldPop v3 fallback active ({wp.error_message or 'unavailable'}). Using city-tier density preset.")

        with st.container(border=True):
            st.markdown("##### Population Overrides & Congestion Assumptions")
            pc1, pc2, pc3 = st.columns(3)
            with pc1:
                preset_hint = wp.population_density if wp.population_density is not None else urban_ctx.suggested_density_per_sqkm
                st.session_state.density_override = st.number_input(
                    f"Override Density (persons/km²) · Live/Preset: {preset_hint:,.0f}",
                    min_value=0.0,
                    value=st.session_state.density_override,
                    step=500.0,
                    placeholder=f"{preset_hint:,.0f}",
                )
                st.session_state.density_is_known = st.checkbox(
                    "Mark override as Known (Census/Ward)",
                    value=bool(st.session_state.density_is_known),
                )
            with pc2:
                st.session_state.peak_penalty_pct = st.number_input(
                    "Peak vs Off-Peak Penalty (%)",
                    min_value=0.0,
                    max_value=80.0,
                    value=float(st.session_state.peak_penalty_pct),
                    step=5.0,
                )
                st.session_state.age_bracket_profile = st.text_input(
                    "Age Bracket Profile (override)",
                    value=st.session_state.age_bracket_profile,
                    placeholder="Auto-filled from WorldPop v3 if blank",
                )
            with pc3:
                st.session_state.household_size_avg = st.number_input(
                    "Avg Household Size (optional)",
                    min_value=1.0,
                    max_value=12.0,
                    value=st.session_state.household_size_avg,
                    step=0.1,
                    placeholder="Unset",
                )
                st.session_state.annual_growth_rate_pct = st.number_input(
                    "Annual Pop Growth (%/yr override)",
                    min_value=-5.0,
                    max_value=20.0,
                    value=st.session_state.annual_growth_rate_pct,
                    step=0.1,
                    placeholder="Auto from WorldPop",
                )

        with st.container(border=True):
            st.markdown("##### Nearby Built Stock & Anchors (OSM Overpass)")
            stock_list = report.trajectory.stock_and_anchors.as_list()
            chart_df = pd.DataFrame(
                [
                    {
                        "Category": item.label,
                        "<= 500 m Walk": item.within_500m,
                        "<= 2.5 km Catchment": item.within_2500m,
                    }
                    for item in stock_list
                ]
            ).set_index("Category")
            st.bar_chart(chart_df, horizontal=True, height=340)
            st.dataframe(
                [
                    {"Category": item.label, "<= 500 m Walk": item.within_500m, "<= 2.5 km Catchment": item.within_2500m}
                    for item in stock_list
                ],
                width="stretch",
                hide_index=True,
            )

    with tab_b:
        acc = report.accessibility
        lt = acc.traffic.live_traffic
        with st.container(border=True):
            th1, th2 = st.columns([3, 2], vertical_alignment="center")
            with th1:
                st.markdown("##### Live Traffic & Congestion (TomTom)")
            with th2:
                if lt.status == "live":
                    c_badge = (
                        ":green-badge[Free Flow]"
                        if lt.congestion_label == "Free Flow"
                        else (
                            ":orange-badge[Moderate Congestion]"
                            if lt.congestion_label == "Moderate Congestion"
                            else ":red-badge[Heavy Congestion]"
                        )
                    )
                    st.markdown(c_badge)
                else:
                    st.markdown(":orange-badge[OSM Proxy · Add TomTom Key]")

            if lt.status == "live":
                lm1, lm2, lm3, lm4 = st.columns(4)
                lm1.metric("Current Speed", f"{lt.current_speed_kmh:.0f} km/h" if lt.current_speed_kmh is not None else "—", border=True)
                lm2.metric("Free-Flow Speed", f"{lt.free_flow_speed_kmh:.0f} km/h" if lt.free_flow_speed_kmh is not None else "—", border=True)
                lm3.metric(
                    "Congestion Ratio",
                    f"{lt.congestion_ratio * 100:.0f}%" if lt.congestion_ratio is not None else "—",
                    border=True,
                )
                lm4.metric("Road Closure", "YES" if lt.road_closure else "No", border=True)
                st.caption("Toggle **Live Traffic Flow (TomTom)** in the map's LayerControl (top-right of map) for live road speeds.")
            else:
                st.caption(
                    f"Showing OSM proxy indicators (`{acc.traffic.traffic_signals_1km}` signals in 1 km, "
                    f"`{acc.traffic.railway_level_crossings_2km}` level crossings in 2 km, "
                    f"`{acc.road_hierarchy_counts.trunk + acc.road_hierarchy_counts.primary}` trunk/primary ways). "
                    "Add a free `TOMTOM_API_KEY` in `.streamlit/secrets.toml` or the sidebar for live speeds & traffic tile overlays."
                )

        with st.container(border=True):
            st.markdown("##### Macro Road Hierarchy (1 km OSM Scan)")
            st.caption(
                f"Nearest Mapped Road: **{acc.nearest_mapped_road_name or 'N/A'}** "
                f"(`{acc.nearest_mapped_road_class or 'N/A'}`) — "
                "*Macro Network only (1.2); verify legal abutting paved carriageway in Section 3.3.*"
            )
            rh = acc.road_hierarchy_counts
            r1, r2, r3, r4, r5 = st.columns(5)
            r1.metric("Trunk / Hwy", rh.trunk, border=True)
            r2.metric("Primary", rh.primary, border=True)
            r3.metric("Secondary", rh.secondary, border=True)
            r4.metric("Tertiary", rh.tertiary, border=True)
            r5.metric("Residential", rh.residential, border=True)

        c_hub, c_tr = st.columns(2)
        with c_hub:
            with st.container(border=True):
                st.markdown("##### Multimodal Hub Distances")
                st.dataframe(
                    [
                        {
                            "Hub": h.hub_type,
                            "Name": h.name,
                            "Distance (km)": f"{h.distance_km:.2f}" if h.distance_km is not None else "—",
                            "Source": h.source,
                        }
                        for h in acc.multimodal_hubs
                    ],
                    width="stretch",
                    hide_index=True,
                )
        with c_tr:
            with st.container(border=True):
                st.markdown("##### Transit & Signal Friction")
                tr = acc.transit
                tf = acc.traffic
                t1, t2, t3 = st.columns(3)
                t1.metric("Stops <= 800 m", tr.transit_stops_800m, border=True)
                t2.metric("Signals (1 km)", tf.traffic_signals_1km, border=True)
                t3.metric("Level Xings (2 km)", tf.railway_level_crossings_2km, border=True)
                st.session_state.route_frequency = st.text_input("Transit Route Frequency (field note)", value=st.session_state.route_frequency)
                st.session_state.last_mile_feeder = st.text_input("Last-Mile Feeder Availability", value=st.session_state.last_mile_feeder)

        with st.container(border=True):
            st.markdown("##### Detected Physical Barriers & Severances (<= 1 km)")
            if acc.walkability.barrier_severances:
                st.dataframe(
                    [
                        {
                            "Barrier Type": b.barrier_type,
                            "Name": b.name,
                            "Distance (m)": f"{b.distance_m:.0f}",
                            "Severity": b.severity,
                        }
                        for b in acc.walkability.barrier_severances
                    ],
                    width="stretch",
                    hide_index=True,
                )
            else:
                st.caption("No major highways, railway tracks, or drains mapped within 1 km on OSM.")

        with st.container(border=True):
            st.markdown("##### Micro-Catchment Field Audit (Unaudited by Default)")
            a1, a2, a3 = st.columns(3)
            with a1:
                st.session_state.shade_rating = st.selectbox("Shade Rating (1–5)", options=AUDIT_RATING_OPTIONS, index=AUDIT_RATING_OPTIONS.index(st.session_state.shade_rating))
            with a2:
                st.session_state.lighting_rating = st.selectbox("Lighting Rating (1–5)", options=AUDIT_RATING_OPTIONS, index=AUDIT_RATING_OPTIONS.index(st.session_state.lighting_rating))
            with a3:
                st.session_state.crossing_safety = st.selectbox("Crossing Safety (1–5)", options=AUDIT_RATING_OPTIONS, index=AUDIT_RATING_OPTIONS.index(st.session_state.crossing_safety))
            fc1, fc2 = st.columns(2)
            with fc1:
                st.session_state.freight_conflict = st.selectbox("Freight / Commuter Conflict", options=["Unknown", "Low", "Moderate", "High"], index=["Unknown", "Low", "Moderate", "High"].index(st.session_state.freight_conflict))
                st.session_state.choke_points_notes = st.text_input("Choke Points / Bottlenecks", value=st.session_state.choke_points_notes, placeholder="Signal queues, narrow bottlenecks, school-hour jams...")
            with fc2:
                st.session_state.peak_weekend_pattern = st.text_input("Peak / Weekend / Seasonal Pattern", value=st.session_state.peak_weekend_pattern, placeholder="Weekday office peak, weekend beach/mall surge...")

    with tab_c:
        research_obj: UrbanResearchResult | None = st.session_state.urban_research
        st.caption(
            f"Cascade: **Site / Street → Locality → City → District / Regional** · Model: `{gemini_model}` "
            "(fallback `gemini-3.5-flash-lite` + Wikipedia). All AI/wiki items are tagged **Uncertain** until verified."
        )
        if research_obj is not None:
            level = research_obj.specificity_level
            lvl_color = (
                "green"
                if level == "Site / Street"
                else ("blue" if level == "Locality" else ("orange" if level == "City" else "gray"))
            )
            mode_txt = research_obj.grounding_mode or "Site Memory"
            if research_obj.status in {"live", "partial"}:
                st.markdown(
                    f"**Specificity Level:** :{lvl_color}-badge[{level}]   "
                    f"**Source Mode:** :gray-badge[{mode_txt}]"
                )
                if research_obj.specificity_note:
                    st.caption(research_obj.specificity_note)
                if research_obj.status == "live":
                    st.success(research_obj.summary or "Site Memory & Significance populated (tagged Uncertain for verification).")
                else:
                    st.info(research_obj.summary or "Public fallback summary populated (tagged Uncertain for verification).")
            elif research_obj.error_message:
                st.warning(research_obj.error_message)
            if research_obj.citations:
                with st.expander(f"Grounding Citations ({len(research_obj.citations)})", expanded=False):
                    for c in research_obj.citations:
                        st.markdown(f"- [{c.title}]({c.url})")

        with st.container(border=True):
            st.markdown(
                f"##### Memory & Significance of Place — Historical & Cultural "
                f":{'green' if st.session_state.past_epistemic == 'Known' else 'orange'}-badge[{st.session_state.past_epistemic}]"
            )
            st.session_state.past_transitions = st.text_area("Historical Transitions & Evolution", value=st.session_state.past_transitions, height=110)
            p1, p2 = st.columns(2)
            with p1:
                st.session_state.past_legacy = st.text_area("Legacy Trade / Civic / Industrial Identity", value=st.session_state.past_legacy, height=95)
                st.session_state.past_redev = st.text_area("Redevelopment Waves", value=st.session_state.past_redev, height=95)
            with p2:
                st.session_state.past_heritage = st.text_area("Heritage & Cultural Significance", value=st.session_state.past_heritage, height=95)
                st.session_state.past_master_plan = st.text_area("Master Plan Evolution", value=st.session_state.past_master_plan, height=95)

        with st.container(border=True):
            st.markdown("##### Social & Stakeholder DNA · Seasonal Rhythms")
            sd1, sd2 = st.columns(2)
            with sd1:
                st.session_state.past_social_dna = st.text_area("Social DNA (typical resident / user profile)", value=st.session_state.past_social_dna, height=95)
                st.session_state.stakeholder_context = st.text_area("Stakeholder Context (occupants, RWAs, adjacent communities)", value=st.session_state.stakeholder_context, height=95)
            with sd2:
                st.session_state.past_sensitivities = st.text_area("Community / Heritage / Ecological Sensitivities", value=st.session_state.past_sensitivities, height=95)
                st.session_state.past_rhythms = st.text_area("Seasonal / Festival / Tourism Rhythms", value=st.session_state.past_rhythms, height=95)

        sp1, sp2 = st.columns(2)
        with sp1:
            with st.container(border=True):
                st.markdown("##### Self-Potential (Intrinsic Assets, 1 per line)")
                new_intrinsic = st.text_area(
                    "Intrinsic Assets",
                    value=st.session_state.intrinsic_assets_text,
                    label_visibility="collapsed",
                    placeholder="Coastline, hills, waterfront, heritage precinct...",
                    height=90,
                )
                if new_intrinsic != st.session_state.intrinsic_assets_text:
                    st.session_state.intrinsic_assets_text = new_intrinsic
                    st.session_state.intrinsic_user_edited = True
        with sp2:
            with st.container(border=True):
                st.markdown("##### Context Potential (Regional Drivers, 1 per line)")
                st.session_state.spillover_drivers_text = st.text_area(
                    "Regional Spillover Drivers",
                    value=st.session_state.spillover_drivers_text,
                    label_visibility="collapsed",
                    placeholder="Airport zone, IT corridor, tourism belt, port/industrial...",
                    height=90,
                )

        with st.container(border=True):
            bc, sc = len(report.base_case_projects), len(report.speculative_projects)
            st.markdown(
                f"##### Infrastructure Pipeline & Political Schemes "
                f":green-badge[{bc} Base Case · Sanctioned & Funded] "
                f":orange-badge[{sc} Speculative · DPR/Proposal/Rumor]"
            )
            st.caption("Strict Base-Case Rule: ONLY **Sanctioned & Funded** projects enter committed assumptions.")
            default_df = pd.DataFrame(
                st.session_state.pipeline_rows if st.session_state.pipeline_rows else [],
                columns=[
                    "project_name",
                    "project_type",
                    "status_tier",
                    "row_acquisition_status",
                    "agency",
                    "target_opening_year",
                    "execution_credibility",
                    "source_note",
                ],
            )
            edited_df = st.data_editor(
                default_df,
                num_rows="dynamic",
                width="stretch",
                hide_index=True,
                column_config={
                    "project_name": st.column_config.TextColumn("Project Name", required=True),
                    "project_type": st.column_config.SelectboxColumn("Type", options=["Road", "Metro", "Rail", "Flyover", "Airport/Port", "Corridor/SEZ", "Other"], default="Road"),
                    "status_tier": st.column_config.SelectboxColumn("Status Tier", options=["Sanctioned & Funded", "DPR / Alignment Notified", "Proposal / Rumor"], default="Proposal / Rumor"),
                    "row_acquisition_status": st.column_config.SelectboxColumn("RoW Acquisition", options=["Acquired", "In Progress", "Pending / Disputed", "Unknown"], default="Unknown"),
                    "agency": st.column_config.TextColumn("Agency"),
                    "target_opening_year": st.column_config.TextColumn("Target Year"),
                    "execution_credibility": st.column_config.SelectboxColumn("Credibility", options=["High", "Medium", "Low"], default="Low"),
                    "source_note": st.column_config.TextColumn("Source Note"),
                },
                key="pipeline_editor",
            )
            st.session_state.pipeline_rows = edited_df.fillna("").to_dict(orient="records")

    with tab_d:
        s1, s2, s3, s4 = st.columns(4)
        conn_val = report.accessibility.network_connectivity_index.value
        s1.metric("Connectivity Index", f"{conn_val}/100" if conn_val is not None else "N/A", border=True)
        s2.metric("Permeability", report.accessibility.walkability.block_permeability_level, border=True)
        s3.metric("Base-Case Projects", len(report.base_case_projects), border=True)
        s4.metric("Speculative Projects", len(report.speculative_projects), border=True)

        with st.container(border=True):
            st.markdown("##### Section 1 Intra-Pillar Friction Flags (Preview of 5.1)")
            if report.friction_flags:
                for flag in report.friction_flags:
                    badge = (
                        ":red-badge[HIGH]"
                        if flag.severity == "High"
                        else (":orange-badge[MEDIUM]" if flag.severity == "Medium" else ":gray-badge[LOW]")
                    )
                    st.markdown(f"- {badge} **{flag.title}** (`{flag.code}`): {flag.detail}")
            else:
                st.success("No intra-pillar Section 1 friction flags triggered.")

        for note in report.summary_notes:
            st.caption(note)

    return report, [*base_params, *report.tracked_params]


def _opt_param(
    parameter_id: str,
    value: float | None,
    unit: str | None,
    source: str,
    epistemic: EpistemicStatus = "Known",
    confidence: ConfidenceLevel = "Medium",
    control: str = "External",
) -> TrackedParam | None:
    if value is None:
        return None
    return TrackedParam(
        parameter_id=parameter_id,
        owner="2.Market",
        value=value,
        unit=unit,
        epistemic_status=epistemic,
        control_status=control,  # type: ignore[arg-type]
        confidence=confidence,
        source=source,
        date=today_iso(),
    )


def _render_section2_workspace(
    base_profile: BaseSiteProfile,
    urban_report: UrbanAnalysisReport | None,
    gemini_key: str,
    gemini_model: str,
) -> MarketAnalysisReport:
    """Render Section 2 — Market & Economy (Strictly Evidence-Only, 4 sub-tabs)."""
    st.divider()
    st.subheader("Section 2 — Market & Economy (Evidence-Only)")
    st.caption(
        "Zero guesses · Skip-If-Empty rule · Official NBC 2016 occupancy groups only. "
        "Any blank input skips its calculation cleanly and appears in Data Gaps."
    )

    macro = cached_fetch_india_macro()
    cpwd_ref = _load_json_ref("cpwd_par_2025.json")
    portals = _load_json_ref("official_portals.json")
    state_name = base_profile.place_details.state.strip()

    tab_2a, tab_2b, tab_2c, tab_2d = st.tabs(
        [
            "2A · Macro & Portals",
            "2B · Enter Your Evidence",
            "2C · Conditional Results",
            "2D · Data Gaps & Audit",
        ]
    )

    with tab_2a:
        m_gdp, m_cpi = macro.gdp_growth, macro.cpi_inflation
        mc1, mc2 = st.columns(2)
        with mc1:
            with st.container(border=True):
                h1, h2 = st.columns([3, 1])
                h1.markdown("##### India GDP Growth (World Bank v2)")
                h2.markdown(":green-badge[LIVE]" if m_gdp.status == "live" else ":orange-badge[OFFLINE]")
                if m_gdp.value is not None:
                    st.metric(f"Annual % ({m_gdp.data_year})", f"{m_gdp.value:.2f}%", border=True)
                else:
                    st.caption("Unavailable — left blank (zero fake macro numbers).")
        with mc2:
            with st.container(border=True):
                h1, h2 = st.columns([3, 1])
                h1.markdown("##### India CPI Inflation (World Bank v2)")
                h2.markdown(":green-badge[LIVE]" if m_cpi.status == "live" else ":orange-badge[OFFLINE]")
                if m_cpi.value is not None:
                    st.metric(f"Annual % ({m_cpi.data_year})", f"{m_cpi.value:.2f}%", border=True)
                else:
                    st.caption("Unavailable — left blank (zero fake macro numbers).")

        with st.container(border=True):
            st.markdown(f"##### Official Verification Portals ({state_name or 'India'})")
            nat_links = portals.get("national", [])
            state_links = portals.get("states", {}).get(state_name, [])
            if not state_links and state_name:
                for st_key, links in portals.get("states", {}).items():
                    if st_key.lower() in state_name.lower() or state_name.lower() in st_key.lower():
                        state_links = links
                        break
            for item in [*state_links, *nat_links]:
                st.markdown(f"- :gray-badge[{item['category']}] [{item['name']}]({item['url']})")
            if not state_links:
                st.caption("Select a site pin in Andhra Pradesh, Telangana, Karnataka, Maharashtra, Tamil Nadu, West Bengal, Delhi, or UP to see state-specific IGRS & RERA links.")

        with st.container(border=True):
            rc1, rc2 = st.columns([2.2, 2.8], vertical_alignment="center")
            with rc1:
                if st.button("Search Local Market Evidence (Read-Only)", width="stretch"):
                    place = base_profile.place_details
                    with st.spinner("Searching public market pointers (read-only)..."):
                        st.session_state.market_research_res = cached_market_research(
                            place.suburb_or_locality,
                            place.city_or_town,
                            place.state,
                            gemini_key,
                            gemini_model,
                        )
                    st.rerun()
            with rc2:
                st.caption("Strictly **read-only** cited notes — NEVER auto-writes into calculator inputs.")

            mres: MarketResearchResult | None = st.session_state.market_research_res
            if mres is not None:
                if mres.status in {"live", "partial"}:
                    st.info(mres.summary_notes)
                elif mres.error_message:
                    st.warning(mres.error_message)
                if mres.citations:
                    with st.expander(f"Market Evidence Citations ({len(mres.citations)})", expanded=False):
                        for cit in mres.citations:
                            st.markdown(f"- [{cit.title}]({cit.url})")

        with st.container(border=True):
            st.markdown("##### Extrinsic Rates, Supply & Absorption (Blank by Default)")
            if urban_report is not None:
                st_items = urban_report.trajectory.stock_and_anchors
                st.caption(
                    f"Read-only Step 2 OSM context (2.5 km): `{st_items.housing_apartments.within_2500m}` apartments · "
                    f"`{st_items.shops_retail.within_2500m}` shops · `{st_items.offices_it_parks.within_2500m}` offices · "
                    f"`{st_items.hotels.within_2500m}` hotels. (*OSM stock ≠ RERA supply or absorption.*)"
                )
            ec1, ec2, ec3 = st.columns(3)
            with ec1:
                st.session_state.mkt_rbi_repo_rate = st.number_input("RBI Repo Rate (%, optional)", min_value=0.0, max_value=25.0, value=st.session_state.mkt_rbi_repo_rate, step=0.25, placeholder="Unset")
                st.session_state.mkt_debt_interest_rate = st.number_input("Debt Interest Rate (%, optional)", min_value=0.0, max_value=30.0, value=st.session_state.mkt_debt_interest_rate, step=0.25, placeholder="Unset")
            with ec2:
                st.session_state.mkt_rera_supply = st.number_input("RERA Pipeline Supply (units/sq.m)", min_value=0.0, value=st.session_state.mkt_rera_supply, step=10.0, placeholder="Unset")
                st.session_state.mkt_vacancy_pct = st.number_input("Local Vacancy Rate (%)", min_value=0.0, max_value=100.0, value=st.session_state.mkt_vacancy_pct, step=0.5, placeholder="Unset")
            with ec3:
                st.session_state.mkt_absorption = st.number_input("Quarterly Absorption Velocity", min_value=0.0, value=st.session_state.mkt_absorption, step=1.0, placeholder="Unset")
                st.session_state.mkt_nhb_note = st.text_input("NHB RESIDEX Note", value=st.session_state.mkt_nhb_note, placeholder="Optional index observation")
            st.session_state.mkt_diff_gap_note = st.text_area("Differentiation Gap & Missing Classes Note", value=st.session_state.mkt_diff_gap_note, height=60, placeholder="Why are specific asset classes absent or undersupplied?")

    with tab_2b:
        with st.container(border=True):
            st.markdown("##### Land Pricing Evidence (Leave Blank If Unverified)")
            lc1, lc2, lc3 = st.columns(3)
            with lc1:
                st.session_state.mkt_asking_cr = st.number_input("Seller Asking Price (₹ Cr)", min_value=0.0, value=st.session_state.mkt_asking_cr, step=0.5, placeholder="Unset")
            with lc2:
                st.session_state.mkt_circle_rate = st.number_input("Guideline / Circle Rate (₹/m²)", min_value=0.0, value=st.session_state.mkt_circle_rate, step=500.0, placeholder="Unset")
            with lc3:
                st.session_state.mkt_registered_comp = st.number_input("Registered Comp Rate (₹/m²)", min_value=0.0, value=st.session_state.mkt_registered_comp, step=500.0, placeholder="Unset")
            st.session_state.mkt_land_source_note = st.text_input("Land Pricing Source & Date", value=st.session_state.mkt_land_source_note, placeholder="e.g., IGRS deed ref / broker quote + date")

        with st.container(border=True):
            pa1, pa2 = st.columns([3, 2], vertical_alignment="center")
            pa1.markdown("##### Provisional Area & Client Hurdle")
            pa2.markdown(":orange-badge[Provisional — Locked in Step 5]")
            pc1, pc2, pc3 = st.columns(3)
            with pc1:
                st.session_state.mkt_provisional_far = st.number_input("Provisional FAR / FSI", min_value=0.0, max_value=20.0, value=st.session_state.mkt_provisional_far, step=0.1, placeholder="Unset")
                st.session_state.mkt_provisional_gfa = st.number_input("OR Provisional GFA (sq.m)", min_value=0.0, value=st.session_state.mkt_provisional_gfa, step=100.0, placeholder="Unset")
            with pc2:
                st.session_state.mkt_target_profit_pct = st.number_input("Target Developer Profit (%)", min_value=0.0, max_value=100.0, value=st.session_state.mkt_target_profit_pct, step=1.0, placeholder="Unset")
                st.session_state.mkt_hurdle_irr_pct = st.number_input("Client Hurdle IRR / Discount (%)", min_value=0.0, max_value=60.0, value=st.session_state.mkt_hurdle_irr_pct, step=0.5, placeholder="Unset")
            with pc3:
                st.session_state.mkt_debt_ltv_pct = st.number_input("Debt LTV (%, optional)", min_value=0.0, max_value=90.0, value=st.session_state.mkt_debt_ltv_pct, step=5.0, placeholder="Unset")

        with st.container(border=True):
            st.markdown("##### NBC 2016 (Part 4) Asset-Class Evidence Builder")
            selected_groups: list[NbcOccupancyGroup] = st.multiselect(
                "Select ONLY the occupancy group(s) you have evidence for",
                options=list(NBC_GROUP_LABELS.keys()),
                default=st.session_state.mkt_selected_nbc,
                format_func=lambda k: NBC_GROUP_LABELS[k],
            )
            st.session_state.mkt_selected_nbc = selected_groups

            cpwd_map = cpwd_ref.get("recommended_opt_in_by_nbc_group", {})
            for grp in selected_groups:
                store: dict[str, Any] = st.session_state.mkt_asset_inputs.setdefault(
                    grp,
                    {
                        "revenue_model": DEFAULT_REVENUE_MODEL_BY_GROUP[grp],
                        "sale_price": None,
                        "headline_rent": None,
                        "rent_free_mo": None,
                        "fitout_pct": None,
                        "occupancy_pct": None,
                        "opex_pct": None,
                        "cap_rate_pct": None,
                        "hotel_adr": None,
                        "hotel_keys": None,
                        "hard_cost": None,
                        "hard_cost_source": "User Manual Entry",
                        "hard_cost_epistemic": "Known",
                        "hard_cost_conf": "Medium",
                        "soft_cost_pct": None,
                        "demo_cr": None,
                        "cycle_months": None,
                        "source_note": "",
                    },
                )
                with st.expander(NBC_GROUP_LABELS[grp], expanded=True):
                    top_l, top_r = st.columns([2.2, 2.2], vertical_alignment="bottom")
                    with top_l:
                        rev_opts = ["for_sale", "leased_area", "hospitality_keys", "institutional_capacity"]
                        store["revenue_model"] = st.selectbox(
                            "Revenue Model",
                            options=rev_opts,
                            index=rev_opts.index(store["revenue_model"]),
                            key=f"rev_model_{grp}",
                        )
                    with top_r:
                        cpwd_item = cpwd_map.get(grp, {})
                        cpwd_rate = cpwd_item.get("rate_inr_sqm")
                        if cpwd_rate and st.button(
                            f"Load CPWD PAR 2025 Civil Rate Reference (₹{cpwd_rate:,.0f}/m²)",
                            key=f"cpwd_btn_{grp}",
                            width="stretch",
                        ):
                            store["hard_cost"] = float(cpwd_rate)
                            store["hard_cost_source"] = "CPWD PAR 2025 Reference (Opt-In)"
                            store["hard_cost_epistemic"] = "Uncertain"
                            store["hard_cost_conf"] = "Medium"
                            st.rerun()

                    gc1, gc2, gc3 = st.columns(3)
                    with gc1:
                        if store["revenue_model"] in {"for_sale", "institutional_capacity"}:
                            store["sale_price"] = st.number_input("Sale Price (₹/m²)", min_value=0.0, value=store["sale_price"], step=1000.0, placeholder="Unset", key=f"sale_{grp}")
                        if store["revenue_model"] in {"leased_area", "institutional_capacity"}:
                            store["headline_rent"] = st.number_input("Headline Rent (₹/m²/mo)", min_value=0.0, value=store["headline_rent"], step=50.0, placeholder="Unset", key=f"rent_{grp}")
                            store["rent_free_mo"] = st.number_input("Rent-Free Months (36m lease)", min_value=0.0, max_value=36.0, value=store["rent_free_mo"], step=1.0, placeholder="Unset", key=f"rf_{grp}")
                            store["fitout_pct"] = st.number_input("Fitout / Brokerage (%)", min_value=0.0, max_value=50.0, value=store["fitout_pct"], step=1.0, placeholder="Unset", key=f"fo_{grp}")
                        if store["revenue_model"] == "hospitality_keys":
                            store["hotel_adr"] = st.number_input("Hotel ADR (₹/night)", min_value=0.0, value=store["hotel_adr"], step=250.0, placeholder="Unset", key=f"adr_{grp}")
                            store["hotel_keys"] = st.number_input("Hotel Keys Count", min_value=0.0, value=store["hotel_keys"], step=5.0, placeholder="Unset", key=f"keys_{grp}")
                    with gc2:
                        if store["revenue_model"] != "for_sale":
                            store["occupancy_pct"] = st.number_input("Stabilized Occupancy (%)", min_value=0.0, max_value=100.0, value=store["occupancy_pct"], step=1.0, placeholder="Unset", key=f"occ_{grp}")
                            store["opex_pct"] = st.number_input("OpEx Ratio (%)", min_value=0.0, max_value=100.0, value=store["opex_pct"], step=1.0, placeholder="Unset", key=f"opex_{grp}")
                            store["cap_rate_pct"] = st.number_input("Exit Cap Rate (%)", min_value=0.0, max_value=30.0, value=store["cap_rate_pct"], step=0.25, placeholder="Unset", key=f"cap_{grp}")
                    with gc3:
                        store["hard_cost"] = st.number_input(
                            f"Hard Cost (₹/m²) · {store['hard_cost_epistemic']}",
                            min_value=0.0,
                            value=store["hard_cost"],
                            step=500.0,
                            placeholder="Unset",
                            key=f"hc_{grp}",
                        )
                        store["soft_cost_pct"] = st.number_input("Soft Cost (%)", min_value=0.0, max_value=60.0, value=store["soft_cost_pct"], step=1.0, placeholder="Unset", key=f"sc_{grp}")
                        store["demo_cr"] = st.number_input("Demolition / Relocation (₹ Cr)", min_value=0.0, value=store["demo_cr"], step=0.1, placeholder="Unset", key=f"demo_{grp}")
                        store["cycle_months"] = st.number_input("Total Cycle (months)", min_value=0.0, value=store["cycle_months"], step=3.0, placeholder="Unset", key=f"cyc_{grp}")
                    store["source_note"] = st.text_input("Evidence Source / Comp Note", value=store["source_note"], key=f"src_{grp}", placeholder="Broker comp, tender doc, RERA filing...")

    # Assemble Section 2 inputs & run pure-Python conditional engine
    land_src = st.session_state.mkt_land_source_note.strip() or "User Manual Entry"
    extrinsic = ExtrinsicMarketInput(
        gdp_growth_pct=macro.gdp_growth.param,
        cpi_inflation_pct=macro.cpi_inflation.param,
        rbi_repo_rate_pct=_opt_param("2.1_rbi_repo_rate_pct", st.session_state.mkt_rbi_repo_rate, "%", "User Manual Entry"),
        debt_interest_rate_pct=_opt_param("2.1_debt_interest_rate_pct", st.session_state.mkt_debt_interest_rate, "%", "User Manual Entry", control="Controllable"),
        nhb_residex_note=st.session_state.mkt_nhb_note.strip(),
        employment_drivers_note=st.session_state.mkt_employment_note.strip(),
        tourism_seasonality_note=st.session_state.mkt_tourism_note.strip(),
        rera_pipeline_supply=_opt_param("2.1_rera_pipeline_supply", st.session_state.mkt_rera_supply, "units/sq.m", "User Manual Entry"),
        vacancy_rate_pct=_opt_param("2.1_vacancy_rate_pct", st.session_state.mkt_vacancy_pct, "%", "User Manual Entry"),
        quarterly_absorption_velocity=_opt_param("2.1_quarterly_absorption", st.session_state.mkt_absorption, "units/qtr", "User Manual Entry"),
        differentiation_gap_note=st.session_state.mkt_diff_gap_note.strip(),
        why_missing_classes_absent_note=st.session_state.mkt_missing_classes_note.strip(),
    )
    intrinsic = IntrinsicMarketInput(
        seller_asking_price_cr=_opt_param("2.2_seller_asking_price_cr", st.session_state.mkt_asking_cr, "₹ Cr", land_src, control="External"),
        guideline_circle_rate_inr_sqm=_opt_param("2.2_circle_rate_inr_sqm", st.session_state.mkt_circle_rate, "₹/m²", land_src, control="External"),
        registered_comp_inr_sqm=_opt_param("2.2_registered_comp_inr_sqm", st.session_state.mkt_registered_comp, "₹/m²", land_src, control="External"),
        land_pricing_source_note=land_src,
        provisional_far=_opt_param("2.2_provisional_far", st.session_state.mkt_provisional_far, "ratio", "Provisional — Locked in Step 5", epistemic="Uncertain", confidence="Low", control="External"),
        provisional_gfa_sqm=_opt_param("2.2_provisional_gfa_sqm", st.session_state.mkt_provisional_gfa, "sq.m", "Provisional — Locked in Step 5", epistemic="Uncertain", confidence="Low", control="External"),
        target_profit_pct=_opt_param("2.2_target_profit_pct", st.session_state.mkt_target_profit_pct, "%", "User Client Hurdle", control="Controllable"),
        client_hurdle_irr_pct=_opt_param("2.2_client_hurdle_irr_pct", st.session_state.mkt_hurdle_irr_pct, "%", "User Client Hurdle", control="Controllable"),
        debt_ltv_pct=_opt_param("2.2_debt_ltv_pct", st.session_state.mkt_debt_ltv_pct, "%", "User Capital Structure", control="Controllable"),
    )

    asset_models: list[AssetClassEvidence] = []
    for grp in st.session_state.mkt_selected_nbc:
        s = st.session_state.mkt_asset_inputs.get(grp, {})
        if not s:
            continue
        asrc = s.get("source_note", "").strip() or "User Manual Entry"
        asset_models.append(
            AssetClassEvidence(
                nbc_group_id=grp,
                revenue_model=s["revenue_model"],
                sale_price_inr_sqm=_opt_param(f"2.2_{grp}_sale_price", s.get("sale_price"), "₹/m²", asrc),
                headline_rent_inr_sqm_mo=_opt_param(f"2.2_{grp}_headline_rent", s.get("headline_rent"), "₹/m²/mo", asrc),
                rent_free_months=_opt_param(f"2.2_{grp}_rent_free_mo", s.get("rent_free_mo"), "months", asrc, control="Controllable"),
                fitout_brokerage_pct=_opt_param(f"2.2_{grp}_fitout_pct", s.get("fitout_pct"), "%", asrc, control="Controllable"),
                stabilized_occupancy_pct=_opt_param(f"2.2_{grp}_occupancy_pct", s.get("occupancy_pct"), "%", asrc),
                opex_ratio_pct=_opt_param(f"2.2_{grp}_opex_pct", s.get("opex_pct"), "%", asrc, control="Controllable"),
                exit_cap_rate_pct=_opt_param(f"2.2_{grp}_cap_rate_pct", s.get("cap_rate_pct"), "%", asrc),
                hotel_adr_inr=_opt_param(f"2.2_{grp}_hotel_adr", s.get("hotel_adr"), "₹/night", asrc),
                hotel_keys_count=_opt_param(f"2.2_{grp}_hotel_keys", s.get("hotel_keys"), "keys", asrc, control="Controllable"),
                hard_cost_inr_sqm=_opt_param(
                    f"2.2_{grp}_hard_cost",
                    s.get("hard_cost"),
                    "₹/m²",
                    s.get("hard_cost_source", asrc),
                    epistemic=s.get("hard_cost_epistemic", "Known"),
                    confidence=s.get("hard_cost_conf", "Medium"),
                    control="Controllable",
                ),
                soft_cost_pct=_opt_param(f"2.2_{grp}_soft_cost_pct", s.get("soft_cost_pct"), "%", asrc, control="Controllable"),
                demolition_relocation_cr=_opt_param(f"2.2_{grp}_demo_cr", s.get("demo_cr"), "₹ Cr", asrc, control="Controllable"),
                total_cycle_months=_opt_param(f"2.2_{grp}_cycle_mo", s.get("cycle_months"), "months", asrc, control="Controllable"),
                source_note=asrc,
            )
        )

    market_report = analyze_market_section(
        base_site=base_profile,
        extrinsic=extrinsic,
        intrinsic=intrinsic,
        assets=asset_models,
        urban_report=urban_report,
        api_health=macro.api_health,
    )

    with tab_2c:
        lpc = market_report.land_pricing_check
        with st.container(border=True):
            st.markdown(f"##### Land Pricing Reality Check · :gray-badge[{lpc.status}]")
            if lpc.asking_per_sqm is not None:
                l1, l2, l3, l4 = st.columns(4)
                l1.metric("Asking / m²", f"₹{lpc.asking_per_sqm:,.0f}", border=True)
                l2.metric("Asking / sq.yd", f"₹{lpc.asking_per_sqyd:,.0f}", border=True)
                l3.metric("Asking / Circle", f"{lpc.asking_to_circle_ratio:.2f}×" if lpc.asking_to_circle_ratio is not None else "Skipped", border=True)
                l4.metric("vs Reg. Comp", f"{lpc.asking_vs_comp_pct:+.1f}%" if lpc.asking_vs_comp_pct is not None else "Skipped", border=True)
            else:
                st.caption("Skipped — Enter Seller Asking Price (₹ Cr) and Step 1 Plot Area to compute land rates.")

        computed = [r for r in market_report.asset_results if r.calc_status == "Computed"]
        skipped = [r for r in market_report.asset_results if r.calc_status != "Computed"]

        if not market_report.asset_results:
            st.info("No NBC 2016 occupancy groups selected yet. Add evidence in **Tab 2B** to compute conditional returns.")

        for res in skipped:
            st.markdown(f"**{res.label}** — :gray-badge[{res.calc_status}]")
            if res.effective_rent_inr_sqm_mo is not None:
                disc_txt = (
                    f"{res.effective_vs_headline_discount_pct:.1f}% below headline"
                    if res.effective_vs_headline_discount_pct is not None
                    else "vs headline"
                )
                st.caption(f"Effective Rent computed: ₹{res.effective_rent_inr_sqm_mo:,.2f}/m²/mo ({disc_txt}).")

        if computed:
            st.markdown("##### Computed NBC 2016 Financial Screen")
            comp_rows = [
                {
                    "Occupancy Group": r.label,
                    "GFA (m²)": f"{r.provisional_gfa_used_sqm:,.0f}",
                    "GDV (₹ Cr)": r.gdv_cr,
                    "TDC (₹ Cr)": r.tdc_cr,
                    "Base RLV (₹ Cr)": r.rlv_cr,
                    "Downside RLV (₹ Cr)": r.downside_rlv_cr,
                    "Ind. IRR (%)": r.project_irr_pct,
                    "NPV (₹ Cr)": r.npv_cr,
                }
                for r in computed
            ]
            st.dataframe(comp_rows, width="stretch", hide_index=True)
            chart_df = pd.DataFrame(
                [
                    {
                        "Group": r.label,
                        "Base RLV (₹ Cr)": r.rlv_cr or 0.0,
                        "Downside RLV (₹ Cr)": r.downside_rlv_cr or 0.0,
                    }
                    for r in computed
                ]
            ).set_index("Group")
            st.bar_chart(chart_df, height=260)

    with tab_2d:
        with st.container(border=True):
            st.markdown(f"##### Missing Evidence / Data Gaps ({len(market_report.data_gaps)})")
            if market_report.data_gaps:
                for gap in market_report.data_gaps:
                    st.markdown(f"- :gray-badge[GAP] {gap}")
            else:
                st.success("All entered checks and asset groups have complete evidence.")

        with st.container(border=True):
            st.markdown("##### Section 2 Friction Flags")
            if market_report.friction_flags:
                for fl in market_report.friction_flags:
                    badge = ":red-badge[HIGH]" if fl.severity == "High" else (":orange-badge[MEDIUM]" if fl.severity == "Medium" else ":gray-badge[LOW]")
                    st.markdown(f"- {badge} **{fl.title}** (`{fl.code}`): {fl.detail}")
            else:
                st.caption("No evidence-based Section 2 friction flags triggered.")

    return market_report


def _checklist_rows_to_models(rows: list[dict[str, Any]]) -> list[FieldChecklistItem]:
    valid_statuses = {"Pending", "Verified", "Issue Flagged"}
    out: list[FieldChecklistItem] = []
    for r in rows:
        item_label = str(r.get("item") or "").strip()
        if not item_label:
            continue
        status_val = str(r.get("status") or "Pending")
        if status_val not in valid_statuses:
            status_val = "Pending"
        out.append(
            FieldChecklistItem(
                item=item_label,
                status=status_val,  # type: ignore[arg-type]
                note_or_value=str(r.get("note_or_value") or "").strip(),
                source=str(r.get("source") or "").strip(),
            )
        )
    return out if out else default_field_checklist()


def _render_section3_workspace(base_profile: BaseSiteProfile) -> SiteInfraReport | None:
    """Render Section 3 — Site Infrastructure (3 clean Light/Dark adaptive sub-tabs)."""
    st.divider()
    h1, h2 = st.columns([3, 1.4], vertical_alignment="center")
    with h1:
        st.subheader("Section 3 — Site Infrastructure (Climate, Sun & Hazards)")
        st.caption(
            "Auto-fetches 12-month ERA5 climate/wind/humidity/rain/solar, exact astronomical sun-path, "
            "DEM elevation ring & GloFAS flood discharge. Non-internet facts use the compact 10-item checklist."
        )
    with h2:
        fetch_clicked = st.button("Fetch Climate, Sun & Hazard Signals", width="stretch", type="primary")

    lat_key = round(float(st.session_state.lat), 5)
    lon_key = round(float(st.session_state.lon), 5)
    if fetch_clicked:
        with st.spinner("Fetching Open-Meteo ERA5 (12-mo), Elevation Ring & GloFAS Flood..."):
            st.session_state.site_infra_bundle = cached_fetch_site_infra_signals(
                lat_key,
                lon_key,
                int(st.session_state.site_infra_nonce),
            )
            st.session_state.site_infra_coord = (lat_key, lon_key)
        st.rerun()

    bundle: SiteInfraBundle | None = st.session_state.site_infra_bundle
    if bundle is None:
        st.info(
            "Click **Fetch Climate, Sun & Hazard Signals** to load 12-month wind/humidity/temperature/rainfall/solar, "
            "Solstice/Equinox sun-path angles, 500 m elevation ring, and GloFAS river discharge."
        )
        return None

    pills = "  ".join(f"**{h.service}:** {_health_badge(h.status)} ({h.latency_ms} ms)" for h in bundle.api_health)
    st.markdown(pills)

    checklist_models = _checklist_rows_to_models(st.session_state.si_checklist_rows)
    report = analyze_site_infra(base_profile, bundle, checklist_models)

    tab_3a, tab_3b, tab_3c = st.tabs(
        [
            "3A · Climate, Wind, Humidity & Sun",
            "3B · Topography & Hazards",
            "3C · Field Study Checklist & Audit",
        ]
    )

    with tab_3a:
        cl = report.climate
        sp = report.sun_path
        if cl.status == "live":
            k1, k2, k3, k4 = st.columns(4)
            k1.metric(
                "Mean / Peak Temp",
                f"{_fmt_num(cl.temp_mean_c, '.1f', '°')} / {_fmt_num(cl.temp_max_c, '.1f', '°C')}",
                border=True,
            )
            k2.metric(
                "Mean Humidity (RH)",
                _fmt_num(cl.rh_mean_pct, ".1f", "%"),
                border=True,
            )
            k3.metric(
                "Wind / Peak Gust",
                f"{cl.dominant_wind_sector} · {_fmt_num(cl.peak_wind_gust_kmh, '.0f', ' km/h')}",
                border=True,
            )
            k4.metric(
                "Rain / Daily Sun",
                f"{_fmt_num(cl.annual_rainfall_mm, ',.0f', ' mm')} · {_fmt_num(cl.mean_daily_sunshine_hrs, '.1f', 'h')}",
                border=True,
            )
            st.caption(
                f"Period: **{cl.start_date} → {cl.end_date}** ({cl.days_count} days) · "
                f"Mean Solar Radiation: **{_fmt_num(cl.mean_daily_solar_mj_m2, '.1f', ' MJ/m²/day')}** · "
                f"Max 1-Day Rain: **{_fmt_num(cl.max_daily_rain_mm, '.1f', ' mm')}** · "
                f"Source: Open-Meteo ERA5 Historical Archive"
            )

            if cl.monthly:
                ch1, ch2 = st.columns(2)
                with ch1:
                    with st.container(border=True):
                        st.markdown("##### Monthly Temperature (°C) & Humidity (%)")
                        th_df = pd.DataFrame(
                            [
                                {
                                    "Month": m.month,
                                    "Mean Temp (°C)": m.temp_mean_c,
                                    "Peak Temp (°C)": m.temp_max_c,
                                    "Mean RH (%)": m.rh_mean_pct,
                                }
                                for m in cl.monthly
                            ]
                        ).set_index("Month")
                        st.line_chart(th_df, height=230)
                with ch2:
                    with st.container(border=True):
                        st.markdown("##### Monthly Rainfall (mm)")
                        rn_df = pd.DataFrame(
                            [{"Month": m.month, "Rainfall (mm)": m.precipitation_total_mm} for m in cl.monthly]
                        ).set_index("Month")
                        st.bar_chart(rn_df, height=230)
        else:
            st.warning(f"ERA5 climate archive unavailable ({cl.error_message or 'offline'}).")

        with st.container(border=True):
            lat_hem = "N" if sp.latitude_deg >= 0 else "S"
            lon_hem = "E" if sp.longitude_deg >= 0 else "W"
            st.markdown(
                f"##### Exact Sun Path & Solar Angles (`{abs(sp.latitude_deg):.4f}°{lat_hem}, {abs(sp.longitude_deg):.4f}°{lon_hem}`)"
            )
            st.dataframe(
                [
                    {
                        "Solar Event": e.event,
                        "Date": e.date_label,
                        "Noon Alt (°)": e.solar_noon_altitude_deg,
                        "Noon Bearing": e.noon_direction,
                        "Sunrise Az (°)": e.sunrise_azimuth_deg,
                        "Sunset Az (°)": e.sunset_azimuth_deg,
                        "Daylight (hrs)": e.daylight_hours,
                    }
                    for e in sp.entries
                ],
                width="stretch",
                hide_index=True,
            )
            st.markdown("**Critical Heat-Gain Orientations:** " + " · ".join(sp.critical_heat_gain_orientations))
            for cue in sp.passive_design_cues:
                st.caption(f"• {cue}")

    with tab_3b:
        el = report.elevation
        fl = report.flood
        se = report.seismic

        c_el, c_se = st.columns(2)
        with c_el:
            with st.container(border=True):
                dep_badge = ":red-badge[LOW-LYING DEPRESSION]" if el.depression_flag else ":green-badge[NORMAL RELIEF]"
                st.markdown(f"##### Elevation & 500 m Ring {_health_badge(el.status)} {dep_badge if el.status == 'live' else ''}")
                if el.status == "live":
                    m1, m2, m3 = st.columns(3)
                    m1.metric("Pin Elev.", _fmt_num(el.pin_elevation_m, ".1f", " m"), border=True)
                    m2.metric("Δ vs Ring", _fmt_num(el.pin_minus_ring_mean_m, "+.1f", " m"), border=True)
                    m3.metric("Relief Span", _fmt_num(el.relief_range_m, ".1f", " m"), border=True)
                    st.dataframe(
                        [
                            {"Point": "Site Pin", "Elevation (m)": el.pin_elevation_m},
                            {"Point": "North (+500 m)", "Elevation (m)": el.north_500m_m},
                            {"Point": "South (-500 m)", "Elevation (m)": el.south_500m_m},
                            {"Point": "East (+500 m)", "Elevation (m)": el.east_500m_m},
                            {"Point": "West (-500 m)", "Elevation (m)": el.west_500m_m},
                        ],
                        width="stretch",
                        hide_index=True,
                    )
                else:
                    st.warning(f"Elevation unavailable: {el.error_message}")
        with c_se:
            with st.container(border=True):
                st.markdown(f"##### IS 1893 Seismic Baseline :orange-badge[Zone {se.zone}]")
                st.markdown(f"**Match:** {se.match_level}")
                st.caption(f"{se.note} *(Tagged Uncertain — confirm with structural engineer.)*")

            with st.container(border=True):
                st.markdown(f"##### Riverine Flood Discharge (GloFAS) {_health_badge(fl.status)}")
                if fl.status == "live":
                    f1, f2, f3 = st.columns(3)
                    f1.metric("Latest", _fmt_num(fl.latest_discharge_m3s, ".1f", " m³/s"), border=True)
                    f2.metric("30d Peak", _fmt_num(fl.peak_30d_discharge_m3s, ".1f", " m³/s"), border=True)
                    f3.metric("7d Fcst Peak", _fmt_num(fl.peak_7d_forecast_m3s, ".1f", " m³/s"), border=True)
                    if fl.series:
                        f_df = pd.DataFrame([{"Date": p.date, "Discharge (m³/s)": p.discharge_m3s} for p in fl.series]).set_index("Date")
                        st.line_chart(f_df, height=180)
                else:
                    st.caption(fl.error_message or "No non-null GloFAS discharge at this grid cell — verify local HFL.")

    with tab_3c:
        with st.container(border=True):
            done_cnt = sum(1 for c in report.field_checklist if c.status == "Verified")
            flag_cnt = sum(1 for c in report.field_checklist if c.status == "Issue Flagged")
            st.markdown(
                f"##### Field & Site-Study Checklist (10 Non-Internet Items) "
                f":green-badge[{done_cnt} Verified] :red-badge[{flag_cnt} Issues]"
            )
            st.caption("Edit status, measured values/notes, and source directly below.")
            chk_df = pd.DataFrame([c.model_dump() for c in report.field_checklist])
            edited_chk = st.data_editor(
                chk_df,
                width="stretch",
                hide_index=True,
                disabled=["item"],
                column_config={
                    "item": st.column_config.TextColumn("Site-Study Verification Item", width="large"),
                    "status": st.column_config.SelectboxColumn("Status", options=["Pending", "Verified", "Issue Flagged"], required=True),
                    "note_or_value": st.column_config.TextColumn("Measured Value / Note"),
                    "source": st.column_config.TextColumn("Source / Doc Ref"),
                },
                key="si_field_checklist_editor",
            )
            st.session_state.si_checklist_rows = edited_chk.fillna("").to_dict(orient="records")

        with st.container(border=True):
            st.markdown("##### Section 3 Friction Flags")
            if report.friction_flags:
                for fl_item in report.friction_flags:
                    badge = ":red-badge[HIGH]" if fl_item.severity == "High" else (":orange-badge[MEDIUM]" if fl_item.severity == "Medium" else ":gray-badge[LOW]")
                    st.markdown(f"- {badge} **{fl_item.title}** (`{fl_item.code}`): {fl_item.detail}")
            else:
                st.success("No Section 3 climate/hazard/checklist friction flags triggered.")

        if report.data_gaps:
            with st.expander(f"Section 3 Data Gaps ({len(report.data_gaps)})", expanded=False):
                for gap in report.data_gaps:
                    st.markdown(f"- :gray-badge[GAP] {gap}")

    return report


def _scan_local_reference_pdfs() -> list[tuple[str, float]]:
    """Return (relative_name, size_mb) for uploaded PDFs inside books/ or docs/."""
    root = Path(__file__).resolve().parent
    found: list[tuple[str, float]] = []
    for folder_name in ("books", "docs"):
        folder = root / folder_name
        if not folder.exists():
            continue
        for p in sorted(folder.glob("*.pdf")):
            found.append((f"{folder_name}/{p.name}", round(p.stat().st_size / (1024 * 1024), 2)))
    return found


def _clearance_rows_to_models(rows: list[dict[str, Any]]) -> list[ClearanceGateItem]:
    valid_statuses = {"Required — Pending", "Obtained", "Not Applicable"}
    out: list[ClearanceGateItem] = []
    for r in rows:
        name = str(r.get("clearance_name") or "").strip()
        if not name:
            continue
        st_val = str(r.get("status") or "Required — Pending")
        if st_val not in valid_statuses:
            st_val = "Required — Pending"
        out.append(
            ClearanceGateItem(
                clearance_name=name,
                trigger_note=str(r.get("trigger_note") or "").strip(),
                status=st_val,  # type: ignore[arg-type]
                reference_note=str(r.get("reference_note") or "").strip(),
            )
        )
    return out if out else default_clearances()


def _render_section4_workspace(base_profile: BaseSiteProfile) -> ByelawsReport:
    """Render Section 4 — Bye-Laws & 4-Layer Envelope (4 Light/Dark sub-tabs)."""
    st.divider()
    st.subheader("Section 4 — Bye-Laws & 4-Layer Envelope (Vizag & Kolkata)")
    st.caption(
        "Dual statutory regimes kept strictly separate: **AP Building Rules (Setback & Height)** vs "
        "**KMC Building Rules (FAR & Ground Coverage)**. All rule baselines remain **Uncertain** until verified."
    )

    suggested: JurisdictionId = suggest_jurisdiction(
        base_profile.place_details.state,
        base_profile.place_details.city_or_town,
    )
    active_jur: JurisdictionId = st.session_state.bl_jurisdiction or suggested

    j_col, pdf_col = st.columns([2, 3], vertical_alignment="center")
    with j_col:
        jur_labels = {
            "ap_vizag": "Visakhapatnam · AP Building Rules (Setback & Height)",
            "wb_kolkata": "Kolkata · KMC Building Rules (FAR & Ground Coverage)",
        }
        chosen_jur: JurisdictionId = st.selectbox(
            "Statutory Jurisdiction",
            options=["ap_vizag", "wb_kolkata"],
            index=0 if active_jur == "ap_vizag" else 1,
            format_func=lambda k: jur_labels[k],
        )
        if st.session_state.bl_jurisdiction is not None and chosen_jur != st.session_state.bl_jurisdiction:
            st.session_state.bl_base_far = None
            st.session_state.bl_max_gc_pct = None
            st.session_state.bl_front_sb = None
            st.session_state.bl_rear_sb = None
            st.session_state.bl_side1_sb = None
            st.session_state.bl_side2_sb = None
            st.session_state.bl_zoning_h = None
            st.session_state.bl_fire_h = None
            st.session_state.bl_epistemic = "Uncertain"
            st.session_state.bl_source_citation = "Switched jurisdiction — load baseline or enter verified rules"
        st.session_state.bl_jurisdiction = chosen_jur
    with pdf_col:
        pdfs = _scan_local_reference_pdfs()
        if pdfs:
            with st.expander(f"Local Reference PDFs ({len(pdfs)} found in books/ or docs/)", expanded=False):
                for fname, size_mb in pdfs:
                    st.caption(f"• `{fname}` ({size_mb:.2f} MB)")
        else:
            st.caption("No local PDFs found in `books/` or `docs/`.")

    tab_4a, tab_4b, tab_4c, tab_4d = st.tabs(
        [
            "4A · Zoning & Overlays",
            "4B · 4-Layer Envelope",
            "4C · Clearances & Title Gate",
            "4D · Flags, Gaps & Audit",
        ]
    )

    with tab_4a:
        with st.container(border=True):
            st.markdown("##### Master-Plan Zone & NBC 2016 Permissibility")
            zc1, zc2, zc3 = st.columns(3)
            with zc1:
                st.session_state.bl_master_plan_zone = st.text_input(
                    "Master-Plan Land-Use Zone",
                    value=st.session_state.bl_master_plan_zone,
                    placeholder="e.g., R-1, Mixed Use, Commercial, CRZ-II",
                )
            with zc2:
                st.session_state.bl_nbc_group = st.selectbox(
                    "NBC 2016 Occupancy Group",
                    options=list(NBC_GROUP_LABELS.keys()),
                    index=list(NBC_GROUP_LABELS.keys()).index(st.session_state.bl_nbc_group),
                    format_func=lambda k: NBC_GROUP_LABELS[k],
                )
            with zc3:
                perm_opts = ["Pending Verification", "Permissible", "Conditional / Special Sanction", "Prohibited"]
                st.session_state.bl_permissibility = st.selectbox(
                    "Permissibility Status",
                    options=perm_opts,
                    index=perm_opts.index(st.session_state.bl_permissibility),
                )

        with st.container(border=True):
            st.markdown("##### Statutory Overlays & Buffer Deductions")
            oc1, oc2, oc3 = st.columns(3)
            with oc1:
                st.session_state.bl_crz = st.checkbox("CRZ / Coastal Overlay", value=bool(st.session_state.bl_crz))
                st.session_state.bl_waterbody = st.checkbox("Waterbody / Nala Buffer", value=bool(st.session_state.bl_waterbody))
            with oc2:
                st.session_state.bl_heritage = st.checkbox("Heritage Precinct Overlay", value=bool(st.session_state.bl_heritage))
                st.session_state.bl_ht = st.checkbox("HT Line Corridor", value=bool(st.session_state.bl_ht))
            with oc3:
                st.session_state.bl_aai = st.checkbox("AAI Aviation Funnel", value=bool(st.session_state.bl_aai))
                st.session_state.bl_overlay_ded_sqm = st.number_input(
                    "Overlay Buffer Deduction (sq.m)",
                    min_value=0.0,
                    value=float(st.session_state.bl_overlay_ded_sqm),
                    step=10.0,
                )

    with tab_4b:
        with st.container(border=True):
            bc1, bc2 = st.columns([2.2, 2.2], vertical_alignment="center")
            bc1.markdown(
                f"##### Opt-In Rule Loader · :orange-badge[{st.session_state.bl_epistemic}]"
            )
            with bc2:
                btn_label = (
                    "Load AP Building Rules 2017 Baseline"
                    if chosen_jur == "ap_vizag"
                    else "Load KMC Building Rules 2009 Baseline"
                )
                if st.button(btn_label, width="stretch"):
                    raw_area = float(base_profile.plot_area_sqm.value) if base_profile.plot_area_sqm.value else None
                    preset = get_opt_in_baseline_envelope(
                        chosen_jur,
                        st.session_state.bl_nbc_group,
                        raw_area,
                        st.session_state.bl_road_width_m,
                    )
                    st.session_state.bl_base_far = preset["base_far"]
                    st.session_state.bl_max_gc_pct = preset["max_ground_coverage_pct"]
                    st.session_state.bl_front_sb = preset["front_setback_m"]
                    st.session_state.bl_rear_sb = preset["rear_setback_m"]
                    st.session_state.bl_side1_sb = preset["side_1_setback_m"]
                    st.session_state.bl_side2_sb = preset["side_2_setback_m"]
                    st.session_state.bl_tot_lot_pct = preset["tot_lot_open_space_pct"]
                    st.session_state.bl_zoning_h = preset["zoning_height_cap_m"]
                    st.session_state.bl_fire_h = preset["fire_threshold_cap_m"]
                    st.session_state.bl_stilt_m = preset["stilt_or_plinth_m"]
                    st.session_state.bl_f2f_m = preset["floor_to_floor_m"]
                    st.session_state.bl_eff_factor = preset["efficiency_factor"]
                    st.session_state.bl_epistemic = "Uncertain"
                    st.session_state.bl_source_citation = preset["source_citation"]
                    st.rerun()

            ec1, ec2, ec3 = st.columns(3)
            with ec1:
                st.session_state.bl_plot_width_m = st.number_input("Plot Width (m)", min_value=0.0, value=st.session_state.bl_plot_width_m, step=1.0, placeholder="Unset")
                st.session_state.bl_plot_depth_m = st.number_input("Plot Depth (m)", min_value=0.0, value=st.session_state.bl_plot_depth_m, step=1.0, placeholder="Unset")
                st.session_state.bl_road_width_m = st.number_input("Abutting Road Width (m)", min_value=0.0, value=st.session_state.bl_road_width_m, step=1.0, placeholder="Unset")
                st.session_state.bl_rw_ded_sqm = st.number_input("Road-Widening Deduction (sq.m)", min_value=0.0, value=float(st.session_state.bl_rw_ded_sqm), step=10.0)
                st.session_state.bl_tdr_credit = st.checkbox("Road Surrender TDR Eligible", value=bool(st.session_state.bl_tdr_credit))
            with ec2:
                st.session_state.bl_base_far = st.number_input("Base FAR (KMC only; blank for AP)", min_value=0.0, value=st.session_state.bl_base_far, step=0.25, placeholder="Unset")
                st.session_state.bl_bonus_far = st.number_input("Bonus / TDR FAR", min_value=0.0, value=float(st.session_state.bl_bonus_far), step=0.1)
                st.session_state.bl_max_gc_pct = st.number_input("Max Ground Coverage (%)", min_value=0.0, max_value=100.0, value=st.session_state.bl_max_gc_pct, step=1.0, placeholder="Unset")
                st.session_state.bl_front_sb = st.number_input("Front Setback (m)", min_value=0.0, value=st.session_state.bl_front_sb, step=0.5, placeholder="Unset")
                st.session_state.bl_rear_sb = st.number_input("Rear Setback (m)", min_value=0.0, value=st.session_state.bl_rear_sb, step=0.5, placeholder="Unset")
            with ec3:
                st.session_state.bl_side1_sb = st.number_input("Side 1 Setback (m)", min_value=0.0, value=st.session_state.bl_side1_sb, step=0.5, placeholder="Unset")
                st.session_state.bl_side2_sb = st.number_input("Side 2 Setback (m)", min_value=0.0, value=st.session_state.bl_side2_sb, step=0.5, placeholder="Unset")
                st.session_state.bl_zoning_h = st.number_input("Zoning Height Cap (m)", min_value=0.0, value=st.session_state.bl_zoning_h, step=1.0, placeholder="Unset")
                st.session_state.bl_aai_h = st.number_input("AAI Aviation Height Cap (m)", min_value=0.0, value=st.session_state.bl_aai_h, step=1.0, placeholder="Unset")
                st.session_state.bl_fire_h = st.number_input("Fire Threshold Cap (m, opt.)", min_value=0.0, value=st.session_state.bl_fire_h, step=1.0, placeholder="Unset")

            pc1, pc2, pc3, pc4 = st.columns(4)
            with pc1:
                st.session_state.bl_req_ecs = st.number_input("Required Parking (ECS)", min_value=0, value=st.session_state.bl_req_ecs, step=1, placeholder="Unset")
            with pc2:
                st.session_state.bl_ach_ecs = st.number_input("Achievable Parking (ECS)", min_value=0, value=st.session_state.bl_ach_ecs, step=1, placeholder="Unset")
            with pc3:
                st.session_state.bl_f2f_m = st.number_input("Floor-to-Floor (m)", min_value=2.4, max_value=6.0, value=float(st.session_state.bl_f2f_m), step=0.1)
            with pc4:
                is_known = st.checkbox("Rules Verified (Known)", value=(st.session_state.bl_epistemic == "Known"))
                st.session_state.bl_epistemic = "Known" if is_known else "Uncertain"

    # Build models & evaluate pure-Python engine
    zoning_in = ZoningOverlaysInput(
        jurisdiction_id=chosen_jur,
        master_plan_zone=st.session_state.bl_master_plan_zone,
        nbc_group_id=st.session_state.bl_nbc_group,
        permissibility_status=st.session_state.bl_permissibility,
        crz_coastal_overlay=bool(st.session_state.bl_crz),
        waterbody_nala_buffer_overlay=bool(st.session_state.bl_waterbody),
        heritage_overlay=bool(st.session_state.bl_heritage),
        ht_line_corridor_overlay=bool(st.session_state.bl_ht),
        aai_aviation_funnel_overlay=bool(st.session_state.bl_aai),
        overlay_deduction_sqm=float(st.session_state.bl_overlay_ded_sqm),
    )
    env_in = EnvelopeInputs(
        jurisdiction_id=chosen_jur,
        plot_width_m=st.session_state.bl_plot_width_m,
        plot_depth_m=st.session_state.bl_plot_depth_m,
        road_width_m=st.session_state.bl_road_width_m,
        road_widening_deduction_sqm=float(st.session_state.bl_rw_ded_sqm),
        tdr_surrender_credit=bool(st.session_state.bl_tdr_credit),
        base_far=st.session_state.bl_base_far,
        bonus_tdr_far=float(st.session_state.bl_bonus_far),
        max_ground_coverage_pct=st.session_state.bl_max_gc_pct,
        front_setback_m=st.session_state.bl_front_sb,
        rear_setback_m=st.session_state.bl_rear_sb,
        side_1_setback_m=st.session_state.bl_side1_sb,
        side_2_setback_m=st.session_state.bl_side2_sb,
        tot_lot_open_space_pct=float(st.session_state.bl_tot_lot_pct),
        zoning_height_cap_m=st.session_state.bl_zoning_h,
        aai_aviation_cap_m=st.session_state.bl_aai_h,
        fire_threshold_cap_m=st.session_state.bl_fire_h,
        stilt_or_plinth_m=float(st.session_state.bl_stilt_m),
        floor_to_floor_m=float(st.session_state.bl_f2f_m),
        required_ecs=st.session_state.bl_req_ecs,
        achievable_ecs=st.session_state.bl_ach_ecs,
        efficiency_factor=float(st.session_state.bl_eff_factor),
        rules_epistemic=st.session_state.bl_epistemic,
        source_citation=st.session_state.bl_source_citation,
    )
    clr_models = _clearance_rows_to_models(st.session_state.bl_clearances_rows)
    title_in = TitleGovernanceInput(
        ownership_tenure=st.session_state.bl_tenure,
        encumbrance_certificate_clear=st.session_state.bl_ec_clear,
        nala_conversion_status=st.session_state.bl_nala_status,
        litigation_or_easement_flag=bool(st.session_state.bl_litigation),
        approval_route=st.session_state.bl_approval_route,
        estimated_approval_months=st.session_state.bl_approval_months,
        notes=st.session_state.bl_title_notes,
    )
    report = analyze_byelaws(base_profile, zoning_in, env_in, clr_models, title_in)
    ev = report.envelope

    with tab_4b:
        with st.container(border=True):
            st.markdown(
                f"##### 4-Layer Envelope Output · :gray-badge[{ev.status}] "
                f":orange-badge[Binding: {ev.binding_constraint}]"
            )
            l1, l2, l3, l4 = st.columns(4)
            l1.metric("L1 · Recognized Plot", f"{ev.recognized_plot_sqm:,.0f} m²" if ev.recognized_plot_sqm is not None else "—", border=True)
            l2.metric("L2 · Footprint", f"{ev.footprint_sqm:,.0f} m²" if ev.footprint_sqm is not None else "—", border=True)
            l3.metric("L3 · Max Height / Floors", f"{ev.effective_max_height_m:.1f} m / {ev.max_storeys}F" if ev.effective_max_height_m is not None and ev.max_storeys is not None else "—", border=True)
            l4.metric("L4 · Realizable GFA", f"{ev.realizable_gfa_sqm:,.0f} m²" if ev.realizable_gfa_sqm is not None else "—", border=True)

            if ev.realizable_gfa_sqm is not None:
                st.caption(
                    f"Carpet est.: **{_fmt_num(ev.estimated_carpet_area_sqm, ',.0f', ' m²')}** · "
                    f"Saleable/Leasable est.: **{_fmt_num(ev.saleable_or_leasable_area_sqm, ',.0f', ' m²')}** · "
                    f"Regime: `{ev.regime}`"
                )
                if st.button("Apply Realizable GFA to Section 2 (Market)", width="stretch"):
                    st.session_state.mkt_provisional_gfa = float(ev.realizable_gfa_sqm)
                    st.toast(f"Applied realizable GFA ({ev.realizable_gfa_sqm:,.0f} m²) to Section 2.")
                    st.rerun()

    with tab_4c:
        with st.container(border=True):
            gate_badge = (
                ":green-badge[Title Gate · VERIFIED]"
                if report.title_gate_passed
                else (
                    ":red-badge[Title Gate · BLOCKER]"
                    if title_in.encumbrance_certificate_clear == "Fail" or title_in.litigation_or_easement_flag
                    else ":orange-badge[Title Gate · PENDING]"
                )
            )
            st.markdown(f"##### 4.4 Title, Tenure & Approval Gate  {gate_badge}")
            tc1, tc2, tc3 = st.columns(3)
            with tc1:
                st.session_state.bl_tenure = st.text_input("Ownership Tenure", value=st.session_state.bl_tenure, placeholder="Freehold, leasehold, GPA...")
                st.session_state.bl_approval_route = st.selectbox("Approval Route", options=["Pending", "As-of-Right", "CLU / Variance Required"], index=["Pending", "As-of-Right", "CLU / Variance Required"].index(st.session_state.bl_approval_route))
            with tc2:
                st.session_state.bl_ec_clear = st.selectbox("Encumbrance Certificate (EC)", options=["Pending", "Pass", "Fail"], index=["Pending", "Pass", "Fail"].index(st.session_state.bl_ec_clear))
                st.session_state.bl_nala_status = st.selectbox("NALA / Land Conversion", options=["Pending", "Pass", "Fail"], index=["Pending", "Pass", "Fail"].index(st.session_state.bl_nala_status))
            with tc3:
                st.session_state.bl_litigation = st.checkbox("Litigation / Easement Dispute", value=bool(st.session_state.bl_litigation))
                st.session_state.bl_approval_months = st.number_input("Est. Approval Months", min_value=0.0, value=st.session_state.bl_approval_months, step=1.0, placeholder="Unset")

        with st.container(border=True):
            st.markdown("##### 4.3 Statutory Clearances Checklist")
            clr_df = pd.DataFrame([c.model_dump() for c in report.clearances])
            edited_clr = st.data_editor(
                clr_df,
                width="stretch",
                hide_index=True,
                disabled=["clearance_name", "trigger_note"],
                column_config={
                    "clearance_name": st.column_config.TextColumn("Clearance / NOC"),
                    "trigger_note": st.column_config.TextColumn("Trigger"),
                    "status": st.column_config.SelectboxColumn("Status", options=["Required — Pending", "Obtained", "Not Applicable"], required=True),
                    "reference_note": st.column_config.TextColumn("NOC Ref / Note"),
                },
                key="bl_clearances_editor",
            )
            st.session_state.bl_clearances_rows = edited_clr.fillna("").to_dict(orient="records")

    with tab_4d:
        with st.container(border=True):
            st.markdown("##### Section 4 Friction Flags & Blockers")
            if report.friction_flags:
                for fl_item in report.friction_flags:
                    badge = ":red-badge[HIGH]" if fl_item.severity == "High" else (":orange-badge[MEDIUM]" if fl_item.severity == "Medium" else ":gray-badge[LOW]")
                    st.markdown(f"- {badge} **{fl_item.title}** (`{fl_item.code}`): {fl_item.detail}")
            else:
                st.success("No Section 4 regulatory blockers or clashes.")

        with st.container(border=True):
            st.markdown(f"##### Section 4 Data Gaps ({len(report.data_gaps)})")
            if report.data_gaps:
                for gap in report.data_gaps:
                    st.markdown(f"- :gray-badge[GAP] {gap}")
            else:
                st.success("All Section 4 inputs & clearances accounted for.")

    return report


def _render_roadmap() -> None:
    """Render compact build roadmap strip for Steps 1–11."""
    st.subheader("Build Roadmap")
    badge_parts = [
        f":green-badge[Step {num}: {title} · Complete]"
        if status == "Complete"
        else f":gray-badge[Step {num}: {title} · Pending]"
        for num, title, status in ROADMAP_STEPS
    ]
    st.markdown(" ".join(badge_parts))


def main() -> None:
    st.set_page_config(
        page_title="SiteScope v2 — Urban & Accessibility",
        page_icon="📍",
        layout="wide",
    )
    _init_session_state()
    basemap_label, ors_key, gemini_key, gemini_model, tomtom_key, worldpop_key = _render_sidebar()

    st.title("SiteScope v2")
    st.caption("Step 2 of 11 — Base Pin, WorldPop v3 Demographics, Live Traffic & Site Memory")

    _render_search_bar()

    urban_ctx: UrbanContextBundle | None = st.session_state.urban_context
    map_col, panel_col = st.columns([3, 2], gap="large")
    with map_col:
        folium_map = _build_map(
            lat=float(st.session_state.lat),
            lon=float(st.session_state.lon),
            zoom=int(st.session_state.zoom),
            basemap_label=basemap_label,
            urban_ctx=urban_ctx,
            tomtom_key=tomtom_key,
        )
        # Keep returned_objects strictly ["last_clicked"] so toggling LayerControl never triggers reruns.
        map_output = st_folium(
            folium_map,
            key="base_site_map",
            returned_objects=["last_clicked"],
            width="100%",
            height=480,
        )
        clicked = map_output.get("last_clicked") if isinstance(map_output, dict) else None
        if isinstance(clicked, dict) and "lat" in clicked and "lng" in clicked:
            clicked_lat = float(clicked["lat"])
            clicked_lon = float(clicked["lng"])
            click_pair = (round(clicked_lat, 6), round(clicked_lon, 6))
            differs_from_current = (
                abs(clicked_lat - float(st.session_state.lat)) > COORD_EPSILON
                or abs(clicked_lon - float(st.session_state.lon)) > COORD_EPSILON
            )
            differs_from_last_handled = click_pair != st.session_state.last_handled_click
            if differs_from_current and differs_from_last_handled:
                st.session_state.last_handled_click = click_pair
                _apply_pin_update(
                    clicked_lat,
                    clicked_lon,
                    source="User Map Pin",
                    zoom=max(int(st.session_state.zoom), SELECTED_ZOOM),
                )
                st.rerun()

    with panel_col:
        _render_location_card(st.session_state.place_details)
        area_sqm = _render_plot_input_card()

    validation = validate_base_site(
        lat=float(st.session_state.lat),
        lon=float(st.session_state.lon),
        plot_area_sqm=area_sqm,
    )
    for err in validation.errors:
        st.error(err)
    for warn in validation.warnings:
        st.warning(warn)

    profile, base_params = _build_base_profile_and_params(
        lat=float(st.session_state.lat),
        lon=float(st.session_state.lon),
        is_default_pin=bool(st.session_state.is_default_pin),
        coord_source=str(st.session_state.coord_source),
        place=st.session_state.place_details,
        area_sqm=area_sqm,
        area_unit=st.session_state.plot_area_unit,
        area_epistemic=st.session_state.plot_area_epistemic,
        area_confidence=st.session_state.plot_area_confidence,
    )

    urban_report, base_and_urban_params = _render_section1_workspace(
        profile,
        base_params,
        ors_key,
        gemini_key,
        gemini_model,
        tomtom_key,
        worldpop_key,
    )
    market_report = _render_section2_workspace(profile, urban_report, gemini_key, gemini_model)
    site_infra_report = _render_section3_workspace(profile)
    byelaws_report = _render_section4_workspace(profile)
    all_params = [
        *base_and_urban_params,
        *market_report.tracked_params,
        *(site_infra_report.tracked_params if site_infra_report else []),
        *byelaws_report.tracked_params,
    ]
    workspace_state = SiteWorkspaceState(
        base_site=profile,
        urban_analysis=urban_report,
        market_analysis=market_report,
        site_infra=site_infra_report,
        byelaws=byelaws_report,
    )
    json_payload = workspace_state.model_dump_json(indent=2)

    st.divider()
    st.subheader("Tracked Parameters Audit (Base + Sections 1–4)")
    rows = [
        {
            "ID": p.parameter_id,
            "Owner": p.owner,
            "Value": "—" if p.value is None else str(p.value),
            "Unit": p.unit or "—",
            "Epistemic": p.epistemic_status,
            "Control": p.control_status,
            "Confidence": p.confidence,
            "Source": p.source,
            "Date": p.date,
        }
        for p in all_params
    ]
    st.dataframe(rows, width="stretch", hide_index=True)

    dl_col, _ = st.columns([1.8, 2.2])
    with dl_col:
        st.download_button(
            label="Download Base + Sections 1–4 JSON",
            data=json_payload,
            file_name="site_profile_step5.json",
            mime="application/json",
            width="stretch",
        )

    with st.expander("Raw JSON State", expanded=False):
        st.code(json_payload, language="json")

    st.divider()
    _render_roadmap()


if __name__ == "__main__":
    main()
