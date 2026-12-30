# Score threshold and alert gate

Built in issue #13, all dbt SQL in `staging` (ADR 0002). Terms: `GLOSSARY.md`. Python is unchanged.

- **Variables** (`dbt/dbt_project.yml`): `score_threshold: 0.1`, `min_changed_words: 25`. Placeholders until the evaluation tunes them; both limits are inclusive. Override per run: `dbt build --vars '{score_threshold: 0.2}'`.
- **`stg_section_changes_to_align`**: can be scored (null `not_comparable_reason`) and Change Score at or above `score_threshold`. This is the set Python aligns passages for.
- **`stg_alert_gate`**: one row per Section Change with a current Change Score: score, `changed_words`, `passes_alert_gate` = can be scored and score >= threshold and words >= minimum. The gate never changes the score. A Not comparable row with a leftover score is listed but never passes (tested at `error`).
- **Current Change Score**: `raw.change_scores.predecessor_accession_number` must equal the Predecessor `stg_section_changes` gives now; a score made against an older pairing is stale and ignored (no row).
- **Words**: sum of `raw.passages.word_count` (removed carry 0). No passages = 0 words = does not pass, so the gate cannot tell "not aligned yet" from "nothing added".
- **Not done**: limiting alignment to the Enrichment Scope (no Watchlist table yet), `marts`, storing Change Alerts, quality flags.
- **Tests**: `tests/integration/test_alert_gate.py` (real scores and passages for Item 3 "None." -> "See Note 12." and a 10-Q Risk Factors Section; two dbt runs, the second with `--vars`).
- **Stale passages**: only passages whose `input_hash` equals the `input_hash` of the current Change Score count; otherwise 0 words, no pass. Convention (also a comment in `src/storage/schema.sql`): `input_hash` in `raw.change_scores` and in `raw.passages` is the hash of the same pair of Section texts. So a rescore against a new Predecessor or for changed text drops the old passages until alignment reruns.
- **For the code that reads these models**: a connection left idle inside a transaction after reading a `staging` view blocks `dbt build` (it cannot replace the view), and then every new reader queues behind that; use autocommit or short transactions.
- **For the alignment step**: `section_id` is text here (`10-K/1A`), but `raw.replace_passages` takes the tuple, so the alignment step needs the reverse of `section_id_text` (split on `/`). Done in #41: see [[score-and-align]].
