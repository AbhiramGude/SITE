"""TomTom Traffic Flow Segment Data API & raster tile layer helper (with OSM fallback)."""

from __future__ import annotations

import time

import requests

from schemas.urban import ApiServiceStatus, CongestionLabel, LiveTrafficMetrics

TOMTOM_FLOW_SEGMENT_URL = "https://api.tomtom.com/traffic/services/4/flowSegmentData/relative0/10/json"
TOMTOM_FLOW_TILE_TEMPLATE = "https://api.tomtom.com/traffic/map/4/tile/flow/relative0/{z}/{x}/{y}.png?key={key}"
DEFAULT_TIMEOUT_SECONDS = 12


def tomtom_traffic_tile_url(api_key: str) -> str:
    """Return transparent TomTom live Traffic Flow raster tile URL template."""
    return TOMTOM_FLOW_TILE_TEMPLATE.format(z="{z}", x="{x}", y="{y}", key=api_key.strip())


def classify_congestion(congestion_ratio: float | None) -> CongestionLabel:
    """Classify congestion ratio = 1 - (currentSpeed / freeFlowSpeed)."""
    if congestion_ratio is None:
        return "Unknown"
    if congestion_ratio < 0.15:
        return "Free Flow"
    if congestion_ratio <= 0.35:
        return "Moderate Congestion"
    return "Heavy Congestion"


def fetch_live_traffic(
    lat: float,
    lon: float,
    tomtom_api_key: str | None = None,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> tuple[LiveTrafficMetrics, ApiServiceStatus]:
    """Fetch live road speed & congestion ratio at (lat, lon) via TomTom Traffic API."""
    t0 = time.perf_counter()
    cleaned_key = (tomtom_api_key or "").strip()

    if not cleaned_key:
        return (
            LiveTrafficMetrics(
                status="fallback",
                congestion_label="Unknown",
                source="OSM Proxy — Add Free TomTom Key for Live Traffic",
                error_message="No TOMTOM_API_KEY configured.",
            ),
            ApiServiceStatus(
                service="TomTom Traffic API",
                status="fallback",
                endpoint=TOMTOM_FLOW_SEGMENT_URL,
                latency_ms=0,
                message="No TOMTOM_API_KEY set — showing OSM signal/crossing/road conflict proxy.",
            ),
        )

    try:
        resp = requests.get(
            TOMTOM_FLOW_SEGMENT_URL,
            params={"point": f"{lat:.6f},{lon:.6f}", "key": cleaned_key},
            headers={"User-Agent": "SiteScope-v2-Urban/1.0"},
            timeout=timeout,
        )
        resp.raise_for_status()
        payload = resp.json()
        seg = payload.get("flowSegmentData") if isinstance(payload, dict) else None
        if not isinstance(seg, dict):
            raise ValueError("Missing 'flowSegmentData' in TomTom response.")
    except (requests.exceptions.RequestException, ValueError) as exc:
        latency_ms = int((time.perf_counter() - t0) * 1000)
        return (
            LiveTrafficMetrics(
                status="error",
                congestion_label="Unknown",
                source="TomTom Traffic API (Error — Using OSM Proxy)",
                error_message=str(exc),
            ),
            ApiServiceStatus(
                service="TomTom Traffic API",
                status="error",
                endpoint=TOMTOM_FLOW_SEGMENT_URL,
                latency_ms=latency_ms,
                message=f"TomTom API error ({exc}) — showing OSM proxy.",
            ),
        )

    latency_ms = int((time.perf_counter() - t0) * 1000)
    cur_speed = float(seg["currentSpeed"]) if seg.get("currentSpeed") is not None else None
    free_speed = float(seg["freeFlowSpeed"]) if seg.get("freeFlowSpeed") is not None else None
    ratio: float | None = None
    if cur_speed is not None and free_speed is not None and free_speed > 0:
        ratio = round(max(0.0, min(1.0, 1.0 - (cur_speed / free_speed))), 2)
    label = classify_congestion(ratio)

    metrics = LiveTrafficMetrics(
        status="live",
        current_speed_kmh=round(cur_speed, 1) if cur_speed is not None else None,
        free_flow_speed_kmh=round(free_speed, 1) if free_speed is not None else None,
        current_travel_time_s=int(seg["currentTravelTime"]) if seg.get("currentTravelTime") is not None else None,
        free_flow_travel_time_s=int(seg["freeFlowTravelTime"]) if seg.get("freeFlowTravelTime") is not None else None,
        road_closure=bool(seg.get("roadClosure", False)),
        confidence=round(float(seg["confidence"]), 2) if seg.get("confidence") is not None else None,
        congestion_ratio=ratio,
        congestion_label=label,
        source="TomTom Traffic Flow Segment API v4",
        error_message=None,
    )
    pct_str = f"{ratio * 100:.0f}% delay" if ratio is not None else "n/a"
    return (
        metrics,
        ApiServiceStatus(
            service="TomTom Traffic API",
            status="live",
            endpoint=TOMTOM_FLOW_SEGMENT_URL,
            latency_ms=latency_ms,
            message=f"{label} ({cur_speed:.0f}/{free_speed:.0f} km/h, {pct_str})."
            if cur_speed is not None and free_speed is not None
            else f"{label} ({pct_str}).",
        ),
    )
