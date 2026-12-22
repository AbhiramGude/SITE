"""Optional read-only Gemini + public fallback helper for Section 2 market evidence notes.

STRICT RULE: Never auto-populates any financial/pricing calculator inputs.
Returns cited read-only notes + source URLs for human verification only.

Fallback strategy (never fails blank on free-tier Search grounding 429):
  1. Try Gemini (default gemini-helium, fallback gemini-3.5-flash-lite) WITH Google Search grounding.
  2. If Google Search grounding returns 429 / unavailable, gather public Wikipedia context
     (locality -> city -> state) + matched official portal links and synthesize concise
     read-only pointers via plain Gemini (no Search tool quota).
  3. If Gemini is unavailable/unconfigured, return the matched public pointers directly.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from schemas.market import MarketResearchResult
from schemas.urban import UrbanResearchCitation
from services.urban_research import _build_specificity_ladder, _fetch_wikipedia_cascade

DEFAULT_GEMINI_MODEL = "gemini-helium"
FALLBACK_GEMINI_MODEL = "gemini-3.5-flash-lite"
PORTALS_PATH = Path(__file__).resolve().parent.parent / "data" / "official_portals.json"


def _extract_citations(response: Any) -> list[UrbanResearchCitation]:
    citations: list[UrbanResearchCitation] = []
    seen: set[str] = set()
    for cand in getattr(response, "candidates", None) or []:
        meta = getattr(cand, "grounding_metadata", None)
        if meta is None:
            continue
        for chunk in getattr(meta, "grounding_chunks", None) or []:
            web = getattr(chunk, "web", None)
            if web is None:
                continue
            url = str(getattr(web, "uri", "") or "").strip()
            title = str(getattr(web, "title", "") or url).strip()
            if url and url not in seen:
                seen.add(url)
                citations.append(UrbanResearchCitation(title=title, url=url))
    return citations[:12]


def _get_portal_citations(state: str) -> list[UrbanResearchCitation]:
    if not PORTALS_PATH.exists():
        return []
    try:
        data = json.loads(PORTALS_PATH.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    items: list[dict[str, str]] = []
    states_map = data.get("states", {})
    cleaned_state = state.strip().lower()
    if cleaned_state:
        for st_name, links in states_map.items():
            if st_name.lower() in cleaned_state or cleaned_state in st_name.lower():
                items.extend(links)
                break
    items.extend(data.get("national", []))
    return [
        UrbanResearchCitation(title=str(i.get("name", "")), url=str(i.get("url", "")))
        for i in items
        if i.get("url")
    ]


def research_market_evidence(
    locality: str,
    city: str,
    state: str,
    gemini_api_key: str | None = None,
    gemini_model: str | None = None,
) -> MarketResearchResult:
    """Search public market evidence notes (read-only) with 429-resilient fallback."""
    cleaned_key = (gemini_api_key or "").strip()
    primary_model = (gemini_model or os.environ.get("GEMINI_MODEL") or DEFAULT_GEMINI_MODEL).strip()
    models_to_try = [primary_model]
    if primary_model != FALLBACK_GEMINI_MODEL:
        models_to_try.append(FALLBACK_GEMINI_MODEL)

    place = ", ".join(p.strip() for p in (locality, city, state) if p.strip()) or "India"
    portal_citations = _get_portal_citations(state)
    portal_list_str = "\n".join(f"- {c.title}: {c.url}" for c in portal_citations)

    ladder = _build_specificity_ladder("", locality, city, "", state)
    base_prompt = (
        f"Provide concise, skeptical, **read-only** market context pointers for real estate in **{place}**:\n"
        "1. Known demand drivers, major employers, or notable supply corridors publicly known for this market.\n"
        "2. Official verification steps (circle/guideline/ready-reckoner rates, RERA registered supply, registered deed comps).\n"
        "3. Explicitly highlight what CANNOT be verified from open web sources (e.g., exact registered deed comps, net effective rents, private absorption).\n"
        "Do NOT invent or guess prices, rents, cap rates, or absorption numbers."
    )

    errors: list[str] = []

    if cleaned_key:
        from google import genai
        from google.genai import types

        http_opts = types.HttpOptions(api_version="v1", timeout=20000)

        # Tier 1: Gemini + Google Search grounding
        for model_name in models_to_try:
            try:
                client = genai.Client(api_key=cleaned_key, http_options=http_opts)
                resp = client.models.generate_content(
                    model=model_name,
                    contents=base_prompt,
                    config=types.GenerateContentConfig(
                        tools=[types.Tool(google_search=types.GoogleSearch())],
                        temperature=0.2,
                    ),
                )
                text = str(getattr(resp, "text", "") or "").strip()
                if not text:
                    errors.append(f"{model_name} (search): empty response")
                    continue
                cits = [*_extract_citations(resp), *portal_citations]
                return MarketResearchResult(
                    status="live",
                    summary_notes=text,
                    citations=cits[:14],
                    error_message=None,
                )
            except Exception as exc:  # noqa: BLE001
                err_str = str(exc)
                errors.append(f"{model_name} (search): {err_str.splitlines()[0][:140]}")
                if "429" in err_str or "RESOURCE_EXHAUSTED" in err_str:
                    break

        # Tier 2: Wikipedia + Official Portals + plain Gemini (no Search tool quota)
        wiki_level, wiki_title, wiki_extract, wiki_citations = _fetch_wikipedia_cascade(ladder)
        plain_prompt = base_prompt
        if wiki_extract:
            plain_prompt += f"\n\nPublic Reference Summary ({wiki_level} — Wikipedia '{wiki_title}'):\n\"\"\"{wiki_extract}\"\"\""
        if portal_list_str:
            plain_prompt += f"\n\nOfficial Verification Portals:\n{portal_list_str}"
        plain_prompt += "\n\nNote clearly that Google Search grounding was unavailable, so users must verify current figures on the official portals above."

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
                header = f"*(Mode: Read-only Gemini `{model_name}` + Wikipedia/Official Portals fallback — Google Search quota gated. Zero calculator inputs modified.)*\n\n"
                return MarketResearchResult(
                    status="live",
                    summary_notes=header + text,
                    citations=[*wiki_citations, *portal_citations][:14],
                    error_message=None,
                )
            except Exception as exc:  # noqa: BLE001
                errors.append(f"{model_name} (plain): {str(exc).splitlines()[0][:140]}")
    else:
        wiki_level, wiki_title, wiki_extract, wiki_citations = _fetch_wikipedia_cascade(ladder)

    # Tier 3: Zero-key public fallback (Wikipedia + Official Portals)
    if wiki_extract or portal_citations:
        parts: list[str] = []
        if wiki_extract:
            parts.append(f"**{wiki_level} Context (Wikipedia — {wiki_title}):**\n{wiki_extract}")
        if portal_list_str:
            parts.append(f"**Official Verification Portals:**\n{portal_list_str}")
        if errors:
            parts.append(f"*Gemini fallback note: {'; '.join(errors[:2])}. No calculator inputs were modified.*")
        return MarketResearchResult(
            status="partial",
            summary_notes="\n\n".join(parts),
            citations=[*wiki_citations, *portal_citations][:14],
            error_message=None,
        )

    return MarketResearchResult(
        status="skipped" if not cleaned_key else "error",
        error_message=(
            "No GEMINI_API_KEY configured. Verify prices directly via official IGRS/RERA portal links."
            if not cleaned_key
            else f"Read-only market search unavailable ({' | '.join(errors)}). No calculator inputs were modified."
        ),
    )
