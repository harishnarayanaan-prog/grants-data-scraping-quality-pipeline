# GrantPipe Data Contract

## Canonical `NormalizedGrant` Schema
| Field | Type | Required | Description |
| --- | --- | --- | --- |
| `title` | `str` | Yes | Normalized grant title (<= 300 chars) |
| `funder` | `str` | Yes | Funding organisation name (<= 200 chars, no personal contacts) |
| `description` | `str` | No | Sanitized plain-text summary (<= 10,000 chars) |
| `amount_min` | `float \| None` | No | Minimum award amount (`>= 0`) |
| `amount_max` | `float \| None` | No | Maximum award amount (`> 0` and `>= amount_min`) |
| `currency` | `str \| None` | No | ISO 4217 code (`USD`, `EUR`, `GBP`, `CAD`, `AUD`, `NOK`, `SEK`, `DKK`, `CHF`) |
| `deadline` | `str` | Yes | ISO date `YYYY-MM-DD` or `"rolling"` |
| `posted_date` | `date \| None` | No | ISO date `YYYY-MM-DD` (`<= deadline` when both present) |
| `eligibility_tags` | `list[str]` | No | Normalized eligibility categories |
| `region` | `str` | No | Geographic region (default `"Global"`) |
| `categories` | `list[str]` | No | Topic categories |
| `source` | `str` | Yes | Source adapter identifier |
| `source_url` | `str` | Yes | Resolved absolute source URL |
| `canonical_url` | `str` | Yes | Canonicalized `https://` URL (tracking params & fragments stripped) |
| `fetched_at` | `datetime` | Yes | UTC timestamp of fetch |
| `content_hash` | `str` | Yes | SHA-256 hex digest of raw HTML bytes |

## SQLite Tables
- `raw_pages`: Cached page hashes, ETags, and `Last-Modified` headers for incremental runs.
- `grants`: Canonical deduplicated grants keyed by `canonical_url`.
- `dedup_clusters`: Cluster provenance (`member_urls_json`, `member_sources_json`, `merge_policy`).
- `grant_history`: Field-level change log (`old_value`, `new_value`, `changed_at`, `run_id`).
- `quarantine`: Invalid records with machine-readable `reasons_json`.
- `parse_failures`: Selector/layout failure records.
- `runs`: Per-run execution counts and timestamps.
