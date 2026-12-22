"""Pure-Python analytical engine for Section 3: Site Infrastructure.

Includes exact astronomical/NOAA sun-path geometry, 12-month climate/wind/humidity
summarization, relief/flood/seismic evaluation, and the compact 10-item Field Checklist.

Strict boundary rule: ZERO streamlit, ZERO HTTP, ZERO AI SDK imports.
"""

from __future__ import annotations

import json
import math
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

from schemas.metadata import TrackedParam, today_iso
from schemas.parcel import BaseSiteProfile
from schemas.site_infra import (
    ClimateDailyRecord,
    ClimateSummary,
    FieldChecklistItem,
    MonthlyClimateSummary,
    SeismicZoneBaseline,
    SiteInfraBundle,
    SiteInfraFrictionFlag,
    SiteInfraReport,
    SunPathEntry,
    SunPathProfile,
)

SEISMIC_DATA_PATH = Path(__file__).resolve().parent.parent / "data" / "india_seismic_zones.json"
COMPASS_SECTORS: tuple[str, ...] = ("N", "NE", "E", "SE", "S", "SW", "W", "NW")


def degrees_to_compass(deg: float) -> str:
    """Bin azimuth degrees [0, 360) into an 8-point compass sector."""
    idx = int(((deg % 360.0) + 22.5) // 45.0) % 8
    return COMPASS_SECTORS[idx]


def _circular_mean_deg(angles: list[float]) -> float | None:
    if not angles:
        return None
    sin_sum = sum(math.sin(math.radians(a)) for a in angles)
    cos_sum = sum(math.cos(math.radians(a)) for a in angles)
    if abs(sin_sum) < 1e-9 and abs(cos_sum) < 1e-9:
        return None
    mean_deg = math.degrees(math.atan2(sin_sum, cos_sum)) % 360.0
    return round(mean_deg, 1)


def compute_sun_path(lat: float, lon: float) -> SunPathProfile:
    """Compute exact solar noon altitude, sunrise & sunset azimuths for Solstices & Equinox."""
    events = [
        ("Summer Solstice", "June 21", 23.44),
        ("Equinox", "March 21", 0.0),
        ("Winter Solstice", "December 21", -23.44),
    ]
    phi_rad = math.radians(max(-89.0, min(89.0, lat)))
    cos_phi = max(math.cos(phi_rad), 1e-6)

    entries: list[SunPathEntry] = []
    for name, date_label, decl_deg in events:
        decl_rad = math.radians(decl_deg)
        noon_alt = max(0.0, min(90.0, 90.0 - abs(lat - decl_deg)))
        noon_dir = "South" if lat > decl_deg else ("North" if lat < decl_deg else "Zenith (Overhead)")

        cos_rise = max(-1.0, min(1.0, math.sin(decl_rad) / cos_phi))
        rise_az = math.degrees(math.acos(cos_rise))
        set_az = (360.0 - rise_az) % 360.0

        cos_ha = max(-1.0, min(1.0, -math.tan(phi_rad) * math.tan(decl_rad)))
        daylight_hrs = round((2.0 * math.degrees(math.acos(cos_ha))) / 15.0, 2)

        entries.append(
            SunPathEntry(
                event=name,
                date_label=date_label,
                declination_deg=decl_deg,
                solar_noon_altitude_deg=round(noon_alt, 1),
                noon_direction=noon_dir,
                sunrise_azimuth_deg=round(rise_az, 1),
                sunset_azimuth_deg=round(set_az, 1),
                daylight_hours=daylight_hrs,
            )
        )

    if lat >= 0:
        critical = ["West / South-West (Peak Afternoon Heat Gain)", "South (Low-Angle Winter Sun)", "Roof (High Tropical Solar Incidence)"]
        cues = [
            "Minimize unshaded West & South-West glazing; use deep vertical fins/louvers.",
            "Provide horizontal chajjas/overhangs on South facades for low-angle winter sun control.",
            "Use cool-roof SRI coatings / thermal insulation — summer noon sun is nearly overhead across India.",
        ]
        if lat < 23.44:
            cues.append(f"At {lat:.1f}°N (south of Tropic of Cancer), June noon sun sits slightly North — shade North glazing during summer peak.")
    else:
        critical = ["West / North-West (Peak Afternoon Heat Gain)", "North (Winter Sun)"]
        cues = ["Shade West/North-West openings and insulate roofs."]

    return SunPathProfile(
        latitude_deg=round(lat, 5),
        longitude_deg=round(lon, 5),
        entries=entries,
        critical_heat_gain_orientations=critical,
        passive_design_cues=cues,
    )


def summarize_climate(
    daily: list[ClimateDailyRecord],
    status: str,
    start_date: str = "",
    end_date: str = "",
    error_message: str | None = None,
) -> ClimateSummary:
    """Aggregate 12-month daily ERA5 records into annual KPIs and 12-month chart rows."""
    if not daily:
        return ClimateSummary(
            status=status,  # type: ignore[arg-type]
            start_date=start_date,
            end_date=end_date,
            error_message=error_message,
        )

    def _avg(vals: list[float]) -> float | None:
        return round(sum(vals) / len(vals), 1) if vals else None

    t_means = [r.temp_mean_c for r in daily if r.temp_mean_c is not None]
    t_maxs = [r.temp_max_c for r in daily if r.temp_max_c is not None]
    t_mins = [r.temp_min_c for r in daily if r.temp_min_c is not None]
    rh_means = [r.rh_mean_pct for r in daily if r.rh_mean_pct is not None]
    rh_maxs = [r.rh_max_pct for r in daily if r.rh_max_pct is not None]
    ws_maxs = [r.wind_speed_max_kmh for r in daily if r.wind_speed_max_kmh is not None]
    wg_maxs = [r.wind_gust_max_kmh for r in daily if r.wind_gust_max_kmh is not None]
    w_dirs = [r.wind_dir_dominant_deg for r in daily if r.wind_dir_dominant_deg is not None]
    rains = [r.precipitation_mm for r in daily if r.precipitation_mm is not None]
    rads = [r.solar_radiation_mj_m2 for r in daily if r.solar_radiation_mj_m2 is not None]
    suns = [r.sunshine_hours for r in daily if r.sunshine_hours is not None]

    sector_counter: Counter[str] = Counter(degrees_to_compass(d) for d in w_dirs)
    dom_sector = sector_counter.most_common(1)[0][0] if sector_counter else "Unknown"
    dom_deg = _circular_mean_deg(w_dirs)

    # Monthly grouping by YYYY-MM
    by_month: dict[str, list[ClimateDailyRecord]] = defaultdict(list)
    for rec in daily:
        by_month[rec.date[:7]].append(rec)

    monthly: list[MonthlyClimateSummary] = []
    for ym in sorted(by_month.keys()):
        recs = by_month[ym]
        mt_mean = [r.temp_mean_c for r in recs if r.temp_mean_c is not None]
        mt_max = [r.temp_max_c for r in recs if r.temp_max_c is not None]
        m_rh = [r.rh_mean_pct for r in recs if r.rh_mean_pct is not None]
        m_rain = [r.precipitation_mm for r in recs if r.precipitation_mm is not None]
        m_gust = [r.wind_gust_max_kmh for r in recs if r.wind_gust_max_kmh is not None]
        m_rad = [r.solar_radiation_mj_m2 for r in recs if r.solar_radiation_mj_m2 is not None]
        monthly.append(
            MonthlyClimateSummary(
                month=ym,
                temp_mean_c=_avg(mt_mean),
                temp_max_c=round(max(mt_max), 1) if mt_max else None,
                rh_mean_pct=_avg(m_rh),
                precipitation_total_mm=round(sum(m_rain), 1) if m_rain else 0.0,
                wind_gust_max_kmh=round(max(m_gust), 1) if m_gust else None,
                solar_mj_m2_mean=_avg(m_rad),
            )
        )

    return ClimateSummary(
        status=status,  # type: ignore[arg-type]
        start_date=start_date,
        end_date=end_date,
        days_count=len(daily),
        temp_mean_c=_avg(t_means),
        temp_max_c=round(max(t_maxs), 1) if t_maxs else None,
        temp_min_c=round(min(t_mins), 1) if t_mins else None,
        rh_mean_pct=_avg(rh_means),
        rh_peak_pct=round(max(rh_maxs), 1) if rh_maxs else None,
        dominant_wind_sector=dom_sector,
        dominant_wind_deg=dom_deg,
        wind_speed_mean_max_kmh=_avg(ws_maxs),
        peak_wind_gust_kmh=round(max(wg_maxs), 1) if wg_maxs else None,
        annual_rainfall_mm=round(sum(rains), 1) if rains else None,
        max_daily_rain_mm=round(max(rains), 1) if rains else None,
        mean_daily_solar_mj_m2=_avg(rads),
        mean_daily_sunshine_hrs=_avg(suns),
        monthly=monthly,
        wind_sector_counts={sec: sector_counter.get(sec, 0) for sec in COMPASS_SECTORS},
        error_message=error_message,
    )


def default_field_checklist() -> list[FieldChecklistItem]:
    """Return the exact 10 non-internet field & site-study verification items."""
    items = [
        "FMB / Survey Sketch & Exact Plot Dimensions",
        "Spot Levels & On-Site Drainage / Waterlogging History",
        "Soil Borehole Report (SBC, Water Table & Rock Depth)",
        "Actual Paved Abutting Road Width & Legal Ingress/Egress",
        "4-Side Adjacent Buildings & Nuisance Edges (Noise/Overlook)",
        "Municipal Water Supply & Pressure Headroom",
        "Sewer Invert / On-Site STP Feasibility",
        "Power Substation / HT Feeder & Transformer Space",
        "Fire-Tender Driveway Width & Turning Clearance",
        "On-Site Obstacles (Trees, Overhead HT Lines, Drains, Demolition)",
    ]
    return [FieldChecklistItem(item=label, status="Pending") for label in items]


def lookup_seismic_zone(state: str, district: str = "", city: str = "") -> SeismicZoneBaseline:
    """Resolve IS 1893 (Part 1) baseline seismic zone from bundled JSON (always Uncertain)."""
    try:
        data: dict[str, Any] = json.loads(SEISMIC_DATA_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return SeismicZoneBaseline(zone="Unknown", match_level="Data missing")

    overrides: dict[str, dict[str, str]] = data.get("district_city_overrides", {})
    for candidate in (city, district):
        key = candidate.strip().lower()
        if not key:
            continue
        for match_key, info in overrides.items():
            if match_key in key:
                return SeismicZoneBaseline(
                    zone=info["zone"],
                    match_level=f"City/District override ({match_key.title()})",
                    note=info["note"],
                )

    defaults: dict[str, dict[str, str]] = data.get("state_defaults", {})
    st_clean = state.strip()
    if st_clean:
        for st_name, info in defaults.items():
            if st_name.lower() == st_clean.lower() or st_name.lower() in st_clean.lower():
                return SeismicZoneBaseline(
                    zone=info["zone"],
                    match_level=f"State baseline ({st_name})",
                    note=info["note"],
                )

    return SeismicZoneBaseline(
        zone="Unknown",
        match_level="Unmatched",
        note="Select a pin inside India to match IS 1893 baseline state/district zone.",
    )


def analyze_site_infra(
    base_site: BaseSiteProfile,
    bundle: SiteInfraBundle,
    field_checklist: list[FieldChecklistItem] | None = None,
) -> SiteInfraReport:
    """Run pure-Python Section 3 analysis (Climate, Sun Path, Topo, Hazards, Checklist)."""
    today = today_iso()
    place = base_site.place_details
    lat = float(bundle.lat)
    lon = float(bundle.lon)

    climate = summarize_climate(
        bundle.climate_daily,
        status=bundle.climate_status,
        start_date=bundle.climate_start_date,
        end_date=bundle.climate_end_date,
        error_message=bundle.climate_error,
    )
    sun_path = compute_sun_path(lat, lon)
    seismic = lookup_seismic_zone(place.state, place.district, place.city_or_town)
    checklist = field_checklist if field_checklist else default_field_checklist()

    elev = bundle.elevation
    flood = bundle.flood
    data_gaps: list[str] = []
    friction_flags: list[SiteInfraFrictionFlag] = []

    # Climate flags (backed strictly by ERA5 data)
    if climate.status == "live":
        if climate.rh_mean_pct is not None and climate.rh_mean_pct >= 70.0 and (climate.temp_mean_c or 0.0) >= 26.0:
            friction_flags.append(
                SiteInfraFrictionFlag(
                    code="3.F1_HUMID_HEAT_STRESS",
                    title="High Humidity / Heat Stress Climate",
                    severity="Medium",
                    detail=(
                        f"12-month mean RH is {climate.rh_mean_pct:.1f}% with mean temp "
                        f"{climate.temp_mean_c:.1f}°C (peak {climate.temp_max_c:.1f}°C) — prioritize cross-ventilation & dehumidification."
                    ),
                )
            )
        if climate.peak_wind_gust_kmh is not None and climate.peak_wind_gust_kmh >= 65.0:
            friction_flags.append(
                SiteInfraFrictionFlag(
                    code="3.F1_HIGH_WIND_GUST",
                    title="High Peak Wind Gust Recorded",
                    severity="High" if climate.peak_wind_gust_kmh >= 90.0 else "Medium",
                    detail=(
                        f"ERA5 12-month peak wind gust reached {climate.peak_wind_gust_kmh:.1f} km/h — "
                        "verify IS 875 (Part 3) facade, signage & rooftop wind-load design."
                    ),
                )
            )
        if climate.max_daily_rain_mm is not None and climate.max_daily_rain_mm >= 100.0:
            friction_flags.append(
                SiteInfraFrictionFlag(
                    code="3.F1_EXTREME_RAIN_EVENT",
                    title="Extreme Single-Day Rainfall Event",
                    severity="High" if climate.max_daily_rain_mm >= 150.0 else "Medium",
                    detail=(
                        f"Peak 24-hr rainfall hit {climate.max_daily_rain_mm:.1f} mm "
                        f"(annual total {climate.annual_rainfall_mm:.0f} mm) — size stormwater drains & basement floodproofing accordingly."
                    ),
                )
            )
    else:
        data_gaps.append("ERA5 12-month climate archive unavailable — verify local weather/wind design data.")

    # Elevation / depression flag
    if elev.status == "live" and elev.pin_minus_ring_mean_m is not None:
        if elev.depression_flag or elev.pin_minus_ring_mean_m <= -2.0:
            friction_flags.append(
                SiteInfraFrictionFlag(
                    code="3.F2_LOW_LYING_DEPRESSION",
                    title="Low-Lying Site Relative to 500 m Ring",
                    severity="High" if elev.pin_minus_ring_mean_m <= -5.0 else "Medium",
                    detail=(
                        f"Copernicus DEM pin ({elev.pin_elevation_m:.1f} m) sits "
                        f"{abs(elev.pin_minus_ring_mean_m):.1f} m below 500 m ring mean ({elev.ring_mean_m:.1f} m)."
                    ),
                )
            )
    else:
        data_gaps.append("DEM elevation ring unavailable — contour survey required.")

    # Flood discharge flag
    if flood.status == "live" and flood.peak_30d_discharge_m3s is not None and flood.mean_30d_discharge_m3s is not None:
        if flood.peak_30d_discharge_m3s >= 50.0 or (
            flood.mean_30d_discharge_m3s > 1.0 and flood.peak_30d_discharge_m3s >= flood.mean_30d_discharge_m3s * 2.5
        ):
            friction_flags.append(
                SiteInfraFrictionFlag(
                    code="3.F2_RIVERINE_DISCHARGE_SPIKE",
                    title="Elevated Riverine Discharge Signal (GloFAS)",
                    severity="Medium",
                    detail=(
                        f"30-day peak GloFAS discharge ({flood.peak_30d_discharge_m3s:.1f} m³/s) vs "
                        f"mean ({flood.mean_30d_discharge_m3s:.1f} m³/s). Verify local HFL."
                    ),
                )
            )
    else:
        data_gaps.append("GloFAS river discharge unavailable for this grid cell — verify local flood/HFL records.")

    # Seismic Zone IV / V flag
    if any(z in seismic.zone for z in ("IV", "V")):
        friction_flags.append(
            SiteInfraFrictionFlag(
                code="3.F2_HIGH_SEISMIC_ZONE",
                title=f"High Seismic Baseline (Zone {seismic.zone})",
                severity="High",
                detail=f"IS 1893 baseline places this site in Zone {seismic.zone}. Confirm ductile detailing & liquefaction checks.",
            )
        )

    # Checklist completeness
    pending_items = [c.item for c in checklist if c.status == "Pending"]
    flagged_items = [c.item for c in checklist if c.status == "Issue Flagged"]
    if pending_items:
        data_gaps.append(f"{len(pending_items)}/10 Field & Site-Study checklist items still Pending.")
    if flagged_items:
        friction_flags.append(
            SiteInfraFrictionFlag(
                code="3.F3_FIELD_ISSUES_FLAGGED",
                title=f"{len(flagged_items)} Field-Study Issue(s) Flagged",
                severity="High",
                detail="Issues flagged in site checklist: " + "; ".join(flagged_items[:3]) + ("..." if len(flagged_items) > 3 else "."),
            )
        )

    era5_src = "Open-Meteo ERA5 Historical Archive (12-Month)"
    era5_ep = "Known" if climate.status == "live" else "Uncertain"
    era5_cf = "High" if climate.status == "live" else "Low"

    tracked: list[TrackedParam] = [
        TrackedParam(parameter_id="3.1_temp_mean_12m", owner="3.Physical", value=climate.temp_mean_c, unit="°C", epistemic_status=era5_ep, control_status="External", confidence=era5_cf, source=era5_src, date=today),  # type: ignore[arg-type]
        TrackedParam(parameter_id="3.1_temp_peak_12m", owner="3.Physical", value=climate.temp_max_c, unit="°C", epistemic_status=era5_ep, control_status="External", confidence=era5_cf, source=era5_src, date=today),  # type: ignore[arg-type]
        TrackedParam(parameter_id="3.1_rh_mean_12m", owner="3.Physical", value=climate.rh_mean_pct, unit="%", epistemic_status=era5_ep, control_status="External", confidence=era5_cf, source=era5_src, date=today),  # type: ignore[arg-type]
        TrackedParam(parameter_id="3.1_dominant_wind_sector", owner="3.Physical", value=climate.dominant_wind_sector, unit=None, epistemic_status=era5_ep, control_status="External", confidence=era5_cf, source=era5_src, date=today),  # type: ignore[arg-type]
        TrackedParam(parameter_id="3.1_peak_wind_gust_kmh", owner="3.Physical", value=climate.peak_wind_gust_kmh, unit="km/h", epistemic_status=era5_ep, control_status="External", confidence=era5_cf, source=era5_src, date=today),  # type: ignore[arg-type]
        TrackedParam(parameter_id="3.1_annual_rainfall_mm", owner="3.Physical", value=climate.annual_rainfall_mm, unit="mm", epistemic_status=era5_ep, control_status="External", confidence=era5_cf, source=era5_src, date=today),  # type: ignore[arg-type]
        TrackedParam(parameter_id="3.1_mean_daily_solar_mj_m2", owner="3.Physical", value=climate.mean_daily_solar_mj_m2, unit="MJ/m²", epistemic_status=era5_ep, control_status="External", confidence=era5_cf, source=era5_src, date=today),  # type: ignore[arg-type]
        TrackedParam(parameter_id="3.1_mean_daily_sunshine_hrs", owner="3.Physical", value=climate.mean_daily_sunshine_hrs, unit="hrs/day", epistemic_status=era5_ep, control_status="External", confidence=era5_cf, source=era5_src, date=today),  # type: ignore[arg-type]
        TrackedParam(parameter_id="3.1_summer_noon_sun_alt", owner="3.Physical", value=sun_path.entries[0].solar_noon_altitude_deg, unit="deg", epistemic_status="Known", control_status="External", confidence="High", source="Pure-Python Astronomical Sun-Path Math", date=today),
        TrackedParam(parameter_id="3.2_pin_elevation_m", owner="3.Physical", value=elev.pin_elevation_m, unit="m", epistemic_status="Uncertain", control_status="External", confidence="Medium" if elev.status == "live" else "Low", source="Open-Meteo Copernicus DEM 90m", date=today),
        TrackedParam(parameter_id="3.2_pin_minus_ring_mean_m", owner="3.Physical", value=elev.pin_minus_ring_mean_m, unit="m", epistemic_status="Uncertain", control_status="External", confidence="Medium" if elev.status == "live" else "Low", source="Open-Meteo Copernicus DEM 90m (500 m ring)", date=today),
        TrackedParam(parameter_id="3.2_glofas_peak_30d_discharge", owner="3.Physical", value=flood.peak_30d_discharge_m3s, unit="m³/s", epistemic_status="Uncertain", control_status="External", confidence="Medium" if flood.status == "live" else "Low", source="Open-Meteo GloFAS (~5 km)", date=today),
        TrackedParam(parameter_id="3.2_seismic_zone_baseline", owner="3.Physical", value=seismic.zone, unit=None, epistemic_status="Uncertain", control_status="External", confidence="Medium" if seismic.match_level != "Unmatched" else "Low", source=seismic.source, date=today),
        TrackedParam(parameter_id="3.3_field_checklist_verified", owner="3.Physical", value=sum(1 for c in checklist if c.status == "Verified"), unit="/10 items", epistemic_status="Known" if not pending_items else "Uncertain", control_status="Controllable", confidence="High" if not pending_items else "Low", source="Field & Site-Study Checklist", date=today),
    ]

    return SiteInfraReport(
        climate=climate,
        sun_path=sun_path,
        elevation=elev,
        flood=flood,
        seismic=seismic,
        field_checklist=checklist,
        data_gaps=data_gaps,
        friction_flags=friction_flags,
        api_health=bundle.api_health,
        tracked_params=tracked,
    )
