# Verification Matrix

| Feature / Requirement | Status | Evidence |
| --- | --- | --- |
| Offline synthetic fixture sites (3 distinct layouts) | Mock-verified | `tests/test_parsers_and_normalizers.py` |
| Polite fetcher (`robots.txt`, crawl-delay, backoff, ETag, size/type/SSRF guards) | Unit-test verified | `tests/test_fetcher_safety.py` |
| Per-source HTML parsers + layout-change failure reporting | Unit-test verified | `tests/test_parsers_and_normalizers.py` |
| Normalizers (dates, amounts, unicode, canonical URL) | Unit-test verified | `tests/test_parsers_and_normalizers.py` |
| Declarative validation + quarantine routing | Unit-test verified | `tests/test_validation_dedup_storage.py` |
| Blocked fuzzy dedup v1 & v2 (alias, numeric guard, date-aware, review queue) | Unit-test verified | `tests/test_validation_dedup_storage.py`, `tests/test_dedup_v2.py` |
| Harder Dedup v2 Benchmark & Cluster F1 Bootstrap CI (synthetic) | Unit-test verified | `tests/test_hard_eval.py`, `docs/data_quality.md` |
| SQLite idempotent upserts + `grant_history` + incremental 304 | Integration-test verified | `tests/test_validation_dedup_storage.py` |
| Data-quality report (JSON & Markdown) | Integration-test verified | `tests/test_cli_api_eval.py` |
| Typer CLI (`run`, `report`, `quarantine`, `dedup-eval`, `export`) | Integration-test verified | `tests/test_cli_api_eval.py` |
| FastAPI read-only API + Vite-only CORS | Integration-test verified | `tests/test_cli_api_eval.py` |
| Lint (`ruff check .`) | Lint verified | `ruff check .` (0 errors) |
| Live internet scraping / scheduled runs / Docker / Dashboard | Not verified | Pending (COULD tier; disabled by default) |
