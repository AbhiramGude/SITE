"""Evidence-only Pydantic v2 schemas for Section 3: Site Infrastructure (Climate, Sun, Hazards & Field Checklist)."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from schemas.metadata import TrackedParam
from schemas.urban import ApiServiceStatus, ServiceHealthState

ChecklistStatus = Literal["Pending", "Verified", "Issue Flagged"]


class ClimateDailyRecord(BaseModel):
    """Single daily record from Open-Meteo ERA5 Historical Archive."""

    date: str
    temp_max_c: float | None = None
    temp_min_c: float | None = None
    temp_mean_c: float | None = None
    rh_mean_pct: float | None = None
    rh_max_pct: float | None = None
    wind_speed_max_kmh: float | None = None
    wind_gust_max_kmh: float | None = None
    wind_dir_dominant_deg: float | None = None
    precipitation_mm: float | None = None
    solar_radiation_mj_m2: float | None = None
    sunshine_hours: float | None = None


class MonthlyClimateSummary(BaseModel):
    """Aggregated monthly climate averages/totals for native charts."""

    month: str
    temp_mean_c: float | None = None
    temp_max_c: float | None = None
    rh_mean_pct: float | None = None
    precipitation_total_mm: float = 0.0
    wind_gust_max_kmh: float | None = None
    solar_mj_m2_mean: float | None = None


class ClimateSummary(BaseModel):
    """12-month climate, wind, humidity, rainfall & solar summary."""

    status: ServiceHealthState = "fallback"
    start_date: str = ""
    end_date: str = ""
    days_count: int = 0
    temp_mean_c: float | None = None
    temp_max_c: float | None = None
    temp_min_c: float | None = None
    rh_mean_pct: float | None = None
    rh_peak_pct: float | None = None
    dominant_wind_sector: str = "Unknown"
    dominant_wind_deg: float | None = None
    wind_speed_mean_max_kmh: float | None = None
    peak_wind_gust_kmh: float | None = None
    annual_rainfall_mm: float | None = None
    max_daily_rain_mm: float | None = None
    mean_daily_solar_mj_m2: float | None = None
    mean_daily_sunshine_hrs: float | None = None
    monthly: list[MonthlyClimateSummary] = Field(default_factory=list)
    wind_sector_counts: dict[str, int] = Field(default_factory=dict)
    error_message: str | None = None


class SunPathEntry(BaseModel):
    """Astronomical solar geometry for a Solstice or Equinox."""

    event: str
    date_label: str
    declination_deg: float
    solar_noon_altitude_deg: float
    noon_direction: str
    sunrise_azimuth_deg: float
    sunset_azimuth_deg: float
    daylight_hours: float


class SunPathProfile(BaseModel):
    """Exact pure-Python sun-path & passive-design orientation profile."""

    latitude_deg: float
    longitude_deg: float
    entries: list[SunPathEntry] = Field(default_factory=list)
    critical_heat_gain_orientations: list[str] = Field(default_factory=list)
    passive_design_cues: list[str] = Field(default_factory=list)


class ElevationRingSignal(BaseModel):
    """Open-Meteo Copernicus DEM 90 m elevation at pin + 4 cardinal ~500 m points."""

    status: ServiceHealthState = "fallback"
    pin_elevation_m: float | None = None
    north_500m_m: float | None = None
    south_500m_m: float | None = None
    east_500m_m: float | None = None
    west_500m_m: float | None = None
    ring_mean_m: float | None = None
    pin_minus_ring_mean_m: float | None = None
    relief_range_m: float | None = None
    depression_flag: bool = False
    error_message: str | None = None


class FloodDischargePoint(BaseModel):
    """Daily GloFAS river discharge observation/forecast point."""

    date: str
    discharge_m3s: float


class FloodDischargeSignal(BaseModel):
    """Open-Meteo Flood API (GloFAS ~5 km grid) river discharge signal."""

    status: ServiceHealthState = "fallback"
    latest_discharge_m3s: float | None = None
    peak_30d_discharge_m3s: float | None = None
    mean_30d_discharge_m3s: float | None = None
    peak_7d_forecast_m3s: float | None = None
    series: list[FloodDischargePoint] = Field(default_factory=list)
    error_message: str | None = None


class SeismicZoneBaseline(BaseModel):
    """IS 1893 (Part 1) state/district baseline lookup (tagged Uncertain until verified)."""

    zone: str = "Unknown"
    match_level: str = "Unmatched"
    note: str = ""
    source: str = "IS 1893 (Part 1): 2016 Baseline Lookup (Verify with Structural Engineer)"


class FieldChecklistItem(BaseModel):
    """Compact non-internet field & site-study verification item."""

    item: str
    status: ChecklistStatus = "Pending"
    note_or_value: str = ""
    source: str = ""


class SiteInfraBundle(BaseModel):
    """Raw live signals fetched concurrently by services/site_infra.py."""

    lat: float
    lon: float
    climate_status: ServiceHealthState = "fallback"
    climate_start_date: str = ""
    climate_end_date: str = ""
    climate_daily: list[ClimateDailyRecord] = Field(default_factory=list)
    climate_error: str | None = None
    elevation: ElevationRingSignal = Field(default_factory=ElevationRingSignal)
    flood: FloodDischargeSignal = Field(default_factory=FloodDischargeSignal)
    api_health: list[ApiServiceStatus] = Field(default_factory=list)


class SiteInfraFrictionFlag(BaseModel):
    """Section 3 evidence-backed physical/climate/hazard friction flag."""

    code: str
    title: str
    severity: Literal["High", "Medium", "Low"]
    detail: str


class SiteInfraReport(BaseModel):
    """Complete Section 3 report (Climate, Sun, Topo, Hazards + 10-item Field Checklist)."""

    climate: ClimateSummary
    sun_path: SunPathProfile
    elevation: ElevationRingSignal
    flood: FloodDischargeSignal
    seismic: SeismicZoneBaseline
    field_checklist: list[FieldChecklistItem] = Field(default_factory=list)
    data_gaps: list[str] = Field(default_factory=list)
    friction_flags: list[SiteInfraFrictionFlag] = Field(default_factory=list)
    api_health: list[ApiServiceStatus] = Field(default_factory=list)
    tracked_params: list[TrackedParam] = Field(default_factory=list)
