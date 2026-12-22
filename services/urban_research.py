"""Site Memory, Cultural DNA & Pipeline research with hierarchical fallback cascade.

Cascade order (most specific -> broader context):
  1. Site / Street
  2. Locality / Neighborhood
  3. City / Town
  4. District / Regional

Provider strategy (never hangs, never returns blank on quota-gated search tool):
  1. Try Gemini (default gemini-helium, fallback gemini-3.5-flash-lite) WITH Google Search grounding.
  2. If Google Search grounding hits 429/unavailable, fetch live Wikipedia public summary across
     the specificity cascade (zero API key) and synthesize structured JSON via plain Gemini
     (gemini-helium -> gemini-3.5-flash-lite).
  3. If Gemini is unconfigured or fails entirely, return the matched Wikipedia public summary
     directly with citation URL so Site Memory remains useful and transparent.
"""

from __future__ import annotations

import json
import os
import re
from typing import Any, Literal

import requests

from schemas.urban import (
    PastTrajectory,
    PipelineProject,
    UrbanResearchCitation,
    UrbanResearchResult,
)

DEFAULT_GEMINI_MODEL = "gemini-helium"
FALLBACK_GEMINI_MODEL = "gemini-3.5-flash-lite"
RESEARCH_SOURCE_TAG = "Gemini Search Grounding (Verify Primary Docs)"
WIKI_GEMINI_SOURCE_TAG = "Gemini + Wikipedia Fallback (Verify Primary Docs)"
WIKI_ONLY_SOURCE_TAG = "Wikipedia Public Summary (Verify Primary Docs)"

SpecificityLevel = Literal["Site / Street", "Locality", "City", "District / Regional", "Unknown"]

_VALID_PROJECT_TYPES = {"Road", "Metro", "Rail", "Flyover", "Airport/Port", "Corridor/SEZ", "Other"}
_VALID_STATUS_TIERS = {"Sanctioned & Funded", "DPR / Alignment Notified", "Proposal / Rumor"}
_VALID_ROW = {"Acquired", "In Progress", "Pending / Disputed", "Unknown"}
_VALID_CRED = {"High", "Medium", "Low"}
_VALID_SPECIFICITY = {"Site / Street", "Locality", "City", "District / Regional", "Unknown"}

_WIKI_SEARCH_URL = "https://en.wikipedia.org/w/api.php"
_WIKI_SUMMARY_URL = "https://en.wikipedia.org/api/rest_v1/page/summary/{title}"
_HTTP_HEADERS = {"User-Agent": "SiteScope-v2-Urban/1.0"}


def _build_specificity_ladder(
    road_or_street: str,
    locality: str,
    city: str,
    district: str,
    state: str,
) -> list[tuple[SpecificityLevel, str]]:
    """Build ordered (specificity_level, query) ladder from site -> region."""
    ladder: list[tuple[SpecificityLevel, str]] = []
    seen_q: set[str] = set()

    def _add(level: SpecificityLevel, parts: list[str]) -> None:
        q = " ".join(p.strip() for p in parts if p.strip())
        if q and q.lower() not in seen_q:
            seen_q.add(q.lower())
            ladder.append((level, q))

    if road_or_street.strip():
        _add("Site / Street", [road_or_street, locality, city])
    if locality.strip():
        _add("Locality", [locality, city])
    if city.strip():
        _add("City", [city, state])
    if district.strip():
        _add("District / Regional", [district, state])
    if state.strip():
        _add("District / Regional", [state, "India"])
    return ladder


def _fetch_wikipedia_cascade(
    ladder: list[tuple[SpecificityLevel, str]],
    timeout: int = 6,
) -> tuple[SpecificityLevel, str, str, list[UrbanResearchCitation]]:
    """Query Wikipedia public API down the specificity ladder until a real match is found.

    Returns (specificity_level, title, extract, citations).
    """
    if not ladder:
        return "Unknown", "", "", []

    for level, query in ladder:
        try:
            search_resp = requests.get(
                _WIKI_SEARCH_URL,
                params={"action": "query", "list": "search", "srsearch": query, "srlimit": 2, "format": "json"},
                headers=_HTTP_HEADERS,
                timeout=timeout,
            )
            search_resp.raise_for_status()
            hits = (search_resp.json().get("query") or {}).get("search") or []
            if not hits:
                continue

            for hit in hits:
                title = str(hit.get("title") or "").strip()
                if not title:
                    continue
                sum_resp = requests.get(
                    _WIKI_SUMMARY_URL.format(title=requests.utils.quote(title, safe="")),
                    headers=_HTTP_HEADERS,
                    timeout=timeout,
                )
                if sum_resp.status_code != 200:
                    continue
                summary = sum_resp.json()
                extract = str(summary.get("extract") or "").strip()
                if len(extract) < 60:
                    continue
                page_url = (
                    ((summary.get("content_urls") or {}).get("desktop") or {}).get("page")
                    or f"https://en.wikipedia.org/wiki/{requests.utils.quote(title.replace(' ', '_'))}"
                )
                return (
                    level,
                    title,
                    extract,
                    [UrbanResearchCitation(title=f"Wikipedia: {title}", url=str(page_url))],
                )
        except (requests.exceptions.RequestException, ValueError):
            continue

    return "Unknown", "", "", []


def _extract_json_block(text: str) -> dict[str, Any] | None:
    """Extract a JSON object from raw model text or a fenced ```json block."""
    if not text:
        return None
    fenced = re.search(r"```(?:json)?\s*(\{.*?\})\s*```", text, flags=re.DOTALL | re.IGNORECASE)
    candidate = fenced.group(1) if fenced else text.strip()
    if not candidate.startswith("{"):
        start = candidate.find("{")
        end = candidate.rfind("}")
        if start != -1 and end > start:
            candidate = candidate[start : end + 1]
    try:
        parsed = json.loads(candidate)
        return parsed if isinstance(parsed, dict) else None
    except ValueError:
        return None


def _extract_citations(response: Any) -> list[UrbanResearchCitation]:
    """Pull web grounding source titles and URLs from a google-genai response."""
    citations: list[UrbanResearchCitation] = []
    seen: set[str] = set()
    candidates = getattr(response, "candidates", None) or []
    for cand in candidates:
        meta = getattr(cand, "grounding_metadata", None)
        if meta is None:
            continue
        chunks = getattr(meta, "grounding_chunks", None) or []
        for chunk in chunks:
            web = getattr(chunk, "web", None)
            if web is None:
                continue
            url = str(getattr(web, "uri", "") or "").strip()
            title = str(getattr(web, "title", "") or url).strip()
            if url and url not in seen:
                seen.add(url)
                citations.append(UrbanResearchCitation(title=title, url=url))
    return citations[:12]


def _normalize_projects(raw_list: Any, source_tag: str) -> list[PipelineProject]:
    projects: list[PipelineProject] = []
    if not isinstance(raw_list, list):
        return projects
    for item in raw_list:
        if not isinstance(item, dict):
            continue
        name = str(item.get("project_name") or "").strip()
        if not name:
            continue
        ptype = str(item.get("project_type") or "Other")
        if ptype not in _VALID_PROJECT_TYPES:
            ptype = "Other"
        tier = str(item.get("status_tier") or "Proposal / Rumor")
        if tier not in _VALID_STATUS_TIERS:
            tier = "Proposal / Rumor"
        row = str(item.get("row_acquisition_status") or "Unknown")
        if row not in _VALID_ROW:
            row = "Unknown"
        cred = str(item.get("execution_credibility") or "Low")
        if cred not in _VALID_CRED:
            cred = "Low"
        projects.append(
            PipelineProject(
                project_name=name,
                project_type=ptype,  # type: ignore[arg-type]
                status_tier=tier,  # type: ignore[arg-type]
                row_acquisition_status=row,  # type: ignore[arg-type]
                agency=str(item.get("agency") or "").strip(),
                target_opening_year=str(item.get("target_opening_year") or "").strip(),
                execution_credibility=cred,  # type: ignore[arg-type]
                source_note=source_tag,
                enters_base_case=False,  # Strictly recomputed in engine/urban.py.
            )
        )
    return projects


def _build_prompt(
    place_desc: str,
    lat: float,
    lon: float,
    wiki_level: SpecificityLevel,
    wiki_title: str,
    wiki_extract: str,
) -> str:
    wiki_block = ""
    if wiki_extract:
        wiki_block = (
            f"\nReference Public Summary (Wikipedia — matched at '{wiki_level}' level, article '{wiki_title}'):\n"
            f'"""{wiki_extract}"""\n'
        )
    return f"""You are a neutral, skeptical Indian urban historian and planning researcher.
Research the **Memory & Significance of Place** for this pin/corridor:
{place_desc} (coordinates: {lat:.5f}, {lon:.5f}).
{wiki_block}
HIERARCHICAL SPECIFICITY RULE (STRICT):
1. First try **Site / Street** specificity (exact road/junction/landmark history).
2. If the exact site has no notable documented specificity, fall back to **Locality** specificity.
3. If the locality lacks specifics, fall back to **City** specificity.
4. If the city lacks specifics, fall back to **District / Regional** specificity.
Never fabricate hyper-local facts or claim certainty where none exists — report honestly which level you used in `specificity_level` and explain why in `specificity_note`.
If project status is unclear, mark it "Proposal / Rumor".

Return ONLY a valid JSON object matching this exact structure:
{{
  "specificity_level": "Site / Street|Locality|City|District / Regional",
  "specificity_note": "1 short sentence noting the scale used (e.g., exact site lacked records so locality/city context was applied)",
  "summary": "2-3 sentence grounded memory & significance overview",
  "past": {{
    "historical_transitions": "how this corridor/locality/city evolved over decades",
    "legacy_identity": "legacy trade, civic, institutional, or industrial identity",
    "heritage_cultural_significance": "specific heritage sites, cultural memory, or emotional landmarks",
    "redevelopment_waves": "past redevelopment waves and building-form shifts",
    "master_plan_evolution": "past zoning or master-plan shifts",
    "social_dna_profile": "typical resident, business, and visitor profile",
    "community_sensitivities": "local community, heritage, ecological, or RWA sensitivities",
    "seasonal_festival_rhythms": "seasonal, festival, academic, or tourism demand/crowd rhythms"
  }},
  "intrinsic_assets": ["non-replicable local assets: coastline, hills, waterfront, heritage, campus, etc."],
  "regional_spillover_drivers": ["airport, port, IT, industrial, or tourism spillover drivers"],
  "pipeline_projects": [
    {{
      "project_name": "exact named project",
      "project_type": "Road|Metro|Rail|Flyover|Airport/Port|Corridor/SEZ|Other",
      "status_tier": "Sanctioned & Funded|DPR / Alignment Notified|Proposal / Rumor",
      "row_acquisition_status": "Acquired|In Progress|Pending / Disputed|Unknown",
      "agency": "implementing agency",
      "target_opening_year": "year or TBD",
      "execution_credibility": "High|Medium|Low"
    }}
  ]
}}"""


def _parse_gemini_result(
    text: str,
    citations: list[UrbanResearchCitation],
    source_tag: str,
    grounding_mode: str,
    fallback_level: SpecificityLevel,
    fallback_note: str,
) -> UrbanResearchResult:
    parsed = _extract_json_block(text)
    if parsed is None:
        return UrbanResearchResult(
            status="partial",
            summary=text[:1200] if text else "",
            specificity_level=fallback_level,
            specificity_note=fallback_note,
            grounding_mode=grounding_mode,
            past=PastTrajectory(
                historical_transitions=text[:800] if text else "",
                epistemic_status="Uncertain",
                confidence="Medium",
                source=source_tag,
            ),
            citations=citations,
            error_message=f"{grounding_mode} returned non-JSON text; summary captured for manual review.",
        )

    raw_level = str(parsed.get("specificity_level") or fallback_level).strip()
    level: SpecificityLevel = raw_level if raw_level in _VALID_SPECIFICITY else fallback_level  # type: ignore[assignment]
    spec_note = str(parsed.get("specificity_note") or fallback_note).strip()
    raw_past = parsed.get("past") if isinstance(parsed.get("past"), dict) else {}
    past = PastTrajectory(
        historical_transitions=str(raw_past.get("historical_transitions") or "").strip(),
        legacy_identity=str(raw_past.get("legacy_identity") or "").strip(),
        heritage_cultural_significance=str(raw_past.get("heritage_cultural_significance") or "").strip(),
        redevelopment_waves=str(raw_past.get("redevelopment_waves") or "").strip(),
        master_plan_evolution=str(raw_past.get("master_plan_evolution") or "").strip(),
        social_dna_profile=str(raw_past.get("social_dna_profile") or "").strip(),
        community_sensitivities=str(raw_past.get("community_sensitivities") or "").strip(),
        seasonal_festival_rhythms=str(raw_past.get("seasonal_festival_rhythms") or "").strip(),
        epistemic_status="Uncertain",
        confidence="Medium",
        source=source_tag,
    )
    intrinsic = [str(x).strip() for x in (parsed.get("intrinsic_assets") or []) if str(x).strip()]
    spillover = [str(x).strip() for x in (parsed.get("regional_spillover_drivers") or []) if str(x).strip()]
    projects = _normalize_projects(parsed.get("pipeline_projects"), source_tag)

    return UrbanResearchResult(
        status="live",
        summary=str(parsed.get("summary") or "").strip(),
        specificity_level=level,
        specificity_note=spec_note,
        grounding_mode=grounding_mode,
        past=past,
        intrinsic_assets=intrinsic,
        regional_spillover_drivers=spillover,
        pipeline_projects=projects,
        citations=citations,
        error_message=None,
    )


def research_area_trajectory(
    locality: str,
    city: str,
    district: str,
    state: str,
    lat: float,
    lon: float,
    gemini_api_key: str | None = None,
    gemini_model: str | None = None,
    road_or_street: str = "",
) -> UrbanResearchResult:
    """Resolve Site Memory & Significance cascading Site -> Locality -> City -> Regional.

    1. Tries Gemini with Google Search grounding (default gemini-helium, fallback gemini-3.5-flash-lite).
    2. If Google Search grounding fails/quota-limits (429), fetches Wikipedia public summary down
       the specificity ladder and synthesizes structured JSON via plain Gemini (no Search tool).
    3. If Gemini is unavailable/unconfigured, returns the matched Wikipedia public summary directly.
    """
    ladder = _build_specificity_ladder(road_or_street, locality, city, district, state)
    place_desc = (
        ", ".join(p for p in (road_or_street, locality, city, district, state) if p.strip())
        or f"{lat:.5f}, {lon:.5f}"
    )
    cleaned_key = (gemini_api_key or "").strip()
    primary_model = (gemini_model or os.environ.get("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL).strip()
    models_to_try = [primary_model]
    if primary_model != FALLBACK_GEMINI_MODEL:
        models_to_try.append(FALLBACK_GEMINI_MODEL)

    errors: list[str] = []

    if cleaned_key:
        from google import genai
        from google.genai import types

        # Fast-fail timeout so free-tier 429 on Search grounding doesn't stall the UI.
        http_opts = types.HttpOptions(api_version="v1", timeout=20000)

        # Tier 1: Gemini + Google Search grounding
        search_prompt = _build_prompt(place_desc, lat, lon, "Unknown", "", "")
        for model_name in models_to_try:
            try:
                client = genai.Client(api_key=cleaned_key, http_options=http_opts)
                resp = client.models.generate_content(
                    model=model_name,
                    contents=search_prompt,
                    config=types.GenerateContentConfig(
                        tools=[types.Tool(google_search=types.GoogleSearch())],
                        temperature=0.2,
                    ),
                )
                text = str(getattr(resp, "text", "") or "").strip()
                if not text:
                    errors.append(f"{model_name} (search): empty response")
                    continue
                citations = _extract_citations(resp)
                return _parse_gemini_result(
                    text=text,
                    citations=citations,
                    source_tag=f"{RESEARCH_SOURCE_TAG} · {model_name}",
                    grounding_mode=f"Gemini + Google Search ({model_name})",
                    fallback_level="Locality" if locality.strip() else ("City" if city.strip() else "District / Regional"),
                    fallback_note="Resolved with Google Search grounding.",
                )
            except Exception as exc:  # noqa: BLE001
                err_str = str(exc)
                errors.append(f"{model_name} (search): {err_str.splitlines()[0][:140]}")
                # If Search grounding itself is quota-gated (429 RESOURCE_EXHAUSTED), jump straight
                # to Tier 2 (Wikipedia + plain Gemini) instead of waiting on another Search 429.
                if "429" in err_str or "RESOURCE_EXHAUSTED" in err_str:
                    break

        # Tier 2: Wikipedia public summary cascade + plain Gemini synthesis (no Search tool quota)
        wiki_level, wiki_title, wiki_extract, wiki_citations = _fetch_wikipedia_cascade(ladder)
        wiki_note = (
            f"Google Search grounding unavailable; grounded using Wikipedia '{wiki_title}' ({wiki_level} level)."
            if wiki_title
            else "Google Search grounding unavailable; using Gemini regional/historical knowledge (verify primary docs)."
        )
        plain_prompt = _build_prompt(place_desc, lat, lon, wiki_level, wiki_title, wiki_extract)

        for model_name in models_to_try:
            try:
                client = genai.Client(api_key=cleaned_key, http_options=http_opts)
                resp = client.models.generate_content(
                    model=model_name,
                    contents=plain_prompt,
                    config=types.GenerateContentConfig(temperature=0.2),
                )
                text = str(getattr(resp, "text", "") or "").strip()
                if not text:
                    errors.append(f"{model_name} (plain): empty response")
                    continue
                return _parse_gemini_result(
                    text=text,
                    citations=wiki_citations,
                    source_tag=f"{WIKI_GEMINI_SOURCE_TAG} · {model_name}",
                    grounding_mode=f"Gemini + Wikipedia Fallback ({model_name})"
                    if wiki_title
                    else f"Gemini Plain Knowledge Fallback ({model_name})",
                    fallback_level=wiki_level if wiki_level != "Unknown" else ("City" if city.strip() else "District / Regional"),
                    fallback_note=wiki_note,
                )
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{model_name} (plain): {str(exc).splitlines()[0][:140]}")
    else:
        wiki_level, wiki_title, wiki_extract, wiki_citations = _fetch_wikipedia_cascade(ladder)

    # Tier 3: Wikipedia public summary direct fallback (works with zero API key!)
    if wiki_title and wiki_extract:
        note = (
            f"Matched Wikipedia '{wiki_title}' at **{wiki_level}** specificity "
            "(broader context applied where exact site lacked a dedicated article)."
        )
        if errors:
            note += f" Gemini unavailable: {'; '.join(errors[:2])}"
        return UrbanResearchResult(
            status="partial",
            summary=wiki_extract,
            specificity_level=wiki_level,
            specificity_note=note,
            grounding_mode="Wikipedia Public Summary (Zero-Key Fallback)",
            past=PastTrajectory(
                historical_transitions=wiki_extract,
                epistemic_status="Uncertain",
                confidence="Low",
                source=WIKI_ONLY_SOURCE_TAG,
            ),
            citations=wiki_citations,
            error_message=note if errors else None,
        )

    return UrbanResearchResult(
        status="error" if cleaned_key else "skipped",
        error_message=(
            f"Site Memory unavailable ({' | '.join(errors)}). All fields remain manually editable."
            if errors
            else "No GEMINI_API_KEY configured and no matching Wikipedia summary found. All fields remain manually editable."
        ),
    )
