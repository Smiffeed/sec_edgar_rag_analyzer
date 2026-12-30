# Score threshold and alert gate

Built in issue #13, all dbt SQL in `staging` (ADR 0002). Terms: `GLOSSARY.md`. Python is unchanged.

- **Limits**: the score threshold is one per Section id, the column `score_threshold` of the seed `dbt/seeds/scored_sections.csv` (issue #45; it replaced the dbt variable `score_threshold: 0.1`, which no 10-K Item 1, 1A or 7 ever reached: the highest Item 1A score was 0.006). `min_changed_words: 25` stays a variable in `dbt/dbt_project.yml`. Both are placeholders until the evaluation tunes them, both inclusive. Override the words per run: `dbt build --vars '{min_changed_words: 10}'`. A dbt test fails a build when a threshold is null or outside 0 to 1. The seed has `full_refresh` on, because dbt cannot load a CSV with a new column into an old seed table (an existing database needs no flag).
- **`stg_section_changes_to_align`**: can be scored (null `not_comparable_reason`) and Change Score at or above the `score_threshold` of its Section id. This is the set Python aligns passages for.
- **`stg_alert_gate`**: one row per Section Change with a current Change Score: score, `changed_words`, `passes_alert_gate` = can be scored and score >= threshold and words >= minimum. The gate never changes the score. A Not comparable row with a leftover score is listed but never passes (tested at `error`).
- **Current Change Score**: `raw.change_scores.predecessor_accession_number` must equal the Predecessor `stg_section_changes` gives now, and (issue #41 review) its `input_hash` must be the hash of the Section texts now in `raw.sections`, both sides, computed in SQL (`encode(sha256(length || bytes || length || bytes))`, equal to `input_hash` in `src/section_changes/common.py`; a test with an emoji and an accented letter fails when they differ). A score made against an older pairing or for other texts is stale and ignored (no row), so a text that changed after `score` ran never passes on its old score and passages; `stg_section_changes_to_align` is unchanged, so `align` still reports "score it again". A row with a text missing on one side (new or dropped Section) keeps its row, is Not comparable and never passes. The gate has no code version: a raised code version counts only after `score` and `align` ran again.
- **Words**: sum of `raw.passages.word_count`, the words that changed (issue #45, see [[passage-alignment]]): added, its words; removed, the words of the Predecessor text; modified, only the words that differ; numbers never count. dbt only sums. No passages = 0 words = does not pass, so the gate cannot tell "not aligned yet" from "nothing added".
- **Not done**: limiting alignment to the Enrichment Scope (no Watchlist table yet), `marts`, storing Change Alerts, quality flags.
- **Tests**: `tests/integration/test_alert_gate.py` (real scores and passages for Item 3 "None." -> "See Note 12." and a 10-Q Risk Factors Section; two dbt runs, the second with `--vars`).
- **Stale passages**: only passages whose `input_hash` equals the `input_hash` of the current Change Score count; otherwise 0 words, no pass. Convention (also a comment in `src/storage/schema.sql`): `input_hash` in `raw.change_scores` and in `raw.passages` is the hash of the same pair of Section texts. So a rescore against a new Predecessor or for changed text drops the old passages until alignment reruns.
- **For the code that reads these models**: a connection left idle inside a transaction after reading a `staging` view blocks `dbt build` (it cannot replace the view), and then every new reader queues behind that; use autocommit or short transactions.
- **For the alignment step**: `section_id` is text here (`10-K/1A`), but `raw.replace_passages` takes the tuple, so the alignment step needs the reverse of `section_id_text` (split on `/`). Done in #41: see [[score-and-align]].

## Starting thresholds and the real run (issue #45, 2026-12-31)

Starting values, the top 20% of each Section id on the 176 stored Filings of 10 companies (571 scored Section Changes) without Henry Schein: 10-K/1 0.0057, 10-K/1A 0.0029, 10-K/3 0.1825, 10-K/7 0.0156, 10-K/7A 0.0328, 10-K/9A 0.0142, 10-Q/I/2 0.0296, 10-Q/I/3 0.0784, 10-Q/II/1 0.0743, 10-Q/II/1A 0.2442. They are not tuned. Left alone: `change_score`, ADR 0001, `min_changed_words`.

- **Unstable ones**: 10-K/3, 10-Q/II/1 and 10-Q/II/1A move a lot when one company is left out (few pairs, a few huge scores), so their values say little. Walmart's FY2024 Item 1A grew by about 1,600 words and scores 0.0015, below the 0.0029 of 10-K/1A, so it still does not pass: a text-only term-frequency score cannot see a long, uniform growth.
- **Section Changes that pass** (score and 25 changed words), same 571 pairs, same bge-large model, same real run: before (one threshold 0.1, words = added + modified words of the whole sentence) 43; after 100. 104 Section Changes reach alignment (53 before). The lost six passes all sit in Section ids whose threshold is now above 0.1 (10-K/3 at 0.1825, 10-Q/II/1A at 0.2442).

| Section id | before | after |
|---|---|---|
| 10-K/1 | 0 | 4 |
| 10-K/1A | 0 | 8 |
| 10-K/3 | 5 | 5 |
| 10-K/7 | 0 | 5 |
| 10-K/7A | 0 | 4 |
| 10-K/9A | 0 | 8 |
| 10-Q/I/2 | 0 | 22 |
| 10-Q/I/3 | 11 | 14 |
| 10-Q/II/1 | 8 | 14 |
| 10-Q/II/1A | 19 | 16 |

| Company | before | after |
|---|---|---|
| Boeing | 6 | 23 |
| Coca-Cola | 3 | 1 |
| Exxon Mobil | 18 | 34 |
| Henry Schein | 2 | 13 |
| IBM | 0 | 0 |
| Microsoft | 0 | 3 |
| Nike | 1 | 6 |
| Pfizer | 6 | 8 |
| Snap-on | 3 | 5 |
| Walmart | 4 | 7 |

- **Why 100 and not 104**: 104 reach alignment; 4 of them have fewer than 25 changed words under the new count (the old count measured 104 passes with the old sentence splitting and a slightly different word rule).
- **Time**: `align` of 104 Section Changes 104 s (model load included, 103.7 s wall, 105 s user), 53 took 19 s before; the large 10-K Items 1, 1A and 7 are what cost. A second run skips all 104 in about 1 s.
- **Passages read** (24 passing Section Changes, 14 Section ids x companies at random plus Boeing FY2024 Item 1A): all but a few are real changes. Boeing FY2024 Item 1A (score 0.0064, 2,767 changed words) is real: the Spirit AeroSystems merger and its risks (added), credit rating and integration risks. Other real ones: XOM 2022 Item 3 (new Texas complaint), HSIC FY2023 7A (new interest rate swaps), PFE Q3 2024 II/1A and KO Q3 2022 II/1A (risk factors removed), BA Q2 2025 I/2. Not a real change: Nike Q1 2024 Part II Item 1 (51 words: "no material developments" became "Refer to Note 11"), the same kind as Item 3 "None." -> "See Note 12.". Mixed: Walmart FY2022 7A (mostly figures and years in a few sentences), Pfizer FY2024 1A (a reordering of forward-looking bullets, one heading paired with a bullet), XOM Q1 2022 I/2 (a few table rows flattened to one passage).
