# Data quality gates

Decided 2026-12-28 in the wayfinder ticket [Data quality gates](https://github.com/Smiffeed/sec_edgar_rag_analyzer/issues/19) (full resolution in its last comment). No ADR: cheap to reverse.

- Terms: `GLOSSARY.md` (Not comparable now also covers a Section, or its Predecessor Section, that failed a data quality check).
- Python only detects (flags on `raw` rows); dbt alone decides what a flag means. This keeps ADR 0002's one-writer split.
- Bad data is kept and marked, never skipped or moved to a quarantine schema: failed Sections become Not comparable, so the UI and backtest need no new state.
- A failed Filing still acts as the Predecessor; there is no fallback to the Filing two years back.
- Only invariants and a >20% Filing failure rate block a run, and they block before the paid summary step and before marts, so old marts and the demo survive.
