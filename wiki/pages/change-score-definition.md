# Change Score definition

Decided 2026-12-24 in the wayfinder ticket [Change Score definition and change taxonomy](https://github.com/Smiffeed/sec_edgar_rag_analyzer/issues/5) (full resolution in its last comment).

- Formal decision: `docs/adr/0001-change-score-definition.md` (year-ago Predecessor, TF-cosine per Section, text only).
- Terms: `GLOSSARY.md` (Predecessor, Change Score, Not comparable).
- Non-obvious points: Item 8 is not scored; EX-13 pointer Sections are Not comparable in v1; the LLM only summarises and categorises alerts (9 closed categories, max 3) under a $5 hard stop; the backtest needs a Section-to-Filing roll-up (open in Backtest design).

## Filing comparison entry point (issue #10, `src/engine/filing_comparison.py`)

- `compare_filings(filing, predecessor)` returns one Change Score per scored Section present in both Filings, ordered by Section id. Python owns text logic only; per ADR 0002 dbt owns Predecessor pairing, Not comparable reasons, the score threshold and the alert gate, so a `None` Predecessor or a one-sided Section simply gives no result.
- Text cleanup rule: lowercase, `\w+` word tokens, stop words kept, no stemming, no TF-IDF; raw term counts. Two empty texts score 0, one empty text scores 1.
- Section id is `(form, [part,] item)` with 10-K405 folded to `"10-K"`; results carry the folded id, so raw Sections must be stored with the folded id for the scores to join back in dbt; the scored set lives in `SCORED_SECTIONS` in that module.
