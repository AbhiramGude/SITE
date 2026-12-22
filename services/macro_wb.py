"""World Bank Open Data API v2 fetcher for India macro backdrop (zero API key)."""

from __future__ import annotations

import time

import requests

from schemas.market import IndiaMacroBundle, MacroIndicator
from schemas.metadata import TrackedParam
from schemas.urban import ApiServiceStatus

WORLD_BANK_BASE_URL = "https://api.worldbank.org/v2/country/IND/indicator"
DEFAULT_TIMEOUT_SECONDS = 8
GDP_INDICATOR = "NY.GDP.MKTP.KD.ZG"
CPI_INDICATOR = "FP.CPI.TOTL.ZG"


def _fetch_single_indicator(
    indicator_code: str,
    label: str,
    parameter_id: str,
    timeout: int = DEFAULT_TIMEOUT_SECONDS,
) -> tuple[MacroIndicator, ApiServiceStatus]:
    url = f"{WORLD_BANK_BASE_URL}/{indicator_code}"
    t0 = time.perf_counter()
    try:
        resp = requests.get(
            url,
            params={"format": "json", "per_page": 5},
            headers={"User-Agent": "SiteScope-v2-Market/1.0"},
            timeout=timeout,
        )
        resp.raise_for_status()
        payload = resp.json()
        rows = payload[1] if isinstance(payload, list) and len(payload) > 1 and isinstance(payload[1], list) else []
        latest = next((r for r in rows if isinstance(r, dict) and r.get("value") is not None), None)
        if latest is None:
            raise ValueError(f"No non-null values returned for {indicator_code}.")
    except (requests.exceptions.RequestException, ValueError, IndexError, TypeError) as exc:
        latency_ms = int((time.perf_counter() - t0) * 1000)
        return (
            MacroIndicator(
                indicator_code=indicator_code,
                label=label,
                status="fallback",
                value=None,
                data_year=None,
                param=None,
                error_message=str(exc),
            ),
            ApiServiceStatus(
                service=f"World Bank ({label})",
                status="fallback",
                endpoint=url,
                latency_ms=latency_ms,
                message=f"Unavailable ({exc}) — left blank (zero fake macro numbers).",
            ),
        )

    latency_ms = int((time.perf_counter() - t0) * 1000)
    data_year = str(latest.get("date") or "").strip()
    val = round(float(latest["value"]), 2)
    iso_date = f"{data_year}-12-31" if len(data_year) == 4 and data_year.isdigit() else "2025-12-31"

    param = TrackedParam(
        parameter_id=parameter_id,
        owner="2.Market",
        value=val,
        unit="%",
        epistemic_status="Known",
        control_status="External",
        confidence="High",
        source=f"World Bank API v2 (WDI, {data_year})",
        date=iso_date,
    )
    return (
        MacroIndicator(
            indicator_code=indicator_code,
            label=label,
            status="live",
            value=val,
            data_year=data_year,
            param=param,
            error_message=None,
        ),
        ApiServiceStatus(
            service=f"World Bank ({label})",
            status="live",
            endpoint=url,
            latency_ms=latency_ms,
            message=f"{val:.2f}% ({data_year})",
        ),
    )


def fetch_india_macro(timeout: int = DEFAULT_TIMEOUT_SECONDS) -> IndiaMacroBundle:
    """Fetch India GDP growth and CPI inflation from World Bank Open Data API v2."""
    gdp, gdp_health = _fetch_single_indicator(
        GDP_INDICATOR,
        "India GDP Growth",
        "2.1_india_gdp_growth_pct",
        timeout=timeout,
    )
    cpi, cpi_health = _fetch_single_indicator(
        CPI_INDICATOR,
        "India CPI Inflation",
        "2.1_india_cpi_inflation_pct",
        timeout=timeout,
    )
    return IndiaMacroBundle(
        gdp_growth=gdp,
        cpi_inflation=cpi,
        api_health=[gdp_health, cpi_health],
    )
