"""Multi-mirror OpenStreetMap Overpass fetcher & India hub distance lookup."""

from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Any

import requests

from schemas.urban import (
    STOCK_CATEGORY_LABELS,
    ApiServiceStatus,
    BarrierItem,
    MapMarker,
    MultimodalHubDistance,
    RoadHierarchyCounts,
    StockAndAnchors,
    StockCategoryCount,
)

OVERPASS_MIRRORS: tuple[str, ...] = (
    "https://overpass.openstreetmap.fr/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://overpass.private.coffee/api/interpreter",
)
DEFAULT_TIMEOUT_SECONDS = 12
DEFAULT_HEADERS = {"User-Agent": "SiteScope-v2-Urban/1.0"}
INDIA_NODES_PATH = Path(__file__).resolve().parent.parent / "data" / "india_nodes.json"
MAX_MAP_MARKERS = 80

ROAD_RANK: dict[str, int] = {
    "motorway": 6,
    "trunk": 5,
    "primary": 4,
    "secondary": 3,
    "tertiary": 2,
    "residential": 1,
    "unclassified": 1,
    "living_street": 1,
}


def haversine_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Return great-circle distance in meters between two WGS84 coordinates."""
    r = 6_371_000.0
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    d_phi = math.radians(lat2 - lat1)
    d_lam = math.radians(lon2 - lon1)
    a = math.sin(d_phi / 2.0) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2.0) ** 2
    return 2.0 * r * math.asin(min(1.0, math.sqrt(a)))


def load_india_nodes() -> dict[str, Any]:
    """Load bundled airports, seaports, city centers, and density baselines."""
    with INDIA_NODES_PATH.open("r", encoding="utf-8") as fh:
        return json.load(fh)


def resolve_india_hubs_and_tier(lat: float, lon: float) -> tuple[list[MultimodalHubDistance], str, float, float, str]:
    """Compute nearest airport/seaport and suggest a neutral city-tier density baseline."""
    nodes = load_india_nodes()
    airports = nodes.get("airports", [])
    seaports = nodes.get("seaports", [])
    city_centers = nodes.get("city_centers", [])
    baselines = nodes.get("density_baselines", {})

    hubs: list[MultimodalHubDistance] = []
    if airports:
        nearest_ap = min(airports, key=lambda a: haversine_m(lat, lon, a["lat"], a["lon"]))
        ap_km = round(haversine_m(lat, lon, nearest_ap["lat"], nearest_ap["lon"]) / 1000.0, 2)
        hubs.append(
            MultimodalHubDistance(
                hub_type="Airport",
                name=nearest_ap["name"],
                distance_km=ap_km,
                source="Bundled india_nodes.json (Haversine)",
            )
        )

    if seaports:
        nearest_sp = min(seaports, key=lambda s: haversine_m(lat, lon, s["lat"], s["lon"]))
        sp_km = round(haversine_m(lat, lon, nearest_sp["lat"], nearest_sp["lon"]) / 1000.0, 2)
        if sp_km <= 150.0:
            hubs.append(
                MultimodalHubDistance(
                    hub_type="Seaport",
                    name=nearest_sp["name"],
                    distance_km=sp_km,
                    source="Bundled india_nodes.json (Haversine)",
                )
            )
        else:
            hubs.append(
                MultimodalHubDistance(
                    hub_type="Seaport",
                    name=f"{nearest_sp['name']} (Inland >150 km)",
                    distance_km=sp_km,
                    source="Bundled india_nodes.json (Haversine)",
                )
            )

    tier_key = "rural"
    if city_centers:
        nearest_city = min(city_centers, key=lambda c: haversine_m(lat, lon, c["lat"], c["lon"]))
        dist_km = haversine_m(lat, lon, nearest_city["lat"], nearest_city["lon"]) / 1000.0
        city_tier = nearest_city.get("tier", "tier3")
        if city_tier == "metro":
            tier_key = "metro_core" if dist_km <= 10.0 else ("metro_outer" if dist_km <= 25.0 else "peri_urban")
        elif city_tier == "tier1":
            tier_key = "tier1_core" if dist_km <= 10.0 else ("peri_urban" if dist_km <= 25.0 else "rural")
        elif city_tier == "tier2":
            tier_key = "tier2_city" if dist_km <= 18.0 else ("peri_urban" if dist_km <= 30.0 else "rural")
        else:
            tier_key = "tier3_town" if dist_km <= 10.0 else ("peri_urban" if dist_km <= 22.0 else "rural")

    baseline = baselines.get(tier_key, baselines.get("tier3_town", {}))
    density = float(baseline.get("density_per_sqkm", 3500.0))
    daytime_mult = float(baseline.get("daytime_multiplier", 1.10))
    density_src = str(baseline.get("source", "City-tier density preset"))
    return hubs, tier_key, density, daytime_mult, density_src


def _build_poi_query(lat: float, lon: float) -> str:
    """Compact Overpass Query 1: built stock, anchors & transit within 2,500 m."""
    return f"""[out:json][timeout:12];
(
  nwr(around:2500,{lat:.6f},{lon:.6f})["shop"];
  nwr(around:2500,{lat:.6f},{lon:.6f})["amenity"~"^(hospital|clinic|doctors|pharmacy|school|college|university|kindergarten|marketplace|bus_station|taxi|place_of_worship|townhall|courthouse|police|fire_station|post_office|library|community_centre|bank|restaurant|cafe|cinema|fuel)$"];
  nwr(around:2500,{lat:.6f},{lon:.6f})["building"~"^(apartments|residential|office|commercial|retail|hotel|industrial|warehouse|hospital|school|college|university)$"];
  nwr(around:2500,{lat:.6f},{lon:.6f})["office"];
  nwr(around:2500,{lat:.6f},{lon:.6f})["tourism"~"^(hotel|guest_house|resort|hostel|attraction|museum)$"];
  nwr(around:2500,{lat:.6f},{lon:.6f})["leisure"~"^(park|garden|playground|beach_resort|sports_centre)$"];
  nwr(around:2500,{lat:.6f},{lon:.6f})["natural"~"^(beach|water|peak)$"];
  nwr(around:2500,{lat:.6f},{lon:.6f})["landuse"~"^(industrial|commercial|retail)$"];
  nwr(around:2500,{lat:.6f},{lon:.6f})["railway"~"^(station|halt|subway_entrance)$"];
  nwr(around:2500,{lat:.6f},{lon:.6f})["highway"="bus_stop"];
  nwr(around:2500,{lat:.6f},{lon:.6f})["public_transport"~"^(station|platform)$"];
  nwr(around:2500,{lat:.6f},{lon:.6f})["historic"];
);
out center tags;"""


def _build_network_query(lat: float, lon: float) -> str:
    """Compact Overpass Query 2: roads, barriers, signals (1 km) & level crossings (2 km)."""
    return f"""[out:json][timeout:12];
(
  way(around:1000,{lat:.6f},{lon:.6f})["highway"~"^(motorway|trunk|primary|secondary|tertiary|unclassified|residential|living_street)$"];
  way(around:1000,{lat:.6f},{lon:.6f})["railway"~"^(rail|light_rail|subway)$"];
  way(around:1000,{lat:.6f},{lon:.6f})["waterway"~"^(river|canal|drain)$"];
  way(around:1000,{lat:.6f},{lon:.6f})["natural"="coastline"];
  node(around:1000,{lat:.6f},{lon:.6f})["highway"="traffic_signals"];
  node(around:2000,{lat:.6f},{lon:.6f})["railway"="level_crossing"];
);
out center tags;"""


def _execute_overpass_with_mirrors(
    query: str,
    label: str,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> tuple[list[dict[str, Any]] | None, ApiServiceStatus]:
    """Run an Overpass QL query across configured mirrors sequentially."""
    errors: list[str] = []
    t0 = time.perf_counter()
    for mirror in OVERPASS_MIRRORS:
        try:
            resp = requests.post(
                mirror,
                data={"data": query},
                headers=DEFAULT_HEADERS,
                timeout=timeout,
            )
            resp.raise_for_status()
            payload = resp.json()
            elements = payload.get("elements") if isinstance(payload, dict) else None
            if not isinstance(elements, list):
                raise ValueError("Missing 'elements' list in Overpass response.")
            latency_ms = int((time.perf_counter() - t0) * 1000)
            return elements, ApiServiceStatus(
                service=f"OSM Overpass ({label})",
                status="live",
                endpoint=mirror,
                latency_ms=latency_ms,
                message=f"Fetched {len(elements)} elements via {mirror.split('/')[2]}.",
            )
        except (requests.exceptions.RequestException, ValueError) as exc:
            errors.append(f"{mirror.split('/')[2]}: {exc}")

    latency_ms = int((time.perf_counter() - t0) * 1000)
    return None, ApiServiceStatus(
        service=f"OSM Overpass ({label})",
        status="error",
        endpoint=", ".join(m.split("/")[2] for m in OVERPASS_MIRRORS),
        latency_ms=latency_ms,
        message="All mirrors failed — " + " | ".join(errors),
    )


def _element_coords(elem: dict[str, Any]) -> tuple[float, float] | None:
    if "lat" in elem and "lon" in elem:
        return float(elem["lat"]), float(elem["lon"])
    center = elem.get("center")
    if isinstance(center, dict) and "lat" in center and "lon" in center:
        return float(center["lat"]), float(center["lon"])
    return None


def _classify_stock_category(tags: dict[str, Any]) -> str | None:
    amenity = str(tags.get("amenity", ""))
    shop = str(tags.get("shop", ""))
    building = str(tags.get("building", ""))
    office = str(tags.get("office", ""))
    tourism = str(tags.get("tourism", ""))
    leisure = str(tags.get("leisure", ""))
    natural = str(tags.get("natural", ""))
    landuse = str(tags.get("landuse", ""))

    if shop == "mall" or building == "mall":
        return "malls"
    if shop or amenity == "marketplace" or building == "retail" or landuse == "retail":
        return "shops_retail"
    if office or building == "office":
        return "offices_it_parks"
    if tourism in {"hotel", "guest_house", "resort", "hostel"} or building == "hotel":
        return "hotels"
    if amenity in {"hospital", "clinic", "doctors", "pharmacy"} or building == "hospital":
        return "hospitals_clinics"
    if amenity in {"school", "college", "university", "kindergarten"} or building in {"school", "college", "university"}:
        return "schools_colleges"
    if amenity in {"townhall", "courthouse", "police", "fire_station", "post_office", "library", "community_centre"}:
        return "civic_public_facilities"
    if amenity == "place_of_worship" or tourism in {"museum", "attraction"} or "historic" in tags:
        return "temples_cultural_landmarks"
    if leisure in {"park", "garden", "playground", "beach_resort", "sports_centre"} or natural == "beach":
        return "parks_beaches_waterfronts"
    if building in {"industrial", "warehouse"} or landuse == "industrial":
        return "industrial_warehouses"
    if building in {"apartments", "residential"}:
        return "housing_apartments"
    return None


def _empty_stock() -> StockAndAnchors:
    return StockAndAnchors(
        **{
            key: StockCategoryCount(key=key, label=label)
            for key, label in STOCK_CATEGORY_LABELS.items()
        }
    )


def fetch_osm_urban(
    lat: float,
    lon: float,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> dict[str, Any]:
    """Fetch Section 1 OSM context using 2 compact multi-mirror Overpass queries."""
    poi_elems, poi_status = _execute_overpass_with_mirrors(_build_poi_query(lat, lon), "POIs & Transit", timeout)
    net_elems, net_status = _execute_overpass_with_mirrors(_build_network_query(lat, lon), "Roads & Barriers", timeout)

    counts_500: dict[str, int] = {k: 0 for k in STOCK_CATEGORY_LABELS}
    counts_2500: dict[str, int] = {k: 0 for k in STOCK_CATEGORY_LABELS}
    intrinsic_assets: set[str] = set()
    markers: list[MapMarker] = []

    nearest_bus_m: float | None = None
    nearest_metro_m: float | None = None
    nearest_rail_m: float | None = None
    nearest_taxi_m: float | None = None
    transit_stops_800 = 0
    transit_stops_2500 = 0
    bus_terminal_m: float | None = None
    bus_terminal_name = ""
    metro_name = ""
    rail_name = ""
    total_pois_2500 = 0

    amenity_marker_candidates: list[tuple[float, MapMarker]] = []
    transit_marker_candidates: list[tuple[float, MapMarker]] = []

    for elem in poi_elems or []:
        tags = elem.get("tags") or {}
        coords = _element_coords(elem)
        if coords is None:
            continue
        dist_m = haversine_m(lat, lon, coords[0], coords[1])
        name = str(tags.get("name") or "").strip()

        # Intrinsic natural/heritage asset hints
        natural = str(tags.get("natural", ""))
        if natural == "beach" and dist_m <= 2000:
            intrinsic_assets.add("Coastal beach / shoreline within 2 km (OSM)")
        if natural == "peak" and dist_m <= 2500:
            intrinsic_assets.add(f"Hill / peak ({name or 'unnamed'}) within 2.5 km (OSM)")
        historic_val = str(tags.get("historic", ""))
        if historic_val in {"monument", "fort", "palace", "castle", "ruins", "archaeological_site", "heritage"} and name and dist_m <= 2000:
            intrinsic_assets.add(f"Heritage site ({name}) within 2 km (OSM)")
        if tags.get("water") in {"river", "lake", "reservoir"} and dist_m <= 1500:
            intrinsic_assets.add(f"Waterfront / {tags.get('water')} ({name or 'unnamed'}) within 1.5 km (OSM)")

        # Transit nodes
        amenity = str(tags.get("amenity", ""))
        railway = str(tags.get("railway", ""))
        highway = str(tags.get("highway", ""))
        pt = str(tags.get("public_transport", ""))
        is_transit = False
        if highway == "bus_stop" or (pt == "platform" and tags.get("bus") == "yes"):
            is_transit = True
            nearest_bus_m = dist_m if nearest_bus_m is None else min(nearest_bus_m, dist_m)
        if amenity == "bus_station":
            is_transit = True
            nearest_bus_m = dist_m if nearest_bus_m is None else min(nearest_bus_m, dist_m)
            if bus_terminal_m is None or dist_m < bus_terminal_m:
                bus_terminal_m = dist_m
                bus_terminal_name = name or "Bus Station"
        if railway == "subway_entrance" or tags.get("station") == "subway" or tags.get("subway") == "yes":
            is_transit = True
            if nearest_metro_m is None or dist_m < nearest_metro_m:
                nearest_metro_m = dist_m
                metro_name = name or "Metro Station"
        elif railway in {"station", "halt"}:
            is_transit = True
            if nearest_rail_m is None or dist_m < nearest_rail_m:
                nearest_rail_m = dist_m
                rail_name = name or "Railway Station"
        if amenity == "taxi":
            is_transit = True
            nearest_taxi_m = dist_m if nearest_taxi_m is None else min(nearest_taxi_m, dist_m)

        if is_transit:
            transit_stops_2500 += 1
            if dist_m <= 800.0:
                transit_stops_800 += 1
            cat_label = name or railway or amenity or highway or "Transit Stop"
            transit_marker_candidates.append(
                (dist_m, MapMarker(lat=coords[0], lon=coords[1], name=cat_label, category="Transit", group="transit"))
            )

        # Stock & anchor classification
        cat_key = _classify_stock_category(tags)
        if cat_key:
            total_pois_2500 += 1
            counts_2500[cat_key] += 1
            if dist_m <= 500.0:
                counts_500[cat_key] += 1
            if name or cat_key in {"malls", "hospitals_clinics", "schools_colleges", "offices_it_parks", "hotels", "parks_beaches_waterfronts"}:
                amenity_marker_candidates.append(
                    (
                        dist_m,
                        MapMarker(
                            lat=coords[0],
                            lon=coords[1],
                            name=name or STOCK_CATEGORY_LABELS[cat_key],
                            category=STOCK_CATEGORY_LABELS[cat_key],
                            group="amenity",
                        ),
                    )
                )

    # Road hierarchy, barriers, traffic signals & crossings
    road_counts = RoadHierarchyCounts()
    nearest_road_dist: float | None = None
    nearest_road_name = ""
    nearest_road_class = ""
    road_way_count = 0
    traffic_signals = 0
    level_crossings = 0
    barriers: list[BarrierItem] = []

    for elem in net_elems or []:
        tags = elem.get("tags") or {}
        coords = _element_coords(elem)
        if coords is None:
            continue
        dist_m = haversine_m(lat, lon, coords[0], coords[1])
        hw = str(tags.get("highway", ""))
        rw = str(tags.get("railway", ""))
        ww = str(tags.get("waterway", ""))
        nat = str(tags.get("natural", ""))
        name = str(tags.get("name") or "").strip()

        if hw == "traffic_signals" and dist_m <= 1000.0:
            traffic_signals += 1
            continue
        if rw == "level_crossing" and dist_m <= 2000.0:
            level_crossings += 1
            continue

        if elem.get("type") == "way":
            if hw in {"motorway", "trunk", "primary", "secondary", "tertiary", "residential", "unclassified", "living_street"}:
                road_way_count += 1
                if hw in {"motorway", "trunk"}:
                    road_counts.trunk += 1
                    sev = "High" if dist_m <= 400.0 else "Moderate"
                    barriers.append(
                        BarrierItem(
                            barrier_type="High-Speed Highway",
                            name=name or hw.title(),
                            distance_m=round(dist_m, 1),
                            severity=sev,
                            lat=coords[0],
                            lon=coords[1],
                        )
                    )
                elif hw == "primary":
                    road_counts.primary += 1
                elif hw == "secondary":
                    road_counts.secondary += 1
                elif hw == "tertiary":
                    road_counts.tertiary += 1
                elif hw == "residential":
                    road_counts.residential += 1
                else:
                    road_counts.other += 1

                if nearest_road_dist is None or dist_m < nearest_road_dist:
                    nearest_road_dist = dist_m
                    nearest_road_name = name or f"Unnamed {hw.replace('_', ' ')} road"
                    nearest_road_class = hw

            if rw in {"rail", "light_rail", "subway"} and dist_m <= 1000.0:
                sev = "High" if dist_m <= 400.0 else "Moderate"
                barriers.append(
                    BarrierItem(
                        barrier_type="Railway Track",
                        name=name or rw.replace("_", " ").title(),
                        distance_m=round(dist_m, 1),
                        severity=sev,
                        lat=coords[0],
                        lon=coords[1],
                    )
                )

            if ww in {"river", "canal", "drain"} and dist_m <= 1000.0:
                sev = "High" if (ww in {"river", "canal"} and dist_m <= 350.0) else "Moderate"
                barriers.append(
                    BarrierItem(
                        barrier_type=f"Waterway ({ww.title()})",
                        name=name or ww.title(),
                        distance_m=round(dist_m, 1),
                        severity=sev,
                        lat=coords[0],
                        lon=coords[1],
                    )
                )

            if nat == "coastline" and dist_m <= 1000.0:
                intrinsic_assets.add("Coastline within 1 km (OSM)")

    # Sort & deduplicate barriers lightly by (type, name), keeping closest instances
    barriers.sort(key=lambda b: b.distance_m)
    dedup_barriers: list[BarrierItem] = []
    seen_b: set[tuple[str, str]] = set()
    for b in barriers:
        key = (b.barrier_type, b.name.lower())
        if key in seen_b:
            continue
        seen_b.add(key)
        dedup_barriers.append(b)
        if len(dedup_barriers) >= 15:
            break

    # Approximate street intersections from road ways (OSM way-density proxy in 1 km)
    intersection_proxy = int(round(road_way_count * 0.75)) if road_way_count > 0 else 0

    # Assemble capped map markers (prioritize closest)
    amenity_marker_candidates.sort(key=lambda pair: pair[0])
    transit_marker_candidates.sort(key=lambda pair: pair[0])
    for _, mk in amenity_marker_candidates[:45]:
        markers.append(mk)
    for _, mk in transit_marker_candidates[:20]:
        markers.append(mk)
    for b in dedup_barriers[:15]:
        markers.append(
            MapMarker(
                lat=b.lat,
                lon=b.lon,
                name=f"{b.barrier_type}: {b.name} ({b.distance_m:.0f} m)",
                category=b.barrier_type,
                group="barrier",
            )
        )
    markers = markers[:MAX_MAP_MARKERS]

    stock = StockAndAnchors(
        **{
            key: StockCategoryCount(
                key=key,
                label=label,
                within_500m=counts_500[key],
                within_2500m=counts_2500[key],
            )
            for key, label in STOCK_CATEGORY_LABELS.items()
        }
    )

    hubs, tier_key, density, daytime_mult, density_src = resolve_india_hubs_and_tier(lat, lon)
    hubs.extend(
        [
            MultimodalHubDistance(
                hub_type="Railway Station",
                name=rail_name or "Not mapped within 2.5 km",
                distance_km=round(nearest_rail_m / 1000.0, 2) if nearest_rail_m is not None else None,
                source="OSM Overpass (2.5 km scan)",
            ),
            MultimodalHubDistance(
                hub_type="Metro Station",
                name=metro_name or "Not mapped within 2.5 km",
                distance_km=round(nearest_metro_m / 1000.0, 2) if nearest_metro_m is not None else None,
                source="OSM Overpass (2.5 km scan)",
            ),
            MultimodalHubDistance(
                hub_type="Bus Terminal",
                name=bus_terminal_name or "Not mapped within 2.5 km",
                distance_km=round(bus_terminal_m / 1000.0, 2) if bus_terminal_m is not None else None,
                source="OSM Overpass (2.5 km scan)",
            ),
        ]
    )

    if poi_status.status == "live" and net_status.status == "live":
        osm_status = "live"
    elif poi_status.status == "live" or net_status.status == "live":
        osm_status = "partial"
    else:
        osm_status = "error"

    return {
        "stock_and_anchors": stock,
        "road_hierarchy": road_counts,
        "nearest_mapped_road_name": nearest_road_name,
        "nearest_mapped_road_class": nearest_road_class,
        "intersection_count_1km": intersection_proxy,
        "multimodal_hubs": hubs,
        "barrier_severances": dedup_barriers,
        "intrinsic_osm_assets": sorted(intrinsic_assets)[:8],
        "traffic_signals_1km": traffic_signals,
        "railway_level_crossings_2km": level_crossings,
        "nearest_bus_stop_m": round(nearest_bus_m, 1) if nearest_bus_m is not None else None,
        "nearest_metro_station_m": round(nearest_metro_m, 1) if nearest_metro_m is not None else None,
        "nearest_rail_station_m": round(nearest_rail_m, 1) if nearest_rail_m is not None else None,
        "nearest_taxi_auto_stand_m": round(nearest_taxi_m, 1) if nearest_taxi_m is not None else None,
        "transit_stops_800m": transit_stops_800,
        "transit_stops_2500m": transit_stops_2500,
        "markers": markers,
        "city_tier_key": tier_key,
        "suggested_density_per_sqkm": density,
        "suggested_daytime_multiplier": daytime_mult,
        "density_source_note": density_src,
        "osm_total_pois_2500m": total_pois_2500,
        "osm_status": osm_status,
        "api_health": [poi_status, net_status],
    }
