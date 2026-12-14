"""SQLite storage with idempotent upserts, change history, quarantine, and run metadata."""

from __future__ import annotations

import json
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from grantpipe.models import (
    DedupCluster,
    NormalizedGrant,
    ParseFailure,
    QuarantinedRecord,
    RawPage,
)

TRACKED_HISTORY_FIELDS = (
    "title",
    "funder",
    "description",
    "amount_min",
    "amount_max",
    "currency",
    "deadline",
    "posted_date",
    "region",
)


class GrantStorage:
    """SQLite persistence layer for GrantPipe."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = Path(db_path)
        if str(db_path) != ":memory:":
            self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(db_path), check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self._init_schema()

    def close(self) -> None:
        self.conn.close()

    def __enter__(self) -> GrantStorage:
        return self

    def __exit__(self, *_: object) -> None:
        self.close()

    def _init_schema(self) -> None:
        cur = self.conn.cursor()
        cur.executescript(
            """
            CREATE TABLE IF NOT EXISTS raw_pages (
                url TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                etag TEXT,
                last_modified TEXT,
                fetched_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS grants (
                canonical_url TEXT PRIMARY KEY,
                cluster_id TEXT NOT NULL,
                title TEXT NOT NULL,
                funder TEXT NOT NULL,
                description TEXT NOT NULL,
                amount_min REAL,
                amount_max REAL,
                currency TEXT,
                deadline TEXT NOT NULL,
                posted_date TEXT,
                eligibility_tags_json TEXT NOT NULL,
                region TEXT NOT NULL,
                categories_json TEXT NOT NULL,
                source TEXT NOT NULL,
                source_url TEXT NOT NULL,
                fetched_at TEXT NOT NULL,
                content_hash TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS grant_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                canonical_url TEXT NOT NULL,
                field_name TEXT NOT NULL,
                old_value TEXT,
                new_value TEXT,
                changed_at TEXT NOT NULL,
                run_id TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS dedup_clusters (
                cluster_id TEXT PRIMARY KEY,
                canonical_url TEXT NOT NULL,
                canonical_title TEXT NOT NULL,
                canonical_funder TEXT NOT NULL,
                member_urls_json TEXT NOT NULL,
                member_sources_json TEXT NOT NULL,
                member_count INTEGER NOT NULL DEFAULT 1,
                merge_policy TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS quarantine (
                canonical_url TEXT PRIMARY KEY,
                source TEXT NOT NULL,
                source_url TEXT NOT NULL,
                raw_payload_json TEXT NOT NULL,
                reasons_json TEXT NOT NULL,
                quarantined_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS parse_failures (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                run_id TEXT NOT NULL,
                source TEXT NOT NULL,
                url TEXT NOT NULL,
                reason TEXT NOT NULL,
                selector_tried TEXT,
                snippet TEXT NOT NULL,
                recorded_at TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS runs (
                run_id TEXT PRIMARY KEY,
                started_at TEXT NOT NULL,
                finished_at TEXT,
                mode TEXT NOT NULL,
                sources_json TEXT NOT NULL,
                pages_fetched INTEGER NOT NULL DEFAULT 0,
                pages_not_modified INTEGER NOT NULL DEFAULT 0,
                parsed_count INTEGER NOT NULL DEFAULT 0,
                parse_failure_count INTEGER NOT NULL DEFAULT 0,
                valid_count INTEGER NOT NULL DEFAULT 0,
                quarantine_count INTEGER NOT NULL DEFAULT 0,
                dedup_cluster_count INTEGER NOT NULL DEFAULT 0,
                errors_json TEXT NOT NULL DEFAULT '[]'
            );
            """
        )
        self.conn.commit()

    def get_cached_headers(self, url: str) -> tuple[str | None, str | None]:
        row = self.conn.execute(
            "SELECT etag, last_modified FROM raw_pages WHERE url = ?", (url,)
        ).fetchone()
        if row is None:
            return None, None
        return row["etag"], row["last_modified"]

    def upsert_raw_page(self, page: RawPage) -> None:
        if page.not_modified:
            return
        existing = self.conn.execute(
            "SELECT content_hash, etag, last_modified FROM raw_pages WHERE url = ?",
            (page.url,),
        ).fetchone()
        if (
            existing is not None
            and existing["content_hash"] == page.content_hash
            and existing["etag"] == page.etag
        ):
            return
        self.conn.execute(
            """
            INSERT INTO raw_pages (url, source, content_hash, etag, last_modified, fetched_at)
            VALUES (?, ?, ?, ?, ?, ?)
            ON CONFLICT(url) DO UPDATE SET
                source=excluded.source,
                content_hash=excluded.content_hash,
                etag=excluded.etag,
                last_modified=excluded.last_modified,
                fetched_at=excluded.fetched_at
            """,
            (
                page.url,
                page.source,
                page.content_hash,
                page.etag,
                page.last_modified,
                page.fetched_at.isoformat(),
            ),
        )
        self.conn.commit()

    def upsert_grants(
        self,
        grants: list[NormalizedGrant],
        clusters: list[DedupCluster],
        run_id: str,
    ) -> int:
        """Upsert canonical grants and dedup clusters, recording field changes in grant_history."""
        cluster_by_url = {c.canonical_url: c.cluster_id for c in clusters}
        now_iso = datetime.now(UTC).isoformat()
        changes_recorded = 0

        for g in grants:
            cid = cluster_by_url.get(g.canonical_url, "")
            posted_str = g.posted_date.isoformat() if g.posted_date else None
            elig_json = json.dumps(g.eligibility_tags, sort_keys=True)
            cats_json = json.dumps(g.categories, sort_keys=True)

            existing = self.conn.execute(
                "SELECT * FROM grants WHERE canonical_url = ?", (g.canonical_url,)
            ).fetchone()

            if existing is not None:
                new_vals = {
                    "title": g.title,
                    "funder": g.funder,
                    "description": g.description,
                    "amount_min": g.amount_min,
                    "amount_max": g.amount_max,
                    "currency": g.currency,
                    "deadline": g.deadline,
                    "posted_date": posted_str,
                    "region": g.region,
                }
                changed = False
                for field_name in TRACKED_HISTORY_FIELDS:
                    old_val = existing[field_name]
                    new_val = new_vals[field_name]
                    if old_val != new_val:
                        changed = True
                        changes_recorded += 1
                        self.conn.execute(
                            """
                            INSERT INTO grant_history (
                                canonical_url, field_name, old_value, new_value, changed_at, run_id
                            )
                            VALUES (?, ?, ?, ?, ?, ?)
                            """,
                            (
                                g.canonical_url,
                                field_name,
                                None if old_val is None else str(old_val),
                                None if new_val is None else str(new_val),
                                now_iso,
                                run_id,
                            ),
                        )
                if (
                    not changed
                    and existing["cluster_id"] == cid
                    and existing["eligibility_tags_json"] == elig_json
                    and existing["categories_json"] == cats_json
                ):
                    continue

            self.conn.execute(
                """
                INSERT INTO grants (
                    canonical_url, cluster_id, title, funder, description,
                    amount_min, amount_max, currency, deadline, posted_date,
                    eligibility_tags_json, region, categories_json,
                    source, source_url, fetched_at, content_hash
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(canonical_url) DO UPDATE SET
                    cluster_id=excluded.cluster_id,
                    title=excluded.title,
                    funder=excluded.funder,
                    description=excluded.description,
                    amount_min=excluded.amount_min,
                    amount_max=excluded.amount_max,
                    currency=excluded.currency,
                    deadline=excluded.deadline,
                    posted_date=excluded.posted_date,
                    eligibility_tags_json=excluded.eligibility_tags_json,
                    region=excluded.region,
                    categories_json=excluded.categories_json,
                    source=excluded.source,
                    source_url=excluded.source_url,
                    fetched_at=excluded.fetched_at,
                    content_hash=excluded.content_hash
                """,
                (
                    g.canonical_url,
                    cid,
                    g.title,
                    g.funder,
                    g.description,
                    g.amount_min,
                    g.amount_max,
                    g.currency,
                    g.deadline,
                    posted_str,
                    elig_json,
                    g.region,
                    cats_json,
                    g.source,
                    g.source_url,
                    g.fetched_at.isoformat(),
                    g.content_hash,
                ),
            )

        for c in clusters:
            member_urls_json = json.dumps(c.member_urls)
            member_sources_json = json.dumps(c.member_sources)
            self.conn.execute(
                """
                INSERT INTO dedup_clusters (
                    cluster_id, canonical_url, canonical_title, canonical_funder,
                    member_urls_json, member_sources_json, member_count, merge_policy
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(cluster_id) DO UPDATE SET
                    canonical_url=excluded.canonical_url,
                    canonical_title=excluded.canonical_title,
                    canonical_funder=excluded.canonical_funder,
                    member_urls_json=excluded.member_urls_json,
                    member_sources_json=excluded.member_sources_json,
                    member_count=excluded.member_count,
                    merge_policy=excluded.merge_policy
                """,
                (
                    c.cluster_id,
                    c.canonical_url,
                    c.canonical_title,
                    c.canonical_funder,
                    member_urls_json,
                    member_sources_json,
                    c.member_count,
                    c.merge_policy,
                ),
            )

        self.conn.commit()
        return changes_recorded

    def upsert_quarantine(self, records: list[QuarantinedRecord]) -> None:
        for rec in records:
            reasons_json = json.dumps([r.model_dump(mode="json") for r in rec.reasons])
            payload_json = json.dumps(rec.raw_payload, sort_keys=True)
            existing = self.conn.execute(
                "SELECT reasons_json FROM quarantine WHERE canonical_url = ?",
                (rec.canonical_url,),
            ).fetchone()
            if existing is not None and existing["reasons_json"] == reasons_json:
                continue
            self.conn.execute(
                """
                INSERT INTO quarantine (
                    canonical_url, source, source_url,
                    raw_payload_json, reasons_json, quarantined_at
                )
                VALUES (?, ?, ?, ?, ?, ?)
                ON CONFLICT(canonical_url) DO UPDATE SET
                    source=excluded.source,
                    source_url=excluded.source_url,
                    raw_payload_json=excluded.raw_payload_json,
                    reasons_json=excluded.reasons_json,
                    quarantined_at=excluded.quarantined_at
                """,
                (
                    rec.canonical_url,
                    rec.source,
                    rec.source_url,
                    payload_json,
                    reasons_json,
                    rec.quarantined_at.isoformat(),
                ),
            )
        self.conn.commit()

    def record_parse_failures(self, failures: list[ParseFailure], run_id: str) -> None:
        now_iso = datetime.now(UTC).isoformat()
        for f in failures:
            self.conn.execute(
                """
                INSERT INTO parse_failures (
                    run_id, source, url, reason, selector_tried, snippet, recorded_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (run_id, f.source, f.url, f.reason, f.selector_tried, f.snippet, now_iso),
            )
        self.conn.commit()

    def record_run(self, metadata: dict[str, Any]) -> None:
        self.conn.execute(
            """
            INSERT INTO runs (
                run_id, started_at, finished_at, mode, sources_json,
                pages_fetched, pages_not_modified, parsed_count, parse_failure_count,
                valid_count, quarantine_count, dedup_cluster_count, errors_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(run_id) DO UPDATE SET
                finished_at=excluded.finished_at,
                pages_fetched=excluded.pages_fetched,
                pages_not_modified=excluded.pages_not_modified,
                parsed_count=excluded.parsed_count,
                parse_failure_count=excluded.parse_failure_count,
                valid_count=excluded.valid_count,
                quarantine_count=excluded.quarantine_count,
                dedup_cluster_count=excluded.dedup_cluster_count,
                errors_json=excluded.errors_json
            """,
            (
                metadata["run_id"],
                metadata["started_at"],
                metadata.get("finished_at"),
                metadata["mode"],
                json.dumps(metadata["sources"]),
                metadata.get("pages_fetched", 0),
                metadata.get("pages_not_modified", 0),
                metadata.get("parsed_count", 0),
                metadata.get("parse_failure_count", 0),
                metadata.get("valid_count", 0),
                metadata.get("quarantine_count", 0),
                metadata.get("dedup_cluster_count", 0),
                json.dumps(metadata.get("errors", [])),
            ),
        )
        self.conn.commit()

    def list_grants(
        self,
        *,
        source: str | None = None,
        region: str | None = None,
        currency: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if source:
            clauses.append("source = ?")
            params.append(source)
        if region:
            clauses.append("region = ?")
            params.append(region)
        if currency:
            clauses.append("currency = ?")
            params.append(currency)
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        sql = f"SELECT * FROM grants {where} ORDER BY canonical_url LIMIT ? OFFSET ?"
        params.extend([limit, offset])
        rows = self.conn.execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def list_quarantine(self) -> list[dict[str, Any]]:
        rows = self.conn.execute("SELECT * FROM quarantine ORDER BY canonical_url").fetchall()
        return [dict(r) for r in rows]

    def list_runs(self, limit: int = 20) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [dict(r) for r in rows]

    def list_history(self, canonical_url: str | None = None) -> list[dict[str, Any]]:
        if canonical_url:
            rows = self.conn.execute(
                "SELECT * FROM grant_history WHERE canonical_url = ? ORDER BY id",
                (canonical_url,),
            ).fetchall()
        else:
            rows = self.conn.execute("SELECT * FROM grant_history ORDER BY id").fetchall()
        return [dict(r) for r in rows]
