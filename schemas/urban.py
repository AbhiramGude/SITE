"""Typed Pydantic v2 schemas for Section 1: Urban Infrastructure & Accessibility."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from schemas.metadata import ConfidenceLevel, EpistemicStatus, TrackedParam

ServiceHealthState = Literal["live", "partial", "fallback", "error", "skipped"]
RoutingMode = Literal["Measured (HeiGIT ORS)", "Estimated (Radial Fallback)"]
ProjectType = Literal[
    "Road",
    "Metro",
    "Rail",
    "Flyover",
    "Airport/Port",
    "Corridor/SEZ",
    "Other",
]
ProjectStatusTier = Literal[
    "Sanctioned & Funded",
    "DPR / Alignment Notified",
    "Proposal / Rumor",
]
RowAcquisitionStatus = Literal[
    "Acquired",
    "In Progress",
    "Pending / Disputed",
    "Unknown",
]
ExecutionCredibility = Literal["High", "Medium", "Low"]
SeverityLevel = Literal["High", "Moderate", "Low"]
ConflictLevel = Literal["Low", "Moderate", "High", "Unknown"]
CongestionLabel = Literal["Free Flow", "Moderate Congestion", "Heavy Congestion", "Unknown"]

STOCK_CATEGORY_LABELS: dict[str, str] = {
    "housing_apartments": "Housing / Apartments",
    "shops_retail": "Shops / Retail",
    "malls": "Malls",
    "offices_it_parks": "Offices / IT Parks",
    "hotels": "Hotels",
    "hospitals_clinics": "Hospitals / Clinics",
    "schools_colleges": "Schools / Colleges",
    "civic_public_facilities": "Civic / Public Facilities",
    "temples_cultural_landmarks": "Temples / Cultural",
    "parks_beaches_waterfronts": "Parks / Beaches / Waterfronts",
    "industrial_warehouses": "Industrial / Warehouses",
}


class ApiServiceStatus(BaseModel):
    """Explicit health log entry for an external API or fallback step."""

    service: str
    status: ServiceHealthState
    endpoint: str = ""
    latency_ms: int = 0
    message: str = ""


class CatchmentZone(BaseModel):
    """Single walk or drive travel-time catchment polygon."""

    label: str
    mode: Literal["walk", "drive"]
    minutes: int
    geojson: dict[str, Any] = Field(default_factory=dict)
    area_sqkm: float = 0.0
    is_measured: bool = False


class CatchmentZones(BaseModel):
    """Walk sheds and drive isochrones around the active site pin."""

    walk_5m: CatchmentZone
    walk_10m: CatchmentZone
    drive_15m: CatchmentZone
    drive_30m: CatchmentZone
    drive_45m: CatchmentZone | None = None
    routing_mode: RoutingMode
    peak_vs_offpeak_penalty_pct: TrackedParam


class PastTrajectory(BaseModel):
    """1.1 Past: historical development, culture, and social DNA."""

    historical_transitions: str = ""
    legacy_identity: str = ""
    heritage_cultural_significance: str = ""
    redevelopment_waves: str = ""
    master_plan_evolution: str = ""
    social_dna_profile: str = ""
    community_sensitivities: str = ""
    seasonal_festival_rhythms: str = ""
    epistemic_status: EpistemicStatus = "Uncertain"
    confidence: ConfidenceLevel = "Low"
    source: str = "Not Researched / Manual Entry"


class PopulationTrendPoint(BaseModel):
    """Single annual WorldPop gridded population estimate (2015–2030)."""

    year: int
    total_population: float
    population_density: float


class WorldPopDemographics(BaseModel):
    """Real gridded population & demographic dynamics from WorldPop API v3."""

    status: ServiceHealthState = "fallback"
    data_year: int | None = None
    data_source: str = ""
    area_km2: float | None = None
    total_population: float | None = None
    population_density: float | None = None
    median_age: float | None = None
    sex_ratio: float | None = None
    dependency_ratio_total: float | None = None
    dependency_ratio_young: float | None = None
    dependency_ratio_old: float | None = None
    youth_share_pct: float | None = None
    working_age_share_pct: float | None = None
    senior_share_pct: float | None = None
    annual_growth_rate_pct: float | None = None
    trend_points: list[PopulationTrendPoint] = Field(default_factory=list)
    error_message: str | None = None


class LiveTrafficMetrics(BaseModel):
    """Real-time road speed & congestion metrics from TomTom Flow Segment Data API."""

    status: ServiceHealthState = "fallback"
    current_speed_kmh: float | None = None
    free_flow_speed_kmh: float | None = None
    current_travel_time_s: int | None = None
    free_flow_travel_time_s: int | None = None
    road_closure: bool = False
    confidence: float | None = None
    congestion_ratio: float | None = None
    congestion_label: CongestionLabel = "Unknown"
    source: str = "OSM Proxy — Add Free TomTom Key for Live Traffic"
    error_message: str | None = None


class PopulationProfile(BaseModel):
    """1.1 Present: population & demographic profile."""

    resident_pop_15m: TrackedParam
    pop_density_per_sqkm: TrackedParam
    daytime_floating_pop_est: TrackedParam
    age_bracket_profile: TrackedParam
    household_size_avg: TrackedParam
    annual_growth_rate_pct: TrackedParam
    demographics: WorldPopDemographics = Field(default_factory=WorldPopDemographics)


class StockCategoryCount(BaseModel):
    """Counts of one built-stock / anchor category within 500 m and 2.5 km."""

    key: str
    label: str
    within_500m: int = 0
    within_2500m: int = 0


class StockAndAnchors(BaseModel):
    """1.1 Present: existing built stock, civic/cultural anchors & stakeholders."""

    housing_apartments: StockCategoryCount
    shops_retail: StockCategoryCount
    malls: StockCategoryCount
    offices_it_parks: StockCategoryCount
    hotels: StockCategoryCount
    hospitals_clinics: StockCategoryCount
    schools_colleges: StockCategoryCount
    civic_public_facilities: StockCategoryCount
    temples_cultural_landmarks: StockCategoryCount
    parks_beaches_waterfronts: StockCategoryCount
    industrial_warehouses: StockCategoryCount
    stakeholder_context: str = ""

    def as_list(self) -> list[StockCategoryCount]:
        return [
            self.housing_apartments,
            self.shops_retail,
            self.malls,
            self.offices_it_parks,
            self.hotels,
            self.hospitals_clinics,
            self.schools_colleges,
            self.civic_public_facilities,
            self.temples_cultural_landmarks,
            self.parks_beaches_waterfronts,
            self.industrial_warehouses,
        ]


class PipelineProject(BaseModel):
    """1.1 Future: planned/ongoing infrastructure or scheme."""

    project_name: str
    project_type: ProjectType = "Other"
    status_tier: ProjectStatusTier = "Proposal / Rumor"
    row_acquisition_status: RowAcquisitionStatus = "Unknown"
    agency: str = ""
    target_opening_year: str = ""
    execution_credibility: ExecutionCredibility = "Low"
    source_note: str = ""
    enters_base_case: bool = False


class DevelopmentTrajectory(BaseModel):
    """Complete Section 1.1 model (Past -> Present -> Future)."""

    past: PastTrajectory = Field(default_factory=PastTrajectory)
    population: PopulationProfile
    stock_and_anchors: StockAndAnchors
    intrinsic_assets: list[str] = Field(default_factory=list)
    regional_spillover_drivers: list[str] = Field(default_factory=list)
    pipeline_projects: list[PipelineProject] = Field(default_factory=list)


class RoadHierarchyCounts(BaseModel):
    """OSM macro road way counts within 1 km (NOT legal abutting edge 3.3)."""

    trunk: int = 0
    primary: int = 0
    secondary: int = 0
    tertiary: int = 0
    residential: int = 0
    other: int = 0


class MultimodalHubDistance(BaseModel):
    """Distance from site pin to a major multimodal hub."""

    hub_type: str
    name: str
    distance_km: float | None = None
    source: str = ""


class BarrierItem(BaseModel):
    """Physical severance / barrier auto-detected from OSM within 1 km."""

    barrier_type: str
    name: str
    distance_m: float
    severity: SeverityLevel
    lat: float
    lon: float


class ApproachQualityAudit(BaseModel):
    """Editable field audit ratings (None = Unaudited, never silently defaulted)."""

    shade_rating: int | None = Field(default=None, ge=1, le=5)
    lighting_rating: int | None = Field(default=None, ge=1, le=5)
    crossing_safety: int | None = Field(default=None, ge=1, le=5)


class WalkabilityProfile(BaseModel):
    """1.2 Micro-catchment walkability, permeability & severance profile."""

    block_permeability_level: Literal["High", "Moderate", "Low", "Unknown"] = "Unknown"
    intersection_count_1km: int = 0
    barrier_severances: list[BarrierItem] = Field(default_factory=list)
    approach_quality: ApproachQualityAudit = Field(default_factory=ApproachQualityAudit)
    walkable_amenities_500m: dict[str, int] = Field(default_factory=dict)


class TransitProfile(BaseModel):
    """1.2 Public transit nodes and last-mile access profile."""

    nearest_bus_stop_m: float | None = None
    nearest_metro_station_m: float | None = None
    nearest_rail_station_m: float | None = None
    nearest_taxi_auto_stand_m: float | None = None
    transit_stops_800m: int = 0
    transit_stops_2500m: int = 0
    route_frequency: str = "Unknown / Field Check Required"
    last_mile_feeder_availability: str = "Unknown / Field Check Required"


class TrafficProfile(BaseModel):
    """1.2 Traffic signals, crossings, live TomTom flow, and congestion friction."""

    traffic_signals_1km: int = 0
    railway_level_crossings_2km: int = 0
    unsignalized_major_junctions_est: int = 0
    choke_points_notes: str = ""
    freight_commuter_conflict: ConflictLevel = "Unknown"
    peak_weekend_seasonal_pattern: str = ""
    live_traffic: LiveTrafficMetrics = Field(default_factory=LiveTrafficMetrics)


class AccessibilityProfile(BaseModel):
    """Complete Section 1.2 model (networks, catchments, walkability, transit, traffic)."""

    road_hierarchy_counts: RoadHierarchyCounts = Field(default_factory=RoadHierarchyCounts)
    nearest_mapped_road_name: str = ""
    nearest_mapped_road_class: str = ""
    multimodal_hubs: list[MultimodalHubDistance] = Field(default_factory=list)
    freight_corridor_proximity: bool = False
    network_connectivity_index: TrackedParam
    catchments: CatchmentZones
    walkability: WalkabilityProfile = Field(default_factory=WalkabilityProfile)
    transit: TransitProfile = Field(default_factory=TransitProfile)
    traffic: TrafficProfile = Field(default_factory=TrafficProfile)


class MapMarker(BaseModel):
    """Lightweight map overlay marker for amenities, transit, or barriers."""

    lat: float
    lon: float
    name: str
    category: str
    group: Literal["amenity", "transit", "barrier"]


class FrictionFlag(BaseModel):
    """Intra-pillar Section 1 friction / caveat flag (preview of Section 5.1)."""

    code: str
    title: str
    severity: Literal["High", "Medium", "Low"]
    detail: str


class UrbanResearchCitation(BaseModel):
    """Source URL / title extracted from Gemini Google Search grounding."""

    title: str
    url: str


class UrbanResearchResult(BaseModel):
    """Structured result returned by optional Gemini Search / Wikipedia Site Memory research."""

    status: ServiceHealthState
    summary: str = ""
    specificity_level: Literal["Site / Street", "Locality", "City", "District / Regional", "Unknown"] = "Unknown"
    specificity_note: str = ""
    grounding_mode: str = ""
    past: PastTrajectory = Field(default_factory=PastTrajectory)
    intrinsic_assets: list[str] = Field(default_factory=list)
    regional_spillover_drivers: list[str] = Field(default_factory=list)
    pipeline_projects: list[PipelineProject] = Field(default_factory=list)
    citations: list[UrbanResearchCitation] = Field(default_factory=list)
    error_message: str | None = None


class UrbanContextBundle(BaseModel):
    """Raw live-fetched GIS context passed into pure-Python engine/urban.py."""

    lat: float
    lon: float
    catchments: CatchmentZones
    stock_and_anchors: StockAndAnchors
    road_hierarchy: RoadHierarchyCounts = Field(default_factory=RoadHierarchyCounts)
    nearest_mapped_road_name: str = ""
    nearest_mapped_road_class: str = ""
    intersection_count_1km: int = 0
    multimodal_hubs: list[MultimodalHubDistance] = Field(default_factory=list)
    barrier_severances: list[BarrierItem] = Field(default_factory=list)
    intrinsic_osm_assets: list[str] = Field(default_factory=list)
    traffic_signals_1km: int = 0
    railway_level_crossings_2km: int = 0
    nearest_bus_stop_m: float | None = None
    nearest_metro_station_m: float | None = None
    nearest_rail_station_m: float | None = None
    nearest_taxi_auto_stand_m: float | None = None
    transit_stops_800m: int = 0
    transit_stops_2500m: int = 0
    markers: list[MapMarker] = Field(default_factory=list)
    city_tier_key: str = "tier3_town"
    suggested_density_per_sqkm: float = 3500.0
    suggested_daytime_multiplier: float = 1.10
    density_source_note: str = ""
    worldpop: WorldPopDemographics = Field(default_factory=WorldPopDemographics)
    live_traffic: LiveTrafficMetrics = Field(default_factory=LiveTrafficMetrics)
    osm_total_pois_2500m: int = 0
    osm_status: ServiceHealthState = "skipped"
    api_health: list[ApiServiceStatus] = Field(default_factory=list)


class UrbanManualOverrides(BaseModel):
    """User-entered manual overrides & field audits merged by engine/urban.py."""

    density_per_sqkm: float | None = None
    density_is_known: bool = False
    peak_penalty_pct: float = 30.0
    age_bracket_profile: str = ""
    household_size_avg: float | None = None
    annual_growth_rate_pct: float | None = None
    stakeholder_context: str = ""
    shade_rating: int | None = None
    lighting_rating: int | None = None
    crossing_safety: int | None = None
    route_frequency: str = "Unknown / Field Check Required"
    last_mile_feeder_availability: str = "Unknown / Field Check Required"
    choke_points_notes: str = ""
    freight_commuter_conflict: ConflictLevel = "Unknown"
    peak_weekend_seasonal_pattern: str = ""
    past: PastTrajectory | None = None
    intrinsic_assets: list[str] | None = None
    regional_spillover_drivers: list[str] | None = None
    pipeline_projects: list[PipelineProject] | None = None


class UrbanAnalysisReport(BaseModel):
    """Complete pure-Python Section 1 analytical report."""

    trajectory: DevelopmentTrajectory
    accessibility: AccessibilityProfile
    base_case_projects: list[PipelineProject] = Field(default_factory=list)
    speculative_projects: list[PipelineProject] = Field(default_factory=list)
    friction_flags: list[FrictionFlag] = Field(default_factory=list)
    api_health: list[ApiServiceStatus] = Field(default_factory=list)
    tracked_params: list[TrackedParam] = Field(default_factory=list)
    summary_notes: list[str] = Field(default_factory=list)
