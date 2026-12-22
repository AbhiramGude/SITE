"""Mocked unit tests for HeiGIT ORS routing, Overpass mirrors, and Gemini research."""

from __future__ import annotations

from unittest.mock import MagicMock, Mock, patch

import requests

from services.osm_urban import OVERPASS_MIRRORS, fetch_osm_urban
from services.population import WORLDPOP_V3_BASE_URL, fetch_worldpop_demographics
from services.routing import HEIGIT_ISOCHRONE_BASE_URL, fetch_catchments
from services.traffic import classify_congestion, fetch_live_traffic, tomtom_traffic_tile_url
from services.urban_research import DEFAULT_GEMINI_MODEL, FALLBACK_GEMINI_MODEL, research_area_trajectory


def _mock_resp(payload: object, status_code: int = 200) -> Mock:
    resp = Mock()
    resp.status_code = status_code
    resp.json.return_value = payload
    if status_code >= 400:
        resp.raise_for_status.side_effect = requests.exceptions.HTTPError(f"{status_code}")
    else:
        resp.raise_for_status.return_value = None
    return resp


def test_routing_uses_heigit_endpoint_live() -> None:
    walk_payload = {
        "features": [
            {"properties": {"value": 300, "area": 250000.0}, "geometry": {"type": "Polygon", "coordinates": []}},
            {"properties": {"value": 600, "area": 950000.0}, "geometry": {"type": "Polygon", "coordinates": []}},
        ]
    }
    drive_payload = {
        "features": [
            {"properties": {"value": 900, "area": 18_500_000.0}, "geometry": {"type": "Polygon", "coordinates": []}},
            {"properties": {"value": 1800, "area": 72_000_000.0}, "geometry": {"type": "Polygon", "coordinates": []}},
            {"properties": {"value": 2700, "area": 140_000_000.0}, "geometry": {"type": "Polygon", "coordinates": []}},
        ]
    }
    with patch("services.routing.requests.post", side_effect=[_mock_resp(walk_payload), _mock_resp(drive_payload)]) as mock_post:
        zones, health = fetch_catchments(17.7185, 83.3315, ors_api_key="test-key")

    assert health.status == "live"
    assert zones.routing_mode == "Measured (HeiGIT ORS)"
    assert zones.walk_5m.area_sqkm == 0.25
    assert zones.drive_15m.area_sqkm == 18.5
    assert zones.drive_45m is not None and zones.drive_45m.area_sqkm == 140.0
    first_url = mock_post.call_args_list[0].args[0]
    second_url = mock_post.call_args_list[1].args[0]
    assert first_url == f"{HEIGIT_ISOCHRONE_BASE_URL}/foot-walking"
    assert second_url == f"{HEIGIT_ISOCHRONE_BASE_URL}/driving-car"
    assert mock_post.call_args_list[0].kwargs["json"]["locations"] == [[83.3315, 17.7185]]


def test_routing_no_key_and_error_fallback() -> None:
    zones_nokey, health_nokey = fetch_catchments(17.7185, 83.3315, ors_api_key="")
    assert health_nokey.status == "fallback"
    assert zones_nokey.routing_mode == "Estimated (Radial Fallback)"
    assert not zones_nokey.walk_5m.is_measured
    assert len(zones_nokey.walk_5m.geojson["coordinates"][0]) == 37

    with patch("services.routing.requests.post", side_effect=requests.exceptions.Timeout("timeout")):
        zones_err, health_err = fetch_catchments(17.7185, 83.3315, ors_api_key="bad-key")
    assert health_err.status == "fallback"
    assert "timeout" in health_err.message.lower()
    assert not zones_err.drive_15m.is_measured


def test_overpass_mirror_failover_and_double_fail() -> None:
    poi_ok = {
        "elements": [
            {"type": "node", "lat": 17.719, "lon": 83.332, "tags": {"shop": "supermarket", "name": "Fresh Mart"}},
            {"type": "node", "lat": 17.720, "lon": 83.331, "tags": {"highway": "bus_stop", "name": "Beach Stop"}},
        ]
    }
    net_ok = {
        "elements": [
            {"type": "way", "center": {"lat": 17.719, "lon": 83.331}, "tags": {"highway": "primary", "name": "Beach Road"}},
            {"type": "node", "lat": 17.720, "lon": 83.332, "tags": {"highway": "traffic_signals"}},
        ]
    }
    # Primary mirror fails on Query 1, private.coffee succeeds; primary succeeds on Query 2
    with patch(
        "services.osm_urban.requests.post",
        side_effect=[
            requests.exceptions.Timeout("primary down"),
            _mock_resp(poi_ok),
            _mock_resp(net_ok),
        ],
    ) as mock_post:
        res = fetch_osm_urban(17.7185, 83.3315)

    assert res["osm_status"] == "live"
    assert mock_post.call_args_list[0].args[0] == OVERPASS_MIRRORS[0]
    assert mock_post.call_args_list[1].args[0] == OVERPASS_MIRRORS[1]
    assert res["stock_and_anchors"].shops_retail.within_500m == 1
    assert res["nearest_mapped_road_name"] == "Beach Road"
    assert res["traffic_signals_1km"] == 1
    assert res["transit_stops_800m"] == 1

    # Both mirrors fail -> clean error status
    with patch("services.osm_urban.requests.post", side_effect=requests.exceptions.ConnectionError("offline")):
        err_res = fetch_osm_urban(17.7185, 83.3315)
    assert err_res["osm_status"] == "error"
    assert all(h.status == "error" for h in err_res["api_health"])


def test_urban_research_no_key_and_mocked_grounded() -> None:
    with patch("services.urban_research._fetch_wikipedia_cascade", return_value=("Unknown", "", "", [])):
        skipped = research_area_trajectory("Indiranagar", "Bengaluru", "Bengaluru Urban", "Karnataka", 12.9784, 77.6408, "")
    assert skipped.status == "skipped"
    assert skipped.error_message is not None

    fake_chunk = MagicMock()
    fake_chunk.web.uri = "https://example.gov.in/dpr"
    fake_chunk.web.title = "Official DPR Summary"
    fake_resp = MagicMock()
    fake_resp.text = """```json
    {
      "specificity_level": "Locality",
      "specificity_note": "Locality-level records applied.",
      "summary": "Established mixed-use eastern Bengaluru corridor.",
      "past": {
        "historical_transitions": "BDA layout developed in the 1970s.",
        "legacy_identity": "Residential garden-suburb turned retail hub",
        "heritage_cultural_significance": "Cosmopolitan urban culture",
        "redevelopment_waves": "Low-rise to boutique commercial",
        "master_plan_evolution": "RMP mixed-use zoning",
        "social_dna_profile": "Young professionals and longtime families",
        "community_sensitivities": "Parking spillover and noise complaints",
        "seasonal_festival_rhythms": "Weekend retail surge"
      },
      "intrinsic_assets": ["Tree-lined grid streets"],
      "regional_spillover_drivers": ["Outer Ring Road IT belt"],
      "pipeline_projects": [
        {
          "project_name": "Suburban Rail Corridor 2",
          "project_type": "Rail",
          "status_tier": "Sanctioned & Funded",
          "row_acquisition_status": "In Progress",
          "agency": "K-RIDE",
          "target_opening_year": "2028",
          "execution_credibility": "Medium"
        }
      ]
    }
    ```"""
    fake_resp.candidates = [MagicMock(grounding_metadata=MagicMock(grounding_chunks=[fake_chunk]))]

    fake_client = MagicMock()
    fake_client.models.generate_content.return_value = fake_resp
    fake_genai_module = MagicMock()
    fake_genai_module.Client.return_value = fake_client

    with patch.dict("sys.modules", {"google.genai": fake_genai_module, "google": MagicMock(genai=fake_genai_module)}):
        res = research_area_trajectory(
            "Indiranagar", "Bengaluru", "Bengaluru Urban", "Karnataka", 12.9784, 77.6408, "test-gemini-key"
        )

    assert res.status == "live"
    assert res.specificity_level == "Locality"
    assert res.past.epistemic_status == "Uncertain"
    assert res.past.confidence == "Medium"
    assert res.past.social_dna_profile.startswith("Young professionals")
    assert res.citations[0].url == "https://example.gov.in/dpr"
    assert len(res.pipeline_projects) == 1
    assert res.pipeline_projects[0].enters_base_case is False
    assert fake_client.models.generate_content.call_args.kwargs["model"] == DEFAULT_GEMINI_MODEL


def test_urban_research_search_429_falls_back_to_wikipedia_plus_plain_gemini() -> None:
    fake_resp = MagicMock()
    fake_resp.text = (
        '{"specificity_level": "City", "specificity_note": "Fell back to city context.", '
        '"summary": "Coastal port city history.", "past": {"historical_transitions": "Maritime growth"}, "pipeline_projects": []}'
    )
    fake_resp.candidates = []

    fake_client = MagicMock()
    fake_client.models.generate_content.side_effect = [
        RuntimeError("429 RESOURCE_EXHAUSTED"),
        RuntimeError("gemini-helium plain empty"),
        fake_resp,
    ]
    fake_genai_module = MagicMock()
    fake_genai_module.Client.return_value = fake_client

    with (
        patch.dict("sys.modules", {"google.genai": fake_genai_module, "google": MagicMock(genai=fake_genai_module)}),
        patch(
            "services.urban_research._fetch_wikipedia_cascade",
            return_value=("City", "Visakhapatnam", "Largest city in Andhra Pradesh.", []),
        ),
    ):
        res = research_area_trajectory(
            "Pedda Waltair", "Visakhapatnam", "Visakhapatnam", "Andhra Pradesh", 17.7185, 83.3315, "test-key"
        )

    assert res.status == "live"
    assert res.specificity_level == "City"
    assert FALLBACK_GEMINI_MODEL in res.past.source
    assert "Wikipedia" in res.grounding_mode


def test_urban_research_wikipedia_only_fallback_when_no_key() -> None:
    with patch(
        "services.urban_research._fetch_wikipedia_cascade",
        return_value=("City", "Visakhapatnam", "Visakhapatnam is a major coastal port city.", []),
    ):
        res = research_area_trajectory(
            "Unknown Lane", "Visakhapatnam", "Visakhapatnam", "Andhra Pradesh", 17.71, 83.33, ""
        )
    assert res.status == "partial"
    assert res.specificity_level == "City"
    assert "coastal port city" in res.summary


def test_worldpop_v3_live_and_fallback() -> None:
    poly = {"type": "Polygon", "coordinates": [[[83.31, 17.70], [83.34, 17.70], [83.34, 17.73], [83.31, 17.73], [83.31, 17.70]]]}
    pop_payload = {
        "total_population": 79686.82,
        "area_km2": 10.566,
        "population_density": 7541.85,
        "data_year": 2026,
        "data_source": "WorldPop Global2 R2025A, 100 m",
    }
    ind_payload = {
        "data_year": 2026,
        "median_age": 32.3,
        "sex_ratio": 100.8,
        "dependency_ratio": {"total": 38.4, "young": 27.0, "old": 11.3},
        "shares": {"under_15": 0.1954, "age_15_64": 0.7227, "age_65_plus": 0.0819},
    }
    trend_payload = {
        "years": [
            {"data_year": 2015, "total_population": 74584.47, "population_density": 7058.94},
            {"data_year": 2026, "total_population": 79686.82, "population_density": 7541.85},
            {"data_year": 2030, "total_population": 81500.0, "population_density": 7713.4},
        ]
    }
    with patch(
        "services.population.requests.post",
        side_effect=[_mock_resp(pop_payload), _mock_resp(ind_payload), _mock_resp(trend_payload)],
    ) as mock_post:
        wp, health = fetch_worldpop_demographics(poly)

    assert health.status == "live"
    assert wp.total_population == 79686.8
    assert wp.median_age == 32.3
    assert wp.dependency_ratio_total == 38.4
    assert wp.working_age_share_pct == 72.3
    assert wp.annual_growth_rate_pct is not None and wp.annual_growth_rate_pct > 0
    assert len(wp.trend_points) == 3
    assert mock_post.call_args_list[0].args[0] == f"{WORLDPOP_V3_BASE_URL}/population"
    assert mock_post.call_args_list[0].kwargs["json"]["geojson"] == poly

    with patch("services.population.requests.post", side_effect=requests.exceptions.Timeout("timeout")):
        wp_fb, health_fb = fetch_worldpop_demographics(poly)
    assert health_fb.status == "fallback"
    assert wp_fb.status == "fallback"


def test_tomtom_traffic_live_and_no_key_fallback() -> None:
    nokey, h_nokey = fetch_live_traffic(17.7185, 83.3315, "")
    assert h_nokey.status == "fallback"
    assert "TomTom" in nokey.source

    assert classify_congestion(0.10) == "Free Flow"
    assert classify_congestion(0.25) == "Moderate Congestion"
    assert classify_congestion(0.50) == "Heavy Congestion"
    assert "key=abc123" in tomtom_traffic_tile_url("abc123")

    payload = {
        "flowSegmentData": {
            "currentSpeed": 24,
            "freeFlowSpeed": 40,
            "currentTravelTime": 150,
            "freeFlowTravelTime": 90,
            "confidence": 0.96,
            "roadClosure": False,
        }
    }
    with patch("services.traffic.requests.get", return_value=_mock_resp(payload)):
        metrics, health = fetch_live_traffic(17.7185, 83.3315, "tt-key")

    assert health.status == "live"
    assert metrics.current_speed_kmh == 24.0
    assert metrics.free_flow_speed_kmh == 40.0
    assert metrics.congestion_ratio == 0.4
    assert metrics.congestion_label == "Heavy Congestion"
