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

## Pre-Registered Dedup v2 Evaluation Protocol (`grantpipe.hard_eval` v2)

> **Pre-Registration Notice**: Written before running `TEST v2`. All records are **100% synthetic**; no live scraping was performed.

- **DEV Set**: Previously seen sets (`seed=101` and `seed=2026`) used exclusively to design normalization rules, date tolerance `N=2` days, multi-feature weights, merge threshold, and `needs_review` band.
- **Locked TEST v2 Set**: New `seed=3030` (`80` duplicate clusters + `50` hard-negative pairs) generated with `generate_hard_dedup_dataset_v2`, adding unseen noise operators:
  - hyphenation and punctuation variants
  - unicode normalization variants (NFKC / accents / en-dash)
  - two-digit years (`'26` vs `2026`)
  - `&` vs `and`
  - reordered funder names
- **Frozen Evaluation**: Record `TEST v2` SHA-256 before evaluating **once** for both `dedup v1` and `dedup v2`.
- **Metrics**: Pairwise Precision & Recall (Wilson 95% CI), F1 (cluster-level bootstrap 95% CI containing point estimate), hard-negative false-merge rate, per-noise-operator recall, blocking recall & candidate pairs vs all-pairs, `needs_review` queue size, precision-recall threshold table, and scaling benchmark (`1k`, `5k`, `20k` records).

### Dedup v1 vs v2 Results on Locked TEST v2 (`seed=3030`, Synthetic, Evaluated Once)

- **Locked TEST v2 SHA-256** (`260` records, `80` true pairs, `50` hard negatives): `f6bc1e47af0549105bb692dc856d3693a6dec335feeffdddd866543048438212`
- **DEV-Selected v2 Threshold**: `0.82` (mean F1 `1.0000` on DEV `seed=101` & `seed=2026` with `0` hard-negative false merges)

| Metric | Dedup v1 (`t=90.0`) | Dedup v2 (`t=0.82`) |
|---|---|---|
| **Blocking Recall** | `73 / 80` (`0.9125`, `595` cands / `33,670` all-pairs) | **`80 / 80` (`1.0000`**, `629` cands / `33,670` all-pairs) |
| **Precision (Wilson 95% CI)** | `0.4552` `[0.3763, 0.5363]` (`66/145`) | `0.4762` `[0.4020, 0.5514]` (`80/168`) |
| **Recall (Wilson 95% CI)** | `0.8250` `[0.7274, 0.8928]` (`66/80`) | **`1.0000`** `[0.9542, 1.0000]` (`80/80`) |
| **F1 (Cluster Bootstrap 95% CI)** | `0.5867` `[0.5000, 0.6638]` | **`0.6452`** `[0.5612, 0.7243]` |
| **Hard-Neg False-Merge Rate** | `33 / 50` (`66.0%`) | **`4 / 50` (`8.0%`)** |
| **Review Queue Size** | `0` (no review band) | `139` borderline pairs |

#### Per-Noise-Operator Recall on TEST v2 (Synthetic)

| Noise Operator | v1 Recall | v2 Recall |
|---|---:|---:|
| `abbrev_expand` | `1.0000` (`7/7`) | `1.0000` (`7/7`) |
| `amp_vs_and` | `1.0000` (`6/6`) | `1.0000` (`6/6`) |
| `currency_date_fmt` | `1.0000` (`7/7`) | `1.0000` (`7/7`) |
| `date_shift_1d` | `0.0000` (`0/7`) | **`1.0000` (`7/7`)** |
| `funder_alias` | `0.0000` (`0/7`) | **`1.0000` (`7/7`)** |
| `funder_reorder` | `1.0000` (`6/6`) | `1.0000` (`6/6`) |
| `hyphen_punct` | `1.0000` (`7/7`) | `1.0000` (`7/7`) |
| `ocr_confusion` | `1.0000` (`7/7`) | `1.0000` (`7/7`) |
| `two_digit_year` | `1.0000` (`6/6`) | `1.0000` (`6/6`) |
| `unicode_norm` | `1.0000` (`6/6`) | `1.0000` (`6/6`) |
| `word_dropout` | `1.0000` (`7/7`) | `1.0000` (`7/7`) |
| `word_swap` | `1.0000` (`7/7`) | `1.0000` (`7/7`) |

#### Precision-Recall Table Across Thresholds on TEST v2 (Dedup v2, Synthetic)

| Threshold | Precision (Wilson 95% CI) | Recall (Wilson 95% CI) | F1 | Hard-Neg False Merges | Review Queue |
|---:|---:|---:|---:|---:|---:|
| `0.72` | `0.1751` `[0.1430, 0.2126]` | `1.0000` `[0.9542, 1.0000]` | `0.2980` | `20 / 50` | `12` |
| `0.75` | `0.2094` `[0.1716, 0.2530]` | `1.0000` `[0.9542, 1.0000]` | `0.3463` | `13 / 50` | `34` |
| `0.78` | `0.2899` `[0.2395, 0.3460]` | `1.0000` `[0.9542, 1.0000]` | `0.4494` | `5 / 50` | `89` |
| `0.80` | `0.4061` `[0.3399, 0.4758]` | `1.0000` `[0.9542, 1.0000]` | `0.5776` | `4 / 50` | `114` |
| `0.82` (DEV) | `0.4762` `[0.4020, 0.5514]` | `1.0000` `[0.9542, 1.0000]` | `0.6452` | `4 / 50` | `139` |
| `0.85` | `0.7143` `[0.6246, 0.7898]` | `1.0000` `[0.9542, 1.0000]` | `0.8333` | `0 / 50` | `173` |
| `0.88` | `0.7407` `[0.6508, 0.8141]` | `1.0000` `[0.9542, 1.0000]` | `0.8511` | `0 / 50` | `177` |

#### Scaling Benchmark (`deduplicate_grants_v2`, Synthetic)

| Records ($N$) | Candidate Comparisons | All-Pairs $N(N-1)/2$ | Runtime (s) | Canonical Clusters | Review Queue |
|---:|---:|---:|---:|---:|---:|
| `1,000` | `12,370` | `499,500` | `0.3401` | `352` | `2,518` |
| `5,000` | `319,884` | `12,497,500` | `5.3194` | `876` | `32,161` |
| `20,000` | `5,154,054` | `199,990,000` | `67.859` | `3,374` | `361,675` |

---

## Pre-Registered Dedup v3 Protocol (`grantpipe.hard_eval` v3)

> **Pre-Registration Notice**: Written before running `TEST v3`. All records are **100% synthetic**; no live scraping was performed or verified.

- **DEV Set**: All previously seen sets (`seed=101`, `seed=2026`, `seed=3030`).
- **Cost Ratio**: A wrong merge (`FP`) costs **5×** a missed merge (`FN`) because false merges corrupt canonical grant records and merge distinct funding opportunities, whereas a missed merge preserves both records (`expected_cost = 5 * FP + 1 * FN`). `merge_threshold` and `review_threshold` are chosen on DEV by minimizing expected cost.
- **Alias Generalization**: `_FUNDER_ALIAS_MAP` contains only DEV-visible aliases plus documented rule-based initials/acronym matching (`_funder_acronym_key`). `TEST v3` (`seed=4040`) uses a **disjoint** set of unseen funder aliases (`NIH`, `DOE`, `UNDP`, `ESRC`, `NOAA`, `CSIRO`) alongside seen aliases (`NSF`, `ERC`, `BMGF`) to measure seen vs. unseen `funder_alias` recall separately.
- **Blocking v3**: Bounded block size (`max_block_size=80` default; trade-off table over `{20, 40, 80, 160}`) using acronym-normalized funder+YM+title key and sorted-title-token keys. Target: `< 1M` candidate pairs and `< 20 s` at `20k` records (plus `50k` scaling point).

### TEST v2 False-Positive Diagnosis (`seed=3030`, Before v3 Changes)

- **Predicted Merge Definitions**:
  - `auto_merge_only` (`t=0.82`): `TP=80, FP=88, FN=0` -> Precision `0.4762`, Recall `1.0000`.
  - `auto_merge_plus_review` (`t>=0.68`): `TP=80, FP=223, FN=0` -> Precision `0.2640`, Recall `1.0000`.
- **Where the 88 auto-merge false positives came from**:
  - `56` `cross_cluster:same_funder_and_topic` (distinct clusters sharing topic+funder with different nouns)
  - `28` `cross_cluster:same_funder_diff_programme`
  - `4` `hard_negative:same_title_diff_year`

### Locked TEST v3 Results (`seed=4040`, Synthetic, Evaluated Once)

- **Locked TEST v3 SHA-256** (`312` records, `96` true pairs, `60` hard negatives): `d88cc8d6b70e0e650f13caabaee37139c7fcbc622d040309b43254bf3c60b2a2`
- **DEV-Selected v3 Threshold**: `0.92` (`review_threshold=0.74`, minimizing `expected_cost = 5*FP + FN` on DEV `101, 2026, 3030`; DEV cost `118`).

| Metric | v1 (`t=90.0`) | v2 (`t=0.82`) | v3 (`t=0.92`) |
|---|---:|---:|---:|
| **Precision (Wilson 95% CI)** | `0.3970` `[0.3316, 0.4663]` | `0.5714` `[0.4958, 0.6438]` | **`0.7311`** `[0.6451, 0.8026]` |
| **Recall (Wilson 95% CI)** | `0.8229` `[0.7346, 0.8864]` | **`1.0000`** `[0.9615, 1.0000]` | `0.9062` `[0.8313, 0.9499]` |
| **F1 (Cluster Bootstrap 95% CI)** | `0.5356` `[0.4607, 0.6069]` | `0.7273` `[0.6596, 0.7862]` | **`0.8093`** `[0.7539, 0.8547]` |
| **Expected Cost (`5*FP + FN`)** | `617` | `248` | **`169`** |
| **Hard-Neg False Merges** | `40 / 60` (`66.7%`) | **`0 / 60` (`0.0%`)** | **`0 / 60` (`0.0%`)** |
| **Review Queue Size** | `0` | `80` | `110` |
| **Unseen `funder_alias` Recall** | `0.0000` (`0/8`) | `0.0000` (`0/8`) | **`1.0000` (`8/8`)** |

#### Blocking Trade-Off Table on TEST v3 (`deduplicate_grants_v3`)

| `max_block_size` | Candidate Pairs | Blocking Recall | F1 | Expected Cost |
|---:|---:|---:|---:|---:|
| `10` | `577` | `0.9062` | `0.8093` | `169` |
| `20` (default) | `577` | `0.9062` | `0.8093` | `169` |
| `40` | `577` | `0.9062` | `0.8093` | `169` |
| `80` | `577` | `0.9062` | `0.8093` | `169` |

#### Scaling Benchmark (`deduplicate_grants_v3`, `max_block_size=20`, Synthetic)

| Records ($N$) | Candidate Upper Bound | All-Pairs $N(N-1)/2$ | Runtime (s) | Canonical Clusters | Review Queue |
|---:|---:|---:|---:|---:|---:|
| `1,000` | `13,650` | `499,500` | `0.2156` | `482` | `1,032` |
| `5,000` | `183,349` | `12,497,500` | `1.4336` | `2,169` | `23,707` |
| `20,000` | `995,751` | `199,990,000` | `7.4947` | `4,884` | `177,600` |
| `50,000` | `2,700,828` | `1,249,975,000` | `22.2075` | `9,901` | `528,741` |
