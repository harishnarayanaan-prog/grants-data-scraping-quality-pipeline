"""Typer CLI for GrantPipe."""

from __future__ import annotations

import json
from pathlib import Path

import pandas as pd
import typer

from grantpipe.evaluation import evaluate_dedup, evaluate_parsing
from grantpipe.pipeline import run_pipeline
from grantpipe.report import write_quality_reports
from grantpipe.storage import GrantStorage

app = typer.Typer(help="GrantPipe: offline-first grant scraping & data quality pipeline.")

DEFAULT_DB = Path("data/grants.db")
DEFAULT_REPORTS = Path("reports")


@app.command()
def run(
    source: list[str] | None = typer.Option(None, "--source", help="Source name(s) to run."),
    incremental: bool = typer.Option(
        False, "--incremental/--full", help="Use conditional ETag requests."
    ),
    db: Path = typer.Option(DEFAULT_DB, "--db", help="Path to SQLite database."),
) -> None:
    """Run the ETL pipeline on offline synthetic fixture sites."""
    with GrantStorage(db) as storage:
        summary = run_pipeline(storage, sources=source or None, incremental=incremental)
    typer.echo(json.dumps(summary, indent=2))


@app.command()
def report(
    db: Path = typer.Option(DEFAULT_DB, "--db", help="Path to SQLite database."),
    out_dir: Path = typer.Option(DEFAULT_REPORTS, "--out-dir", help="Report output directory."),
) -> None:
    """Generate JSON and Markdown data-quality reports."""
    with GrantStorage(db) as storage:
        json_path, md_path, payload = write_quality_reports(storage, out_dir)
    typer.echo(f"Wrote {json_path} and {md_path}")
    typer.echo(json.dumps(payload["summary"], indent=2))


@app.command()
def quarantine(
    db: Path = typer.Option(DEFAULT_DB, "--db", help="Path to SQLite database."),
) -> None:
    """List quarantined records and reasons."""
    with GrantStorage(db) as storage:
        rows = storage.list_quarantine()
    typer.echo(json.dumps(rows, indent=2))


@app.command("dedup-eval")
def dedup_eval() -> None:
    """Run pre-registered synthetic deduplication and parsing evaluations."""
    result = {
        "dedup": evaluate_dedup(),
        "parsing": evaluate_parsing(),
    }
    typer.echo(json.dumps(result, indent=2))


@app.command()
def export(
    format: str = typer.Option("json", "--format", help="Export format: csv or json."),
    db: Path = typer.Option(DEFAULT_DB, "--db", help="Path to SQLite database."),
    out: Path | None = typer.Option(None, "--out", help="Output file path."),
) -> None:
    """Export canonical grants to CSV or JSON."""
    fmt = format.lower()
    if fmt not in {"csv", "json"}:
        raise typer.BadParameter("format must be 'csv' or 'json'")
    with GrantStorage(db) as storage:
        rows = storage.list_grants(limit=100_000)
    df = pd.DataFrame(rows)
    if out is None:
        out = Path(f"reports/grants_export.{fmt}")
    out.parent.mkdir(parents=True, exist_ok=True)
    if fmt == "csv":
        df.to_csv(out, index=False)
    else:
        out.write_text(json.dumps(rows, indent=2), encoding="utf-8")
    typer.echo(f"Exported {len(rows)} grants to {out}")


if __name__ == "__main__":
    app()
