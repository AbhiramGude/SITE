"""Mocked unit tests for Nominatim geocoding service."""

from __future__ import annotations

from unittest.mock import Mock, patch

import requests

from services.geocoding import DEFAULT_HEADERS, reverse_geocode, search_place


def _mock_response(payload: object, status_code: int = 200) -> Mock:
    resp = Mock()
    resp.status_code = status_code
    resp.json.return_value = payload
    if status_code >= 400:
        resp.raise_for_status.side_effect = requests.exceptions.HTTPError(
            f"{status_code} Error"
        )
    else:
        resp.raise_for_status.return_value = None
    return resp


def test_reverse_geocode_success_and_headers() -> None:
    sample_payload = {
        "display_name": "VIP Road, Dwaraka Nagar, Visakhapatnam, Andhra Pradesh, 530016, India",
        "address": {
            "road": "VIP Road",
            "suburb": "Dwaraka Nagar",
            "city": "Visakhapatnam",
            "state_district": "Visakhapatnam",
            "state": "Andhra Pradesh",
            "postcode": "530016",
            "country": "India",
        },
    }
    with patch("services.geocoding.requests.get", return_value=_mock_response(sample_payload)) as mock_get:
        details = reverse_geocode(17.7231, 83.3012)

    assert details.geocode_status == "live"
    assert details.error_message is None
    assert details.road_or_street == "VIP Road"
    assert details.suburb_or_locality == "Dwaraka Nagar"
    assert details.city_or_town == "Visakhapatnam"
    assert details.district == "Visakhapatnam"
    assert details.state == "Andhra Pradesh"
    assert details.postcode == "530016"
    assert details.country == "India"
    _, kwargs = mock_get.call_args
    assert kwargs["headers"] == DEFAULT_HEADERS
    assert kwargs["timeout"] == 8
    assert kwargs["params"]["zoom"] == 18


def test_reverse_geocode_city_fallback_chain() -> None:
    payload = {
        "display_name": "Rural Road, Small Hamlet, Sample County, Test State, India",
        "address": {
            "residential": "Rural Road",
            "neighbourhood": "Small Hamlet",
            "county": "Sample County",
            "state": "Test State",
            "country": "India",
        },
    }
    with patch("services.geocoding.requests.get", return_value=_mock_response(payload)):
        details = reverse_geocode(16.5, 80.5)

    assert details.geocode_status == "live"
    assert details.road_or_street == "Rural Road"
    assert details.suburb_or_locality == "Small Hamlet"
    assert details.city_or_town == "Sample County"


def test_reverse_geocode_timeout_fallback() -> None:
    with patch(
        "services.geocoding.requests.get",
        side_effect=requests.exceptions.Timeout("Read timed out"),
    ):
        details = reverse_geocode(17.7231, 83.3012)

    assert details.geocode_status == "fallback"
    assert details.error_message is not None
    assert "timed out" in details.error_message.lower()


def test_reverse_geocode_http_error_fallback() -> None:
    with patch(
        "services.geocoding.requests.get",
        return_value=_mock_response({}, status_code=503),
    ):
        details = reverse_geocode(17.7231, 83.3012)

    assert details.geocode_status == "fallback"
    assert details.error_message is not None
    assert "503" in details.error_message


def test_search_place_success() -> None:
    payload = [
        {
            "display_name": "Indiranagar, Bengaluru, Karnataka, India",
            "lat": "12.9784",
            "lon": "77.6408",
            "type": "suburb",
        },
        {
            "display_name": "Indiranagar Metro Station, Bengaluru, Karnataka, India",
            "lat": "12.9783",
            "lon": "77.6387",
            "type": "station",
        },
    ]
    with patch("services.geocoding.requests.get", return_value=_mock_response(payload)) as mock_get:
        results = search_place("Indiranagar Bengaluru", limit=5)

    assert len(results) == 2
    assert results[0].display_name.startswith("Indiranagar, Bengaluru")
    assert results[0].lat == 12.9784
    assert results[0].lon == 77.6408
    assert results[0].place_type == "suburb"
    _, kwargs = mock_get.call_args
    assert kwargs["params"]["countrycodes"] == "in"
    assert kwargs["params"]["limit"] == 5


def test_search_place_blank_and_timeout() -> None:
    with patch("services.geocoding.requests.get") as mock_get:
        assert search_place("   ") == []
        mock_get.assert_not_called()

    with patch(
        "services.geocoding.requests.get",
        side_effect=requests.exceptions.Timeout("Timed out"),
    ):
        assert search_place("Pune") == []
