# GrantPipe (`grantpipe`)

Reproducible, polite, offline-first ETL pipeline that collects public grant/funding opportunity listings from synthetic fixture sites, normalizes them into a validated Pydantic schema, deduplicates with blocking and `rapidfuzz`, loads them into SQLite with full provenance and change history, and generates JSON/Markdown data-quality reports.

> **Offline & Fixture-Based Notice**: GrantPipe is **100% fixture-based**. **No live scraping was performed or verified**, and **all accuracy, precision, recall, and scaling numbers are on synthetic data**. By default it runs against synthetic local HTML fixture sites via `httpx.MockTransport`.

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
- **Synthetic Dedup Evaluation (Easy Baseline, *synthetic*)**: Held-out F1 = `1.0000` on the original easy set.
- **Harder Dedup v3 (`grantpipe.hard_eval`, *synthetic*, locked TEST v3 `seed=4040`)**: At cost-optimal DEV threshold `0.92` (`5*FP + FN`), v3 cuts expected cost from `617` (v1) and `248` (v2) to **`169`**, raises F1 to **`0.8093`** `[0.7539, 0.8547]` with `0/60` hard-negative false merges, achieves **`1.0000` (`8/8`)** recall on **unseen** funder aliases (`0/8` for v1/v2), and scales `20k` records in **`7.49 s`** (`995,751` candidate pairs) and `50k` in `22.21 s`. All numbers are synthetic; no live scraping was performed or verified.
- **Trickier Fixture Parsing (*synthetic*, 3 pages / 24 fields)**: `18 / 24` (`0.7500`, Wilson 95% CI `[0.5510, 0.8800]`), `1` missing-link failure. See [Data Quality & Evaluation](docs/data_quality.md).

## Documentation
- [Architecture](docs/architecture.md)
- [Data Contract](docs/data_contract.md)
- [Data Quality & Evaluation](docs/data_quality.md)
- [Scraping Ethics & Safety](docs/scraping_ethics.md)
- [Verification Matrix](docs/verification_matrix.md)
