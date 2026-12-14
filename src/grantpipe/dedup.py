"""Deduplication with blocking, rapidfuzz matching, and provenance-preserving clusters."""

from __future__ import annotations

import hashlib
import re
from collections import defaultdict

from rapidfuzz import fuzz

from grantpipe.models import DedupCluster, NormalizedGrant

_STOPWORDS = frozenset({"the", "and", "for", "of", "in", "to", "a", "an", "on", "with", "grant"})
_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)

DEFAULT_FUZZY_THRESHOLD = 82.0
DEFAULT_FUNDER_THRESHOLD = 70.0


def _norm_for_match(text: str) -> str:
    cleaned = _PUNCT_RE.sub(" ", text.lower())
    return " ".join(cleaned.split())


def _blocking_keys(grant: NormalizedGrant) -> list[str]:
    """Generate blocking keys to avoid O(n^2) all-pairs comparisons."""
    keys: list[str] = []
    funder_tokens = [t for t in _norm_for_match(grant.funder).split() if t not in _STOPWORDS]
    title_tokens = [t for t in _norm_for_match(grant.title).split() if t not in _STOPWORDS]

    dl = grant.deadline or "none"
    if funder_tokens:
        keys.append(f"f:{funder_tokens[0][:4]}|d:{dl}")
    for tok in sorted(set(title_tokens))[:3]:
        keys.append(f"t:{tok[:5]}|d:{dl}")
    if not keys:
        keys.append(f"d:{dl}")
    return keys


def pair_similarity(a: NormalizedGrant, b: NormalizedGrant) -> tuple[float, bool]:
    """Compute (title_similarity, is_compatible) for a candidate pair."""
    funder_a = _norm_for_match(a.funder)
    funder_b = _norm_for_match(b.funder)
    funder_score = fuzz.token_sort_ratio(funder_a, funder_b)
    if funder_score < DEFAULT_FUNDER_THRESHOLD:
        return 0.0, False

    if a.deadline != b.deadline:
        # Different non-matching deadlines (e.g. rolling vs fixed, or different dates)
        return 0.0, False

    title_a = _norm_for_match(a.title)
    title_b = _norm_for_match(b.title)
    sort_score = float(fuzz.token_sort_ratio(title_a, title_b))
    set_score = float(fuzz.token_set_ratio(title_a, title_b))
    score = 0.5 * sort_score + 0.5 * set_score
    return score, True


def _completeness_score(grant: NormalizedGrant) -> tuple[int, int, str]:
    score = 0
    if grant.description:
        score += 2
    if grant.amount_min is not None:
        score += 1
    if grant.amount_max is not None:
        score += 1
    if grant.currency:
        score += 1
    if grant.posted_date is not None:
        score += 1
    score += len(grant.eligibility_tags) + len(grant.categories)
    return (score, len(grant.description), grant.canonical_url)


class _UnionFind:
    def __init__(self, n: int) -> None:
        self.parent = list(range(n))

    def find(self, x: int) -> int:
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: int, b: int) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            if ra < rb:
                self.parent[rb] = ra
            else:
                self.parent[ra] = rb


def deduplicate_grants(
    grants: list[NormalizedGrant],
    *,
    fuzzy_threshold: float = DEFAULT_FUZZY_THRESHOLD,
) -> tuple[list[NormalizedGrant], list[DedupCluster]]:
    """Deduplicate grants using exact URL/hash match then blocked fuzzy matching.

    Returns (canonical_grants, clusters_with_provenance).
    """
    if not grants:
        return [], []

    n = len(grants)
    uf = _UnionFind(n)

    # 1. Exact deduplication by canonical_url
    by_url: dict[str, int] = {}
    for idx, g in enumerate(grants):
        if g.canonical_url in by_url:
            uf.union(by_url[g.canonical_url], idx)
        else:
            by_url[g.canonical_url] = idx

    # 2. Blocked fuzzy deduplication
    blocks: dict[str, list[int]] = defaultdict(list)
    for idx, g in enumerate(grants):
        for key in _blocking_keys(g):
            blocks[key].append(idx)

    seen_pairs: set[tuple[int, int]] = set()
    for indices in blocks.values():
        if len(indices) < 2:
            continue
        for i in range(len(indices)):
            for j in range(i + 1, len(indices)):
                a_idx, b_idx = indices[i], indices[j]
                pair = (min(a_idx, b_idx), max(a_idx, b_idx))
                if pair in seen_pairs or uf.find(a_idx) == uf.find(b_idx):
                    continue
                seen_pairs.add(pair)
                score, compatible = pair_similarity(grants[a_idx], grants[b_idx])
                if compatible and score >= fuzzy_threshold:
                    uf.union(a_idx, b_idx)

    # 3. Group into clusters and pick canonical record (most complete wins)
    groups: dict[int, list[NormalizedGrant]] = defaultdict(list)
    for idx, g in enumerate(grants):
        groups[uf.find(idx)].append(g)

    canonical_grants: list[NormalizedGrant] = []
    clusters: list[DedupCluster] = []
    for members in groups.values():
        # Sort by completeness descending, then canonical_url ascending for determinism
        winner = max(members, key=_completeness_score)
        member_urls = sorted({m.canonical_url for m in members})
        member_sources = sorted({m.source for m in members})
        cluster_id = hashlib.sha256(winner.canonical_url.encode("utf-8")).hexdigest()[:16]

        canonical_grants.append(winner)
        clusters.append(
            DedupCluster(
                cluster_id=cluster_id,
                canonical_url=winner.canonical_url,
                canonical_title=winner.title,
                canonical_funder=winner.funder,
                member_urls=member_urls,
                member_sources=member_sources,
                member_count=len(members),
                merge_policy="most_complete_record_wins",
            )
        )

    canonical_grants.sort(key=lambda g: g.canonical_url)
    clusters.sort(key=lambda c: c.cluster_id)
    return canonical_grants, clusters
