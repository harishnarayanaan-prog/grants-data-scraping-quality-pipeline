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

## Pre-Registered Harder Dedup Evaluation Protocol (`grantpipe.hard_eval`)

> **Pre-Registration Notice**: This protocol is written before running the locked `TEST` evaluation. All records and fixtures are **100% synthetic**; no live scraping was performed or verified.

- **Generator (`src/grantpipe/hard_eval.py`)**: Independently generates duplicate clusters and hard-negative pairs using 7 duplicate noise operators (`word_dropout`, `word_swap`, `abbrev_expand`, `ocr_confusion`, `funder_alias`, `currency_date_fmt`, `date_shift_1d`) and 3 hard-negative types (`same_funder_diff_programme`, `same_title_diff_year`, `templated_year_title`).
- **DEV / TEST Split**:
  - `DEV` (`seed=101`, `40` duplicate clusters + `30` hard-negative pairs): used to sweep `fuzzy_threshold` in `{65, 70, 75, 80, 82, 85, 90}` and inspect blocking keys.
  - `TEST` (`seed=2026`, `60` duplicate clusters + `40` hard-negative pairs): serialized deterministically; **SHA-256 recorded** before evaluating **once** at the DEV-selected threshold.
- **Metrics**:
  - Pairwise **Precision** and **Recall** with **Wilson 95% CIs**, and **F1** with **bootstrap 95% CI** (1000 resamples).
  - Precision-Recall table across `{65, 70, 75, 80, 82, 85, 90}`.
  - Per-noise-operator recall, hard-negative false-merge rate, and **blocking recall** (fraction of true duplicate pairs sharing at least one `_blocking_keys` key).
  - **Scaling Benchmark**: `1,000`, `5,000`, `20,000` synthetic records reporting wall-clock runtime (s) and candidate pair comparisons vs all-pairs $N(N-1)/2$.
- **Trickier Fixture Parsing**: 3 additional synthetic fixture pages (`nested_table`, `jsonld`, `mixed_missing_labels`) evaluated honestly for field-level parsing accuracy, including missing-label and malformed-field failures.

### Harder Dedup Evaluation Results (Locked TEST `seed=2026`, Evaluated Once)

- **DEV SHA-256** (`seed=101`, `140` records, `40` true pairs, `30` hard negatives): `e96f9ba223b8efd48cfb7a4eabfa0d8681ae9af4766f33c2bd7343f55dbd3c45`
- **Locked TEST SHA-256** (`seed=2026`, `200` records, `60` true pairs, `40` hard negatives): `9b22fa6b90b5a778e3536af63546022cde2c67bb67ff8b7630dd481be97c7e29`
- **DEV-Selected Threshold**: `90.0`
- **Blocking Recall**: `52 / 60` (`0.8667`, `94` candidate comparisons vs `19,900` all-pairs, `99.53%` reduction). `date_shift_1d` pairs are lost in blocking because `_blocking_keys` appends `|d:<deadline>`.
- **Locked TEST Metrics at `90.0`**:
  - **Precision**: `0.6232` (`43/69`, Wilson 95% CI `[0.5052, 0.7282]`)
  - **Recall**: `0.7167` (`43/60`, Wilson 95% CI `[0.5923, 0.8149]`)
  - **F1**: `0.6667` (Bootstrap 95% CI `[0.5943, 0.5997]`)
  - **Hard-negative false-merge rate**: `26 / 40` (`0.6500` — templated year-variant titles with shared funder/deadline cause false merges)

#### Precision-Recall Table Across Thresholds (Locked TEST)

| Threshold | Precision (Wilson 95% CI) | Recall (Wilson 95% CI) | F1 | Hard-Neg False Merges |
|---:|---:|---:|---:|---:|
| `65.0` | `0.5294` `[0.4243, 0.6319]` | `0.7500` `[0.6277, 0.8422]` | `0.6207` | `40 / 40` (`100.0%`) |
| `70.0` | `0.5294` `[0.4243, 0.6319]` | `0.7500` `[0.6277, 0.8422]` | `0.6207` | `40 / 40` (`100.0%`) |
| `75.0` | `0.5769` `[0.4662, 0.6804]` | `0.7500` `[0.6277, 0.8422]` | `0.6522` | `33 / 40` (`82.5%`) |
| `80.0` | `0.6338` `[0.5176, 0.7363]` | `0.7500` `[0.6277, 0.8422]` | `0.6870` | `26 / 40` (`65.0%`) |
| `82.0` | `0.6338` `[0.5176, 0.7363]` | `0.7500` `[0.6277, 0.8422]` | `0.6870` | `26 / 40` (`65.0%`) |
| `85.0` | `0.6338` `[0.5176, 0.7363]` | `0.7500` `[0.6277, 0.8422]` | `0.6870` | `26 / 40` (`65.0%`) |
| `90.0` (DEV-selected) | `0.6232` `[0.5052, 0.7282]` | `0.7167` `[0.5923, 0.8149]` | `0.6667` | `26 / 40` (`65.0%`) |

#### Per-Noise-Operator Recall (Locked TEST at `90.0`)

| Noise Operator | Hits / Total | Recall | Notes |
|---|---:|---:|---|
| `abbrev_expand` | `9 / 9` | `1.0000` | Token-set ratio handles abbreviations |
| `currency_date_fmt` | `8 / 8` | `1.0000` | Normalized ISO dates match |
| `word_swap` | `9 / 9` | `1.0000` | Token-sort ratio is order-invariant |
| `ocr_confusion` | `8 / 9` | `0.8889` | Minor character substitutions tolerated |
| `word_dropout` | `8 / 9` | `0.8889` | 1 pair fell below `90.0` |
| `funder_alias` | `1 / 8` | `0.1250` | Acronym vs full name fails `funder_score >= 70` |
| `date_shift_1d` | `0 / 8` | `0.0000` | Blocking and exact deadline check reject 1-day shift |

#### Scaling Benchmark (`deduplicate_grants`)

| Records ($N$) | Candidate Comparisons | All-Pairs $N(N-1)/2$ | Runtime (s) |
|---:|---:|---:|---:|
| `1,000` | `593` | `499,500` | `0.0200` |
| `5,000` | `2,924` | `12,497,500` | `0.1053` |
| `20,000` | `11,743` | `199,990,000` | `0.4913` |

### Trickier Fixture Parsing Accuracy (3 Pages, 6 Records, 24 Fields)

- **Overall Field-Level Accuracy**: **`18 / 24 = 0.7500`** (Wilson 95% CI `[0.5510, 0.8800]`)
- **Per-Field**: `title = 5/6 (0.8333)`, `funder = 3/6 (0.5000)`, `amount = 5/6 (0.8333)`, `deadline = 5/6 (0.8333)`.
- **Observed Failures**: `1` card-level parse failure (`tricky-missing.fixture.local/list: card missing <a> link`), plus missed `funder` on unlabeled `<td>` and bare `<span>` elements.
