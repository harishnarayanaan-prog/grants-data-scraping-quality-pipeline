"""Declarative validation rules and quarantine routing for normalized grants."""

from __future__ import annotations

from datetime import UTC, date, datetime
from urllib.parse import urlparse

from grantpipe.models import (
    NormalizedGrant,
    QuarantinedRecord,
    Severity,
    ValidationIssue,
)

ALLOWED_CURRENCIES = frozenset({"USD", "EUR", "GBP", "CAD", "AUD", "NOK", "SEK", "DKK", "CHF"})
ALLOWED_REGIONS = frozenset(
    {"Global", "North America", "US", "EU", "Europe", "Nordics", "UK", "APAC"}
)

MAX_TITLE_LEN = 300
MAX_FUNDER_LEN = 200
MAX_DESC_LEN = 10_000


def validate_grant(
    grant: NormalizedGrant,
    *,
    reference_date: date | None = None,
    quarantine_stale: bool = False,
) -> list[ValidationIssue]:
    """Run all declarative validation rules on a NormalizedGrant."""
    issues: list[ValidationIssue] = []
    ref_date = reference_date or datetime.now(UTC).date()

    # 1. Required fields
    for field_name in ("title", "funder", "canonical_url", "deadline"):
        val = getattr(grant, field_name)
        if not val or not str(val).strip():
            issues.append(
                ValidationIssue(
                    rule="required_field",
                    severity=Severity.ERROR,
                    field=field_name,
                    message=f"Required field {field_name!r} is missing or empty.",
                )
            )

    # 2. Valid HTTPS URL
    if grant.canonical_url:
        parsed = urlparse(grant.canonical_url)
        if parsed.scheme != "https" or not parsed.netloc:
            issues.append(
                ValidationIssue(
                    rule="valid_https_url",
                    severity=Severity.ERROR,
                    field="canonical_url",
                    message=f"URL must be valid https: {grant.canonical_url!r}",
                )
            )

    # 3. Deadline format + posted_date ordering + staleness
    if grant.deadline and grant.deadline != "rolling":
        try:
            dl_date = date.fromisoformat(grant.deadline)
            if grant.posted_date and dl_date < grant.posted_date:
                issues.append(
                    ValidationIssue(
                        rule="deadline_not_before_posted",
                        severity=Severity.ERROR,
                        field="deadline",
                        message=f"Deadline {dl_date} precedes posted_date {grant.posted_date}.",
                    )
                )
            if dl_date < ref_date:
                issues.append(
                    ValidationIssue(
                        rule="stale_record",
                        severity=Severity.ERROR if quarantine_stale else Severity.WARNING,
                        field="deadline",
                        message=f"Deadline {dl_date} is in the past (ref={ref_date}).",
                    )
                )
        except ValueError:
            issues.append(
                ValidationIssue(
                    rule="valid_deadline_format",
                    severity=Severity.ERROR,
                    field="deadline",
                    message=f"Invalid deadline value: {grant.deadline!r}",
                )
            )

    # 4. Positive amounts
    if grant.amount_min is not None and grant.amount_min < 0:
        issues.append(
            ValidationIssue(
                rule="positive_amounts",
                severity=Severity.ERROR,
                field="amount_min",
                message=f"amount_min must be >= 0, got {grant.amount_min}.",
            )
        )
    if grant.amount_max is not None and grant.amount_max <= 0:
        issues.append(
            ValidationIssue(
                rule="positive_amounts",
                severity=Severity.ERROR,
                field="amount_max",
                message=f"amount_max must be > 0, got {grant.amount_max}.",
            )
        )

    # 5. amount_min <= amount_max
    if (
        grant.amount_min is not None
        and grant.amount_max is not None
        and grant.amount_min > grant.amount_max
    ):
        issues.append(
            ValidationIssue(
                rule="amount_min_le_max",
                severity=Severity.ERROR,
                field="amount_min",
                message=f"amount_min ({grant.amount_min}) exceeds amount_max ({grant.amount_max}).",
            )
        )

    # 6. Allowed currency codes
    if grant.currency is not None and grant.currency not in ALLOWED_CURRENCIES:
        issues.append(
            ValidationIssue(
                rule="allowed_currency",
                severity=Severity.ERROR,
                field="currency",
                message=f"Unsupported currency code: {grant.currency!r}",
            )
        )

    # 7. Max text lengths
    if len(grant.title) > MAX_TITLE_LEN:
        issues.append(
            ValidationIssue(
                rule="max_text_length",
                severity=Severity.ERROR,
                field="title",
                message=f"title exceeds {MAX_TITLE_LEN} chars.",
            )
        )
    if len(grant.funder) > MAX_FUNDER_LEN:
        issues.append(
            ValidationIssue(
                rule="max_text_length",
                severity=Severity.ERROR,
                field="funder",
                message=f"funder exceeds {MAX_FUNDER_LEN} chars.",
            )
        )
    if len(grant.description) > MAX_DESC_LEN:
        issues.append(
            ValidationIssue(
                rule="max_text_length",
                severity=Severity.ERROR,
                field="description",
                message=f"description exceeds {MAX_DESC_LEN} chars.",
            )
        )

    # 8. Enum values (region)
    if grant.region and grant.region not in ALLOWED_REGIONS:
        issues.append(
            ValidationIssue(
                rule="enum_region",
                severity=Severity.WARNING,
                field="region",
                message=(
                    f"Unrecognized region {grant.region!r}; "
                    f"expected one of {sorted(ALLOWED_REGIONS)}."
                ),
            )
        )

    return issues


def partition_valid_and_quarantine(
    grants: list[NormalizedGrant],
    *,
    reference_date: date | None = None,
    quarantine_stale: bool = False,
) -> tuple[list[NormalizedGrant], list[QuarantinedRecord], list[ValidationIssue]]:
    """Split normalized grants into valid records and quarantined records."""
    valid: list[NormalizedGrant] = []
    quarantined: list[QuarantinedRecord] = []
    all_warnings: list[ValidationIssue] = []
    now = datetime.now(UTC)

    for grant in grants:
        issues = validate_grant(
            grant, reference_date=reference_date, quarantine_stale=quarantine_stale
        )
        errors = [i for i in issues if i.severity == Severity.ERROR]
        warnings = [i for i in issues if i.severity == Severity.WARNING]
        all_warnings.extend(warnings)
        if errors:
            quarantined.append(
                QuarantinedRecord(
                    source=grant.source,
                    source_url=grant.source_url,
                    canonical_url=grant.canonical_url,
                    raw_payload=grant.model_dump(mode="json"),
                    reasons=errors,
                    quarantined_at=now,
                )
            )
        else:
            valid.append(grant)

    return valid, quarantined, all_warnings
