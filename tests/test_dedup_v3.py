"""Tests for dedup v3 alias generalization, bounded blocking, expected cost, and hard_eval v2/v3."""

from __future__ import annotations

import hashlib

from grantpipe.dedup import (
    blocking_keys_v3,
    deduplicate_grants_v3,
    funder_acronym_key,
    is_funder_compatible,
    pair_score_v3,
)
from grantpipe.hard_eval import (
    bootstrap_ci,
    compute_blocking_stats_v2,
    compute_blocking_stats_v3,
    evaluate_hard_dedup_version,
    generate_hard_dedup_dataset_v2,
    generate_hard_dedup_dataset_v3,
    wilson_ci,
)
from grantpipe.models import NormalizedGrant


def _g(url: str, title: str, funder: str, deadline: str = "2027-05-10") -> NormalizedGrant:
    return NormalizedGrant(
        source="test",
        source_url=url,
        canonical_url=url,
        fetched_at="2026-02-01T00:00:00Z",
        content_hash=hashlib.sha256(url.encode()).hexdigest(),
        title=title,
        funder=funder,
        description="Synthetic grant.",
        deadline=deadline,
        posted_date="2026-01-01",
    )


def test_unseen_acronym_generalization() -> None:
    # Unseen aliases not in _FUNDER_ALIAS_MAP
    sim, ok = is_funder_compatible("National Institutes of Health", "NIH")
    assert ok and sim >= 0.9
    sim2, ok2 = is_funder_compatible("Department of Energy", "DOE")
    assert ok2 and sim2 >= 0.9
    assert len(funder_acronym_key("United Nations Development Programme")) == 4


def test_dedup_v3_merges_unseen_alias_and_blocks_diff_year() -> None:
    g1 = _g("https://a.local/1", "Clean Water Infrastructure Scheme 2027", "Department of Energy")
    g2 = _g("https://b.local/2", "Clean Water Infrastructure Scheme 2027", "DOE", "2027-05-11")
    g3 = _g("https://c.local/3", "Clean Water Infrastructure Scheme 2026", "DOE")
    g4 = _g("https://d.local/4", "Solar Microgrid Dispatch Scheme 2027", "DOE")

    assert set(blocking_keys_v3(g1)) & set(blocking_keys_v3(g2))
    s_ok, compat, _ = pair_score_v3(g1, g2)
    assert compat and s_ok >= 0.90
    _, compat_yr, reason_yr = pair_score_v3(g1, g3)
    assert not compat_yr and reason_yr == "conflicting_numbers"

    _, clusters, _ = deduplicate_grants_v3([g1, g2, g3, g4], merge_threshold=0.90)
    assert len(clusters) == 3  # (g1, g2) merged; g3 & g4 stay separate


def test_hard_eval_v2_and_v3_and_edge_intervals() -> None:
    assert wilson_ci(0, 0) == [0.0, 0.0]
    assert bootstrap_ci([]) == [0.0, 0.0]

    ds2 = generate_hard_dedup_dataset_v2(seed=3031, n_clusters=12, n_hard_negatives=6)
    b2 = compute_blocking_stats_v2(ds2)
    assert b2["blocking_recall"] > 0.8

    ds3 = generate_hard_dedup_dataset_v3(seed=4041, n_clusters=24, n_hard_negatives=12)
    b3 = compute_blocking_stats_v3(ds3, max_block_size=20)
    assert b3["blocking_recall"] >= 0.8
    ev3 = evaluate_hard_dedup_version(ds3, threshold=0.92, version="v3", review_threshold=0.74)
    assert ev3["f1_ci"][0] <= ev3["f1"] <= ev3["f1_ci"][1]
    assert ev3["expected_cost"] >= 0
