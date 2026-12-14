# GrantPipe Architecture

## Pipeline Flow

```mermaid
flowchart LR
    A["Synthetic Fixture Sites<br/>(httpx.MockTransport)"] --> B["PoliteFetcher<br/>(robots.txt, rate limit, ETag, SSRF guard)"]
    B --> C["SourceAdapters<br/>(Civic, Euro, Nordic parsers)"]
    C -->|ParseFailure| Q1["parse_failures table"]
    C --> D["Normalizers<br/>(dates, amounts, unicode, canonical URL)"]
    D --> E["Declarative Validator"]
    E -->|Errors| Q2["quarantine table"]
    E -->|Valid| F["Blocked Fuzzy Dedup<br/>(rapidfuzz + union-find)"]
    F --> G["SQLite Storage<br/>(grants, dedup_clusters, grant_history, runs)"]
    G --> H["Quality Report<br/>(JSON + Markdown)"]
    G --> I["CLI (typer) & Read-Only API (FastAPI)"]
```

## Module Responsibilities
- `src/grantpipe/fixtures.py`: Synthetic HTML fixture sites and `httpx.MockTransport` registry.
- `src/grantpipe/fetcher.py`: Safety-hardened HTTP fetcher (`PoliteFetcher`).
- `src/grantpipe/parsers.py`: `SourceAdapter` interface and per-source HTML parsers with selector fallbacks and explicit failure recording.
- `src/grantpipe/normalizers.py`: Date, deadline, amount, unicode/whitespace, and URL canonicalization.
- `src/grantpipe/validation.py`: Declarative validation rules and quarantine routing.
- `src/grantpipe/dedup.py`: Exact + blocked fuzzy deduplication with `most_complete_record_wins` merge policy and full provenance.
- `src/grantpipe/storage.py`: Idempotent SQLite persistence, change history, quarantine, and run metadata.
- `src/grantpipe/report.py`: Data-quality metrics computation and JSON/Markdown rendering.
- `src/grantpipe/evaluation.py`: Pre-registered synthetic dedup evaluation (with 95% bootstrap CIs) and fixture parsing accuracy.
- `src/grantpipe/cli.py`: Typer CLI (`run`, `report`, `quarantine`, `dedup-eval`, `export`).
- `src/grantpipe/api.py`: FastAPI read-only endpoints (`/api/health`, `/api/grants`, `/api/quality`, `/api/runs`).
