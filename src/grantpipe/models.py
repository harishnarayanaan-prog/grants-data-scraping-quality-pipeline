"""Core data models for GrantPipe pipeline stages."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class Severity(StrEnum):
    ERROR = "error"
    WARNING = "warning"


@dataclass
class RawPage:
    """Raw fetched HTML page with provenance and HTTP caching metadata."""

    source: str
    url: str
    status_code: int
    content_type: str
    html: str
    content_hash: str
    fetched_at: datetime
    etag: str | None = None
    last_modified: str | None = None
    not_modified: bool = False


@dataclass
class ParseFailure:
    """Structured record of a parse failure (never silently dropped)."""

    source: str
    url: str
    reason: str
    selector_tried: str | None = None
    snippet: str = ""


@dataclass
class ParsedGrant:
    """Intermediate un-normalized grant fields extracted from HTML."""

    source: str
    source_url: str
    fetched_at: datetime
    content_hash: str
    title: str | None = None
    funder: str | None = None
    description: str | None = None
    amount_raw: str | None = None
    currency_hint: str | None = None
    deadline_raw: str | None = None
    posted_date_raw: str | None = None
    eligibility_tags: list[str] = field(default_factory=list)
    region: str | None = None
    categories: list[str] = field(default_factory=list)


class NormalizedGrant(BaseModel):
    """Canonical normalized grant schema."""

    title: str
    funder: str
    description: str = ""
    amount_min: float | None = None
    amount_max: float | None = None
    currency: str | None = None
    deadline: str  # ISO date YYYY-MM-DD or "rolling"
    posted_date: date | None = None
    eligibility_tags: list[str] = Field(default_factory=list)
    region: str = "Global"
    categories: list[str] = Field(default_factory=list)
    source: str
    source_url: str
    canonical_url: str
    fetched_at: datetime
    content_hash: str


class ValidationIssue(BaseModel):
    """Single validation rule failure."""

    rule: str
    severity: Severity
    field: str
    message: str


class QuarantinedRecord(BaseModel):
    """Record routed to quarantine due to validation errors."""

    source: str
    source_url: str
    canonical_url: str
    raw_payload: dict[str, Any]
    reasons: list[ValidationIssue]
    quarantined_at: datetime


class DedupCluster(BaseModel):
    """Deduplication cluster keeping canonical record and all source provenance."""

    cluster_id: str
    canonical_url: str
    canonical_title: str
    canonical_funder: str
    member_urls: list[str]
    member_sources: list[str]
    member_count: int = 1
    merge_policy: str = "most_complete_record_wins"
