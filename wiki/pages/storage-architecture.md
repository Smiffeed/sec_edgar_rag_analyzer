# Storage architecture

Decided 2026-12-24 in the wayfinder ticket [Storage and transformation architecture](https://github.com/Smiffeed/sec_edgar_rag_analyzer/issues/4) (full resolution in its last comment).

- Formal decision: `docs/adr/0002-postgres-dbt-storage.md`.
- Terms: `GLOSSARY.md` (Enrichment Scope, Change Alert).
- Not in the ADR: a full S&P 500 backfill is roughly 216k Section Changes, so LLM summaries for all alerts would cost about $22 (scaled estimate, not measured) against the $5 cap.
