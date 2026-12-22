"""Concurrent 4-worker orchestrator assembling live UrbanContextBundle for Section 1."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from schemas.urban import ApiServiceStatus, UrbanContextBundle
from services.osm_urban import fetch_osm_urban
from services.population import fetch_worldpop_demographics
from services.routing import fetch_catchments
from services.traffic import fetch_live_traffic


def fetch_urban_context(
    lat: float,
    lon: float,
    ors_api_key: str | None = None,
    tomtom_api_key: str | None = None,
    worldpop_api_key: str | None = None,
    include_45m: bool = True,
    peak_penalty_pct: float = 30.0,
) -> UrbanContextBundle:
    """Fetch routing, OSM Overpass, WorldPop v3, and TomTom Traffic concurrently."""
    with ThreadPoolExecutor(max_workers=4) as pool:
        routing_future = pool.submit(
            fetch_catchments,
            lat=lat,
            lon=lon,
            ors_api_key=ors_api_key,
            include_45m=include_45m,
            peak_penalty_pct=peak_penalty_pct,
        )
        osm_future = pool.submit(fetch_osm_urban, lat=lat, lon=lon)
        traffic_future = pool.submit(
            fetch_live_traffic,
            lat=lat,
            lon=lon,
            tomtom_api_key=tomtom_api_key,
        )

        # Wait on routing first so WorldPop queries the exact 15-min drive polygon
        # while OSM Overpass is still completing in parallel.
        catchments, routing_health = routing_future.result()
        pop_future = pool.submit(
            fetch_worldpop_demographics,
            geojson_polygon=catchments.drive_15m.geojson,
            worldpop_api_key=worldpop_api_key,
        )

        osm_data = osm_future.result()
        traffic_metrics, traffic_health = traffic_future.result()
        worldpop_data, worldpop_health = pop_future.result()

    api_health: list[ApiServiceStatus] = [
        routing_health,
        worldpop_health,
        traffic_health,
        *osm_data["api_health"],
    ]
    return UrbanContextBundle(
        lat=lat,
        lon=lon,
        catchments=catchments,
        stock_and_anchors=osm_data["stock_and_anchors"],
        road_hierarchy=osm_data["road_hierarchy"],
        nearest_mapped_road_name=osm_data["nearest_mapped_road_name"],
        nearest_mapped_road_class=osm_data["nearest_mapped_road_class"],
        intersection_count_1km=osm_data["intersection_count_1km"],
        multimodal_hubs=osm_data["multimodal_hubs"],
        barrier_severances=osm_data["barrier_severances"],
        intrinsic_osm_assets=osm_data["intrinsic_osm_assets"],
        traffic_signals_1km=osm_data["traffic_signals_1km"],
        railway_level_crossings_2km=osm_data["railway_level_crossings_2km"],
        nearest_bus_stop_m=osm_data["nearest_bus_stop_m"],
        nearest_metro_station_m=osm_data["nearest_metro_station_m"],
        nearest_rail_station_m=osm_data["nearest_rail_station_m"],
        nearest_taxi_auto_stand_m=osm_data["nearest_taxi_auto_stand_m"],
        transit_stops_800m=osm_data["transit_stops_800m"],
        transit_stops_2500m=osm_data["transit_stops_2500m"],
        markers=osm_data["markers"],
        city_tier_key=osm_data["city_tier_key"],
        suggested_density_per_sqkm=osm_data["suggested_density_per_sqkm"],
        suggested_daytime_multiplier=osm_data["suggested_daytime_multiplier"],
        density_source_note=osm_data["density_source_note"],
        worldpop=worldpop_data,
        live_traffic=traffic_metrics,
        osm_total_pois_2500m=osm_data["osm_total_pois_2500m"],
        osm_status=osm_data["osm_status"],
        api_health=api_health,
    )
