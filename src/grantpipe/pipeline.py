"""End-to-end GrantPipe ETL pipeline runner."""

from __future__ import annotations

import uuid
from datetime import UTC, date, datetime
from typing import Any

from grantpipe.dedup import DEFAULT_FUZZY_THRESHOLD, deduplicate_grants
from grantpipe.fetcher import PoliteFetcher
from grantpipe.fixtures import FixtureRegistry
from grantpipe.models import NormalizedGrant, ParsedGrant, ParseFailure
from grantpipe.normalizers import normalize_grant
from grantpipe.parsers import SourceAdapter, get_default_adapters
from grantpipe.storage import GrantStorage
from grantpipe.validation import partition_valid_and_quarantine


def run_pipeline(
    storage: GrantStorage,
    *,
    sources: list[str] | None = None,
    incremental: bool = False,
    fetcher: PoliteFetcher | None = None,
    adapters: dict[str, SourceAdapter] | None = None,
    fuzzy_threshold: float = DEFAULT_FUZZY_THRESHOLD,
    reference_date: date | None = None,
    quarantine_stale: bool = False,
) -> dict[str, Any]:
    """Execute Extract -> Parse -> Normalize -> Validate -> Deduplicate -> Load."""
    all_adapters = adapters or get_default_adapters()
    selected_names = sources or list(all_adapters.keys())
    unknown = [s for s in selected_names if s not in all_adapters]
    if unknown:
        raise ValueError(f"Unknown source(s): {unknown}")

    owns_fetcher = fetcher is None
    if fetcher is None:
        registry = FixtureRegistry.default()
        fetcher = PoliteFetcher(transport=registry.build_transport())

    run_id = uuid.uuid4().hex[:12]
    started_at = datetime.now(UTC).isoformat()

    pages_fetched = 0
    pages_not_modified = 0
    parsed_grants: list[ParsedGrant] = []
    parse_failures: list[ParseFailure] = []
    errors: list[str] = []

    try:
        for name in selected_names:
            adapter = all_adapters[name]
            queue = list(adapter.seed_urls)
            visited: set[str] = set()
            while queue:
                url = queue.pop(0)
                if url in visited:
                    continue
                visited.add(url)
                etag, last_mod = storage.get_cached_headers(url) if incremental else (None, None)
                try:
                    page = fetcher.fetch(name, url, etag=etag, last_modified=last_mod)
                except Exception as exc:  # noqa: BLE001
                    errors.append(f"{name} {url}: {exc}")
                    continue

                if page.not_modified:
                    pages_not_modified += 1
                    continue

                pages_fetched += 1
                storage.upsert_raw_page(page)
                grants, failures, next_urls = adapter.parse_page(page)
                parsed_grants.extend(grants)
                parse_failures.extend(failures)
                for nu in next_urls:
                    if nu not in visited:
                        queue.append(nu)
    finally:
        if owns_fetcher:
            fetcher.close()

    normalized: list[NormalizedGrant] = [normalize_grant(g) for g in parsed_grants]
    valid, quarantined, _warnings = partition_valid_and_quarantine(
        normalized,
        reference_date=reference_date,
        quarantine_stale=quarantine_stale,
    )
    canonical_grants, clusters = deduplicate_grants(valid, fuzzy_threshold=fuzzy_threshold)

    storage.upsert_grants(canonical_grants, clusters, run_id=run_id)
    storage.upsert_quarantine(quarantined)
    storage.record_parse_failures(parse_failures, run_id=run_id)

    summary: dict[str, Any] = {
        "run_id": run_id,
        "started_at": started_at,
        "finished_at": datetime.now(UTC).isoformat(),
        "mode": "incremental" if incremental else "full",
        "sources": selected_names,
        "pages_fetched": pages_fetched,
        "pages_not_modified": pages_not_modified,
        "parsed_count": len(parsed_grants),
        "parse_failure_count": len(parse_failures),
        "valid_count": len(valid),
        "quarantine_count": len(quarantined),
        "dedup_cluster_count": len(clusters),
        "errors": errors,
    }
    storage.record_run(summary)
    return summary
