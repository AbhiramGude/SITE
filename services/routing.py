"""HeiGIT OpenRouteService v2 isochrones service with network-adjusted radial fallback.

Note (Nov 2026): OpenRouteService retired api.openrouteservice.org in favor of
https://api.heigit.org/openrouteservice/v2/isochrones/{profile}.
"""

from __future__ import annotations

import math
import time
from typing import Any

import requests

from schemas.metadata import TrackedParam, today_iso
from schemas.urban import ApiServiceStatus, CatchmentZone, CatchmentZones

HEIGIT_ISOCHRONE_BASE_URL = "https://api.heigit.org/openrouteservice/v2/isochrones"
DEFAULT_TIMEOUT_SECONDS = 12
RADIAL_VERTICES = 36
NETWORK_TORTUOSITY_FACTOR = 0.65

FALLBACK_RADII_KM: dict[tuple[str, int], float] = {
    ("walk", 5): 0.35,
    ("walk", 10): 0.70,
    ("drive", 15): 3.50,
    ("drive", 30): 7.50,
    ("drive", 45): 12.00,
}


def _make_radial_geojson(lat: float, lon: float, radius_km: float, vertices: int = RADIAL_VERTICES) -> dict[str, Any]:
    """Generate a closed GeoJSON Polygon approximating a circle of radius_km."""
    earth_radius_km = 6371.0
    lat_rad = math.radians(lat)
    cos_lat = max(math.cos(lat_rad), 1e-6)
    ring: list[list[float]] = []
    for i in range(vertices):
        bearing = 2.0 * math.pi * i / vertices
        d_lat = (radius_km / earth_radius_km) * math.cos(bearing)
        d_lon = (radius_km / earth_radius_km) * math.sin(bearing) / cos_lat
        pt_lat = lat + math.degrees(d_lat)
        pt_lon = lon + math.degrees(d_lon)
        ring.append([round(pt_lon, 6), round(pt_lat, 6)])
    ring.append(ring[0])
    return {"type": "Polygon", "coordinates": [ring]}


def _build_radial_zone(lat: float, lon: float, mode: str, minutes: int) -> CatchmentZone:
    radius_km = FALLBACK_RADII_KM[(mode, minutes)]
    area_sqkm = round(math.pi * (radius_km ** 2) * NETWORK_TORTUOSITY_FACTOR, 3)
    return CatchmentZone(
        label=f"{minutes}-Min {'Walk' if mode == 'walk' else 'Drive'}",
        mode="walk" if mode == "walk" else "drive",
        minutes=minutes,
        geojson=_make_radial_geojson(lat, lon, radius_km),
        area_sqkm=area_sqkm,
        is_measured=False,
    )


def _fetch_ors_profile(
    lat: float,
    lon: float,
    profile: str,
    ranges_sec: list[int],
    api_key: str,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> dict[int, tuple[dict[str, Any], float]]:
    """POST to HeiGIT ORS v2 isochrones endpoint and return {seconds: (geometry, area_sqkm)}."""
    url = f"{HEIGIT_ISOCHRONE_BASE_URL}/{profile}"
    headers = {
        "Authorization": api_key.strip(),
        "Content-Type": "application/json",
        "Accept": "application/json, application/geo+json",
    }
    payload = {
        "locations": [[lon, lat]],  # ORS expects [lon, lat].
        "range": ranges_sec,
        "attributes": ["area"],
    }
    response = requests.post(url, json=payload, headers=headers, timeout=timeout)
    response.raise_for_status()
    data = response.json()
    features = data.get("features") if isinstance(data, dict) else None
    if not isinstance(features, list) or not features:
        raise ValueError("HeiGIT ORS returned no isochrone features.")

    parsed: dict[int, tuple[dict[str, Any], float]] = {}
    for feat in features:
        if not isinstance(feat, dict):
            continue
        props = feat.get("properties") or {}
        geom = feat.get("geometry") or {}
        sec_val = props.get("value")
        area_sqm = props.get("area")
        if sec_val is None or not geom:
            continue
        minutes_key = int(round(float(sec_val)))
        area_sqkm = round(float(area_sqm) / 1_000_000.0, 3) if area_sqm is not None else 0.0
        parsed[minutes_key] = (geom, area_sqkm)
    return parsed


def fetch_catchments(
    lat: float,
    lon: float,
    ors_api_key: str | None = None,
    include_45m: bool = True,
    peak_penalty_pct: float = 30.0,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> tuple[CatchmentZones, ApiServiceStatus]:
    """Fetch measured walk/drive isochrones from HeiGIT ORS v2 or radial fallback."""
    t0 = time.perf_counter()
    cleaned_key = (ors_api_key or "").strip()

    peak_param = TrackedParam(
        parameter_id="1.2_peak_vs_offpeak_penalty",
        owner="1.Urban",
        value=round(float(peak_penalty_pct), 1),
        unit="%",
        epistemic_status="Uncertain",
        control_status="External",
        confidence="Low",
        source="Editable Urban Congestion Baseline (Verify Field Travel Times)",
        date=today_iso(),
    )

    if not cleaned_key:
        latency_ms = int((time.perf_counter() - t0) * 1000)
        zones = CatchmentZones(
            walk_5m=_build_radial_zone(lat, lon, "walk", 5),
            walk_10m=_build_radial_zone(lat, lon, "walk", 10),
            drive_15m=_build_radial_zone(lat, lon, "drive", 15),
            drive_30m=_build_radial_zone(lat, lon, "drive", 30),
            drive_45m=_build_radial_zone(lat, lon, "drive", 45) if include_45m else None,
            routing_mode="Estimated (Radial Fallback)",
            peak_vs_offpeak_penalty_pct=peak_param,
        )
        return zones, ApiServiceStatus(
            service="HeiGIT ORS Isochrones",
            status="fallback",
            endpoint=HEIGIT_ISOCHRONE_BASE_URL,
            latency_ms=latency_ms,
            message="No ORS_API_KEY configured — using network-adjusted radial fallback (0.65 factor).",
        )

    drive_ranges = [900, 1800, 2700] if include_45m else [900, 1800]
    try:
        walk_data = _fetch_ors_profile(lat, lon, "foot-walking", [300, 600], cleaned_key, timeout)
        drive_data = _fetch_ors_profile(lat, lon, "driving-car", drive_ranges, cleaned_key, timeout)
        latency_ms = int((time.perf_counter() - t0) * 1000)

        def _make_measured(data: dict[int, tuple[dict[str, Any], float]], mode: str, minutes: int) -> CatchmentZone:
            sec = minutes * 60
            if sec not in data:
                return _build_radial_zone(lat, lon, mode, minutes)
            geom, area_sqkm = data[sec]
            return CatchmentZone(
                label=f"{minutes}-Min {'Walk' if mode == 'walk' else 'Drive'}",
                mode="walk" if mode == "walk" else "drive",
                minutes=minutes,
                geojson=geom,
                area_sqkm=area_sqkm,
                is_measured=True,
            )

        walk_5m = _make_measured(walk_data, "walk", 5)
        walk_10m = _make_measured(walk_data, "walk", 10)
        drive_15m = _make_measured(drive_data, "drive", 15)
        drive_30m = _make_measured(drive_data, "drive", 30)
        drive_45m = _make_measured(drive_data, "drive", 45) if include_45m else None

        all_measured = all(
            z.is_measured for z in (walk_5m, walk_10m, drive_15m, drive_30m)
        )
        zones = CatchmentZones(
            walk_5m=walk_5m,
            walk_10m=walk_10m,
            drive_15m=drive_15m,
            drive_30m=drive_30m,
            drive_45m=drive_45m,
            routing_mode="Measured (HeiGIT ORS)" if all_measured else "Estimated (Radial Fallback)",
            peak_vs_offpeak_penalty_pct=peak_param,
        )
        return zones, ApiServiceStatus(
            service="HeiGIT ORS Isochrones",
            status="live" if all_measured else "partial",
            endpoint=HEIGIT_ISOCHRONE_BASE_URL,
            latency_ms=latency_ms,
            message="Measured walk (5/10m) & drive (15/30/45m) isochrones via HeiGIT ORS v2."
            if all_measured
            else "Partial ORS response; missing slices filled with radial fallback.",
        )
    except (requests.exceptions.RequestException, ValueError, KeyError, TypeError) as exc:
        latency_ms = int((time.perf_counter() - t0) * 1000)
        zones = CatchmentZones(
            walk_5m=_build_radial_zone(lat, lon, "walk", 5),
            walk_10m=_build_radial_zone(lat, lon, "walk", 10),
            drive_15m=_build_radial_zone(lat, lon, "drive", 15),
            drive_30m=_build_radial_zone(lat, lon, "drive", 30),
            drive_45m=_build_radial_zone(lat, lon, "drive", 45) if include_45m else None,
            routing_mode="Estimated (Radial Fallback)",
            peak_vs_offpeak_penalty_pct=peak_param,
        )
        return zones, ApiServiceStatus(
            service="HeiGIT ORS Isochrones",
            status="fallback",
            endpoint=HEIGIT_ISOCHRONE_BASE_URL,
            latency_ms=latency_ms,
            message=f"HeiGIT ORS unavailable ({exc}) — using network-adjusted radial fallback.",
        )
