"""Tests for dedup v2 rules, blocking, review queue, and interval correctness."""

from __future__ import annotations

import hashlib

import pytest

from grantpipe.dedup import (
    blocking_keys_v2,
    deduplicate_grants_v2,
    has_conflicting_numbers,
    normalize_funder,
    pair_score_v2,
)
from grantpipe.hard_eval import (
    cluster_f1_bootstrap_ci,
    evaluate_hard_dedup_version,
    generate_hard_dedup_dataset,
    wilson_ci,
)
from grantpipe.models import NormalizedGrant


def _grant(
    url: str,
    title: str,
    funder: str,
    deadline: str = "2026-06-15",
) -> NormalizedGrant:
    return NormalizedGrant(
        source="test",
        source_url=url,
        canonical_url=url,
        fetched_at="2026-01-01T00:00:00Z",
        content_hash=hashlib.sha256(url.encode()).hexdigest(),
        title=title,
        funder=funder,
        description="Synthetic test grant.",
        deadline=deadline,
        posted_date="2026-01-01",
    )


def test_funder_normalization_and_aliases() -> None:
    assert normalize_funder("NSF") == normalize_funder("National Science Foundation")
    assert normalize_funder("Foundation for Urban Research Inc.") == normalize_funder(
        "Urban Research Fdn."
    )
    assert normalize_funder("Science & Tech Fund") == normalize_funder(
        "Science and Technology Fund"
    )


def test_numeric_year_consistency_rule() -> None:
    g_2025 = _grant("https://a.local/1", "Urban Canopy Grant 2025", "NSF")
    g_2026 = _grant("https://b.local/2", "Urban Canopy Grant 2026", "NSF")
    assert has_conflicting_numbers(g_2025, g_2026) is True
    score, ok, reason = pair_score_v2(g_2025, g_2026)
    assert not ok
    assert reason == "conflicting_numbers"

    # Two-digit year '26 matches 2026
    g_26 = _grant("https://c.local/3", "Urban Canopy Grant '26", "NSF")
    assert has_conflicting_numbers(g_2026, g_26) is False
    score2, ok2, _ = pair_score_v2(g_2026, g_26)
    assert ok2 and score2 >= 0.80


def test_date_shift_and_blocking_v2() -> None:
    g1 = _grant(
        "https://a.local/1", "Clean Water Initiative", "National Science Foundation", "2026-05-10"
    )
    g2 = _grant("https://b.local/2", "Clean Water Initiative", "NSF", "2026-05-11")
    keys1 = set(blocking_keys_v2(g1))
    keys2 = set(blocking_keys_v2(g2))
    assert keys1 & keys2
    _, clusters, _ = deduplicate_grants_v2([g1, g2])
    assert len(clusters) == 1


def test_needs_review_queue_for_borderline_pair() -> None:
    g1 = _grant(
        "https://a.local/1",
        "Coastal Resilience Infrastructure Network",
        "Wellcome Trust",
        "2026-05-10",
    )
    g2 = _grant("https://b.local/2", "Coastal Infrastructure Fellowship", "Wellcome", "2026-05-10")
    _, clusters, review_q = deduplicate_grants_v2(
        [g1, g2], merge_threshold=0.90, review_threshold=0.60
    )
    assert len(clusters) == 2  # Not auto-merged
    assert len(review_q) == 1


def test_wilson_ci_and_f1_bootstrap_ci_contains_point_estimate() -> None:
    lo, hi = wilson_ci(8, 10)
    assert lo == pytest.approx(0.4902, abs=1e-3)
    assert hi == pytest.approx(0.9433, abs=1e-3)
    assert lo <= 0.8 <= hi

    ds = generate_hard_dedup_dataset(seed=101, n_clusters=40, n_hard_negatives=30)
    res = evaluate_hard_dedup_version(ds, threshold=0.80, version="v2")
    assert res["f1_ci"][0] <= res["f1"] <= res["f1_ci"][1]
    ci = cluster_f1_bootstrap_ci(
        ["c1", "c1", "c2", "c2", "c3", "c3"],
        {(0, 1), (2, 3), (4, 5)},
        {(0, 1), (2, 3)},
    )
    # 2/3 recall, 1.0 precision -> F1 = 0.80
    assert ci[0] <= 0.80 <= ci[1]
