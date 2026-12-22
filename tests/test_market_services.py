"""Mocked unit tests for World Bank API v2 macro fetcher and read-only Gemini market helper."""

from __future__ import annotations

from unittest.mock import MagicMock, Mock, patch

import requests

from services.macro_wb import fetch_india_macro
from services.market_research import research_market_evidence


def _mock_resp(payload: object) -> Mock:
    resp = Mock()
    resp.status_code = 200
    resp.json.return_value = payload
    resp.raise_for_status.return_value = None
    return resp


def test_fetch_india_macro_live_and_offline() -> None:
    gdp_payload = [{"page": 1}, [{"date": "2025", "value": 7.82}, {"date": "2024", "value": 6.5}]]
    cpi_payload = [{"page": 1}, [{"date": "2025", "value": 2.40}, {"date": "2024", "value": 4.95}]]
    with patch("services.macro_wb.requests.get", side_effect=[_mock_resp(gdp_payload), _mock_resp(cpi_payload)]):
        bundle = fetch_india_macro()

    assert bundle.gdp_growth.status == "live"
    assert bundle.gdp_growth.value == 7.82
    assert bundle.gdp_growth.data_year == "2025"
    assert bundle.gdp_growth.param is not None
    assert bundle.gdp_growth.param.epistemic_status == "Known"
    assert bundle.cpi_inflation.value == 2.40
    assert bundle.cpi_inflation.data_year == "2025"

    with patch("services.macro_wb.requests.get", side_effect=requests.exceptions.Timeout("offline")):
        fb = fetch_india_macro()
    assert fb.gdp_growth.status == "fallback"
    assert fb.gdp_growth.value is None
    assert fb.cpi_inflation.status == "fallback"
    assert fb.cpi_inflation.value is None


def test_market_research_read_only_and_fallbacks() -> None:
    with (
        patch("services.market_research._fetch_wikipedia_cascade", return_value=("Unknown", "", "", [])),
        patch("services.market_research._get_portal_citations", return_value=[]),
    ):
        skipped = research_market_evidence("Pedda Waltair", "Visakhapatnam", "Andhra Pradesh", "")
    assert skipped.status == "skipped"
    assert skipped.error_message is not None

    fake_chunk = MagicMock()
    fake_chunk.web.uri = "https://registration.ap.gov.in/"
    fake_chunk.web.title = "IGRS AP"
    fake_resp = MagicMock()
    fake_resp.text = "Check IGRS AP portal for official market value rates."
    fake_resp.candidates = [MagicMock(grounding_metadata=MagicMock(grounding_chunks=[fake_chunk]))]

    fake_client = MagicMock()
    fake_client.models.generate_content.return_value = fake_resp
    fake_genai_module = MagicMock()
    fake_genai_module.Client.return_value = fake_client

    with patch.dict("sys.modules", {"google.genai": fake_genai_module, "google": MagicMock(genai=fake_genai_module)}):
        res = research_market_evidence("Pedda Waltair", "Visakhapatnam", "Andhra Pradesh", "test-key")
    assert res.status == "live"
    assert "IGRS AP" in res.summary_notes
    assert res.citations[0].url == "https://registration.ap.gov.in/"

    # Free-tier Search 429 falls back cleanly to plain Gemini + Wikipedia/Official Portals
    fake_plain_resp = MagicMock()
    fake_plain_resp.text = "Check AP RERA & IGRS directly; registered deed comps require portal lookup."
    fake_plain_resp.candidates = []
    fake_client.models.generate_content.side_effect = [
        RuntimeError("429 RESOURCE_EXHAUSTED"),
        RuntimeError("gemini-helium plain empty"),
        fake_plain_resp,
    ]
    with (
        patch.dict("sys.modules", {"google.genai": fake_genai_module, "google": MagicMock(genai=fake_genai_module)}),
        patch(
            "services.market_research._fetch_wikipedia_cascade",
            return_value=("City", "Visakhapatnam", "Major port city in Andhra Pradesh.", []),
        ),
    ):
        fb = research_market_evidence("Pedda Waltair", "Visakhapatnam", "Andhra Pradesh", "test-key")
    assert fb.status == "live"
    assert "Zero calculator inputs modified" in fb.summary_notes
    assert "AP RERA" in fb.summary_notes

    # Both Search & plain Gemini fail -> partial Wikipedia + Official Portals (no blank error)
    fake_client.models.generate_content.side_effect = RuntimeError("429 RESOURCE_EXHAUSTED")
    with (
        patch.dict("sys.modules", {"google.genai": fake_genai_module, "google": MagicMock(genai=fake_genai_module)}),
        patch(
            "services.market_research._fetch_wikipedia_cascade",
            return_value=("City", "Visakhapatnam", "Major port city in Andhra Pradesh.", []),
        ),
    ):
        part = research_market_evidence("Pedda Waltair", "Visakhapatnam", "Andhra Pradesh", "test-key")
    assert part.status == "partial"
    assert "Major port city" in part.summary_notes
