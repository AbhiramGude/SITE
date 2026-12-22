"""Concurrent free, keyless Open-Meteo service for Section 3 (Climate, Elevation & Flood).

Endpoints (timeout <= 12s each):
  - Open-Meteo ERA5 Historical Archive (12 months): https://archive-api.open-meteo.com/v1/archive
  - Open-Meteo Elevation (Copernicus DEM 90 m):     https://api.open-meteo.com/v1/elevation
  - Open-Meteo Flood (GloFAS ~5 km grid):           https://flood-api.open-meteo.com/v1/flood
"""

from __future__ import annotations

import datetime as dt
import math
import time
from concurrent.futures import ThreadPoolExecutor

import requests

from schemas.site_infra import (
    ClimateDailyRecord,
    ElevationRingSignal,
    FloodDischargePoint,
    FloodDischargeSignal,
    SiteInfraBundle,
)
from schemas.urban import ApiServiceStatus

ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
ELEVATION_URL = "https://api.open-meteo.com/v1/elevation"
FLOOD_URL = "https://flood-api.open-meteo.com/v1/flood"
DEFAULT_TIMEOUT_SECONDS = 12
RING_OFFSET_M = 500.0

ARCHIVE_DAILY_VARS = (
    "temperature_2m_max",
    "temperature_2m_min",
    "temperature_2m_mean",
    "relative_humidity_2m_mean",
    "relative_humidity_2m_max",
    "wind_speed_10m_max",
    "wind_gusts_10m_max",
    "wind_direction_10m_dominant",
    "precipitation_sum",
    "shortwave_radiation_sum",
    "sunshine_duration",
)


def _ring_offsets(lat: float, lon: float, offset_m: float = RING_OFFSET_M) -> tuple[str, str]:
    d_lat = offset_m / 111_320.0
    cos_lat = max(math.cos(math.radians(lat)), 1e-6)
    d_lon = offset_m / (111_320.0 * cos_lat)
    lats = [lat, lat + d_lat, lat - d_lat, lat, lat]
    lons = [lon, lon, lon, lon + d_lon, lon - d_lon]
    return ",".join(f"{x:.6f}" for x in lats), ",".join(f"{y:.6f}" for y in lons)


def _val_at(arr: list[object], idx: int) -> float | None:
    if idx >= len(arr) or arr[idx] is None:
        return None
    try:
        return float(arr[idx])  # type: ignore[arg-type]
    except (TypeError, ValueError):
        return None


def fetch_climate_archive(
    lat: float,
    lon: float,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> tuple[list[ClimateDailyRecord], str, str, str, str | None, ApiServiceStatus]:
    """Fetch last completed 365 days of ERA5 daily climate, wind, humidity, rain & solar."""
    end_date = dt.date.today() - dt.timedelta(days=5)
    start_date = end_date - dt.timedelta(days=364)
    start_s = start_date.isoformat()
    end_s = end_date.isoformat()

    t0 = time.perf_counter()
    try:
        resp = requests.get(
            ARCHIVE_URL,
            params={
                "latitude": f"{lat:.6f}",
                "longitude": f"{lon:.6f}",
                "start_date": start_s,
                "end_date": end_s,
                "timezone": "auto",
                "daily": ",".join(ARCHIVE_DAILY_VARS),
            },
            headers={"User-Agent": "SiteScope-v2-Physical/1.0"},
            timeout=timeout,
        )
        resp.raise_for_status()
        daily = resp.json().get("daily") or {}
        times = daily.get("time") or []
        if not isinstance(times, list) or not times:
            raise ValueError("Archive API returned empty daily series.")
    except (requests.exceptions.RequestException, ValueError) as exc:
        ms = int((time.perf_counter() - t0) * 1000)
        return (
            [],
            start_s,
            end_s,
            "fallback",
            str(exc),
            ApiServiceStatus(
                service="Open-Meteo ERA5 Archive",
                status="fallback",
                endpoint=ARCHIVE_URL,
                latency_ms=ms,
                message=f"Unavailable ({exc}).",
            ),
        )

    ms = int((time.perf_counter() - t0) * 1000)
    t_max = daily.get("temperature_2m_max") or []
    t_min = daily.get("temperature_2m_min") or []
    t_mean = daily.get("temperature_2m_mean") or []
    rh_mean = daily.get("relative_humidity_2m_mean") or []
    rh_max = daily.get("relative_humidity_2m_max") or []
    ws_max = daily.get("wind_speed_10m_max") or []
    wg_max = daily.get("wind_gusts_10m_max") or []
    w_dir = daily.get("wind_direction_10m_dominant") or []
    precip = daily.get("precipitation_sum") or []
    sw_rad = daily.get("shortwave_radiation_sum") or []
    sun_s = daily.get("sunshine_duration") or []

    records: list[ClimateDailyRecord] = []
    for idx, d_str in enumerate(times):
        sun_sec = _val_at(sun_s, idx)
        records.append(
            ClimateDailyRecord(
                date=str(d_str),
                temp_max_c=_val_at(t_max, idx),
                temp_min_c=_val_at(t_min, idx),
                temp_mean_c=_val_at(t_mean, idx),
                rh_mean_pct=_val_at(rh_mean, idx),
                rh_max_pct=_val_at(rh_max, idx),
                wind_speed_max_kmh=_val_at(ws_max, idx),
                wind_gust_max_kmh=_val_at(wg_max, idx),
                wind_dir_dominant_deg=_val_at(w_dir, idx),
                precipitation_mm=_val_at(precip, idx),
                solar_radiation_mj_m2=_val_at(sw_rad, idx),
                sunshine_hours=round(sun_sec / 3600.0, 2) if sun_sec is not None else None,
            )
        )

    return (
        records,
        start_s,
        end_s,
        "live",
        None,
        ApiServiceStatus(
            service="Open-Meteo ERA5 Archive",
            status="live",
            endpoint=ARCHIVE_URL,
            latency_ms=ms,
            message=f"{len(records)} daily records ({start_s} → {end_s}).",
        ),
    )


def fetch_elevation_ring(
    lat: float,
    lon: float,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> tuple[ElevationRingSignal, ApiServiceStatus]:
    """Fetch pin + 4 cardinal ~500 m elevations from Open-Meteo Copernicus DEM 90 m."""
    lats, lons = _ring_offsets(lat, lon)
    t0 = time.perf_counter()
    try:
        resp = requests.get(
            ELEVATION_URL,
            params={"latitude": lats, "longitude": lons},
            headers={"User-Agent": "SiteScope-v2-Physical/1.0"},
            timeout=timeout,
        )
        resp.raise_for_status()
        elevs = resp.json().get("elevation")
        if not isinstance(elevs, list) or len(elevs) < 5:
            raise ValueError("Elevation API returned fewer than 5 points.")
    except (requests.exceptions.RequestException, ValueError) as exc:
        ms = int((time.perf_counter() - t0) * 1000)
        return (
            ElevationRingSignal(status="fallback", error_message=str(exc)),
            ApiServiceStatus(
                service="Open-Meteo Elevation",
                status="fallback",
                endpoint=ELEVATION_URL,
                latency_ms=ms,
                message=f"Unavailable ({exc}) — verify levels via site survey.",
            ),
        )

    ms = int((time.perf_counter() - t0) * 1000)
    pin_m, n_m, s_m, e_m, w_m = (round(float(v), 1) for v in elevs[:5])
    ring_vals = [n_m, s_m, e_m, w_m]
    ring_mean = round(sum(ring_vals) / 4.0, 1)
    delta = round(pin_m - ring_mean, 1)
    relief = round(max([pin_m, *ring_vals]) - min([pin_m, *ring_vals]), 1)

    return (
        ElevationRingSignal(
            status="live",
            pin_elevation_m=pin_m,
            north_500m_m=n_m,
            south_500m_m=s_m,
            east_500m_m=e_m,
            west_500m_m=w_m,
            ring_mean_m=ring_mean,
            pin_minus_ring_mean_m=delta,
            relief_range_m=relief,
            depression_flag=(delta <= -2.0),
        ),
        ApiServiceStatus(
            service="Open-Meteo Elevation",
            status="live",
            endpoint=ELEVATION_URL,
            latency_ms=ms,
            message=f"Pin {pin_m:.1f} m · Ring {ring_mean:.1f} m (Δ {delta:+.1f} m).",
        ),
    )


def fetch_flood_discharge(
    lat: float,
    lon: float,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> tuple[FloodDischargeSignal, ApiServiceStatus]:
    """Fetch GloFAS river discharge (past 30 days + 7-day forecast) via Open-Meteo Flood API."""
    t0 = time.perf_counter()
    try:
        resp = requests.get(
            FLOOD_URL,
            params={
                "latitude": f"{lat:.6f}",
                "longitude": f"{lon:.6f}",
                "daily": "river_discharge",
                "past_days": 30,
                "forecast_days": 7,
            },
            headers={"User-Agent": "SiteScope-v2-Physical/1.0"},
            timeout=timeout,
        )
        resp.raise_for_status()
        daily = resp.json().get("daily") or {}
        times = daily.get("time") or []
        vals = daily.get("river_discharge") or []
        if not isinstance(times, list) or not isinstance(vals, list) or not times:
            raise ValueError("Flood API returned no daily discharge series.")
    except (requests.exceptions.RequestException, ValueError) as exc:
        ms = int((time.perf_counter() - t0) * 1000)
        return (
            FloodDischargeSignal(status="fallback", error_message=str(exc)),
            ApiServiceStatus(
                service="Open-Meteo Flood (GloFAS)",
                status="fallback",
                endpoint=FLOOD_URL,
                latency_ms=ms,
                message=f"Unavailable ({exc}).",
            ),
        )

    ms = int((time.perf_counter() - t0) * 1000)
    points = [
        FloodDischargePoint(date=str(dt_s), discharge_m3s=round(float(v), 2))
        for dt_s, v in zip(times, vals)
        if v is not None
    ]
    if not points:
        return (
            FloodDischargeSignal(status="fallback", error_message="No non-null GloFAS discharge values at this coastal/grid cell."),
            ApiServiceStatus(
                service="Open-Meteo Flood (GloFAS)",
                status="fallback",
                endpoint=FLOOD_URL,
                latency_ms=ms,
                message="No non-null GloFAS river discharge at this grid cell.",
            ),
        )

    past_pts = points[:-7] if len(points) > 7 else points
    fcst_pts = points[-7:] if len(points) > 7 else points
    latest = past_pts[-1].discharge_m3s
    peak_30d = max(p.discharge_m3s for p in past_pts)
    mean_30d = round(sum(p.discharge_m3s for p in past_pts) / len(past_pts), 2)
    peak_fcst = max(p.discharge_m3s for p in fcst_pts)

    return (
        FloodDischargeSignal(
            status="live",
            latest_discharge_m3s=latest,
            peak_30d_discharge_m3s=peak_30d,
            mean_30d_discharge_m3s=mean_30d,
            peak_7d_forecast_m3s=peak_fcst,
            series=points,
        ),
        ApiServiceStatus(
            service="Open-Meteo Flood (GloFAS)",
            status="live",
            endpoint=FLOOD_URL,
            latency_ms=ms,
            message=f"Latest {latest:.1f} m³/s · 30d peak {peak_30d:.1f} m³/s.",
        ),
    )


def fetch_site_infra_signals(lat: float, lon: float) -> SiteInfraBundle:
    """Fetch ERA5 12-mo Climate, Elevation Ring & GloFAS Flood concurrently."""
    with ThreadPoolExecutor(max_workers=3) as pool:
        f_clim = pool.submit(fetch_climate_archive, lat, lon)
        f_elev = pool.submit(fetch_elevation_ring, lat, lon)
        f_flood = pool.submit(fetch_flood_discharge, lat, lon)

        daily, start_s, end_s, c_status, c_err, clim_h = f_clim.result()
        elev, elev_h = f_elev.result()
        flood, flood_h = f_flood.result()

    return SiteInfraBundle(
        lat=lat,
        lon=lon,
        climate_status=c_status,  # type: ignore[arg-type]
        climate_start_date=start_s,
        climate_end_date=end_s,
        climate_daily=daily,
        climate_error=c_err,
        elevation=elev,
        flood=flood,
        api_health=[clim_h, elev_h, flood_h],
    )
