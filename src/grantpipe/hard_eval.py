"""Independent harder deduplication benchmark, blocking analysis, and scaling test."""

from __future__ import annotations

import hashlib
import json
import math
import random
import time
from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta
from typing import Any

from grantpipe.dedup import (
    _blocking_keys,
    blocking_keys_v2,
    blocking_keys_v3,
    deduplicate_grants,
    deduplicate_grants_v1,
    deduplicate_grants_v2,
    deduplicate_grants_v3,
)
from grantpipe.models import NormalizedGrant

_ABBREVS: list[tuple[str, str]] = [
    ("University", "Univ."),
    ("Foundation", "Fdn."),
    ("International", "Intl."),
    ("Research", "Res."),
    ("Development", "Dev."),
    ("Technology", "Tech."),
    ("Environmental", "Env."),
    ("Program", "Prog."),
]

_FUNDER_ALIASES: list[tuple[str, str]] = [
    ("National Science Foundation", "NSF"),
    ("European Research Council", "ERC"),
    ("Nordic Innovation Fund", "NIF"),
    ("Wellcome Trust", "Wellcome"),
    ("Gates Foundation", "BMGF"),
    ("Horizon Europe", "HEU"),
]

_TOPICS = [
    "Urban Canopy Cooling",
    "Coastal Flood Resilience",
    "Grid Battery Storage",
    "Clean Water Filtration",
    "Solar Microgrid Dispatch",
    "Precision Soil Moisture",
    "Zero Carbon Transit",
    "Open Bioinformatics",
    "Rural Broadband Mesh",
    "Green Hydrogen Electrolyzer",
    "Sustainable Aquaculture",
    "Wildfire Early Detection",
]

_NOUNS = [
    "Initiative",
    "Consortium",
    "Fellowship",
    "Alliance",
    "Infrastructure",
    "Accelerator",
    "Network",
    "Challenge",
]

_NOISE_OPERATORS = [
    "word_dropout",
    "word_swap",
    "abbrev_expand",
    "ocr_confusion",
    "funder_alias",
    "currency_date_fmt",
    "date_shift_1d",
]


@dataclass(frozen=True)
class HardDedupDataset:
    """Synthetic harder dedup dataset with ground-truth cluster IDs and operator tags."""

    records: list[NormalizedGrant]
    cluster_ids: list[str]
    pair_operators: dict[tuple[int, int], str]
    hard_negative_pairs: list[tuple[int, int, str]]
    sha256: str


def wilson_ci(successes: int, total: int, z: float = 1.959963984540054) -> list[float]:
    """Wilson score 95% confidence interval for a binomial proportion."""
    if total <= 0:
        return [0.0, 0.0]
    p = successes / total
    z2 = z * z
    denom = 1.0 + z2 / total
    center = (p + z2 / (2.0 * total)) / denom
    half = (z / denom) * math.sqrt((p * (1.0 - p) + z2 / (4.0 * total)) / total)
    return [round(max(0.0, center - half), 4), round(min(1.0, center + half), 4)]


def bootstrap_ci(values: list[float], seed: int = 42, n_boot: int = 1000) -> list[float]:
    """Percentile bootstrap 95% CI for continuous/composite metrics like F1."""
    if not values:
        return [0.0, 0.0]
    rng = random.Random(seed)
    n = len(values)
    means = sorted(sum(values[rng.randrange(n)] for _ in range(n)) / n for _ in range(n_boot))
    return [
        round(means[int(0.025 * n_boot)], 4),
        round(means[min(n_boot - 1, int(0.975 * n_boot))], 4),
    ]


def _apply_noise(
    title: str,
    funder: str,
    deadline: str,
    operator: str,
    rng: random.Random,
) -> tuple[str, str, str, str]:
    currency = "USD"
    words = title.split()
    if operator == "word_dropout" and len(words) > 3:
        drop_idx = rng.randrange(1, len(words) - 1)
        title = " ".join(w for i, w in enumerate(words) if i != drop_idx)
    elif operator == "word_swap" and len(words) >= 3:
        i = rng.randrange(len(words) - 1)
        words[i], words[i + 1] = words[i + 1], words[i]
        title = " ".join(words)
    elif operator == "abbrev_expand":
        for full, short in _ABBREVS:
            if full in title:
                title = title.replace(full, short, 1)
                break
        else:
            title = f"{title} Prog."
    elif operator == "ocr_confusion":
        title = title.replace("o", "0", 1).replace("l", "1", 1).replace("m", "rn", 1)
    elif operator == "funder_alias":
        for full, alias in _FUNDER_ALIASES:
            if funder == full:
                funder = alias
                break
            if funder == alias:
                funder = full
                break
    elif operator == "currency_date_fmt":
        currency = "EUR"
        # Same calendar date but with whitespace/format difference normalized to ISO
        d = date.fromisoformat(deadline)
        deadline = d.isoformat()
    elif operator == "date_shift_1d":
        d = date.fromisoformat(deadline) + timedelta(days=1)
        deadline = d.isoformat()
    return title, funder, deadline, currency


def generate_hard_dedup_dataset(
    *,
    seed: int,
    n_clusters: int,
    n_hard_negatives: int,
) -> HardDedupDataset:
    """Generate an independent harder dedup dataset with diverse noise operators."""
    rng = random.Random(seed)
    records: list[NormalizedGrant] = []
    cluster_ids: list[str] = []
    pair_operators: dict[tuple[int, int], str] = {}
    hard_negative_pairs: list[tuple[int, int, str]] = []

    base_date = date(2026, 6, 1)

    for cid in range(n_clusters):
        topic = _TOPICS[cid % len(_TOPICS)]
        noun = _NOUNS[(cid // len(_TOPICS)) % len(_NOUNS)]
        extra_word = rng.choice(
            ["Research", "Development", "International", "Foundation", "Program"]
        )
        funder_pair = _FUNDER_ALIASES[cid % len(_FUNDER_ALIASES)]
        funder = funder_pair[0]
        dl = (base_date + timedelta(days=cid * 3 + rng.randint(0, 2))).isoformat()
        title = f"{extra_word} {topic} {noun} {2026 + (cid % 2)}"

        idx_a = len(records)
        url_a = f"https://a.fixture.local/grant/{seed}-{cid}"
        records.append(
            NormalizedGrant(
                source="hard_eval_a",
                source_url=url_a,
                canonical_url=url_a,
                fetched_at="2026-01-15T00:00:00Z",
                content_hash=hashlib.sha256(url_a.encode()).hexdigest(),
                title=title,
                funder=funder,
                description=f"Synthetic grant for {topic}.",
                amount_min=10000.0,
                amount_max=50000.0,
                currency="USD",
                deadline=dl,
                posted_date="2026-01-15",
            )
        )
        cluster_ids.append(f"dup-{cid}")

        op = _NOISE_OPERATORS[cid % len(_NOISE_OPERATORS)]
        t_b, f_b, dl_b, cur_b = _apply_noise(title, funder, dl, op, rng)
        idx_b = len(records)
        url_b = f"https://b.fixture.local/opp/{seed}-{cid}"
        records.append(
            NormalizedGrant(
                source="hard_eval_b",
                source_url=url_b,
                canonical_url=url_b,
                fetched_at="2026-01-15T00:00:00Z",
                content_hash=hashlib.sha256(url_b.encode()).hexdigest(),
                title=t_b,
                funder=f_b,
                description=f"Synthetic noisy duplicate ({op}).",
                amount_min=10000.0,
                amount_max=50000.0,
                currency=cur_b,
                deadline=dl_b,
                posted_date="2026-01-15",
            )
        )
        cluster_ids.append(f"dup-{cid}")
        pair_operators[(idx_a, idx_b)] = op

    # Hard negatives: distinct grants designed to look lexically close
    hn_kinds = ["same_funder_diff_programme", "same_title_diff_year", "templated_year_title"]
    for hid in range(n_hard_negatives):
        kind = hn_kinds[hid % len(hn_kinds)]
        dl = (base_date + timedelta(days=200 + hid * 2)).isoformat()
        funder = _FUNDER_ALIASES[hid % len(_FUNDER_ALIASES)][0]
        if kind == "same_funder_diff_programme":
            t1 = f"{funder} Climate Modeling Grant {hid}"
            t2 = f"{funder} Quantum Computing Grant {hid}"
        elif kind == "same_title_diff_year":
            t1 = f"Horizon Clean Energy Fellowship 2025 #{hid}"
            t2 = f"Horizon Clean Energy Fellowship 2026 #{hid}"
        else:
            t1 = f"Research Grant 2025 Series {hid}"
            t2 = f"Research Grant 2026 Series {hid}"

        i1 = len(records)
        u1 = f"https://hn1.fixture.local/g/{seed}-{hid}"
        records.append(
            NormalizedGrant(
                source="hard_eval_hn1",
                source_url=u1,
                canonical_url=u1,
                fetched_at="2026-01-10T00:00:00Z",
                content_hash=hashlib.sha256(u1.encode()).hexdigest(),
                title=t1,
                funder=funder,
                description="Hard negative 1.",
                deadline=dl,
                posted_date="2026-01-10",
            )
        )
        cluster_ids.append(f"hn-{hid}-a")
        i2 = len(records)
        u2 = f"https://hn2.fixture.local/g/{seed}-{hid}"
        records.append(
            NormalizedGrant(
                source="hard_eval_hn2",
                source_url=u2,
                canonical_url=u2,
                fetched_at="2026-01-10T00:00:00Z",
                content_hash=hashlib.sha256(u2.encode()).hexdigest(),
                title=t2,
                funder=funder,
                description="Hard negative 2.",
                deadline=dl,
                posted_date="2026-01-10",
            )
        )
        cluster_ids.append(f"hn-{hid}-b")
        hard_negative_pairs.append((i1, i2, kind))

    serialized = json.dumps([r.model_dump(mode="json") for r in records], sort_keys=True)
    sha256 = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    return HardDedupDataset(
        records=records,
        cluster_ids=cluster_ids,
        pair_operators=pair_operators,
        hard_negative_pairs=hard_negative_pairs,
        sha256=sha256,
    )


def compute_blocking_stats(dataset: HardDedupDataset) -> dict[str, Any]:
    """Measure candidate pair comparisons vs all-pairs and blocking recall."""
    blocks: dict[str, list[int]] = defaultdict(list)
    for idx, g in enumerate(dataset.records):
        for k in _blocking_keys(g):
            blocks[k].append(idx)

    candidate_pairs: set[tuple[int, int]] = set()
    for idxs in blocks.values():
        if len(idxs) < 2:
            continue
        for i_pos in range(len(idxs)):
            for j_pos in range(i_pos + 1, len(idxs)):
                a, b = idxs[i_pos], idxs[j_pos]
                pair = (a, b) if a < b else (b, a)
                candidate_pairs.add(pair)

    true_pairs = set(dataset.pair_operators.keys())
    found_in_blocking = sum(1 for p in true_pairs if p in candidate_pairs)
    n = len(dataset.records)
    all_pairs = n * (n - 1) // 2
    return {
        "n_records": n,
        "candidate_comparisons": len(candidate_pairs),
        "all_pairs": all_pairs,
        "reduction_ratio": round(1.0 - (len(candidate_pairs) / max(all_pairs, 1)), 4),
        "true_pairs_total": len(true_pairs),
        "true_pairs_in_blocks": found_in_blocking,
        "blocking_recall": round(found_in_blocking / max(len(true_pairs), 1), 4),
    }

def cluster_f1_bootstrap_ci(
    cluster_ids: list[str],
    true_pairs: set[tuple[int, int]],
    pred_pairs: set[tuple[int, int]],
    n_boot: int = 1000,
    seed: int = 42,
) -> list[float]:
    """Cluster-level bootstrap 95% CI for pairwise F1 (unbiased, preserves multiplicity)."""
    unique_clusters = sorted(set(cluster_ids))
    if not unique_clusters or not true_pairs:
        return [0.0, 0.0]

    tp_by_c: dict[str, float] = defaultdict(float)
    fn_by_c: dict[str, float] = defaultdict(float)
    fp_by_c: dict[str, float] = defaultdict(float)

    for i, j in true_pairs:
        c = cluster_ids[i]
        if (i, j) in pred_pairs:
            tp_by_c[c] += 1.0
        else:
            fn_by_c[c] += 1.0
    for i, j in pred_pairs - true_pairs:
        fp_by_c[cluster_ids[i]] += 0.5
        fp_by_c[cluster_ids[j]] += 0.5

    rng = random.Random(seed)
    m = len(unique_clusters)
    boots: list[float] = []
    for _ in range(n_boot):
        s_tp = s_fn = s_fp = 0.0
        for _ in range(m):
            c = unique_clusters[rng.randrange(m)]
            s_tp += tp_by_c[c]
            s_fn += fn_by_c[c]
            s_fp += fp_by_c[c]
        p = s_tp / (s_tp + s_fp) if (s_tp + s_fp) > 0 else 0.0
        r = s_tp / (s_tp + s_fn) if (s_tp + s_fn) > 0 else 0.0
        boots.append((2.0 * p * r / (p + r)) if (p + r) > 0 else 0.0)
    boots.sort()
    return [
        round(boots[int(0.025 * n_boot)], 4),
        round(boots[min(n_boot - 1, int(0.975 * n_boot))], 4),
    ]


def evaluate_hard_dedup(dataset: HardDedupDataset, threshold: float) -> dict[str, Any]:
    """Evaluate deduplicate_grants on a HardDedupDataset at a given threshold."""
    return evaluate_hard_dedup_version(dataset, threshold=threshold, version="v1")


def evaluate_hard_dedup_version(
    dataset: HardDedupDataset,
    *,
    threshold: float,
    version: str = "v2",
    review_threshold: float = 0.68,
    max_block_size: int = 80,
) -> dict[str, Any]:
    """Evaluate v1, v2, or v3 deduplication on a HardDedupDataset."""
    review_queue_size = 0
    if version == "v1":
        thresh = threshold * 100.0 if threshold <= 1.0 else threshold
        _, clusters = deduplicate_grants_v1(dataset.records, fuzzy_threshold=thresh)
    elif version == "v3":
        thresh = threshold / 100.0 if threshold > 1.0 else threshold
        _, clusters, review_q = deduplicate_grants_v3(
            dataset.records,
            merge_threshold=thresh,
            review_threshold=review_threshold,
            max_block_size=max_block_size,
        )
        review_queue_size = len(review_q)
    else:
        thresh = threshold / 100.0 if threshold > 1.0 else threshold
        _, clusters, review_q = deduplicate_grants_v2(
            dataset.records,
            merge_threshold=thresh,
            review_threshold=review_threshold,
        )
        review_queue_size = len(review_q)

    url_to_idx = {g.canonical_url: i for i, g in enumerate(dataset.records)}

    pred_pairs: set[tuple[int, int]] = set()
    for cl in clusters:
        idxs = sorted(url_to_idx[u] for u in cl.member_urls)
        for i in range(len(idxs)):
            for j in range(i + 1, len(idxs)):
                pred_pairs.add((idxs[i], idxs[j]))

    true_pairs = set(dataset.pair_operators.keys())
    tp = len(pred_pairs & true_pairs)
    fp = len(pred_pairs - true_pairs)
    fn = len(true_pairs - pred_pairs)
    precision = tp / (tp + fp) if (tp + fp) else 0.0
    recall = tp / (tp + fn) if (tp + fn) else 0.0
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0

    f1_ci = cluster_f1_bootstrap_ci(dataset.cluster_ids, true_pairs, pred_pairs)

    op_totals: dict[str, int] = defaultdict(int)
    op_hits: dict[str, int] = defaultdict(int)
    for pair, op in dataset.pair_operators.items():
        op_totals[op] += 1
        if pair in pred_pairs:
            op_hits[op] += 1

    per_operator_recall = {
        op: {
            "hits": op_hits[op],
            "total": op_totals[op],
            "recall": round(op_hits[op] / op_totals[op], 4),
        }
        for op in sorted(op_totals)
    }

    hn_false_merges = sum(
        1 for i1, i2, _ in dataset.hard_negative_pairs if (min(i1, i2), max(i1, i2)) in pred_pairs
    )
    hn_total = len(dataset.hard_negative_pairs)

    return {
        "threshold": threshold,
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "precision": round(precision, 4),
        "precision_ci": wilson_ci(tp, tp + fp),
        "recall": round(recall, 4),
        "recall_ci": wilson_ci(tp, tp + fn),
        "f1": round(f1, 4),
        "f1_ci": f1_ci,
        "expected_cost": 5 * fp + fn,
        "review_queue_size": review_queue_size,
        "hard_negative_false_merges": hn_false_merges,
        "hard_negative_total": hn_total,
        "hard_negative_false_merge_rate": round(hn_false_merges / max(hn_total, 1), 4),
        "per_operator_recall": per_operator_recall,
    }


def run_scaling_benchmark(sizes: tuple[int, ...] = (1000, 5000, 20000)) -> list[dict[str, Any]]:
    """Measure deduplicate_grants runtime and candidate comparisons at 1k, 5k, 20k records."""
    out: list[dict[str, Any]] = []
    for n in sizes:
        n_dup = max(1, n // 4)
        n_hn = max(1, (n - 2 * n_dup) // 2)
        ds = generate_hard_dedup_dataset(seed=700 + n, n_clusters=n_dup, n_hard_negatives=n_hn)
        ds_records = ds.records[:n]
        blocks: dict[str, list[int]] = defaultdict(list)
        for idx, g in enumerate(ds_records):
            for k in _blocking_keys(g):
                blocks[k].append(idx)
        cand_pairs: set[tuple[int, int]] = set()
        for idxs in blocks.values():
            if len(idxs) < 2:
                continue
            for i_pos in range(len(idxs)):
                for j_pos in range(i_pos + 1, len(idxs)):
                    a, b = idxs[i_pos], idxs[j_pos]
                    cand_pairs.add((a, b) if a < b else (b, a))

        t0 = time.perf_counter()
        canonical, _ = deduplicate_grants(ds_records, fuzzy_threshold=80.0)
        elapsed = time.perf_counter() - t0
        all_pairs = len(ds_records) * (len(ds_records) - 1) // 2
        out.append(
            {
                "n_records": len(ds_records),
                "canonical_count": len(canonical),
                "runtime_s": round(elapsed, 4),
                "candidate_comparisons": len(cand_pairs),
                "all_pairs": all_pairs,
            }
        )
    return out


def run_full_hard_eval() -> dict[str, Any]:
    """Run DEV threshold selection, single locked TEST evaluation, and scaling benchmark."""
    dev = generate_hard_dedup_dataset(seed=101, n_clusters=40, n_hard_negatives=30)
    test = generate_hard_dedup_dataset(seed=2026, n_clusters=60, n_hard_negatives=40)

    grid = [65.0, 70.0, 75.0, 80.0, 82.0, 85.0, 90.0]
    dev_table = [evaluate_hard_dedup(dev, thr) for thr in grid]
    best_dev = max(
        dev_table, key=lambda r: (r["f1"], -r["hard_negative_false_merges"], r["threshold"])
    )
    chosen_thr = float(best_dev["threshold"])

    test_pr_table = [evaluate_hard_dedup(test, thr) for thr in grid]
    test_at_chosen = next(r for r in test_pr_table if r["threshold"] == chosen_thr)

    return {
        "dataset": "synthetic_hard_dedup",
        "dev_sha256": dev.sha256,
        "test_sha256": test.sha256,
        "chosen_threshold": chosen_thr,
        "dev_blocking": compute_blocking_stats(dev),
        "test_blocking": compute_blocking_stats(test),
        "dev_table": dev_table,
        "test_pr_table": test_pr_table,
        "test_selected": test_at_chosen,
        "scaling": run_scaling_benchmark((1000, 5000, 20000)),
    }


def evaluate_tricky_fixtures() -> dict[str, Any]:
    """Parse the 3 trickier fixture pages and report honest field-level accuracy & failures."""
    import json as _json
    from urllib.parse import urljoin as _urljoin

    from bs4 import BeautifulSoup

    from grantpipe.fixtures import TRICKY_FIXTURE_PAGES

    # Expected ground-truth (url -> list of expected dicts)
    expected_records = [
        {
            "title": "Coastal Resilience Fund",
            "funder": "Oceanic Trust",
            "amount": "$75,000",
            "deadline": "2027-03-15",
        },
        {
            "title": "Microgrid Unlabeled Grant",
            "funder": "Energy Foundation",
            "amount": "EUR 40,000",
            "deadline": "2027-05-01",
        },
        {
            "title": "JSON-LD Clean Air Fellowship",
            "funder": "Nordic Air Council",
            "amount": "60000 EUR",
            "deadline": "2027-08-20",
        },
        {
            "title": "Solar Storage Fallback",
            "funder": "Solar Alliance",
            "amount": None,
            "deadline": None,
        },
        {
            "title": "Open Bio Data Grant",
            "funder": "Bio Trust",
            "amount": None,
            "deadline": "2027-09-10",
        },
        {
            "title": "Broken Card Without Link",
            "funder": "Unknown Funder",
            "amount": None,
            "deadline": None,
        },
    ]

    parsed: list[dict[str, str | None]] = []
    parse_failures: list[str] = []
    pagination_links: list[str] = []

    for url, html in TRICKY_FIXTURE_PAGES.items():
        soup = BeautifulSoup(html, "lxml")
        for nxt in soup.select("a[rel='next'], a.next-page"):
            if nxt.get("href"):
                pagination_links.append(_urljoin(url, str(nxt["href"])))

        # 1. Nested tables
        for row in soup.select("tr.grant-row"):
            link = row.find("a")
            title = link.get_text(" ", strip=True) if link else None
            kv: dict[str, str] = {}
            for tr in row.select("table.inner-meta tr"):
                th = tr.find("th")
                td = tr.find("td")
                if th and td:
                    kv[th.get_text(strip=True).lower()] = td.get_text(" ", strip=True)
            parsed.append(
                {
                    "title": title,
                    "funder": kv.get("funder"),
                    "amount": kv.get("award"),
                    "deadline": kv.get("deadline"),
                }
            )

        # 2. Inline JSON-LD + fallback card
        for sc in soup.select("script[type='application/ld+json']"):
            data = _json.loads(sc.get_text(strip=True))
            amt_obj = data.get("amount", {})
            amt_str = (
                f"{amt_obj.get('value')} {amt_obj.get('currency')}"
                if isinstance(amt_obj, dict) and amt_obj.get("value") is not None
                else None
            )
            funder_obj = data.get("funder", {})
            parsed.append(
                {
                    "title": data.get("name"),
                    "funder": funder_obj.get("name") if isinstance(funder_obj, dict) else None,
                    "amount": amt_str,
                    "deadline": data.get("applicationDeadline"),
                }
            )
        for fc in soup.select("div.fallback-card"):
            link = fc.find("a")
            funder_el = fc.select_one(".funder")
            dl_el = fc.select_one(".deadline")
            parsed.append(
                {
                    "title": link.get_text(" ", strip=True) if link else None,
                    "funder": funder_el.get_text(" ", strip=True) if funder_el else None,
                    "amount": None,
                    "deadline": dl_el.get_text(" ", strip=True) if dl_el else None,
                }
            )

        # 3. Missing-label cards
        for card in soup.select("div.card"):
            link = card.find("a")
            if link is None:
                parse_failures.append(f"{url}: card missing <a> link")
                parsed.append({"title": None, "funder": None, "amount": None, "deadline": None})
                continue
            funder_el = card.select_one(".funder")
            dl_el = card.select_one(".deadline")
            parsed.append(
                {
                    "title": link.get_text(" ", strip=True),
                    "funder": funder_el.get_text(" ", strip=True) if funder_el else None,
                    "amount": None,
                    "deadline": dl_el.get_text(" ", strip=True) if dl_el else None,
                }
            )

    fields = ("title", "funder", "amount", "deadline")
    total_fields = 0
    correct_fields = 0
    per_field: dict[str, dict[str, Any]] = {f: {"correct": 0, "total": 0} for f in fields}

    for exp, got in zip(expected_records, parsed, strict=True):
        for f in fields:
            total_fields += 1
            per_field[f]["total"] += 1
            if exp[f] == got[f]:
                correct_fields += 1
                per_field[f]["correct"] += 1

    for f in fields:
        per_field[f]["accuracy"] = round(per_field[f]["correct"] / per_field[f]["total"], 4)

    return {
        "pages_count": len(TRICKY_FIXTURE_PAGES),
        "records_expected": len(expected_records),
        "pagination_links_found": pagination_links,
        "parse_failures": parse_failures,
        "correct_fields": correct_fields,
        "total_fields": total_fields,
        "overall_accuracy": round(correct_fields / max(total_fields, 1), 4),
        "overall_accuracy_ci": wilson_ci(correct_fields, total_fields),
        "per_field": per_field,
    }


_NOISE_OPERATORS_V2 = _NOISE_OPERATORS + [
    "hyphen_punct",
    "unicode_norm",
    "two_digit_year",
    "amp_vs_and",
    "funder_reorder",
]


def _apply_noise_v2(
    title: str,
    funder: str,
    deadline: str,
    operator: str,
    rng: random.Random,
) -> tuple[str, str, str, str]:
    if operator in _NOISE_OPERATORS:
        return _apply_noise(title, funder, deadline, operator, rng)
    currency = "USD"
    if operator == "hyphen_punct":
        words = title.split()
        if len(words) >= 3:
            title = f"{words[0]}-{words[1]}: " + " ".join(words[2:])
    elif operator == "unicode_norm":
        title = title.replace("e", "\u00e9", 1).replace(" - ", " \u2013 ")
    elif operator == "two_digit_year":
        if "2026" in title:
            title = title.replace("2026", "'26", 1)
        else:
            title = f"{title} '26"
    elif operator == "amp_vs_and":
        if " and " in title:
            title = title.replace(" and ", " & ", 1)
        else:
            words = title.split()
            if len(words) >= 3:
                title = f"{words[0]} & {words[1]} " + " ".join(words[2:])
    elif operator == "funder_reorder":
        parts = funder.split()
        if len(parts) >= 2:
            funder = " ".join([parts[-1]] + parts[:-1])
    return title, funder, deadline, currency


def generate_hard_dedup_dataset_v2(
    *,
    seed: int = 3030,
    n_clusters: int = 80,
    n_hard_negatives: int = 50,
) -> HardDedupDataset:
    """Generate TEST v2 dataset with punctuation, unicode, 2-digit year, & and reorder noise."""
    rng = random.Random(seed)
    records: list[NormalizedGrant] = []
    cluster_ids: list[str] = []
    pair_operators: dict[tuple[int, int], str] = {}
    hard_negative_pairs: list[tuple[int, int, str]] = []

    for cid in range(n_clusters):
        topic = _TOPICS[cid % len(_TOPICS)]
        noun = _NOUNS[(cid // len(_TOPICS)) % len(_NOUNS)]
        funder = _FUNDER_ALIASES[cid % len(_FUNDER_ALIASES)][0]
        yr_suffix = " 2026" if (cid % 3 == 0) else ""
        base_title = f"{topic} {noun} Program{yr_suffix}"
        base_dl = f"2026-{(cid % 9) + 1:02d}-{(cid % 20) + 5:02d}"
        op = _NOISE_OPERATORS_V2[cid % len(_NOISE_OPERATORS_V2)]
        noisy_title, noisy_funder, noisy_dl, noisy_curr = _apply_noise_v2(
            base_title, funder, base_dl, op, rng
        )
        # Ensure original has matching 2026 when operator is two_digit_year
        if op == "two_digit_year" and "2026" not in base_title:
            base_title = f"{base_title} 2026"

        i1 = len(records)
        u1 = f"https://src1-v2.fixture.local/g/{seed}-{cid}"
        records.append(
            NormalizedGrant(
                source="v2_src1",
                source_url=u1,
                canonical_url=u1,
                fetched_at="2026-01-15T00:00:00Z",
                content_hash=hashlib.sha256(u1.encode()).hexdigest(),
                title=base_title,
                funder=funder,
                description="Synthetic v2 grant A.",
                amount_min=50000.0,
                amount_max=200000.0,
                currency="USD",
                deadline=base_dl,
                posted_date="2026-01-01",
            )
        )
        cluster_ids.append(f"dupv2-{cid}")

        i2 = len(records)
        u2 = f"https://src2-v2.fixture.local/g/{seed}-{cid}"
        records.append(
            NormalizedGrant(
                source="v2_src2",
                source_url=u2,
                canonical_url=u2,
                fetched_at="2026-01-15T00:00:00Z",
                content_hash=hashlib.sha256(u2.encode()).hexdigest(),
                title=noisy_title,
                funder=noisy_funder,
                description="Synthetic v2 grant B.",
                amount_min=60000.0,
                amount_max=180000.0,
                currency=noisy_curr,
                deadline=noisy_dl,
                posted_date="2026-01-01",
            )
        )
        cluster_ids.append(f"dupv2-{cid}")
        pair_operators[(i1, i2)] = op

    for hid in range(n_hard_negatives):
        topic = _TOPICS[hid % len(_TOPICS)]
        funder = _FUNDER_ALIASES[hid % len(_FUNDER_ALIASES)][0]
        dl = f"2026-{(hid % 9) + 1:02d}-15"
        kind = ["same_funder_diff_programme", "same_title_diff_year", "templated_year_title"][
            hid % 3
        ]
        if kind == "same_funder_diff_programme":
            t1 = f"{topic} Research Initiative 2026"
            t2 = f"{_TOPICS[(hid + 3) % len(_TOPICS)]} Fellowship 2026"
        elif kind == "same_title_diff_year":
            t1 = f"{topic} Infrastructure Award 2025"
            t2 = f"{topic} Infrastructure Award 2026"
        else:
            t1 = f"{topic} Track {hid + 1} 2026"
            t2 = f"{topic} Track {hid + 2} 2026"

        i1 = len(records)
        u1 = f"https://hn1-v2.fixture.local/g/{seed}-{hid}"
        records.append(
            NormalizedGrant(
                source="v2_hn1",
                source_url=u1,
                canonical_url=u1,
                fetched_at="2026-01-15T00:00:00Z",
                content_hash=hashlib.sha256(u1.encode()).hexdigest(),
                title=t1,
                funder=funder,
                description="Hard negative v2 A.",
                deadline=dl,
                posted_date="2026-01-01",
            )
        )
        cluster_ids.append(f"hnv2-{hid}-a")
        i2 = len(records)
        u2 = f"https://hn2-v2.fixture.local/g/{seed}-{hid}"
        records.append(
            NormalizedGrant(
                source="v2_hn2",
                source_url=u2,
                canonical_url=u2,
                fetched_at="2026-01-15T00:00:00Z",
                content_hash=hashlib.sha256(u2.encode()).hexdigest(),
                title=t2,
                funder=funder,
                description="Hard negative v2 B.",
                deadline=dl,
                posted_date="2026-01-01",
            )
        )
        cluster_ids.append(f"hnv2-{hid}-b")
        hard_negative_pairs.append((i1, i2, kind))

    serialized = json.dumps([r.model_dump(mode="json") for r in records], sort_keys=True)
    sha256 = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    return HardDedupDataset(
        records=records,
        cluster_ids=cluster_ids,
        pair_operators=pair_operators,
        hard_negative_pairs=hard_negative_pairs,
        sha256=sha256,
    )


def compute_blocking_stats_v2(dataset: HardDedupDataset) -> dict[str, Any]:
    """Measure v2 blocking candidate comparisons vs all-pairs and blocking recall."""
    blocks: dict[str, list[int]] = defaultdict(list)
    for idx, g in enumerate(dataset.records):
        for k in blocking_keys_v2(g):
            blocks[k].append(idx)

    candidate_pairs: set[tuple[int, int]] = set()
    for idxs in blocks.values():
        if len(idxs) < 2:
            continue
        for i_pos in range(len(idxs)):
            for j_pos in range(i_pos + 1, len(idxs)):
                a, b = idxs[i_pos], idxs[j_pos]
                candidate_pairs.add((a, b) if a < b else (b, a))

    true_pairs = set(dataset.pair_operators.keys())
    found_in_blocking = sum(1 for p in true_pairs if p in candidate_pairs)
    n = len(dataset.records)
    all_pairs = n * (n - 1) // 2
    return {
        "n_records": n,
        "candidate_comparisons": len(candidate_pairs),
        "all_pairs": all_pairs,
        "reduction_ratio": round(1.0 - (len(candidate_pairs) / max(all_pairs, 1)), 4),
        "true_pairs_total": len(true_pairs),
        "true_pairs_in_blocks": found_in_blocking,
        "blocking_recall": round(found_in_blocking / max(len(true_pairs), 1), 4),
    }


_UNSEEN_FUNDER_ALIASES_V3: list[tuple[str, str]] = [
    ("National Institutes of Health", "NIH"),
    ("Department of Energy", "DOE"),
    ("United Nations Development Programme", "UNDP"),
    ("Economic and Social Research Council", "ESRC"),
    ("National Oceanic and Atmospheric Administration", "NOAA"),
    ("Commonwealth Scientific and Industrial Research", "CSIRO"),
]


def generate_hard_dedup_dataset_v3(
    *,
    seed: int = 4040,
    n_clusters: int = 96,
    n_hard_negatives: int = 60,
) -> HardDedupDataset:
    """Generate TEST v3 with disjoint unseen funder aliases and seen aliases."""
    rng = random.Random(seed)
    records: list[NormalizedGrant] = []
    cluster_ids: list[str] = []
    pair_operators: dict[tuple[int, int], str] = {}
    hard_negative_pairs: list[tuple[int, int, str]] = []

    all_funders = _FUNDER_ALIASES + _UNSEEN_FUNDER_ALIASES_V3
    seen_set = {a for _, a in _FUNDER_ALIASES} | {f for f, _ in _FUNDER_ALIASES}

    for cid in range(n_clusters):
        topic = _TOPICS[cid % len(_TOPICS)]
        noun = _NOUNS[(cid // len(_TOPICS)) % len(_NOUNS)]
        full_funder, alias_funder = all_funders[(cid * 5 + 1) % len(all_funders)]
        yr_suffix = " 2027" if (cid % 3 == 0) else ""
        base_title = f"{topic} {noun} Scheme{yr_suffix}"
        base_dl = f"2027-{(cid % 9) + 1:02d}-{(cid % 20) + 5:02d}"
        op = _NOISE_OPERATORS_V2[cid % len(_NOISE_OPERATORS_V2)]

        if op == "funder_alias":
            noisy_title, noisy_funder, noisy_dl, noisy_curr = (
                base_title,
                alias_funder,
                base_dl,
                "USD",
            )
            op_tag = "funder_alias_seen" if alias_funder in seen_set else "funder_alias_unseen"
        else:
            noisy_title, noisy_funder, noisy_dl, noisy_curr = _apply_noise_v2(
                base_title, full_funder, base_dl, op, rng
            )
            if op == "two_digit_year":
                base_title = f"{base_title} 2026"
            op_tag = op

        i1 = len(records)
        u1 = f"https://src1-v3.fixture.local/g/{seed}-{cid}"
        records.append(
            NormalizedGrant(
                source="v3_src1",
                source_url=u1,
                canonical_url=u1,
                fetched_at="2026-02-01T00:00:00Z",
                content_hash=hashlib.sha256(u1.encode()).hexdigest(),
                title=base_title,
                funder=full_funder,
                description="Synthetic v3 grant A.",
                amount_min=50000.0,
                amount_max=200000.0,
                currency="USD",
                deadline=base_dl,
                posted_date="2026-01-01",
            )
        )
        cluster_ids.append(f"dupv3-{cid}")

        i2 = len(records)
        u2 = f"https://src2-v3.fixture.local/g/{seed}-{cid}"
        records.append(
            NormalizedGrant(
                source="v3_src2",
                source_url=u2,
                canonical_url=u2,
                fetched_at="2026-02-01T00:00:00Z",
                content_hash=hashlib.sha256(u2.encode()).hexdigest(),
                title=noisy_title,
                funder=noisy_funder,
                description="Synthetic v3 grant B.",
                amount_min=60000.0,
                amount_max=180000.0,
                currency=noisy_curr,
                deadline=noisy_dl,
                posted_date="2026-01-01",
            )
        )
        cluster_ids.append(f"dupv3-{cid}")
        pair_operators[(i1, i2)] = op_tag

    for hid in range(n_hard_negatives):
        topic = _TOPICS[hid % len(_TOPICS)]
        funder = all_funders[hid % len(all_funders)][0]
        dl = f"2027-{(hid % 9) + 1:02d}-15"
        kind = ["same_funder_diff_programme", "same_title_diff_year", "templated_year_title"][
            hid % 3
        ]
        if kind == "same_funder_diff_programme":
            t1 = f"{topic} Research Initiative 2027"
            t2 = f"{_TOPICS[(hid + 3) % len(_TOPICS)]} Fellowship 2027"
        elif kind == "same_title_diff_year":
            t1 = f"{topic} Infrastructure Award 2026"
            t2 = f"{topic} Infrastructure Award 2027"
        else:
            t1 = f"{topic} Track {hid + 1} 2027"
            t2 = f"{topic} Track {hid + 2} 2027"

        i1 = len(records)
        u1 = f"https://hn1-v3.fixture.local/g/{seed}-{hid}"
        records.append(
            NormalizedGrant(
                source="v3_hn1",
                source_url=u1,
                canonical_url=u1,
                fetched_at="2026-02-01T00:00:00Z",
                content_hash=hashlib.sha256(u1.encode()).hexdigest(),
                title=t1,
                funder=funder,
                description="Hard negative v3 A.",
                deadline=dl,
                posted_date="2026-01-01",
            )
        )
        cluster_ids.append(f"hnv3-{hid}-a")
        i2 = len(records)
        u2 = f"https://hn2-v3.fixture.local/g/{seed}-{hid}"
        records.append(
            NormalizedGrant(
                source="v3_hn2",
                source_url=u2,
                canonical_url=u2,
                fetched_at="2026-02-01T00:00:00Z",
                content_hash=hashlib.sha256(u2.encode()).hexdigest(),
                title=t2,
                funder=funder,
                description="Hard negative v3 B.",
                deadline=dl,
                posted_date="2026-01-01",
            )
        )
        cluster_ids.append(f"hnv3-{hid}-b")
        hard_negative_pairs.append((i1, i2, kind))

    serialized = json.dumps([r.model_dump(mode="json") for r in records], sort_keys=True)
    sha256 = hashlib.sha256(serialized.encode("utf-8")).hexdigest()
    return HardDedupDataset(
        records=records,
        cluster_ids=cluster_ids,
        pair_operators=pair_operators,
        hard_negative_pairs=hard_negative_pairs,
        sha256=sha256,
    )


def compute_blocking_stats_v3(
    dataset: HardDedupDataset, max_block_size: int = 80
) -> dict[str, Any]:
    """Measure bounded v3 blocking candidate comparisons vs all-pairs and blocking recall."""
    blocks: dict[str, list[int]] = defaultdict(list)
    for idx, g in enumerate(dataset.records):
        for k in blocking_keys_v3(g):
            blocks[k].append(idx)

    cap = max(2, max_block_size)
    candidate_pairs: set[tuple[int, int]] = set()
    for idxs in blocks.values():
        m = len(idxs)
        if m < 2:
            continue
        for i_pos in range(m):
            for j_pos in range(i_pos + 1, min(m, i_pos + cap)):
                a, b = idxs[i_pos], idxs[j_pos]
                candidate_pairs.add((a, b) if a < b else (b, a))

    true_pairs = set(dataset.pair_operators.keys())
    found_in_blocking = sum(1 for p in true_pairs if p in candidate_pairs)
    n = len(dataset.records)
    all_pairs = n * (n - 1) // 2
    return {
        "max_block_size": max_block_size,
        "n_records": n,
        "candidate_comparisons": len(candidate_pairs),
        "all_pairs": all_pairs,
        "reduction_ratio": round(1.0 - (len(candidate_pairs) / max(all_pairs, 1)), 4),
        "true_pairs_total": len(true_pairs),
        "true_pairs_in_blocks": found_in_blocking,
        "blocking_recall": round(found_in_blocking / max(len(true_pairs), 1), 4),
    }
