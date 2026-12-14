# GrantPipe (`grantpipe`)

Reproducible, polite, offline-first ETL pipeline that collects public grant/funding opportunity listings from synthetic fixture sites, normalizes them into a validated Pydantic schema, deduplicates with blocking and `rapidfuzz`, loads them into SQLite with full provenance and change history, and generates JSON/Markdown data-quality reports.

> **Offline & Synthetic Default**: By default, GrantPipe runs 100% offline against synthetic local HTML fixture sites (`civic-grants.fixture.local`, `euro-horizon.fixture.local`, `nordic-research.fixture.local`) via `httpx.MockTransport`. No real-world personal contact data is collected. Live scraping is disabled (`Not verified`).

## Quickstart

```powershell
# 1. Create and activate virtual environment
python -m venv .venv
.\.venv\Scripts\Activate.ps1

# 2. Install dependencies
pip install -e ".[dev]"

# 3. Run the offline ETL pipeline and generate reports
$env:PYTHONPATH = "src"
python -m grantpipe.cli run
python -m grantpipe.cli report
python -m grantpipe.cli dedup-eval
python -m grantpipe.cli export --format csv

# 4. Run FastAPI read-only API (SHOULD tier)
uvicorn grantpipe.api:app --reload
```

## Verification & Quality
- **Tests**: `pytest --cov=grantpipe --cov-report=term-missing` -> **59 passed**, **94% coverage** (mocked HTTP transport, fake clock/sleeper).
- **Lint**: `ruff check .` -> **0 errors**.
- **Synthetic Dedup Evaluation** (*synthetic labelled set; not real-world accuracy*): Held-out F1 = `1.0000` (95% CI `[1.0, 1.0]`), `0 / 30` hard-negative false merges at pre-registered dev threshold `90.0`.

## Documentation
- [Architecture](docs/architecture.md)
- [Data Contract](docs/data_contract.md)
- [Data Quality & Evaluation](docs/data_quality.md)
- [Scraping Ethics & Safety](docs/scraping_ethics.md)
- [Verification Matrix](docs/verification_matrix.md)
