"""SiteScope v2 — Step 1: Base Website (Map, Point Location & Place Details).

Run locally with:
    streamlit run app.py
"""

from __future__ import annotations

import folium
import streamlit as st
from streamlit_folium import st_folium

from engine.validation import (
    PlotAreaUnit,
    convert_from_sqm,
    convert_to_sqm,
    derive_site_label,
    validate_base_site,
    validate_coordinates,
)
from schemas.metadata import ConfidenceLevel, EpistemicStatus, TrackedParam, today_iso
from schemas.parcel import (
    BaseSiteProfile,
    PlaceDetails,
    PlaceSearchResult,
    SiteWorkspaceState,
)
from services.geocoding import reverse_geocode, search_place

# Neutral India geographic center to avoid demo-city bias on initial load.
DEFAULT_LAT = 20.5937
DEFAULT_LON = 78.9629
DEFAULT_ZOOM = 5
SELECTED_ZOOM = 16
COORD_EPSILON = 1e-6

BASEMAPS: dict[str, dict[str, str]] = {
    "Light · CartoDB Positron": {
        "tiles": "https://{s}.basemaps.cartocdn.com/light_all/{z}/{x}/{y}{r}.png",
        "attr": "&copy; OpenStreetMap contributors &copy; CARTO",
    },
    "Dark · CartoDB DarkMatter": {
        "tiles": "https://{s}.basemaps.cartocdn.com/dark_all/{z}/{x}/{y}{r}.png",
        "attr": "&copy; OpenStreetMap contributors &copy; CARTO",
    },
    "Standard · OpenStreetMap": {
        "tiles": "https://tile.openstreetmap.org/{z}/{x}/{y}.png",
        "attr": "&copy; OpenStreetMap contributors",
    },
    "Satellite · Esri WorldImagery": {
        "tiles": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/{z}/{y}/{x}",
        "attr": "Tiles &copy; Esri &mdash; Source: Esri, Maxar, Earthstar Geographics",
    },
}

ROADMAP_STEPS: list[tuple[int, str, str]] = [
    (1, "Base Website", "Complete"),
    (2, "Urban & OSM", "Pending"),
    (3, "Market & Finance", "Pending"),
    (4, "Site Infra", "Pending"),
    (5, "Bye-Laws", "Pending"),
    (6, "Cross-Analysis", "Pending"),
    (7, "HBU", "Pending"),
    (8, "Risks", "Pending"),
    (9, "Guidance", "Pending"),
    (10, "Integration", "Pending"),
    (11, "Polish & Export", "Pending"),
]


@st.cache_data(ttl=3600, show_spinner=False)
def cached_reverse_geocode(lat_key: float, lon_key: float) -> PlaceDetails:
    """Cache Nominatim reverse-geocode results keyed on 5-decimal rounded coords."""
    return reverse_geocode(lat_key, lon_key)


@st.cache_data(ttl=3600, show_spinner=False)
def cached_search_place(query: str) -> list[PlaceSearchResult]:
    """Cache Nominatim forward search results for 1 hour."""
    return search_place(query, limit=5)


def _init_session_state() -> None:
    """Initialize required session-state keys without silent plot defaults."""
    defaults: dict[str, object] = {
        "lat": DEFAULT_LAT,
        "lon": DEFAULT_LON,
        "zoom": DEFAULT_ZOOM,
        "is_default_pin": True,
        "coord_source": "Initial Default Pin (India Center)",
        "place_details": PlaceDetails(geocode_status="manual"),
        "last_geocoded_coord": None,
        "last_handled_click": None,
        "search_results": [],
        "last_search_query": "",
        "search_performed": False,
        "site_label": "",
        "site_label_user_edited": False,
        "plot_area_value": None,
        "plot_area_unit": "sq.m",
        "plot_area_epistemic": "Uncertain",
        "plot_area_confidence": "Low",
        "site_notes": "",
        "manual_lat_input": DEFAULT_LAT,
        "manual_lon_input": DEFAULT_LON,
    }
    for key, value in defaults.items():
        if key not in st.session_state:
            st.session_state[key] = value


def _apply_pin_update(
    new_lat: float,
    new_lon: float,
    source: str,
    zoom: int | None = None,
) -> None:
    """Update active coordinates, trigger cached reverse geocoding, and sync inputs."""
    rounded = (round(new_lat, 5), round(new_lon, 5))
    st.session_state.lat = float(new_lat)
    st.session_state.lon = float(new_lon)
    st.session_state.manual_lat_input = float(new_lat)
    st.session_state.manual_lon_input = float(new_lon)
    st.session_state.is_default_pin = False
    st.session_state.coord_source = source
    if zoom is not None:
        st.session_state.zoom = zoom

    if st.session_state.last_geocoded_coord != rounded:
        with st.spinner("Resolving place details..."):
            details = cached_reverse_geocode(rounded[0], rounded[1])
        st.session_state.place_details = details
        st.session_state.last_geocoded_coord = rounded
        if not st.session_state.site_label_user_edited:
            auto_label = derive_site_label(details)
            if auto_label:
                st.session_state.site_label = auto_label


def _build_map(lat: float, lon: float, zoom: int, basemap_label: str) -> folium.Map:
    """Create a Folium map with the chosen basemap and active site marker."""
    basemap = BASEMAPS[basemap_label]
    m = folium.Map(
        location=[lat, lon],
        zoom_start=zoom,
        tiles=basemap["tiles"],
        attr=basemap["attr"],
        control_scale=True,
    )
    tooltip_text = "Initial default pin — click anywhere to set site"
    if not st.session_state.is_default_pin:
        tooltip_text = f"Site Pin ({lat:.5f}, {lon:.5f})"
    folium.Marker(
        location=[lat, lon],
        tooltip=tooltip_text,
        popup=folium.Popup(
            f"<b>Lat:</b> {lat:.6f}<br><b>Lon:</b> {lon:.6f}",
            max_width=240,
        ),
        icon=folium.Icon(color="red", icon="map-marker", prefix="fa"),
    ).add_to(m)
    return m


def _build_tracked_params(
    lat: float,
    lon: float,
    is_default_pin: bool,
    coord_source: str,
    place: PlaceDetails,
    area_sqm: float | None,
    area_unit: PlotAreaUnit,
    area_epistemic: EpistemicStatus,
    area_confidence: ConfidenceLevel,
) -> tuple[BaseSiteProfile, list[TrackedParam]]:
    """Build BaseSiteProfile and the complete ordered list of Step 1 TrackedParams."""
    today = today_iso()
    coord_epistemic: EpistemicStatus = "Uncertain" if is_default_pin else "Known"
    coord_confidence: ConfidenceLevel = "Low" if is_default_pin else "High"

    lat_param = TrackedParam(
        parameter_id="0.1_latitude",
        owner="0.Base",
        value=round(lat, 6),
        unit="deg",
        epistemic_status=coord_epistemic,
        control_status="Controllable",
        confidence=coord_confidence,
        source=coord_source,
        date=today,
    )
    lon_param = TrackedParam(
        parameter_id="0.1_longitude",
        owner="0.Base",
        value=round(lon, 6),
        unit="deg",
        epistemic_status=coord_epistemic,
        control_status="Controllable",
        confidence=coord_confidence,
        source=coord_source,
        date=today,
    )

    if area_sqm is None:
        area_param = TrackedParam(
            parameter_id="0.2_plot_area",
            owner="0.Base",
            value=None,
            unit="sq.m",
            epistemic_status="Uncertain",
            control_status="Controllable",
            confidence="Low",
            source="Not Entered",
            date=today,
        )
    else:
        area_param = TrackedParam(
            parameter_id="0.2_plot_area",
            owner="0.Base",
            value=round(area_sqm, 2),
            unit="sq.m",
            epistemic_status=area_epistemic,
            control_status="Controllable",
            confidence=area_confidence,
            source=f"User Manual Entry ({area_unit})",
            date=today,
        )

    if place.geocode_status == "live":
        geo_source = "Nominatim OSM Reverse Geocode"
        geo_epistemic: EpistemicStatus = "Known"
        geo_confidence: ConfidenceLevel = "High"
    elif place.geocode_status == "fallback":
        geo_source = "Nominatim Fallback (Unavailable)"
        geo_epistemic = "Uncertain"
        geo_confidence = "Low"
    else:
        geo_source = "Pending Location Selection"
        geo_epistemic = "Uncertain"
        geo_confidence = "Low"

    place_params = [
        TrackedParam(
            parameter_id="0.3_locality",
            owner="0.Base",
            value=place.suburb_or_locality or None,
            unit=None,
            epistemic_status=geo_epistemic if place.suburb_or_locality else "Uncertain",
            control_status="External",
            confidence=geo_confidence if place.suburb_or_locality else "Low",
            source=geo_source,
            date=today,
        ),
        TrackedParam(
            parameter_id="0.4_street_or_road",
            owner="0.Base",
            value=place.road_or_street or None,
            unit=None,
            epistemic_status=geo_epistemic if place.road_or_street else "Uncertain",
            control_status="External",
            confidence=geo_confidence if place.road_or_street else "Low",
            source=geo_source,
            date=today,
        ),
        TrackedParam(
            parameter_id="0.5_city_or_town",
            owner="0.Base",
            value=place.city_or_town or None,
            unit=None,
            epistemic_status=geo_epistemic if place.city_or_town else "Uncertain",
            control_status="External",
            confidence=geo_confidence if place.city_or_town else "Low",
            source=geo_source,
            date=today,
        ),
        TrackedParam(
            parameter_id="0.6_district",
            owner="0.Base",
            value=place.district or None,
            unit=None,
            epistemic_status=geo_epistemic if place.district else "Uncertain",
            control_status="External",
            confidence=geo_confidence if place.district else "Low",
            source=geo_source,
            date=today,
        ),
        TrackedParam(
            parameter_id="0.7_state",
            owner="0.Base",
            value=place.state or None,
            unit=None,
            epistemic_status=geo_epistemic if place.state else "Uncertain",
            control_status="External",
            confidence=geo_confidence if place.state else "Low",
            source=geo_source,
            date=today,
        ),
        TrackedParam(
            parameter_id="0.8_postcode",
            owner="0.Base",
            value=place.postcode or None,
            unit=None,
            epistemic_status=geo_epistemic if place.postcode else "Uncertain",
            control_status="External",
            confidence=geo_confidence if place.postcode else "Low",
            source=geo_source,
            date=today,
        ),
    ]

    profile = BaseSiteProfile(
        site_label=st.session_state.site_label.strip(),
        latitude=lat_param,
        longitude=lon_param,
        plot_area_sqm=area_param,
        place_details=place,
        notes=st.session_state.site_notes.strip(),
    )
    return profile, [lat_param, lon_param, area_param, *place_params]


def _render_sidebar() -> str:
    """Render sidebar controls for basemap selection and manual coordinate entry."""
    with st.sidebar:
        st.header("Map & Coordinates")
        basemap_label = st.selectbox(
            "Basemap Layer",
            options=list(BASEMAPS.keys()),
            index=0,
            key="basemap_selector",
        )

        st.divider()
        st.subheader("Manual Coordinate Entry")
        lat_val = st.number_input(
            "Latitude",
            min_value=-90.0,
            max_value=90.0,
            value=float(st.session_state.manual_lat_input),
            format="%.6f",
            step=0.0005,
        )
        lon_val = st.number_input(
            "Longitude",
            min_value=-180.0,
            max_value=180.0,
            value=float(st.session_state.manual_lon_input),
            format="%.6f",
            step=0.0005,
        )
        if st.button("Go to Coordinates", width="stretch", type="primary"):
            coord_check = validate_coordinates(lat_val, lon_val)
            if not coord_check.is_valid:
                for err in coord_check.errors:
                    st.error(err)
            else:
                st.session_state.last_handled_click = None
                _apply_pin_update(
                    lat_val,
                    lon_val,
                    source="User Manual Coordinates",
                    zoom=SELECTED_ZOOM,
                )
                st.rerun()

        st.divider()
        st.caption(
            "Step 1 of 11 · Base Website\n\n"
            "Geocoding via OpenStreetMap Nominatim (no API key required)."
        )
    return basemap_label


def _render_search_bar() -> None:
    """Render forward place search bar above the map."""
    with st.form("place_search_form", border=False):
        col_q, col_btn = st.columns([5, 1], vertical_alignment="bottom")
        with col_q:
            query = st.text_input(
                "Search Place in India",
                placeholder="Search any place, street, or locality in India...",
                label_visibility="collapsed",
            )
        with col_btn:
            submitted = st.form_submit_button("Search", width="stretch", type="primary")

    if submitted:
        cleaned = query.strip()
        st.session_state.last_search_query = cleaned
        st.session_state.search_performed = True
        if cleaned:
            with st.spinner("Searching Nominatim..."):
                st.session_state.search_results = cached_search_place(cleaned)
        else:
            st.session_state.search_results = []

    results: list[PlaceSearchResult] = st.session_state.search_results
    if results:
        options = [
            f"{idx + 1}. {item.display_name} ({item.lat:.5f}, {item.lon:.5f})"
            for idx, item in enumerate(results)
        ]
        col_sel, col_jump = st.columns([5, 1], vertical_alignment="bottom")
        with col_sel:
            selected_idx = st.selectbox(
                "Matching Places",
                options=range(len(options)),
                format_func=lambda i: options[i],
                label_visibility="collapsed",
                key="search_result_picker",
            )
        with col_jump:
            if st.button("Jump to Pin", width="stretch"):
                chosen = results[selected_idx]
                st.session_state.last_handled_click = None
                st.session_state.search_results = []
                st.session_state.search_performed = False
                _apply_pin_update(
                    chosen.lat,
                    chosen.lon,
                    source="Nominatim OSM Place Search",
                    zoom=SELECTED_ZOOM,
                )
                st.rerun()
    elif st.session_state.search_performed and st.session_state.last_search_query:
        st.caption(
            f"No matching places returned for **{st.session_state.last_search_query}** "
            "(try a broader locality, city, or check network connectivity)."
        )


def _render_location_card(place: PlaceDetails) -> None:
    """Display resolved place details and exact coordinates."""
    with st.container(border=True):
        header_col, badge_col = st.columns([3, 2], vertical_alignment="center")
        with header_col:
            st.subheader("Resolved Location", divider=False)
        with badge_col:
            if place.geocode_status == "live":
                st.markdown(":green-badge[LIVE GEOCODE]")
            elif place.geocode_status == "fallback":
                st.markdown(":orange-badge[FALLBACK]")
            else:
                st.markdown(":gray-badge[DEFAULT PIN]" if st.session_state.is_default_pin else ":gray-badge[MANUAL]")

        if st.session_state.is_default_pin:
            st.info(
                "Showing the neutral initial default pin (India center). "
                "Click the map, search a place above, or enter coordinates in the sidebar."
            )

        if place.geocode_status == "fallback" and place.error_message:
            st.warning(f"Reverse geocoding fallback: {place.error_message}")

        st.code(f"{st.session_state.lat:.6f}, {st.session_state.lon:.6f}", language=None)

        c1, c2 = st.columns(2)
        with c1:
            st.markdown(f"**Locality / Suburb:** {place.suburb_or_locality or '—'}")
            st.markdown(f"**Street / Road:** {place.road_or_street or '—'}")
            st.markdown(f"**City / Town:** {place.city_or_town or '—'}")
        with c2:
            st.markdown(f"**District:** {place.district or '—'}")
            st.markdown(f"**State:** {place.state or '—'}")
            st.markdown(f"**PIN Code:** {place.postcode or '—'}")

        st.markdown(f"**Country:** {place.country or '—'}")
        st.caption(place.display_name or "Full address will appear after selecting a site pin.")


def _render_plot_input_card() -> float | None:
    """Render core plot inputs with live unit conversions and return plot_area_sqm."""
    with st.container(border=True):
        st.subheader("Core Plot Requirements", divider=False)

        new_label = st.text_input(
            "Site Name / Project Label",
            value=st.session_state.site_label,
            placeholder="Auto-filled from locality/city after pin selection",
        )
        if new_label != st.session_state.site_label:
            st.session_state.site_label = new_label
            st.session_state.site_label_user_edited = True

        area_col, unit_col = st.columns([3, 2])
        with area_col:
            raw_area = st.number_input(
                "Plot Area",
                min_value=0.0,
                value=st.session_state.plot_area_value,
                step=10.0,
                format="%.2f",
                placeholder="Enter plot area...",
            )
            st.session_state.plot_area_value = raw_area
        with unit_col:
            area_unit: PlotAreaUnit = st.selectbox(
                "Unit",
                options=["sq.m", "sq.ft", "sq.yd", "acres"],
                index=["sq.m", "sq.ft", "sq.yd", "acres"].index(st.session_state.plot_area_unit),
            )
            st.session_state.plot_area_unit = area_unit

        area_sqm: float | None = None
        if raw_area is not None:
            area_sqm = convert_to_sqm(raw_area, area_unit)
            if area_sqm > 0:
                m1, m2, m3 = st.columns(3)
                m1.metric("sq.m", f"{area_sqm:,.2f}", border=True)
                m2.metric("sq.yd", f"{convert_from_sqm(area_sqm, 'sq.yd'):,.2f}", border=True)
                m3.metric("acres", f"{convert_from_sqm(area_sqm, 'acres'):,.4f}", border=True)
            else:
                st.error("Plot area must be greater than 0.")
        else:
            st.caption("No plot area entered yet (left unset — zero silent defaults).")

        meta_c1, meta_c2 = st.columns(2)
        with meta_c1:
            epistemic: EpistemicStatus = st.selectbox(
                "Epistemic Status (Plot Area)",
                options=["Known", "Uncertain"],
                index=["Known", "Uncertain"].index(st.session_state.plot_area_epistemic),
            )
            st.session_state.plot_area_epistemic = epistemic
        with meta_c2:
            confidence: ConfidenceLevel = st.selectbox(
                "Confidence (Plot Area)",
                options=["High", "Medium", "Low"],
                index=["High", "Medium", "Low"].index(st.session_state.plot_area_confidence),
            )
            st.session_state.plot_area_confidence = confidence

        notes = st.text_area(
            "Site Notes (optional)",
            value=st.session_state.site_notes,
            placeholder="Survey number, corner plot notes, site observations...",
            height=80,
        )
        st.session_state.site_notes = notes

    return area_sqm


def _render_roadmap() -> None:
    """Render compact build roadmap strip for Steps 1–11."""
    st.subheader("Build Roadmap")
    badge_parts: list[str] = []
    for step_num, title, status in ROADMAP_STEPS:
        if status == "Complete":
            badge_parts.append(f":green-badge[Step {step_num}: {title} · Complete]")
        else:
            badge_parts.append(f":gray-badge[Step {step_num}: {title} · Pending]")
    st.markdown(" ".join(badge_parts))


def main() -> None:
    st.set_page_config(
        page_title="SiteScope v2 — Base Website",
        page_icon="📍",
        layout="wide",
    )
    _init_session_state()
    basemap_label = _render_sidebar()

    st.title("SiteScope v2")
    st.caption("Step 1 of 11 — Base Site Pinning, Place Resolution & Metadata Capture")

    _render_search_bar()

    map_col, panel_col = st.columns([3, 2], gap="large")
    with map_col:
        folium_map = _build_map(
            lat=float(st.session_state.lat),
            lon=float(st.session_state.lon),
            zoom=int(st.session_state.zoom),
            basemap_label=basemap_label,
        )
        map_output = st_folium(
            folium_map,
            key="base_site_map",
            returned_objects=["last_clicked"],
            width="100%",
            height=460,
        )
        clicked = map_output.get("last_clicked") if isinstance(map_output, dict) else None
        if isinstance(clicked, dict) and "lat" in clicked and "lng" in clicked:
            clicked_lat = float(clicked["lat"])
            clicked_lon = float(clicked["lng"])
            click_pair = (round(clicked_lat, 6), round(clicked_lon, 6))
            differs_from_current = (
                abs(clicked_lat - float(st.session_state.lat)) > COORD_EPSILON
                or abs(clicked_lon - float(st.session_state.lon)) > COORD_EPSILON
            )
            differs_from_last_handled = click_pair != st.session_state.last_handled_click
            if differs_from_current and differs_from_last_handled:
                st.session_state.last_handled_click = click_pair
                _apply_pin_update(
                    clicked_lat,
                    clicked_lon,
                    source="User Map Pin",
                    zoom=max(int(st.session_state.zoom), 15),
                )
                st.rerun()

    with panel_col:
        _render_location_card(st.session_state.place_details)
        area_sqm = _render_plot_input_card()

    validation = validate_base_site(
        lat=float(st.session_state.lat),
        lon=float(st.session_state.lon),
        plot_area_sqm=area_sqm,
    )
    for err in validation.errors:
        st.error(err)
    for warn in validation.warnings:
        st.warning(warn)

    profile, params = _build_tracked_params(
        lat=float(st.session_state.lat),
        lon=float(st.session_state.lon),
        is_default_pin=bool(st.session_state.is_default_pin),
        coord_source=str(st.session_state.coord_source),
        place=st.session_state.place_details,
        area_sqm=area_sqm,
        area_unit=st.session_state.plot_area_unit,
        area_epistemic=st.session_state.plot_area_epistemic,
        area_confidence=st.session_state.plot_area_confidence,
    )
    workspace_state = SiteWorkspaceState(base_site=profile)
    json_payload = workspace_state.model_dump_json(indent=2)

    st.divider()
    st.subheader("Tracked Parameters")
    rows = [
        {
            "ID": p.parameter_id,
            "Owner": p.owner,
            "Value": "—" if p.value is None else str(p.value),
            "Unit": p.unit or "—",
            "Epistemic": p.epistemic_status,
            "Control": p.control_status,
            "Confidence": p.confidence,
            "Source": p.source,
            "Date": p.date,
        }
        for p in params
    ]
    st.dataframe(rows, width="stretch", hide_index=True)

    dl_col, _ = st.columns([1, 3])
    with dl_col:
        st.download_button(
            label="Download Base Site JSON",
            data=json_payload,
            file_name="site_profile.json",
            mime="application/json",
            width="stretch",
        )

    with st.expander("Raw JSON State", expanded=False):
        st.code(json_payload, language="json")

    st.divider()
    _render_roadmap()


if __name__ == "__main__":
    main()
