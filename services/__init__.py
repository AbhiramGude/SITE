"""External API service integrations for SiteScope v2."""

from services.geocoding import reverse_geocode, search_place
from services.macro_wb import fetch_india_macro
from services.market_research import research_market_evidence
from services.population import fetch_worldpop_demographics
from services.site_infra import fetch_site_infra_signals
from services.traffic import fetch_live_traffic, tomtom_traffic_tile_url
from services.urban_fetcher import fetch_urban_context
from services.urban_research import research_area_trajectory

__all__ = [
    "fetch_india_macro",
    "fetch_live_traffic",
    "fetch_site_infra_signals",
    "fetch_urban_context",
    "fetch_worldpop_demographics",
    "research_area_trajectory",
    "research_market_evidence",
    "reverse_geocode",
    "search_place",
    "tomtom_traffic_tile_url",
]
