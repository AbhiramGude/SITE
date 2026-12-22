"""OpenStreetMap Nominatim forward search and reverse geocoding service."""

from __future__ import annotations

import requests

from schemas.parcel import PlaceDetails, PlaceSearchResult

NOMINATIM_REVERSE_URL = "https://nominatim.openstreetmap.org/reverse"
NOMINATIM_SEARCH_URL = "https://nominatim.openstreetmap.org/search"
DEFAULT_TIMEOUT_SECONDS = 8
DEFAULT_HEADERS = {
    "User-Agent": "SiteScope-v2-Base/1.0",
    "Accept-Language": "en",
}


def _first_present(address: dict[str, object], keys: tuple[str, ...]) -> str:
    for key in keys:
        val = address.get(key)
        if isinstance(val, str) and val.strip():
            return val.strip()
    return ""


def reverse_geocode(
    lat: float,
    lon: float,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> PlaceDetails:
    """Resolve latitude/longitude into structured place details via Nominatim.

    Never raises on network, timeout, HTTP, or payload errors; returns a
    ``PlaceDetails`` instance with ``geocode_status="fallback"`` and the exact
    ``error_message``.
    """
    params = {
        "format": "jsonv2",
        "lat": f"{lat:.6f}",
        "lon": f"{lon:.6f}",
        "zoom": 18,
        "addressdetails": 1,
    }
    try:
        response = requests.get(
            NOMINATIM_REVERSE_URL,
            params=params,
            headers=DEFAULT_HEADERS,
            timeout=timeout,
        )
        response.raise_for_status()
        payload = response.json()
    except requests.exceptions.Timeout as exc:
        return PlaceDetails(
            geocode_status="fallback",
            error_message=f"Nominatim request timed out after {timeout}s: {exc}",
        )
    except requests.exceptions.RequestException as exc:
        return PlaceDetails(
            geocode_status="fallback",
            error_message=f"Nominatim HTTP error: {exc}",
        )
    except ValueError as exc:
        return PlaceDetails(
            geocode_status="fallback",
            error_message=f"Nominatim returned invalid JSON: {exc}",
        )

    if not isinstance(payload, dict):
        return PlaceDetails(
            geocode_status="fallback",
            error_message="Nominatim returned an unexpected non-object response.",
        )

    if payload.get("error"):
        return PlaceDetails(
            geocode_status="fallback",
            error_message=str(payload["error"]),
        )

    raw_address = payload.get("address")
    address: dict[str, object] = raw_address if isinstance(raw_address, dict) else {}

    road = _first_present(address, ("road", "pedestrian", "residential", "street", "path"))
    suburb = _first_present(
        address,
        ("suburb", "neighbourhood", "quarter", "city_district", "hamlet"),
    )
    city = _first_present(address, ("city", "town", "village", "municipality", "county"))
    district = _first_present(address, ("state_district", "county", "district"))
    state = _first_present(address, ("state",))
    postcode = _first_present(address, ("postcode",))
    country = _first_present(address, ("country",))
    display_name = str(payload.get("display_name") or "").strip()

    return PlaceDetails(
        display_name=display_name,
        road_or_street=road,
        suburb_or_locality=suburb,
        city_or_town=city,
        district=district,
        state=state,
        postcode=postcode,
        country=country,
        geocode_status="live",
        error_message=None,
    )


def search_place(
    query: str,
    limit: int = 5,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> list[PlaceSearchResult]:
    """Search places in India via Nominatim forward geocoding.

    Returns an empty list for blank queries or on network/HTTP/parse errors.
    """
    cleaned = query.strip()
    if not cleaned:
        return []

    params = {
        "format": "jsonv2",
        "q": cleaned,
        "countrycodes": "in",
        "limit": max(1, min(limit, 10)),
        "addressdetails": 1,
    }
    try:
        response = requests.get(
            NOMINATIM_SEARCH_URL,
            params=params,
            headers=DEFAULT_HEADERS,
            timeout=timeout,
        )
        response.raise_for_status()
        payload = response.json()
    except (requests.exceptions.RequestException, ValueError):
        return []

    if not isinstance(payload, list):
        return []

    results: list[PlaceSearchResult] = []
    for item in payload:
        if not isinstance(item, dict):
            continue
        try:
            lat = float(item["lat"])
            lon = float(item["lon"])
        except (KeyError, TypeError, ValueError):
            continue
        display_name = str(item.get("display_name") or "").strip()
        if not display_name:
            continue
        place_type = str(item.get("type") or item.get("category") or "").strip()
        results.append(
            PlaceSearchResult(
                display_name=display_name,
                lat=lat,
                lon=lon,
                place_type=place_type,
            )
        )
    return results
