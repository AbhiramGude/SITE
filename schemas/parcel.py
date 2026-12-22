"""Parcel, geocoding, and workspace state schemas for SiteScope v2."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from schemas.byelaws import ByelawsReport
from schemas.market import MarketAnalysisReport
from schemas.metadata import TrackedParam
from schemas.site_infra import SiteInfraReport
from schemas.urban import UrbanAnalysisReport

GeocodeStatus = Literal["live", "fallback", "manual"]
PlotAreaUnit = Literal["sq.m", "sq.ft", "sq.yd", "acres"]


class PlaceDetails(BaseModel):
    """Structured reverse-geocoded place details for a coordinate pair."""

    display_name: str = ""
    road_or_street: str = ""
    suburb_or_locality: str = ""
    city_or_town: str = ""
    district: str = ""
    state: str = ""
    postcode: str = ""
    country: str = ""
    geocode_status: GeocodeStatus = "manual"
    error_message: str | None = None


class PlaceSearchResult(BaseModel):
    """Single forward-geocoding match returned from Nominatim search."""

    display_name: str
    lat: float
    lon: float
    place_type: str = ""


class BaseSiteProfile(BaseModel):
    """Core Step 1 site profile with explicit metadata tagging."""

    site_label: str = ""
    latitude: TrackedParam
    longitude: TrackedParam
    plot_area_sqm: TrackedParam
    place_details: PlaceDetails = Field(default_factory=PlaceDetails)
    notes: str = ""


class SiteWorkspaceState(BaseModel):
    """Top-level workspace container with typed placeholders for Steps 2–9."""

    base_site: BaseSiteProfile | None = None
    urban_analysis: UrbanAnalysisReport | None = None
    market_analysis: MarketAnalysisReport | None = None
    site_infra: SiteInfraReport | None = None
    byelaws: ByelawsReport | None = None
    cross_analysis: Any | None = None
    hbu: Any | None = None
    risks: Any | None = None
    guidance: Any | None = None
