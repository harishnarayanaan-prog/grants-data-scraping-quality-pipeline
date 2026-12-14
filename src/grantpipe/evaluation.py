"""Synthetic evaluation for deduplication (with bootstrap CIs) and fixture parsing accuracy."""

from __future__ import annotations

import random
from datetime import UTC, datetime
from itertools import combinations
from typing import Any

from grantpipe.dedup import deduplicate_grants
from grantpipe.fetcher import PoliteFetcher
from grantpipe.fixtures import FixtureRegistry
from grantpipe.models import NormalizedGrant
from grantpipe.normalizers import normalize_grant
from grantpipe.parsers import get_default_adapters

SYNTHETIC_LABEL = "synthetic labelled set; not real-world accuracy"
THRESHOLD_GRID = (70.0, 75.0, 80.0, 82.0, 85.0, 90.0)


def _make_grant(
    idx: int,
    title: str,
    funder: str,
    deadline: str,
    source: str = "synth_a",
) -> NormalizedGrant:
    return NormalizedGrant(
        title=title,
        funder=funder,
        description="Synthetic grant record for evaluation.",
        amount_min=10000.0,
        amount_max=50000.0,
        currency="USD",
        deadline=deadline,
        source=source,
        source_url=f"https://synth.fixture.local/{source}/{idx}",
        canonical_url=f"https://synth.fixture.local/{source}/{idx}",
        fetched_at=datetime.now(UTC),
        content_hash=f"hash-{idx}",
    )


def generate_synthetic_dedup_split(
    seed: int = 42, n_clusters: int = 30
) -> tuple[list[NormalizedGrant], set[tuple[str, str]], list[tuple[str, str]]]:
    """Generate a synthetic labelled set with varied duplicates and hard negatives."""
    rng = random.Random(seed)
    topics = [
        ("Urban Climate Resilience Initiative", "Green Future Foundation"),
        ("Clean Water Sensor Deployment", "Hydrology Innovation Trust"),
        ("Community Solar Microgrid Program", "Civic Energy Fund"),
        ("Marine Biodiversity Monitoring Network", "Nordic Ocean Council"),
        ("Open Source Civic Data Infrastructure", "Digital Commons Guild"),
        ("Rural Broadband Cooperative Expansion", "Regional Connectivity Bank"),
        ("Sustainable Agriculture Soil Carbon", "AgriTech Endowment"),
        ("Public Transit Electrification Grant", "Metro Mobility Trust"),
    ]
    alt_funders = [
        "Atlantic Philanthropies",
        "Pacific Science Endowment",
        "Global Heritage Foundation",
        "Alpine Research Council",
    ]

    grants: list[NormalizedGrant] = []
    true_pairs: set[tuple[str, str]] = set()
    hard_negatives: list[tuple[str, str]] = []
    idx = 0

    for c_idx in range(n_clusters):
        base_title, base_funder = topics[c_idx % len(topics)]
        title = f"{base_title} Cohort {c_idx + 1}"
        funder = base_funder
        deadline = f"{2027 + (c_idx // 28)}-{(c_idx % 12) + 1:02d}-{(c_idx % 28) + 1:02d}"

        g_orig = _make_grant(idx, title, funder, deadline, source="src_a")
        idx += 1
        grants.append(g_orig)

        # Positive variant: reordered words, case/punctuation, small typo, or abbreviation
        variant_kind = c_idx % 4
        if variant_kind == 0:
            words = title.split()
            rng.shuffle(words)
            v_title = " ".join(words).lower()
        elif variant_kind == 1:
            v_title = title.replace("Initiative", "Init.").replace("Program", "Prog.").upper()
        elif variant_kind == 2:
            v_title = f"{title}: Call & Guidelines!"
        else:
            # Small typo (swap two adjacent chars in first word)
            v_title = title[1] + title[0] + title[2:] if len(title) > 3 else title

        g_dup = _make_grant(idx, v_title, funder, deadline, source="src_b")
        idx += 1
        grants.append(g_dup)
        pair = (
            min(g_orig.canonical_url, g_dup.canonical_url),
            max(g_orig.canonical_url, g_dup.canonical_url),
        )
        true_pairs.add(pair)

        # Hard negative: SAME title, DIFFERENT funder
        other_funder = alt_funders[c_idx % len(alt_funders)]
        g_hard = _make_grant(idx, title, other_funder, deadline, source="src_c")
        idx += 1
        grants.append(g_hard)
        hard_negatives.append(
            (
                min(g_orig.canonical_url, g_hard.canonical_url),
                max(g_orig.canonical_url, g_hard.canonical_url),
            )
        )

    return grants, true_pairs, hard_negatives


def _predicted_pairs(grants: list[NormalizedGrant], threshold: float) -> set[tuple[str, str]]:
    _, clusters = deduplicate_grants(grants, fuzzy_threshold=threshold)
    pred: set[tuple[str, str]] = set()
    for c in clusters:
        for a, b in combinations(sorted(c.member_urls), 2):
            pred.add((a, b))
    return pred


def _prf(pred: set[tuple[str, str]], truth: set[tuple[str, str]]) -> tuple[float, float, float]:
    tp = len(pred & truth)
    fp = len(pred - truth)
    fn = len(truth - pred)
    prec = tp / (tp + fp) if (tp + fp) > 0 else 1.0
    rec = tp / (tp + fn) if (tp + fn) > 0 else 0.0
    f1 = (2 * prec * rec / (prec + rec)) if (prec + rec) > 0 else 0.0
    return prec, rec, f1


def _bootstrap_ci(
    all_pairs: list[tuple[str, str]],
    pred: set[tuple[str, str]],
    truth: set[tuple[str, str]],
    *,
    n_resamples: int = 500,
    seed: int = 123,
) -> dict[str, list[float]]:
    rng = random.Random(seed)
    precs: list[float] = []
    recs: list[float] = []
    f1s: list[float] = []
    n = len(all_pairs)
    for _ in range(n_resamples):
        sample = [all_pairs[rng.randrange(n)] for _ in range(n)]
        tp = sum(1 for p in sample if p in pred and p in truth)
        fp = sum(1 for p in sample if p in pred and p not in truth)
        fn = sum(1 for p in sample if p not in pred and p in truth)
        p_val = tp / (tp + fp) if (tp + fp) > 0 else 1.0
        r_val = tp / (tp + fn) if (tp + fn) > 0 else 0.0
        f_val = (2 * p_val * r_val / (p_val + r_val)) if (p_val + r_val) > 0 else 0.0
        precs.append(p_val)
        recs.append(r_val)
        f1s.append(f_val)

    def _ci(vals: list[float]) -> list[float]:
        s = sorted(vals)
        lo = s[max(0, int(0.025 * len(s)))]
        hi = s[min(len(s) - 1, int(0.975 * len(s)))]
        return [round(lo, 4), round(hi, 4)]

    return {"precision_ci95": _ci(precs), "recall_ci95": _ci(recs), "f1_ci95": _ci(f1s)}


def evaluate_dedup() -> dict[str, Any]:
    """Run pre-registered dedup threshold selection on dev and evaluate on held-out."""
    dev_grants, dev_truth, _ = generate_synthetic_dedup_split(seed=42, n_clusters=24)
    held_grants, held_truth, held_hard_neg = generate_synthetic_dedup_split(seed=99, n_clusters=30)

    # Pre-registered threshold selection on DEV only
    best_threshold = THRESHOLD_GRID[0]
    best_dev_f1 = -1.0
    dev_curve: list[dict[str, float]] = []
    for thr in THRESHOLD_GRID:
        pred = _predicted_pairs(dev_grants, thr)
        p, r, f1 = _prf(pred, dev_truth)
        dev_curve.append(
            {"threshold": thr, "precision": round(p, 4), "recall": round(r, 4), "f1": round(f1, 4)}
        )
        if f1 >= best_dev_f1:
            best_dev_f1 = f1
            best_threshold = thr

    # Single evaluation on HELD-OUT using frozen threshold
    held_pred = _predicted_pairs(held_grants, best_threshold)
    hp, hr, hf1 = _prf(held_pred, held_truth)
    all_held_pairs = [
        (min(a.canonical_url, b.canonical_url), max(a.canonical_url, b.canonical_url))
        for a, b in combinations(held_grants, 2)
    ]
    cis = _bootstrap_ci(all_held_pairs, held_pred, held_truth)
    hard_neg_false_merges = sum(1 for p in held_hard_neg if p in held_pred)

    return {
        "label": SYNTHETIC_LABEL,
        "selected_threshold": best_threshold,
        "dev_curve": dev_curve,
        "held_out": {
            "n_records": len(held_grants),
            "n_true_duplicate_pairs": len(held_truth),
            "precision": round(hp, 4),
            "recall": round(hr, 4),
            "f1": round(hf1, 4),
            **cis,
            "hard_negatives_total": len(held_hard_neg),
            "hard_negatives_false_merges": hard_neg_false_merges,
        },
    }


def evaluate_parsing() -> dict[str, Any]:
    """Evaluate field-level extraction accuracy per fixture site against expected values."""
    expected_by_key: dict[tuple[str, str], dict[str, Any]] = {
        ("civic_grants", "https://civic-grants.fixture.local/grants/urban-canopy-2027"): {
            "title": "Urban Canopy & Café Shade Initiative — Montréal",
            "funder": "Civic Green Foundation",
            "deadline": "2027-06-30",
            "amount_max": 50000.0,
            "currency": "USD",
            "region": "North America",
        },
        ("civic_grants", "https://civic-grants.fixture.local/grants/clean-water-sensors"): {
            "title": "Rural Clean Water Sensor Network",
            "funder": "Civic Green Foundation",
            "deadline": "rolling",
            "amount_max": 40000.0,
            "currency": "USD",
            "region": "North America",
        },
        ("civic_grants", "https://civic-grants.fixture.local/grants/expired-transit-2020"): {
            "title": "Legacy Transit Electrification Pilot",
            "funder": "Metro Mobility Trust",
            "deadline": "2020-01-15",
            "amount_max": None,
            "currency": None,
            "region": "US",
        },
        ("euro_horizon", "https://euro-horizon.fixture.local/calls/eu-battery-recycling"): {
            "title": "Circular Battery Recycling & Storage",
            "funder": "Euro Horizon Directorate",
            "deadline": "2027-03-15",
            "amount_max": 25000.0,
            "currency": "EUR",
            "region": "EU",
        },
        ("nordic_research", "https://nordic-research.fixture.local/grants/nordic-marine-2027"): {
            "title": "Århus Marine Biodiversity Observatory",
            "funder": "Nordic Science Council",
            "deadline": "2027-09-01",
            "amount_max": 100000.0,
            "currency": "USD",
            "region": "Nordics",
        },
    }

    registry = FixtureRegistry.default()
    adapters = get_default_adapters()
    extracted: dict[tuple[str, str], NormalizedGrant] = {}
    with PoliteFetcher(transport=registry.build_transport(), min_delay_seconds=0.0) as fetcher:
        for adapter in adapters.values():
            queue = list(adapter.seed_urls)
            seen: set[str] = set()
            while queue:
                url = queue.pop(0)
                if url in seen:
                    continue
                seen.add(url)
                page = fetcher.fetch(adapter.name, url)
                parsed, _failures, next_urls = adapter.parse_page(page)
                for p in parsed:
                    norm = normalize_grant(p)
                    extracted[(norm.source, norm.canonical_url)] = norm
                queue.extend(nu for nu in next_urls if nu not in seen)

    per_source_hits: dict[str, list[bool]] = {}
    for (src, url), exp in expected_by_key.items():
        actual = extracted.get((src, url))
        per_source_hits.setdefault(src, [])
        for field_name, exp_val in exp.items():
            matched = actual is not None and getattr(actual, field_name) == exp_val
            per_source_hits[src].append(matched)

    per_source_acc = {
        src: round(sum(hits) / len(hits), 4) if hits else 0.0
        for src, hits in per_source_hits.items()
    }
    all_hits = [h for hits in per_source_hits.values() for h in hits]
    overall = round(sum(all_hits) / len(all_hits), 4) if all_hits else 0.0

    return {
        "label": "synthetic fixture parsing accuracy",
        "overall_field_accuracy": overall,
        "fields_checked": len(all_hits),
        "per_source_field_accuracy": per_source_acc,
    }
