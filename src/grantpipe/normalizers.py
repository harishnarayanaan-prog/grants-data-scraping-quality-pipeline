"""Normalization functions for grant fields, dates, amounts, unicode, and URLs."""

from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

from grantpipe.models import NormalizedGrant, ParsedGrant

TRACKING_PARAMS = frozenset(
    {
        "utm_source",
        "utm_medium",
        "utm_campaign",
        "utm_term",
        "utm_content",
        "fbclid",
        "gclid",
        "mc_cid",
        "mc_eid",
        "ref",
    }
)

_CURRENCY_SYMBOLS = {
    "$": "USD",
    "€": "EUR",
    "£": "GBP",
}

_CURRENCY_CODES = ("USD", "EUR", "GBP", "CAD", "AUD", "NOK", "SEK", "DKK", "CHF")

_DATE_FORMATS = (
    "%Y-%m-%d",
    "%d/%m/%Y",
    "%Y/%m/%d",
    "%B %d, %Y",
    "%b %d, %Y",
    "%d %B %Y",
    "%d %b %Y",
    "%m/%d/%Y",
)

_AMOUNT_TOKEN_RE = re.compile(r"([€£$]?)\s*(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*([kKmM]?)\b")


def normalize_text(value: str | None) -> str:
    """Normalize unicode (NFKC) and collapse internal whitespace."""
    if not value:
        return ""
    norm = unicodedata.normalize("NFKC", value)
    return " ".join(norm.split())


def canonicalize_url(url: str) -> str:
    """Canonicalize URL: lowercase scheme/host, strip tracking params and fragments."""
    raw = normalize_text(url)
    if not raw:
        return ""
    parsed = urlparse(raw)
    scheme = parsed.scheme.lower()
    netloc = parsed.netloc.lower()
    if netloc.endswith(":80") and scheme == "http":
        netloc = netloc[:-3]
    elif netloc.endswith(":443") and scheme == "https":
        netloc = netloc[:-4]

    path = parsed.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")

    filtered_qs = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if k.lower() not in TRACKING_PARAMS and not k.lower().startswith("utm_")
    ]
    filtered_qs.sort(key=lambda pair: (pair[0], pair[1]))
    query = urlencode(filtered_qs)
    return urlunparse((scheme, netloc, path, "", query, ""))


def normalize_date(value: str | None) -> date | None:
    """Parse common date formats into a datetime.date, or None if unparseable."""
    text = normalize_text(value)
    if not text:
        return None
    # Handle ISO datetime strings like 2026-11-01T12:00:00Z
    if "T" in text and len(text) >= 10:
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).date()
        except ValueError:
            pass
    for fmt in _DATE_FORMATS:
        try:
            return datetime.strptime(text, fmt).date()
        except ValueError:
            continue
    return None


def normalize_deadline(value: str | None) -> str:
    """Normalize deadline to ISO YYYY-MM-DD or 'rolling' (empty if invalid)."""
    text = normalize_text(value)
    if not text:
        return ""
    lowered = text.lower()
    if lowered in {"rolling", "open", "ongoing", "continuous"}:
        return "rolling"
    parsed = normalize_date(text)
    return parsed.isoformat() if parsed is not None else ""


def _parse_number_token(num_str: str, suffix: str) -> float:
    cleaned = num_str.replace(",", "")
    val = float(cleaned)
    suf = suffix.lower()
    if suf == "k":
        val *= 1_000.0
    elif suf == "m":
        val *= 1_000_000.0
    return val


def normalize_amount(
    raw: str | None, currency_hint: str | None = None
) -> tuple[float | None, float | None, str | None]:
    """Parse amount strings like 'Up to $50,000', '10k-25k EUR', 'Varies'."""
    text = normalize_text(raw)
    if not text:
        return None, None, currency_hint.upper() if currency_hint else None

    lowered = text.lower()
    if any(word in lowered for word in ("varies", "tbd", "unspecified", "negotiable")):
        return None, None, None

    detected_currency: str | None = None
    for sym, code in _CURRENCY_SYMBOLS.items():
        if sym in text:
            detected_currency = code
            break
    if detected_currency is None:
        upper = text.upper()
        for code in _CURRENCY_CODES:
            if re.search(rf"\b{code}\b", upper):
                detected_currency = code
                break
    if detected_currency is None and currency_hint:
        detected_currency = currency_hint.upper()

    matches = _AMOUNT_TOKEN_RE.findall(text)
    if not matches:
        return None, None, detected_currency

    values = [_parse_number_token(num, suf) for _, num, suf in matches]
    if len(values) == 1:
        val = values[0]
        if "up to" in lowered or "max" in lowered or "under" in lowered:
            return None, val, detected_currency
        if "from" in lowered or "min" in lowered or "at least" in lowered:
            return val, None, detected_currency
        return val, val, detected_currency

    return values[0], values[1], detected_currency


def normalize_grant(parsed: ParsedGrant) -> NormalizedGrant:
    """Convert a ParsedGrant into a NormalizedGrant."""
    amount_min, amount_max, currency = normalize_amount(
        parsed.amount_raw, currency_hint=parsed.currency_hint
    )
    deadline = normalize_deadline(parsed.deadline_raw)
    posted_date = normalize_date(parsed.posted_date_raw)
    canonical = canonicalize_url(parsed.source_url)
    region = normalize_text(parsed.region) or "Global"

    return NormalizedGrant(
        title=normalize_text(parsed.title),
        funder=normalize_text(parsed.funder),
        description=normalize_text(parsed.description),
        amount_min=amount_min,
        amount_max=amount_max,
        currency=currency,
        deadline=deadline,
        posted_date=posted_date,
        eligibility_tags=[normalize_text(t) for t in parsed.eligibility_tags if normalize_text(t)],
        region=region,
        categories=[normalize_text(c) for c in parsed.categories if normalize_text(c)],
        source=parsed.source,
        source_url=parsed.source_url,
        canonical_url=canonical,
        fetched_at=parsed.fetched_at,
        content_hash=parsed.content_hash,
    )
