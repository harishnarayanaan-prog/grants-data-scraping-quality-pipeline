"""Tests for quality report, CLI commands, FastAPI read-only API, and evaluations."""

from __future__ import annotations

import json
from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient
from typer.testing import CliRunner

from grantpipe.api import create_app
from grantpipe.cli import app as cli_app
from grantpipe.evaluation import evaluate_dedup, evaluate_parsing
from grantpipe.pipeline import run_pipeline
from grantpipe.report import write_quality_reports
from grantpipe.storage import GrantStorage


def test_quality_report_matches_fixtures(tmp_path: Path) -> None:
    db_path = tmp_path / "grants.db"
    out_dir = tmp_path / "reports"
    with GrantStorage(db_path) as storage:
        run_pipeline(storage, reference_date=date(2026, 12, 14))
        json_path, md_path, report = write_quality_reports(
            storage, out_dir, reference_date=date(2026, 12, 14)
        )

    assert json_path.exists()
    assert md_path.exists()
    s = report["summary"]
    # 8 parsed across 3 sites: 1 quarantined, 7 valid -> 1 exact duplicate -> 6 canonical grants
    assert s["total_valid_grants"] == 6
    assert s["total_quarantined"] == 1
    assert s["duplicates_collapsed"] == 1
    assert s["stale_grants"] == 1
    assert report["quarantine_reasons"] == {"amount_min_le_max": 1}


def test_cli_end_to_end(tmp_path: Path) -> None:
    runner = CliRunner()
    db_path = tmp_path / "cli.db"
    rep_dir = tmp_path / "reports"
    csv_path = tmp_path / "out.csv"
    json_path = tmp_path / "out.json"

    res_run = runner.invoke(cli_app, ["run", "--db", str(db_path)])
    assert res_run.exit_code == 0, res_run.output

    res_rep = runner.invoke(cli_app, ["report", "--db", str(db_path), "--out-dir", str(rep_dir)])
    assert res_rep.exit_code == 0, res_rep.output

    res_quar = runner.invoke(cli_app, ["quarantine", "--db", str(db_path)])
    assert res_quar.exit_code == 0
    assert "amount_min_le_max" in res_quar.output

    res_csv = runner.invoke(
        cli_app, ["export", "--format", "csv", "--db", str(db_path), "--out", str(csv_path)]
    )
    assert res_csv.exit_code == 0
    assert csv_path.exists()

    res_json = runner.invoke(
        cli_app, ["export", "--format", "json", "--db", str(db_path), "--out", str(json_path)]
    )
    assert res_json.exit_code == 0
    assert len(json.loads(json_path.read_text(encoding="utf-8"))) == 6


def test_fastapi_read_only_endpoints_and_cors(tmp_path: Path) -> None:
    db_path = tmp_path / "api.db"
    with GrantStorage(db_path) as storage:
        run_pipeline(storage, reference_date=date(2026, 12, 14))

    client = TestClient(create_app(db_path=db_path))
    assert client.get("/api/health").json() == {"status": "ok", "mode": "offline-fixtures"}

    grants_resp = client.get("/api/grants?currency=EUR&limit=10&offset=0")
    assert grants_resp.status_code == 200
    assert grants_resp.json()["count"] >= 1

    qual_resp = client.get("/api/quality")
    assert qual_resp.status_code == 200
    assert qual_resp.json()["summary"]["total_valid_grants"] == 6

    runs_resp = client.get("/api/runs")
    assert runs_resp.status_code == 200
    assert runs_resp.json()["count"] == 1

    # CORS allows local Vite origin only
    cors_ok = client.get("/api/health", headers={"Origin": "http://localhost:5173"})
    assert cors_ok.headers.get("access-control-allow-origin") == "http://localhost:5173"
    cors_no = client.get("/api/health", headers={"Origin": "https://evil.example.com"})
    assert cors_no.headers.get("access-control-allow-origin") is None


def test_evaluation_dedup_and_parsing() -> None:
    dedup_res = evaluate_dedup()
    assert dedup_res["label"] == "synthetic labelled set; not real-world accuracy"
    held = dedup_res["held_out"]
    assert held["f1"] >= 0.80
    assert held["hard_negatives_false_merges"] == 0
    assert len(held["f1_ci95"]) == 2

    parse_res = evaluate_parsing()
    assert parse_res["overall_field_accuracy"] == 1.0
