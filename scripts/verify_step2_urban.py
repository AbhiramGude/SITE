"""Live 2-location verification script for Step 2 (Urban Infrastructure & Accessibility).

Compares Visakhapatnam Beach Road (17.7185, 83.3315) vs Bengaluru Indiranagar (12.9784, 77.6408).
Reads ORS_API_KEY from .streamlit/secrets.toml or environment if present.
"""

from __future__ import annotations

import os
import sys
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from engine.urban import analyze_urban_section
from schemas.metadata import TrackedParam, today_iso
from schemas.parcel import BaseSiteProfile, PlaceDetails
from services.urban_fetcher import fetch_urban_context


def _load_secret(name: str) -> str:
    env_key = os.environ.get(name, "").strip()
    if env_key:
        return env_key
    secrets_path = ROOT / ".streamlit" / "secrets.toml"
    if secrets_path.exists():
        with secrets_path.open("rb") as fh:
            data = tomllib.load(fh)
        return str(data.get(name, "")).strip()
    return ""


def _make_profile(label: str, lat: float, lon: float) -> BaseSiteProfile:
    today = today_iso()
    return BaseSiteProfile(
        site_label=label,
        latitude=TrackedParam(
            parameter_id="0.1_latitude",
            owner="0.Base",
            value=lat,
            unit="deg",
            epistemic_status="Known",
            control_status="Controllable",
            confidence="High",
            source="Diagnostic Script",
            date=today,
        ),
        longitude=TrackedParam(
            parameter_id="0.1_longitude",
            owner="0.Base",
            value=lon,
            unit="deg",
            epistemic_status="Known",
            control_status="Controllable",
            confidence="High",
            source="Diagnostic Script",
            date=today,
        ),
        plot_area_sqm=TrackedParam(
            parameter_id="0.2_plot_area",
            owner="0.Base",
            value=None,
            unit="sq.m",
            epistemic_status="Uncertain",
            control_status="Controllable",
            confidence="Low",
            source="Not Entered",
            date=today,
        ),
        place_details=PlaceDetails(city_or_town=label, geocode_status="manual"),
    )


def main() -> None:
    ors_key = _load_secret("ORS_API_KEY")
    tomtom_key = _load_secret("TOMTOM_API_KEY")
    worldpop_key = _load_secret("WORLDPOP_API_KEY")
    print(f"ORS_API_KEY loaded: {'YES' if ors_key else 'NO (radial fallback)'}")
    print(f"TOMTOM_API_KEY loaded: {'YES' if tomtom_key else 'NO (OSM proxy)'}")
    print(f"WORLDPOP_API_KEY loaded: {'YES' if worldpop_key else 'NO (public anonymous)'}")
    locations = [
        ("Visakhapatnam Beach Road", 17.7185, 83.3315),
        ("Bengaluru Indiranagar", 12.9784, 77.6408),
    ]
    for label, lat, lon in locations:
        print("\n" + "=" * 72)
        print(f"LOCATION: {label} ({lat}, {lon})")
        print("=" * 72)
        ctx = fetch_urban_context(
            lat,
            lon,
            ors_api_key=ors_key or None,
            tomtom_api_key=tomtom_key or None,
            worldpop_api_key=worldpop_key or None,
        )
        report = analyze_urban_section(_make_profile(label, lat, lon), ctx)
        cz = report.accessibility.catchments
        wp = report.trajectory.population.demographics
        lt = report.accessibility.traffic.live_traffic
        stock = report.trajectory.stock_and_anchors
        rh = report.accessibility.road_hierarchy_counts
        print(f"Routing mode     : {cz.routing_mode}")
        print(f"Walk 5m / 10m    : {cz.walk_5m.area_sqkm:.3f} km² / {cz.walk_10m.area_sqkm:.3f} km²")
        print(f"Drive 15m / 30m  : {cz.drive_15m.area_sqkm:.3f} km² / {cz.drive_30m.area_sqkm:.3f} km²")
        print(f"WorldPop v3      : status={wp.status}, pop={wp.total_population}, density={wp.population_density}, median_age={wp.median_age}, dep={wp.dependency_ratio_total}, growth={wp.annual_growth_rate_pct}%/yr")
        print(f"Res / Daytime Pop: {report.trajectory.population.resident_pop_15m.value:,} ({report.trajectory.population.resident_pop_15m.epistemic_status}) / {report.trajectory.population.daytime_floating_pop_est.value:,} ({report.trajectory.population.daytime_floating_pop_est.epistemic_status})")
        print(f"Traffic          : status={lt.status}, label={lt.congestion_label}, speed={lt.current_speed_kmh}/{lt.free_flow_speed_kmh}")
        print(f"Shops (500/2500) : {stock.shops_retail.within_500m} / {stock.shops_retail.within_2500m}")
        print(f"Offices(500/2500): {stock.offices_it_parks.within_500m} / {stock.offices_it_parks.within_2500m}")
        print(f"Hosp. (500/2500) : {stock.hospitals_clinics.within_500m} / {stock.hospitals_clinics.within_2500m}")
        print(f"Transit 800/2500 : {report.accessibility.transit.transit_stops_800m} / {report.accessibility.transit.transit_stops_2500m}")
        print(f"Nearest Macro Rd : {report.accessibility.nearest_mapped_road_name} ({report.accessibility.nearest_mapped_road_class})")
        print(f"Road Hierarchy   : trunk={rh.trunk} primary={rh.primary} secondary={rh.secondary} tertiary={rh.tertiary} res={rh.residential}")
        print(f"Connectivity Idx : {report.accessibility.network_connectivity_index.value}/100 ({report.accessibility.walkability.block_permeability_level})")
        print(f"Barriers (1 km)  : {len(report.accessibility.walkability.barrier_severances)}")
        print(f"Signals / Xings  : {report.accessibility.traffic.traffic_signals_1km} / {report.accessibility.traffic.railway_level_crossings_2km}")
        print(f"Intrinsic OSM    : {ctx.intrinsic_osm_assets}")
        print("API Health:")
        for h in report.api_health:
            print(f"  - {h.service}: {h.status} ({h.latency_ms} ms) — {h.message}")


if __name__ == "__main__":
    main()
