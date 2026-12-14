# GrantPipe Data Quality & Evaluation

## Validation & Quarantine Rules
- **Error-level rules** (route to `quarantine` table with machine-readable JSON reasons):
  - `required_field`: `title`, `funder`, `canonical_url`, `deadline` must be non-empty.
  - `valid_https_url`: `canonical_url` must use `https://` with a valid host.
  - `deadline_not_before_posted`: ISO `deadline` must not precede `posted_date`.
  - `positive_amounts`: `amount_min >= 0` and `amount_max > 0` when present.
  - `amount_min_le_max`: `amount_min <= amount_max` when both are present.
  - `allowed_currency`: must be in `{USD, EUR, GBP, CAD, AUD, NOK, SEK, DKK, CHF}`.
  - `max_text_length`: `title <= 300`, `funder <= 200`, `description <= 10,000`.
- **Warning-level rules** (recorded in quality report):
  - `stale_record`: `deadline` earlier than reference date.
  - `enum_region`: unrecognized region string.

## Synthetic Evaluation Results
> **Important**: All evaluation numbers below are on a **synthetic labelled set; not real-world accuracy**.

### Deduplication Evaluation (`grantpipe dedup-eval`)
- **Pre-registered protocol**: Threshold grid `{70, 75, 80, 82, 85, 90}` evaluated on `dev` split (`n_clusters=24`), selecting `90.0` (highest tied F1). Evaluated once on held-out split (`90` records, `30` true duplicate pairs, `30` hard negatives with same title and different funder).
- **Held-out Precision**: `1.0000` (95% bootstrap CI `[1.0, 1.0]`)
- **Held-out Recall**: `1.0000` (95% bootstrap CI `[1.0, 1.0]`)
- **Held-out F1**: `1.0000` (95% bootstrap CI `[1.0, 1.0]`)
- **Hard-negative false merges**: `0 / 30`

### Fixture Parsing Accuracy
- **Overall field-level accuracy**: `1.0000` (`30 / 30` fields across `civic_grants`, `euro_horizon`, `nordic_research`).
