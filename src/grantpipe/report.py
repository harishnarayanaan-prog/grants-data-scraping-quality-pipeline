"""Data-quality report generation (JSON and Markdown) from SQLite storage."""

from __future__ import annotations

import json
from collections import Counter
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

from grantpipe.storage import GrantStorage


def build_quality_report(
    storage: GrantStorage, *, reference_date: date | None = None
) -> dict[str, Any]:
    """Compute data-quality metrics directly from SQLite tables."""
    ref_date = reference_date or datetime.now(UTC).date()
    grants = storage.conn.execute("SELECT * FROM grants").fetchall()
    quarantine = storage.conn.execute("SELECT * FROM quarantine").fetchall()
    clusters = storage.conn.execute("SELECT * FROM dedup_clusters").fetchall()
    parse_failures = storage.conn.execute("SELECT * FROM parse_failures").fetchall()

    total_valid = len(grants)
    total_quarantined = len(quarantine)
    total_evaluated = total_valid + total_quarantined

    # Completeness per field on valid grants
    fields = (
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
    completeness: dict[str, float] = {}
    for f in fields:
        if total_valid == 0:
            completeness[f] = 0.0
        else:
            non_empty = sum(1 for row in grants if row[f] is not None and str(row[f]).strip() != "")
            completeness[f] = round(non_empty / total_valid, 4)

    # Timeliness / staleness
    stale_count = 0
    rolling_count = 0
    for row in grants:
        dl = row["deadline"]
        if dl == "rolling":
            rolling_count += 1
        else:
            try:
                if date.fromisoformat(dl) < ref_date:
                    stale_count += 1
            except ValueError:
                pass

    # Uniqueness / duplicate rate across clusters
    total_cluster_members = sum(int(c["member_count"]) for c in clusters)
    duplicates_collapsed = max(0, total_cluster_members - len(clusters))
    duplicate_rate = (
        round(duplicates_collapsed / total_cluster_members, 4) if total_cluster_members > 0 else 0.0
    )

    # Per-source breakdown
    per_source: dict[str, dict[str, int]] = {}
    for row in grants:
        src = row["source"]
        per_source.setdefault(src, {"valid": 0, "quarantined": 0})
        per_source[src]["valid"] += 1
    for row in quarantine:
        src = row["source"]
        per_source.setdefault(src, {"valid": 0, "quarantined": 0})
        per_source[src]["quarantined"] += 1

    # Quarantine reasons
    reason_counts: Counter[str] = Counter()
    for row in quarantine:
        for r in json.loads(row["reasons_json"]):
            reason_counts[r.get("rule", "unknown")] += 1

    validity_rate = round(total_valid / total_evaluated, 4) if total_evaluated > 0 else 0.0
    staleness_rate = round(stale_count / total_valid, 4) if total_valid > 0 else 0.0

    return {
        "generated_at": datetime.now(UTC).isoformat(),
        "reference_date": ref_date.isoformat(),
        "summary": {
            "total_valid_grants": total_valid,
            "total_quarantined": total_quarantined,
            "total_evaluated": total_evaluated,
            "validity_rate": validity_rate,
            "dedup_clusters": len(clusters),
            "total_cluster_members": total_cluster_members,
            "duplicates_collapsed": duplicates_collapsed,
            "duplicate_rate": duplicate_rate,
            "stale_grants": stale_count,
            "rolling_grants": rolling_count,
            "staleness_rate": staleness_rate,
            "parse_failures_recorded": len(parse_failures),
        },
        "completeness": completeness,
        "per_source": per_source,
        "quarantine_reasons": dict(reason_counts),
    }


def render_quality_markdown(report: dict[str, Any]) -> str:
    """Render a quality report dict as Markdown."""
    s = report["summary"]
    lines = [
        "# GrantPipe Data Quality Report",
        "",
        f"- Generated at: `{report['generated_at']}`",
        f"- Reference date: `{report['reference_date']}`",
        "",
        "## Summary",
        f"- Valid grants: **{s['total_valid_grants']}**",
        f"- Quarantined records: **{s['total_quarantined']}**",
        f"- Validity rate: **{s['validity_rate']:.2%}**",
        f"- Dedup clusters: **{s['dedup_clusters']}** "
        f"(collapsed {s['duplicates_collapsed']} duplicates; "
        f"duplicate rate {s['duplicate_rate']:.2%})",
        f"- Stale grants: **{s['stale_grants']}** (staleness rate {s['staleness_rate']:.2%})",
        f"- Parse failures recorded: **{s['parse_failures_recorded']}**",
        "",
        "## Field Completeness (Valid Grants)",
        "| Field | Completeness |",
        "| --- | ---: |",
    ]
    for field_name, ratio in report["completeness"].items():
        lines.append(f"| `{field_name}` | {ratio:.2%} |")

    lines.extend(
        ["", "## Per-Source Breakdown", "| Source | Valid | Quarantined |", "| --- | ---: | ---: |"]
    )
    for src, counts in sorted(report["per_source"].items()):
        lines.append(f"| `{src}` | {counts['valid']} | {counts['quarantined']} |")

    lines.extend(["", "## Quarantine Reasons", "| Rule | Count |", "| --- | ---: |"])
    if report["quarantine_reasons"]:
        for rule, cnt in sorted(report["quarantine_reasons"].items()):
            lines.append(f"| `{rule}` | {cnt} |")
    else:
        lines.append("| (none) | 0 |")
    lines.append("")
    return "\n".join(lines)


def write_quality_reports(
    storage: GrantStorage,
    out_dir: str | Path,
    *,
    reference_date: date | None = None,
) -> tuple[Path, Path, dict[str, Any]]:
    """Write quality_report.json and quality_report.md into out_dir."""
    out_path = Path(out_dir)
    out_path.mkdir(parents=True, exist_ok=True)
    report = build_quality_report(storage, reference_date=reference_date)
    json_path = out_path / "quality_report.json"
    md_path = out_path / "quality_report.md"
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    md_path.write_text(render_quality_markdown(report), encoding="utf-8")
    return json_path, md_path, report
