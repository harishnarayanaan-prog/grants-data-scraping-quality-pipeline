"""Tests for harder dedup benchmark, blocking recall, scaling, and tricky fixture parsing."""

from __future__ import annotations

import pytest

from grantpipe.hard_eval import (
    compute_blocking_stats,
    evaluate_hard_dedup,
    evaluate_tricky_fixtures,
    generate_hard_dedup_dataset,
    run_scaling_benchmark,
    wilson_ci,
)


@pytest.mark.parametrize(
    ("k", "n", "exp_lo", "exp_hi"),
    [
        pytest.param(0, 20, 0.0, 0.1611, id="zero_of_twenty"),
        pytest.param(18, 24, 0.551, 0.88, id="eighteen_of_twentyfour"),
        pytest.param(43, 69, 0.5052, 0.7282, id="fortythree_of_sixtynine"),
    ],
)
def test_wilson_ci(k: int, n: int, exp_lo: float, exp_hi: float) -> None:
    lo, hi = wilson_ci(k, n)
    assert lo == pytest.approx(exp_lo, abs=1e-4)
    assert hi == pytest.approx(exp_hi, abs=1e-4)


def test_hard_dedup_determinism_and_blocking() -> None:
    d1 = generate_hard_dedup_dataset(seed=2026, n_clusters=20, n_hard_negatives=10)
    d2 = generate_hard_dedup_dataset(seed=2026, n_clusters=20, n_hard_negatives=10)
    assert d1.sha256 == d2.sha256
    b = compute_blocking_stats(d1)
    assert 0.0 < b["blocking_recall"] < 1.0
    assert b["candidate_comparisons"] < b["all_pairs"]

    res = evaluate_hard_dedup(d1, threshold=85.0)
    assert 0.0 <= res["precision"] <= 1.0
    assert 0.0 <= res["recall"] <= 1.0
    assert res["per_operator_recall"]["date_shift_1d"]["recall"] == 0.0


def test_scaling_benchmark_smoke() -> None:
    rows = run_scaling_benchmark((100, 300))
    assert len(rows) == 2
    assert all(r["candidate_comparisons"] < r["all_pairs"] for r in rows)


def test_tricky_fixtures_honest_failures() -> None:
    res = evaluate_tricky_fixtures()
    assert res["pages_count"] == 3
    assert res["total_fields"] == 24
    assert res["correct_fields"] < res["total_fields"]
    assert len(res["parse_failures"]) == 1
    assert len(res["pagination_links_found"]) == 1
