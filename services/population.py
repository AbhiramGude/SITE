"""WorldPop API v3 gridded population & demographic dynamics service.

Endpoints verified against https://api.worldpop.org/v3/openapi.json (OpenAPI 3.0.0):
  - POST /population  {"geojson": <Polygon>, "year": 2026}
  - POST /indicators  {"geojson": <Polygon>, "year": 2026}
  - POST /trend       {"geojson": <Polygon>, "from_year": 2015, "to_year": 2030}
"""

from __future__ import annotations

import time
from typing import Any

import requests

from schemas.urban import ApiServiceStatus, PopulationTrendPoint, WorldPopDemographics

WORLDPOP_V3_BASE_URL = "https://api.worldpop.org/v3"
DEFAULT_TIMEOUT_SECONDS = 12
TARGET_YEAR = 2026
TREND_FROM_YEAR = 2015
TREND_TO_YEAR = 2030


def _compute_cagr_pct(points: list[PopulationTrendPoint], start_year: int = 2015, end_year: int = 2026) -> float | None:
    by_year = {p.year: p.total_population for p in points}
    p0 = by_year.get(start_year)
    p1 = by_year.get(end_year)
    if p0 is None or p1 is None or p0 <= 0 or end_year <= start_year:
        return None
    cagr = ((p1 / p0) ** (1.0 / (end_year - start_year)) - 1.0) * 100.0
    return round(cagr, 2)


def fetch_worldpop_demographics(
    geojson_polygon: dict[str, Any],
    worldpop_api_key: str | None = None,
    year: int = TARGET_YEAR,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> tuple[WorldPopDemographics, ApiServiceStatus]:
    """Fetch gridded population, demographic indicators, and 2015–2030 trend from WorldPop v3."""
    t0 = time.perf_counter()
    if not geojson_polygon or "coordinates" not in geojson_polygon:
        return (
            WorldPopDemographics(
                status="fallback",
                error_message="No valid catchment GeoJSON polygon available for WorldPop query.",
            ),
            ApiServiceStatus(
                service="WorldPop API v3",
                status="fallback",
                endpoint=WORLDPOP_V3_BASE_URL,
                latency_ms=0,
                message="Missing catchment polygon — using density preset fallback.",
            ),
        )

    headers: dict[str, str] = {"Content-Type": "application/json", "User-Agent": "SiteScope-v2-Urban/1.0"}
    cleaned_key = (worldpop_api_key or "").strip()
    if cleaned_key:
        headers["Authorization"] = f"Bearer {cleaned_key}"

    pop_data: dict[str, Any] | None = None
    ind_data: dict[str, Any] | None = None
    trend_data: dict[str, Any] | None = None
    errors: list[str] = []

    try:
        r_pop = requests.post(
            f"{WORLDPOP_V3_BASE_URL}/population",
            json={"geojson": geojson_polygon, "year": year},
            headers=headers,
            timeout=timeout,
        )
        r_pop.raise_for_status()
        pop_data = r_pop.json()
    except (requests.exceptions.RequestException, ValueError) as exc:
        errors.append(f"/population: {exc}")

    try:
        r_ind = requests.post(
            f"{WORLDPOP_V3_BASE_URL}/indicators",
            json={"geojson": geojson_polygon, "year": year},
            headers=headers,
            timeout=timeout,
        )
        r_ind.raise_for_status()
        ind_data = r_ind.json()
    except (requests.exceptions.RequestException, ValueError) as exc:
        errors.append(f"/indicators: {exc}")

    try:
        r_tr = requests.post(
            f"{WORLDPOP_V3_BASE_URL}/trend",
            json={"geojson": geojson_polygon, "from_year": TREND_FROM_YEAR, "to_year": TREND_TO_YEAR},
            headers=headers,
            timeout=timeout,
        )
        r_tr.raise_for_status()
        trend_data = r_tr.json()
    except (requests.exceptions.RequestException, ValueError) as exc:
        errors.append(f"/trend: {exc}")

    latency_ms = int((time.perf_counter() - t0) * 1000)

    if pop_data is None and ind_data is None and trend_data is None:
        err_msg = " | ".join(errors) or "WorldPop v3 unavailable."
        return (
            WorldPopDemographics(status="fallback", error_message=err_msg),
            ApiServiceStatus(
                service="WorldPop API v3",
                status="fallback",
                endpoint=WORLDPOP_V3_BASE_URL,
                latency_ms=latency_ms,
                message=f"WorldPop v3 failed ({err_msg}) — using city-tier density preset fallback.",
            ),
        )

    trend_points: list[PopulationTrendPoint] = []
    if isinstance(trend_data, dict):
        for row in trend_data.get("years") or []:
            if not isinstance(row, dict):
                continue
            try:
                trend_points.append(
                    PopulationTrendPoint(
                        year=int(row["data_year"]),
                        total_population=round(float(row["total_population"]), 1),
                        population_density=round(float(row.get("population_density", 0.0)), 1),
                    )
                )
            except (KeyError, TypeError, ValueError):
                continue
        trend_points.sort(key=lambda pt: pt.year)

    dep = (ind_data or {}).get("dependency_ratio") or {}
    shares = (ind_data or {}).get("shares") or {}

    def _pct(raw: Any) -> float | None:
        return round(float(raw) * 100.0, 1) if raw is not None else None

    total_pop = (
        round(float(pop_data["total_population"]), 1)
        if isinstance(pop_data, dict) and pop_data.get("total_population") is not None
        else (
            round(float(ind_data["total_population"]), 1)
            if isinstance(ind_data, dict) and ind_data.get("total_population") is not None
            else None
        )
    )
    area_km2 = (
        round(float(pop_data["area_km2"]), 3)
        if isinstance(pop_data, dict) and pop_data.get("area_km2") is not None
        else None
    )
    pop_density = (
        round(float(pop_data["population_density"]), 1)
        if isinstance(pop_data, dict) and pop_data.get("population_density") is not None
        else None
    )

    is_full = pop_data is not None and ind_data is not None and trend_data is not None
    status = "live" if is_full else "partial"
    cagr_pct = _compute_cagr_pct(trend_points, 2015, min(year, TREND_TO_YEAR))

    demographics = WorldPopDemographics(
        status=status,  # type: ignore[arg-type]
        data_year=int((pop_data or ind_data or {}).get("data_year", year)),
        data_source=str((pop_data or {}).get("data_source") or "WorldPop Global2 100 m (API v3)"),
        area_km2=area_km2,
        total_population=total_pop,
        population_density=pop_density,
        median_age=round(float(ind_data["median_age"]), 1) if isinstance(ind_data, dict) and ind_data.get("median_age") is not None else None,
        sex_ratio=round(float(ind_data["sex_ratio"]), 1) if isinstance(ind_data, dict) and ind_data.get("sex_ratio") is not None else None,
        dependency_ratio_total=round(float(dep["total"]), 1) if dep.get("total") is not None else None,
        dependency_ratio_young=round(float(dep["young"]), 1) if dep.get("young") is not None else None,
        dependency_ratio_old=round(float(dep["old"]), 1) if dep.get("old") is not None else None,
        youth_share_pct=_pct(shares.get("under_15")),
        working_age_share_pct=_pct(shares.get("age_15_64")),
        senior_share_pct=_pct(shares.get("age_65_plus")),
        annual_growth_rate_pct=cagr_pct,
        trend_points=trend_points,
        error_message=" | ".join(errors) if errors else None,
    )

    msg = (
        f"Fetched WorldPop v3 ({demographics.data_source}, {year}) — {total_pop:,.0f} residents in {area_km2:.2f} km²."
        if total_pop is not None and area_km2 is not None
        else f"Partial WorldPop v3 response ({' | '.join(errors)})."
    )
    return (
        demographics,
        ApiServiceStatus(
            service="WorldPop API v3",
            status=status,  # type: ignore[arg-type]
            endpoint=WORLDPOP_V3_BASE_URL,
            latency_ms=latency_ms,
            message=msg,
        ),
    )
