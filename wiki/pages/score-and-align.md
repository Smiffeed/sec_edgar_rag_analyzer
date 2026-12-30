# Score and align

Built in issue #41 (`src/section_changes/`). Terms: `GLOSSARY.md`; decisions: ADR 0001 (the score), ADR 0002 (who does what). The two Python steps that connect the engine to the database. No LLM, no cost.

- **Run**: `DATABASE_URL=... python -m src.section_changes score`, then `uv run --group embeddings python -m src.section_changes align`. No other option. Each prints a summary (`found N, scored|aligned M, skipped K, failed F`, one line per Section Change written, one per failure with its reason) and exits non-zero when a Section Change failed or the connection was lost (a lost connection ends the run there, with its summary, no traceback). One commit per Section Change; the connection uses autocommit, so no transaction is open between two writes or while embedding (the functions refuse another kind of connection).
- **Order of a run**: extract (Python), `dbt build` (pairs, quality), `score`, `align`, `dbt build` again if marts are wanted. `staging` models are views: `score` and `align` see new rows without another dbt run, and a dbt run is only needed to change the models. The stop on failed Filings (more than 20% and at least 5, see [[data-quality-gates]]) works only through `dbt build`; the two commands do not check it.
- **`score`**: reads `staging.stg_section_changes` where `not_comparable_reason` is null, both Section texts from `raw.sections`, `change_score` of `src/engine/filing_comparison.py`, writes `raw.change_scores` with `raw.upsert_change_scores`. It imports neither the embedder nor the alignment (a unit test runs a fresh interpreter and checks `sys.modules`), so it needs no model download.
- **`align`**: reads `staging.stg_section_changes_to_align` (dbt applied the score threshold; Python applies none), `align_passages` with `src/adapters/embedder.py` (bge-large, loads its model on the first sentence it embeds, so nothing loads when nothing needs aligning), writes `raw.passages` with `raw.replace_passages` (the whole passage set of the Section Change in one transaction: fewer passages on a second alignment leave no old ones).
- **`input_hash`** (`common.py`, one function for both steps): SHA-256 over the Section text and the Predecessor's, each after its 8-byte length, so `("ab","c")` and `("a","bc")` differ. A Change Score and the passages of that text pair carry the same value, which is what `stg_alert_gate` joins on. `align` recomputes it from the texts it reads; if it differs from the stored Change Score's, the text changed since `score` ran: the Section Change is reported failed with "score it again" and no passage is written.
- **Up to date**: a Change Score is skipped when its stored Predecessor, `input_hash` and `code_version` all equal what a new run would write; passages when `input_hash` and `code_version` equal. A changed Section text, another Predecessor (every Change Score of that Filing is made again, even for identical texts, because the stored Predecessor differs; passages are made again only where the pair of texts changed) or a raised code version is done again.
- **Code versions**: `score.SCORE_CODE_VERSION` ("1") and `align.ALIGN_CODE_VERSION` ("1") are raised by hand. The passages' `code_version` is `<number>+<model id>@<revision>+threshold-<alignment threshold>`, so a new model, revision or `ALIGNMENT_THRESHOLD` aligns again.
- **Shortcut**: a Section Change that gave no passages has no row to compare, so it is aligned again on every run (a comment in `align.py`). Nothing stops an alignment from stale rows of a Section Change that left `stg_section_changes_to_align` (a lower score after a rescore): the gate ignores them through the hash.
- **Tests**: `tests/unit/test_section_changes.py` (hash, versions, summary, the import check), `tests/integration/test_score_and_align.py` (one dbt build for the file: two stored Snap-on 10-Qs through extraction, dbt, `score`, `align` with a fake embedder to `stg_alert_gate`, then small hand-made Filings in `raw` for each rule above: changed text, changed Predecessor, raised code version, text changed between the steps, one failing Section Change in the middle for each step, fewer passages, lost connection, unknown command). The file adds about 5 s to the integration job (one build of 48 models and tests, about 3 s) and the changed stop test one more `dbt test` (about 3 s).

## Run on the stored IBM and Snap-on Filings (2026-12-31)

16 Filings (8 IBM 10-Q/10-K 2010-2011, 8 Snap-on 2000-2001), extracted with `python -m src.extraction`, `dbt build` (PASS 46, WARN 2: `warn_short_section` 5 rows and `failed_filing_share` 13, the share of failed Filings rounded up: 2 of 16, IBM Q1 2011 and Snap-on Q1 2000, so under the stop of 5), `score`, `align` with the real model (`HF_HUB_OFFLINE=1`, bge-large from the cache).

- **13 Section Changes can be scored, 3 reach 0.1**, all Snap-on market risk (Item 3 of Part I of the Q1, Q2 and Q3 10-Qs of 2001). Exactly as expected before the change; no difference.
- **Times**: `score` 13 Section Changes 0.25 s; `align` 3 Section Changes 15.2 s wall including loading the model (14 s user); second run of both, everything skipped: 0.17 s each (no model load). Extraction took 2 to 3 s per IBM 10-Q and under 1 s per Snap-on Filing.

| Company | Filing (period) | Section | Words now | Words before | Change Score | Changed words | Gate |
|---|---|---|---|---|---|---|---|
| IBM | 10-Q Q2 2011 | I/2 MD&A | 20,157 | 18,796 | 0.026 | 0 | no |
| IBM | 10-Q Q2 2011 | II/1 Legal | 18 | 18 | 0.095 | 0 | no |
| IBM | 10-Q Q3 2011 | I/2 MD&A | 19,865 | 18,751 | 0.024 | 0 | no |
| IBM | 10-Q Q3 2011 | II/1 Legal | 18 | 18 | 0.095 | 0 | no |
| IBM | 10-K FY2011 | 1 Business | 5,713 | 5,359 | 0.005 | 0 | no |
| IBM | 10-K FY2011 | 1A Risk | 2,985 | 2,936 | 0.000 | 0 | no |
| IBM | 10-K FY2011 | 9A Controls | 144 | 144 | 0.005 | 0 | no |
| Snap-on | 10-Q Q1 2001 | I/3 Market risk | 217 | 292 | 0.129 | 208 | **yes** |
| Snap-on | 10-Q Q2 2001 | I/2 MD&A | 3,702 | 3,037 | 0.073 | 0 | no |
| Snap-on | 10-Q Q2 2001 | I/3 Market risk | 202 | 294 | 0.111 | 185 | **yes** |
| Snap-on | 10-Q Q3 2001 | I/2 MD&A | 4,542 | 2,995 | 0.065 | 0 | no |
| Snap-on | 10-Q Q3 2001 | I/3 Market risk | 202 | 294 | 0.111 | 185 | **yes** |
| Snap-on | 10-K405 FY2001 | 1 Business | 3,159 | 3,320 | 0.005 | 0 | no |

(Changed words 0 = not aligned, below the score threshold.) IBM Q1 2011 and Snap-on Q1 2000 have no row: their Filing failed its quality check (see [[data-quality-gates]]), so there is no Predecessor comparison for them.

- **The passages look right** (read all 38). Q1 2001: 8 `modified` (193 words), 2 `added`, 4 `removed`. The `modified` pairs are the same sentence with "The Corporation" renamed "Snap-on", "estimates were made" for "are made", "March 31, 2001" for "April 1, 2000", and the Item 3 heading (a trailing "- -" in 2000); the `removed` are the four sentences on intercompany transactions, netting and swaps that the 2001 text dropped. The two `added` are noise: the page number "16" and the running page header "SNAP-ON INCORPORATED MANAGEMENT'S DISCUSSION ... (continued)", which the 2001 plain text holds and 2000 does not. Q2 and Q3 have the same 8 `modified` (185 words) and 4 `removed`. Limit: a `modified` passage counts the words of the whole sentence, so a renamed company counts as the words of each sentence; the gate here (25 words) passes on rewording alone, as the table shows.
- Not verified here: the same on a larger set; passage quality on a pair with real new risk text (no such pair among the 16 Filings).
