# Change Score definition

Decided 2026-12-24 in the wayfinder ticket [Change Score definition and change taxonomy](https://github.com/Smiffeed/sec_edgar_rag_analyzer/issues/5) (full resolution in its last comment).

- Decision: `docs/adr/0001-change-score-definition.md`. Terms: `GLOSSARY.md` (Predecessor, Change Score, Not comparable).
- Not in the ADR: Item 8 is not scored; the LLM only summarises and categorises alerts (9 closed categories, max 3) under a $5 hard stop; the backtest needs a Section-to-Filing roll-up (open in Backtest design).

## Filing comparison entry point (issue #10)

- `compare_filings` and `SCORED_SECTIONS` in `src/engine/filing_comparison.py` (docstrings cover the Section id folding and the dbt split, ADR 0002).
- Text cleanup rule: lowercase, `\w+` word tokens, stop words kept, no stemming, no TF-IDF. Two empty texts score 0, one empty text scores 1.
