"""Tests for HTML parsers, layout-change failures, script sanitization, and normalizers."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest

from grantpipe.fetcher import PoliteFetcher
from grantpipe.fixtures import FixtureRegistry
from grantpipe.models import RawPage
from grantpipe.normalizers import (
    canonicalize_url,
    normalize_amount,
    normalize_date,
    normalize_deadline,
    normalize_text,
)
from grantpipe.parsers import CivicGrantsAdapter, EuroHorizonAdapter, NordicResearchAdapter


def test_all_three_fixture_sites_parse_with_pagination_and_script_stripping() -> None:
    reg = FixtureRegistry.default()
    with PoliteFetcher(transport=reg.build_transport(), min_delay_seconds=0.0) as fetcher:
        civic = CivicGrantsAdapter()
        p1 = fetcher.fetch("civic_grants", civic.seed_urls[0])
        g1, f1, next_urls = civic.parse_page(p1)
        assert len(g1) == 2
        assert f1 == []
        assert next_urls == ["https://civic-grants.fixture.local/page/2"]
        # Script tag must be stripped and never executed
        assert "window.__xss" not in (g1[0].description or "")
        # Escaped img tag stays inert text
        assert "<img src=x onerror=alert(1)>" in (g1[1].description or "")

        p2 = fetcher.fetch("civic_grants", next_urls[0])
        g2, f2, next2 = civic.parse_page(p2)
        assert len(g2) == 1
        assert g2[0].deadline_raw == "2020-01-15"
        assert next2 == []

        euro = EuroHorizonAdapter()
        pe = fetcher.fetch("euro_horizon", euro.seed_urls[0])
        ge, fe, _ = euro.parse_page(pe)
        assert len(ge) == 3
        assert fe == []

        nordic = NordicResearchAdapter()
        pn = fetcher.fetch("nordic_research", nordic.seed_urls[0])
        gn, fn, _ = nordic.parse_page(pn)
        assert len(gn) == 2
        assert fn == []
        assert gn[0].source_url == "https://nordic-research.fixture.local/grants/nordic-marine-2027"


@pytest.mark.parametrize(
    "adapter_cls",
    [CivicGrantsAdapter, EuroHorizonAdapter, NordicResearchAdapter],
    ids=["civic", "euro", "nordic"],
)
def test_layout_change_produces_failure_report(adapter_cls: type) -> None:
    adapter = adapter_cls()
    changed_page = RawPage(
        source=adapter.name,
        url="https://example.fixture.local/changed",
        status_code=200,
        content_type="text/html",
        html="<html><body><div class='totally-new-layout'>Hello</div></body></html>",
        content_hash="abc",
        fetched_at=datetime.now(UTC),
    )
    grants, failures, _ = adapter.parse_page(changed_page)
    assert grants == []
    assert len(failures) == 1
    assert "Layout mismatch" in failures[0].reason


@pytest.mark.parametrize(
    "raw,expected",
    [
        pytest.param(None, "", id="none"),
        pytest.param("   ", "", id="whitespace_only"),
        pytest.param(
            "Café\u00a0  Montréal\n\tGrant", "Café Montréal Grant", id="unicode_and_spaces"
        ),
        pytest.param("ＡＢＣ  １２３", "ABC 123", id="nfkc_fullwidth"),
    ],
)
def test_normalize_text(raw: str | None, expected: str) -> None:
    assert normalize_text(raw) == expected


@pytest.mark.parametrize(
    "raw_url,expected",
    [
        pytest.param(
            "HTTPS://Civic-Grants.Fixture.Local:443/grants/a/?utm_source=x&fbclid=1&id=7#sec",
            "https://civic-grants.fixture.local/grants/a?id=7",
            id="strips_tracking_and_fragment",
        ),
        pytest.param("", "", id="empty"),
    ],
)
def test_canonicalize_url(raw_url: str, expected: str) -> None:
    assert canonicalize_url(raw_url) == expected


@pytest.mark.parametrize(
    "raw_date,expected",
    [
        pytest.param(None, None, id="none"),
        pytest.param("", None, id="empty"),
        pytest.param("not-a-date", None, id="invalid"),
        pytest.param("2027-06-30", date(2027, 6, 30), id="iso"),
        pytest.param("15/03/2027", date(2027, 3, 15), id="dmy_slash"),
        pytest.param("March 30, 2027", date(2027, 3, 30), id="month_name"),
    ],
)
def test_normalize_date(raw_date: str | None, expected: date | None) -> None:
    assert normalize_date(raw_date) == expected


@pytest.mark.parametrize(
    "raw,expected",
    [
        pytest.param("Rolling", "rolling", id="rolling"),
        pytest.param("Ongoing", "rolling", id="ongoing"),
        pytest.param("2027-09-01", "2027-09-01", id="iso_date"),
        pytest.param("bad", "", id="invalid"),
    ],
)
def test_normalize_deadline(raw: str, expected: str) -> None:
    assert normalize_deadline(raw) == expected


@pytest.mark.parametrize(
    "raw,hint,expected",
    [
        pytest.param("Up to $50,000", None, (None, 50000.0, "USD"), id="up_to_usd"),
        pytest.param("10k-25k EUR", None, (10000.0, 25000.0, "EUR"), id="range_k_eur"),
        pytest.param("Varies", None, (None, None, None), id="varies"),
        pytest.param("£75k", None, (75000.0, 75000.0, "GBP"), id="single_gbp_k"),
        pytest.param("€1.5M", None, (1500000.0, 1500000.0, "EUR"), id="millions_eur"),
        pytest.param("999,999,999", "CAD", (999999999.0, 999999999.0, "CAD"), id="huge_with_hint"),
        pytest.param(None, None, (None, None, None), id="none"),
    ],
)
def test_normalize_amount(
    raw: str | None, hint: str | None, expected: tuple[float | None, float | None, str | None]
) -> None:
    assert normalize_amount(raw, currency_hint=hint) == expected
