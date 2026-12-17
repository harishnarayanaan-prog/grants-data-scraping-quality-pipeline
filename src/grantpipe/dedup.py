"""Deduplication v1 & v2: blocking, normalization, multi-feature scoring, and review queue."""

from __future__ import annotations

import hashlib
import re
import unicodedata
from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from urllib.parse import urlparse

from rapidfuzz import fuzz

from grantpipe.models import DedupCluster, NormalizedGrant

_STOPWORDS = frozenset(
    {"the", "and", "for", "of", "in", "to", "a", "an", "on", "with", "grant", "program", "award"}
)
_LEGAL_SUFFIXES = frozenset({"inc", "ltd", "llc", "corp", "gmbh", "plc"})
_PUNCT_RE = re.compile(r"[^\w\s]", re.UNICODE)
_TWO_DIGIT_YEAR_RE = re.compile(r"(?:^|\s)['’](\d{2})\b")
_NUM_RE = re.compile(r"\b\d+\b")

# Documented abbreviation/expansion rules + DEV-visible funder alias map (never derived from TEST)
_ABBREV_MAP: dict[str, str] = {
    "univ": "university",
    "fdn": "foundation",
    "intl": "international",
    "res": "research",
    "dev": "development",
    "tech": "technology",
    "env": "environmental",
    "prog": "program",
    "natl": "national",
    "sci": "science",
}

_FUNDER_ALIAS_MAP: dict[str, str] = {
    "nsf": "national science foundation",
    "erc": "european research council",
    "nif": "nordic innovation fund",
    "wellcome": "wellcome trust",
    "bmgf": "gates foundation",
    "heu": "horizon europe",
}

DEFAULT_FUZZY_THRESHOLD = 82.0
DEFAULT_FUNDER_THRESHOLD = 70.0
DEFAULT_V2_MERGE_THRESHOLD = 0.80
DEFAULT_V2_REVIEW_THRESHOLD = 0.68
DEFAULT_DATE_TOLERANCE_DAYS = 2


@dataclass(frozen=True, slots=True)
class ReviewPair:
    """Borderline candidate pair routed to human/QA review instead of auto-merge."""

    url_a: str
    url_b: str
    score: float
    reason: str


def _norm_for_match(text: str) -> str:
    nfkc = unicodedata.normalize("NFKC", text)
    nfkc = _TWO_DIGIT_YEAR_RE.sub(lambda m: f" 20{m.group(1)}", nfkc)
    nfkc = nfkc.replace("&", " and ").replace("–", "-").replace("—", "-")
    cleaned = _PUNCT_RE.sub(" ", nfkc.lower())
    tokens = [_ABBREV_MAP.get(t, t) for t in cleaned.split()]
    return " ".join(tokens)


def normalize_funder(text: str) -> str:
    """Normalize funder name: NFKC, &->and, legal suffix removal, alias expansion, sorted tokens."""
    norm = _norm_for_match(text)
    if norm in _FUNDER_ALIAS_MAP:
        norm = _FUNDER_ALIAS_MAP[norm]
    tokens = [t for t in norm.split() if t not in _STOPWORDS and t not in _LEGAL_SUFFIXES]
    if not tokens:
        return norm
    joined = " ".join(tokens)
    if joined in _FUNDER_ALIAS_MAP:
        joined = _FUNDER_ALIAS_MAP[joined]
        tokens = [t for t in joined.split() if t not in _STOPWORDS]
    return " ".join(sorted(set(tokens)))


def funder_acronym_key(text: str) -> str:
    """Map multi-word funder names to sorted initials for unseen alias generalization."""
    norm = normalize_funder(text)
    tokens = norm.split()
    if len(tokens) == 1 and len(tokens[0]) <= 6:
        return tokens[0]
    initials = "".join(t[0] for t in tokens if t)
    return initials if len(initials) >= 2 else norm


def is_funder_compatible(a_funder: str, b_funder: str) -> tuple[float, bool]:
    """Compare funders using normalization + DEV alias map + rule-based acronym matching."""
    nf_a = normalize_funder(a_funder)
    nf_b = normalize_funder(b_funder)
    sim = float(fuzz.token_sort_ratio(nf_a, nf_b)) / 100.0
    if sim >= 0.65:
        return sim, True
    # Rule-based acronym match (generalizes to unseen acronyms like NIH, DOE, UNDP)
    toks_a = [
        t
        for t in _norm_for_match(a_funder).split()
        if t not in _STOPWORDS and t not in _LEGAL_SUFFIXES
    ]
    toks_b = [
        t
        for t in _norm_for_match(b_funder).split()
        if t not in _STOPWORDS and t not in _LEGAL_SUFFIXES
    ]
    acr_a = "".join(t[0] for t in toks_a) if len(toks_a) > 1 else (toks_a[0] if toks_a else "")
    acr_b = "".join(t[0] for t in toks_b) if len(toks_b) > 1 else (toks_b[0] if toks_b else "")
    if acr_a and acr_a == acr_b:
        return 0.92, True
    # Also check initials including stopwords (e.g. "National Institutes of Health" -> "nioh"/"nih")
    all_a = [t for t in _norm_for_match(a_funder).split() if t not in _LEGAL_SUFFIXES]
    all_b = [t for t in _norm_for_match(b_funder).split() if t not in _LEGAL_SUFFIXES]
    if (
        len(all_a) > 1
        and len(toks_b) == 1
        and toks_b[0]
        in (
            "".join(t[0] for t in all_a),
            "".join(t[0] for t in all_a if t not in _STOPWORDS),
        )
    ):
        return 0.92, True
    if (
        len(all_b) > 1
        and len(toks_a) == 1
        and toks_a[0]
        in (
            "".join(t[0] for t in all_b),
            "".join(t[0] for t in all_b if t not in _STOPWORDS),
        )
    ):
        return 0.92, True
    return sim, False


def blocking_keys_v3(grant: NormalizedGrant) -> list[str]:
    """Compact v3 blocking keys using acronym-normalized funder + sorted-title tokens."""
    keys: list[str] = []
    ym = grant.deadline[:7] if grant.deadline and len(grant.deadline) >= 7 else "none"
    fk = funder_acronym_key(grant.funder)
    title_tokens = sorted(
        {
            t
            for t in _norm_for_match(grant.title).split()
            if t not in _STOPWORDS and len(t) > 2 and not t.isdigit()
        }
    )
    if fk and title_tokens:
        keys.append(f"fk:{fk}|ym:{ym}|t:{title_tokens[0][:3]}")
    if len(title_tokens) >= 3:
        keys.append(f"ts3:{'_'.join(title_tokens[:3])}|ym:{ym}")
    elif len(title_tokens) >= 2:
        keys.append(f"ts2:{'_'.join(title_tokens[:2])}|ym:{ym}")
    if len(title_tokens) >= 2:
        keys.append(f"tp:{title_tokens[0][:4]}_{title_tokens[-1][:4]}|ym:{ym}")
    if not keys:
        keys.append(f"d:{grant.deadline or 'none'}")
    return keys


def extract_numeric_tokens(title: str) -> set[str]:
    """Extract numeric/year tokens from a title after 2-digit year normalization."""
    norm = _norm_for_match(title)
    return set(_NUM_RE.findall(norm))


def has_conflicting_numbers(a: NormalizedGrant, b: NormalizedGrant) -> bool:
    """Differing years or numbers in titles block a merge unless canonical_url is identical."""
    if a.canonical_url == b.canonical_url:
        return False
    nums_a = extract_numeric_tokens(a.title)
    nums_b = extract_numeric_tokens(b.title)
    return bool(nums_a and nums_b and nums_a != nums_b)


def _blocking_keys(grant: NormalizedGrant) -> list[str]:
    """Legacy v1 blocking keys (kept for v1 comparison)."""
    keys: list[str] = []
    cleaned = _PUNCT_RE.sub(" ", grant.funder.lower())
    funder_tokens = [t for t in cleaned.split() if t not in _STOPWORDS]
    title_cleaned = _PUNCT_RE.sub(" ", grant.title.lower())
    title_tokens = [t for t in title_cleaned.split() if t not in _STOPWORDS]

    dl = grant.deadline or "none"
    if funder_tokens:
        keys.append(f"f:{funder_tokens[0][:4]}|d:{dl}")
    for tok in sorted(set(title_tokens))[:3]:
        keys.append(f"t:{tok[:5]}|d:{dl}")
    if not keys:
        keys.append(f"d:{dl}")
    return keys


def blocking_keys_v2(grant: NormalizedGrant) -> list[str]:
    """Extended v2 blocking keys: alias-normalized funder+YM+title key + sorted-title-token key."""
    keys: list[str] = []
    dl = grant.deadline or "none"
    ym = grant.deadline[:7] if grant.deadline and len(grant.deadline) >= 7 else "none"
    nf = normalize_funder(grant.funder)
    title_tokens = sorted(
        {
            t
            for t in _norm_for_match(grant.title).split()
            if t not in _STOPWORDS and len(t) > 2 and not t.isdigit()
        }
    )
    if nf and len(title_tokens) >= 2:
        keys.append(f"fa:{nf}|ym:{ym}|t:{title_tokens[0][:3]}_{title_tokens[-1][:3]}")
    elif nf:
        keys.append(f"fa:{nf}|ym:{ym}")
    if len(title_tokens) >= 3:
        keys.append(f"ts:{'_'.join(title_tokens[:3])}|ym:{ym}")
    elif len(title_tokens) >= 2:
        keys.append(f"ts:{'_'.join(title_tokens[:2])}|ym:{ym}")
    for tok in title_tokens[:3]:
        keys.append(f"tk:{tok[:5]}|d:{dl}")
    if not keys:
        keys.append(f"d:{dl}")
    return keys


def pair_similarity(a: NormalizedGrant, b: NormalizedGrant) -> tuple[float, bool]:
    """Legacy v1 pair similarity (kept for v1 comparison)."""
    funder_a = " ".join(_PUNCT_RE.sub(" ", a.funder.lower()).split())
    funder_b = " ".join(_PUNCT_RE.sub(" ", b.funder.lower()).split())
    funder_score = fuzz.token_sort_ratio(funder_a, funder_b)
    if funder_score < DEFAULT_FUNDER_THRESHOLD:
        return 0.0, False

    if a.deadline != b.deadline:
        return 0.0, False

    title_a = " ".join(_PUNCT_RE.sub(" ", a.title.lower()).split())
    title_b = " ".join(_PUNCT_RE.sub(" ", b.title.lower()).split())
    sort_score = float(fuzz.token_sort_ratio(title_a, title_b))
    set_score = float(fuzz.token_set_ratio(title_a, title_b))
    score = 0.5 * sort_score + 0.5 * set_score
    return score, True


def _deadline_proximity(
    a: NormalizedGrant, b: NormalizedGrant, tol_days: int
) -> tuple[float, bool]:
    if not a.deadline or not b.deadline:
        return (1.0 if a.deadline == b.deadline else 0.5), True
    if a.deadline == b.deadline:
        return 1.0, True
    try:
        da = date.fromisoformat(a.deadline)
        db = date.fromisoformat(b.deadline)
    except ValueError:
        return 0.0, False
    diff = abs((da - db).days)
    if diff <= tol_days:
        return max(0.7, 1.0 - 0.1 * diff), True
    if diff <= 14:
        return 0.25, True
    return 0.0, False


def _amount_overlap(a: NormalizedGrant, b: NormalizedGrant) -> float:
    if a.amount_max is None or b.amount_max is None:
        return 0.5
    lo_a = a.amount_min or 0.0
    lo_b = b.amount_min or 0.0
    overlap = min(a.amount_max, b.amount_max) - max(lo_a, lo_b)
    if overlap >= 0:
        return 1.0
    return 0.0


def pair_score_v2(
    a: NormalizedGrant,
    b: NormalizedGrant,
    *,
    date_tolerance_days: int = DEFAULT_DATE_TOLERANCE_DAYS,
) -> tuple[float, bool, str]:
    """Multi-feature v2 pair score in [0, 1] with numeric/year & funder compatibility gates."""
    if has_conflicting_numbers(a, b):
        return 0.0, False, "conflicting_numbers"

    nf_a = normalize_funder(a.funder)
    nf_b = normalize_funder(b.funder)
    funder_sim = float(fuzz.token_sort_ratio(nf_a, nf_b)) / 100.0
    if funder_sim < 0.65:
        return 0.0, False, "funder_mismatch"

    date_sim, date_ok = _deadline_proximity(a, b, date_tolerance_days)
    if not date_ok:
        return 0.0, False, "deadline_mismatch"

    ta = _norm_for_match(a.title)
    tb = _norm_for_match(b.title)
    sort_s = float(fuzz.token_sort_ratio(ta, tb)) / 100.0
    set_s = float(fuzz.token_set_ratio(ta, tb)) / 100.0
    title_sim = 0.55 * sort_s + 0.45 * set_s

    amt_sim = _amount_overlap(a, b)
    dom_a = urlparse(a.canonical_url).netloc
    dom_b = urlparse(b.canonical_url).netloc
    dom_sim = 1.0 if dom_a and dom_a == dom_b else 0.0

    score = 0.50 * title_sim + 0.25 * funder_sim + 0.15 * date_sim + 0.05 * amt_sim + 0.05 * dom_sim
    return score, True, "ok"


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


def _build_clusters(
    grants: list[NormalizedGrant], uf: _UnionFind
) -> tuple[list[NormalizedGrant], list[DedupCluster]]:
    groups: dict[int, list[NormalizedGrant]] = defaultdict(list)
    for idx, g in enumerate(grants):
        groups[uf.find(idx)].append(g)

    canonical_grants: list[NormalizedGrant] = []
    clusters: list[DedupCluster] = []
    for members in groups.values():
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


def deduplicate_grants_v1(
    grants: list[NormalizedGrant],
    *,
    fuzzy_threshold: float = DEFAULT_FUZZY_THRESHOLD,
) -> tuple[list[NormalizedGrant], list[DedupCluster]]:
    """Legacy v1 deduplication (exact URL + v1 blocking + v1 pair_similarity)."""
    if not grants:
        return [], []

    uf = _UnionFind(len(grants))
    by_url: dict[str, int] = {}
    for idx, g in enumerate(grants):
        if g.canonical_url in by_url:
            uf.union(by_url[g.canonical_url], idx)
        else:
            by_url[g.canonical_url] = idx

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

    return _build_clusters(grants, uf)


def deduplicate_grants_v2(
    grants: list[NormalizedGrant],
    *,
    merge_threshold: float = DEFAULT_V2_MERGE_THRESHOLD,
    review_threshold: float = DEFAULT_V2_REVIEW_THRESHOLD,
    date_tolerance_days: int = DEFAULT_DATE_TOLERANCE_DAYS,
) -> tuple[list[NormalizedGrant], list[DedupCluster], list[ReviewPair]]:
    """v2 deduplication with extended blocking, multi-feature scoring, and needs_review queue."""
    if not grants:
        return [], [], []

    uf = _UnionFind(len(grants))
    by_url: dict[str, int] = {}
    for idx, g in enumerate(grants):
        if g.canonical_url in by_url:
            uf.union(by_url[g.canonical_url], idx)
        else:
            by_url[g.canonical_url] = idx

    blocks: dict[str, list[int]] = defaultdict(list)
    for idx, g in enumerate(grants):
        for key in blocking_keys_v2(g):
            blocks[key].append(idx)

    seen_pairs: set[tuple[int, int]] = set()
    review_queue: list[ReviewPair] = []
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
                score, compatible, reason = pair_score_v2(
                    grants[a_idx], grants[b_idx], date_tolerance_days=date_tolerance_days
                )
                if not compatible:
                    continue
                if score >= merge_threshold:
                    uf.union(a_idx, b_idx)
                elif score >= review_threshold:
                    review_queue.append(
                        ReviewPair(
                            url_a=grants[a_idx].canonical_url,
                            url_b=grants[b_idx].canonical_url,
                            score=round(score, 4),
                            reason=reason,
                        )
                    )

    canonical_grants, clusters = _build_clusters(grants, uf)
    return canonical_grants, clusters, review_queue


def pair_score_v3(
    a: NormalizedGrant,
    b: NormalizedGrant,
    *,
    date_tolerance_days: int = DEFAULT_DATE_TOLERANCE_DAYS,
) -> tuple[float, bool, str]:
    """v3 multi-feature score with unseen acronym generalization and stricter title weighting."""
    if has_conflicting_numbers(a, b):
        return 0.0, False, "conflicting_numbers"

    funder_sim, funder_ok = is_funder_compatible(a.funder, b.funder)
    if not funder_ok:
        return 0.0, False, "funder_mismatch"

    date_sim, date_ok = _deadline_proximity(a, b, date_tolerance_days)
    if not date_ok:
        return 0.0, False, "deadline_mismatch"

    ta = _norm_for_match(a.title)
    tb = _norm_for_match(b.title)
    sort_s = float(fuzz.token_sort_ratio(ta, tb)) / 100.0
    set_s = float(fuzz.token_set_ratio(ta, tb)) / 100.0
    title_sim = 0.70 * sort_s + 0.30 * set_s
    amt_sim = _amount_overlap(a, b)

    score = 0.62 * title_sim + 0.20 * funder_sim + 0.13 * date_sim + 0.05 * amt_sim
    return score, True, "ok"


def deduplicate_grants_v3(
    grants: list[NormalizedGrant],
    *,
    merge_threshold: float = 0.86,
    review_threshold: float = 0.74,
    date_tolerance_days: int = DEFAULT_DATE_TOLERANCE_DAYS,
    max_block_size: int = 20,
) -> tuple[list[NormalizedGrant], list[DedupCluster], list[ReviewPair]]:
    """v3 deduplication with bounded blocking, unseen-alias generalization, and cost tuning."""
    if not grants:
        return [], [], []

    uf = _UnionFind(len(grants))
    by_url: dict[str, int] = {}
    for idx, g in enumerate(grants):
        if g.canonical_url in by_url:
            uf.union(by_url[g.canonical_url], idx)
        else:
            by_url[g.canonical_url] = idx

    # Precompute normalized fields once per record for fast scaling
    prepped_titles = [_norm_for_match(g.title) for g in grants]
    prepped_nums = [extract_numeric_tokens(g.title) for g in grants]

    blocks: dict[str, list[int]] = defaultdict(list)
    for idx, g in enumerate(grants):
        for key in blocking_keys_v3(g):
            blocks[key].append(idx)

    seen_pairs: set[tuple[int, int]] = set()
    review_queue: list[ReviewPair] = []
    cap = max(2, max_block_size)
    for indices in blocks.values():
        m = len(indices)
        if m < 2:
            continue
        for i in range(m):
            a_idx = indices[i]
            j_end = min(m, i + cap)
            for j in range(i + 1, j_end):
                b_idx = indices[j]
                pair = (a_idx, b_idx) if a_idx < b_idx else (b_idx, a_idx)
                if pair in seen_pairs or uf.find(a_idx) == uf.find(b_idx):
                    continue
                seen_pairs.add(pair)
                na, nb = prepped_nums[a_idx], prepped_nums[b_idx]
                if na and nb and na != nb:
                    continue
                ga, gb = grants[a_idx], grants[b_idx]
                funder_sim, funder_ok = is_funder_compatible(ga.funder, gb.funder)
                if not funder_ok:
                    continue
                date_sim, date_ok = _deadline_proximity(ga, gb, date_tolerance_days)
                if not date_ok:
                    continue
                ta, tb = prepped_titles[a_idx], prepped_titles[b_idx]
                title_sim = 0.70 * (fuzz.token_sort_ratio(ta, tb) / 100.0) + 0.30 * (
                    fuzz.token_set_ratio(ta, tb) / 100.0
                )
                score = (
                    0.62 * title_sim
                    + 0.20 * funder_sim
                    + 0.13 * date_sim
                    + 0.05 * _amount_overlap(ga, gb)
                )
                if score >= merge_threshold:
                    uf.union(a_idx, b_idx)
                elif score >= review_threshold:
                    review_queue.append(
                        ReviewPair(
                            url_a=ga.canonical_url,
                            url_b=gb.canonical_url,
                            score=round(score, 4),
                            reason="borderline",
                        )
                    )

    canonical_grants, clusters = _build_clusters(grants, uf)
    return canonical_grants, clusters, review_queue


def deduplicate_grants(
    grants: list[NormalizedGrant],
    *,
    fuzzy_threshold: float | None = None,
) -> tuple[list[NormalizedGrant], list[DedupCluster]]:
    """Default deduplication entrypoint (uses v2; maps legacy 0..100 threshold if provided)."""
    if fuzzy_threshold is None:
        thresh = DEFAULT_V2_MERGE_THRESHOLD
    elif fuzzy_threshold > 1.0:
        thresh = fuzzy_threshold / 100.0
    else:
        thresh = fuzzy_threshold
    canonical_grants, clusters, _ = deduplicate_grants_v2(grants, merge_threshold=thresh)
    return canonical_grants, clusters
