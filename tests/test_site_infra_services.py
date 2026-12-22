"""Mocked unit tests for Open-Meteo Archive, Elevation, and Flood services."""

from __future__ import annotations

from unittest.mock import Mock, patch

import requests

from services.site_infra import (
    fetch_climate_archive,
    fetch_elevation_ring,
    fetch_flood_discharge,
)


def _mock_resp(payload: object) -> Mock:
    r = Mock()
    r.status_code = 200
    r.json.return_value = payload
    r.raise_for_status.return_value = None
    return r


def test_fetch_climate_archive_live_and_fallback() -> None:
    payload = {
        "daily": {
            "time": ["2026-12-16", "2026-12-17"],
            "temperature_2m_max": [29.0, 30.0],
            "temperature_2m_min": [20.0, 21.0],
            "temperature_2m_mean": [24.0, 25.0],
            "relative_humidity_2m_mean": [70.0, 72.0],
            "relative_humidity_2m_max": [85.0, 88.0],
            "wind_speed_10m_max": [18.0, 20.0],
            "wind_gusts_10m_max": [32.0, 36.0],
            "wind_direction_10m_dominant": [90.0, 110.0],
            "precipitation_sum": [0.0, 4.5],
            "shortwave_radiation_sum": [17.5, 16.2],
            "sunshine_duration": [36000.0, 32400.0],
        }
    }
    with patch("services.site_infra.requests.get", return_value=_mock_resp(payload)):
        recs, _, _, status, err, health = fetch_climate_archive(17.7185, 83.3315)
    assert status == "live"
    assert err is None
    assert health.status == "live"
    assert len(recs) == 2
    assert recs[0].sunshine_hours == 10.0

    with patch("services.site_infra.requests.get", side_effect=requests.exceptions.Timeout("timeout")):
        recs_fb, _, _, status_fb, err_fb, health_fb = fetch_climate_archive(17.7185, 83.3315)
    assert status_fb == "fallback"
    assert recs_fb == []
    assert err_fb is not None
    assert health_fb.status == "fallback"


def test_fetch_elevation_ring_live_and_fallback() -> None:
    with patch("services.site_infra.requests.get", return_value=_mock_resp({"elevation": [10.0, 14.0, 14.0, 14.0, 14.0]})):
        sig, health = fetch_elevation_ring(17.7185, 83.3315)
    assert health.status == "live"
    assert sig.pin_minus_ring_mean_m == -4.0
    assert sig.depression_flag is True

    with patch("services.site_infra.requests.get", side_effect=requests.exceptions.Timeout("timeout")):
        sig_fb, health_fb = fetch_elevation_ring(17.7185, 83.3315)
    assert health_fb.status == "fallback"
    assert sig_fb.pin_elevation_m is None


def test_fetch_flood_discharge_live_and_fallback() -> None:
    times = [f"2026-12-{i:02d}" for i in range(1, 15)]
    vals = [2.0] * 6 + [10.0] + [3.0] * 7
    with patch("services.site_infra.requests.get", return_value=_mock_resp({"daily": {"time": times, "river_discharge": vals}})):
        sig, health = fetch_flood_discharge(22.5726, 88.3639)
    assert health.status == "live"
    assert sig.peak_30d_discharge_m3s == 10.0
    assert sig.peak_7d_forecast_m3s == 3.0

    with patch("services.site_infra.requests.get", side_effect=requests.exceptions.ConnectionError("offline")):
        sig_fb, health_fb = fetch_flood_discharge(22.5726, 88.3639)
    assert health_fb.status == "fallback"
    assert sig_fb.peak_30d_discharge_m3s is None
