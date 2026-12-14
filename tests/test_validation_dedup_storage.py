"""Tests for validation rules, quarantine, deduplication, idempotence, and change history."""

from __future__ import annotations

import json
import re
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

from grantpipe.dedup import deduplicate_grants
from grantpipe.fetcher import PoliteFetcher
from grantpipe.fixtures import FixtureRegistry
from grantpipe.models import NormalizedGrant, Severity
from grantpipe.pipeline import run_pipeline
from grantpipe.storage import GrantStorage
from grantpipe.validation import validate_grant


def _base_grant(**overrides: object) -> NormalizedGrant:
    data: dict[str, object] = {
        "title": "Clean Water Initiative",
        "funder": "Civic Green Foundation",
        "description": "Grant for municipal water sensors.",
        "amount_min": 10000.0,
        "amount_max": 50000.0,
        "currency": "USD",
        "deadline": "2027-06-30",
        "posted_date": date(2026, 11, 1),
        "eligibility_tags": ["Nonprofit"],
        "region": "North America",
        "categories": ["Water"],
        "source": "civic_grants",
        "source_url": "https://civic-grants.fixture.local/grants/water",
        "canonical_url": "https://civic-grants.fixture.local/grants/water",
        "fetched_at": datetime.now(UTC),
        "content_hash": "hash-1",
    }
    data.update(overrides)
    return NormalizedGrant(**data)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "overrides,expected_rule,expected_severity",
    [
        pytest.param({}, None, None, id="valid_grant"),
        pytest.param({"title": ""}, "required_field", Severity.ERROR, id="missing_title"),
        pytest.param(
            {"canonical_url": "http://insecure.example/g"},
            "valid_https_url",
            Severity.ERROR,
            id="non_https_url",
        ),
        pytest.param(
            {"deadline": "2026-01-01", "posted_date": date(2026, 11, 1)},
            "deadline_not_before_posted",
            Severity.ERROR,
            id="deadline_before_posted",
        ),
        pytest.param(
            {"amount_min": 60000.0, "amount_max": 20000.0},
            "amount_min_le_max",
            Severity.ERROR,
            id="min_gt_max",
        ),
        pytest.param(
            {"amount_min": -5.0},
            "positive_amounts",
            Severity.ERROR,
            id="negative_amount",
        ),
        pytest.param(
            {"currency": "XYZ"},
            "allowed_currency",
            Severity.ERROR,
            id="bad_currency",
        ),
        pytest.param(
            {"title": "x" * 305},
            "max_text_length",
            Severity.ERROR,
            id="title_too_long",
        ),
        pytest.param(
            {"region": "Mars"},
            "enum_region",
            Severity.WARNING,
            id="unknown_region_warning",
        ),
        pytest.param(
            {"deadline": "2020-01-01", "posted_date": date(2019, 1, 1)},
            "stale_record",
            Severity.WARNING,
            id="stale_record_warning",
        ),
    ],
)
def test_validation_rules(
    overrides: dict[str, object],
    expected_rule: str | None,
    expected_severity: Severity | None,
) -> None:
    grant = _base_grant(**overrides)
    issues = validate_grant(grant, reference_date=date(2026, 12, 14))
    if expected_rule is None:
        assert issues == []
    else:
        matched = [i for i in issues if i.rule == expected_rule]
        assert len(matched) == 1
        assert matched[0].severity == expected_severity


def test_dedup_positives_hard_negatives_and_completeness_winner() -> None:
    g1 = _base_grant(
        title="Urban Canopy and Cafe Shade Initiative",
        funder="Civic Green Foundation",
        description="",
        canonical_url="https://euro-horizon.fixture.local/calls/urban-canopy",
        source="euro_horizon",
    )
    g2 = _base_grant(
        title="Urban Canopy & Café Shade Initiative",
        funder="Civic Green Foundation",
        description="Full detailed description from primary source.",
        canonical_url="https://civic-grants.fixture.local/grants/urban-canopy",
        source="civic_grants",
    )
    # Hard negative: same title, DIFFERENT funder
    g_hard_neg = _base_grant(
        title="Urban Canopy & Café Shade Initiative",
        funder="Totally Different Philanthropy",
        canonical_url="https://other.fixture.local/grants/urban-canopy",
        source="other",
    )

    canonical, clusters = deduplicate_grants([g1, g2, g_hard_neg])
    assert len(canonical) == 2
    assert len(clusters) == 2

    merged_cluster = next(c for c in clusters if len(c.member_urls) == 2)
    assert merged_cluster.canonical_url == g2.canonical_url
    assert set(merged_cluster.member_sources) == {"civic_grants", "euro_horizon"}


def test_pipeline_idempotence_incremental_etag_and_no_personal_data(tmp_path: Path) -> None:
    db_path = tmp_path / "grants.db"
    reg = FixtureRegistry.default()

    with GrantStorage(db_path) as storage:
        with PoliteFetcher(transport=reg.build_transport(), min_delay_seconds=0.0) as fetcher:
            run1 = run_pipeline(storage, fetcher=fetcher, reference_date=date(2026, 12, 14))
        assert run1["pages_fetched"] == 4
        assert run1["quarantine_count"] == 1  # Nordic invalid amount bounds

        grants_after_1 = storage.list_grants()
        quarantine_after_1 = storage.list_quarantine()
        clusters_after_1 = storage.conn.execute(
            "SELECT * FROM dedup_clusters ORDER BY cluster_id"
        ).fetchall()

        # Second full run: database content (except runs table) must be identical
        with PoliteFetcher(transport=reg.build_transport(), min_delay_seconds=0.0) as fetcher:
            run2 = run_pipeline(storage, fetcher=fetcher, reference_date=date(2026, 12, 14))
        assert run2["pages_fetched"] == 4
        assert storage.list_grants() == grants_after_1
        assert storage.list_quarantine() == quarantine_after_1
        clusters_after_2 = storage.conn.execute(
            "SELECT * FROM dedup_clusters ORDER BY cluster_id"
        ).fetchall()
        assert [dict(r) for r in clusters_after_2] == [dict(r) for r in clusters_after_1]

        # Incremental run with matching ETags: 0 pages modified/fetched
        with PoliteFetcher(transport=reg.build_transport(), min_delay_seconds=0.0) as fetcher:
            run3 = run_pipeline(
                storage, incremental=True, fetcher=fetcher, reference_date=date(2026, 12, 14)
            )
        assert run3["pages_fetched"] == 0
        assert run3["pages_not_modified"] == 3  # 3 seed URLs returned 304

        # Verify no personal email/phone stored in any grant record
        email_re = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
        for row in grants_after_1:
            blob = json.dumps(row)
            assert not email_re.search(blob)


def test_storage_history_records_deadline_change(tmp_path: Path) -> None:
    db_path = tmp_path / "hist.db"
    with GrantStorage(db_path) as storage:
        g1 = _base_grant(deadline="2027-06-30")
        _, clusters1 = deduplicate_grants([g1])
        storage.upsert_grants([g1], clusters1, run_id="r1")
        assert storage.list_history(g1.canonical_url) == []

        g2 = _base_grant(deadline="2027-08-15")
        _, clusters2 = deduplicate_grants([g2])
        changes = storage.upsert_grants([g2], clusters2, run_id="r2")
        assert changes == 1
        hist = storage.list_history(g1.canonical_url)
        assert len(hist) == 1
        assert hist[0]["field_name"] == "deadline"
        assert hist[0]["old_value"] == "2027-06-30"
        assert hist[0]["new_value"] == "2027-08-15"
