# Project Wiki Index (`sec_edgar_rag_analyzer`)

> Lightweight index of project-specific knowledge in `wiki/pages/`.
> Entry format: `- [[Page Name]] — one-line summary (updated YYYY-MM-DD)`

## Pages (`wiki/pages/`)
<!-- Add concise notes on architecture context, experiments, RAG evaluations, dead ends, and repo quirks. -->
- [[change-score-definition]] — ADR pointer, facts the ADR lacks, and the Filing comparison entry point (updated 2026-12-30)
- [[storage-architecture]] — ADR pointer and the $22 backfill cost estimate behind the Enrichment Scope (updated 2026-12-30)
- [[evaluation-design]] — LLM-made labels, planted changes, 60/60 split, one score threshold per Section id and what gates CI (updated 2026-12-31)
- [[change-monitor-screens]] — Watchlist grid as home, side-by-side detail page, what was dropped (updated 2026-12-25)
- [[ingestion-and-backfill]] — company and processing DAGs, SEC throttling, disk cap and backfill stages; DAGs built in #43 (updated 2026-12-31)
- [[data-quality-gates]] — Python flags, dbt decides; failed Sections become Not comparable; what blocks a run; flags, models, limits and the real-Filing check of issue #34; stop rule needs 5 failed Filings and the `lost_text` flag of issue #41 (updated 2026-12-31)
- [[passage-alignment]] — `align_passages` contract, pairing rules, changed-word count, sentence splitting and blank-line joins, cost (updated 2026-12-31)
- [[postgres-dbt-foundation]] — how to start sec-db, create `raw`, run dbt and the integration tests; Section id storage rule; why `apply_schema` takes no writer lock (updated 2026-12-31)
- [[alert-annotation]] — `annotate_alerts` contract: injected LLM client, prompt rules, validation, rejections keep their cost (updated 2026-12-30)
- [[predecessor-pairing]] — dbt models pairing Filings with Predecessors and giving Not comparable reasons (now incl. failed quality check); period convention, duplicates, scored-set seed (updated 2026-12-30)
- [[alert-annotation]] — budget guard: ledger, cache key, cost estimate, input cap and truncation flag (issue #15, updated 2026-12-30)
- [[alert-gate]] — per-Section-id score thresholds (seed), `min_changed_words`, alert gate models, stale-score rule, zero-passage caveat, starting values and the real run on 176 Filings: 43 -> 105 pass (updated 2026-12-31)
- [[filing-download]] — `python -m src.ingestion`: Filing discovery and download, storage layout, settings, the fiscal year/period rule and its check on 11 companies, acceptance time is UTC (issue #32, 2026-12-30)
- [[production-adapters]] — bge-large embedder, OpenRouter client, Postgres spend ledger, the `live` smoke run and its command; real-pair free results (issue #16, 2026-12-30)
- [[section-extraction]] — `python -m src.extraction`: edgartools (pinned) behind our wrapper, id rules, pointer rule, failure handling, fixtures (issue #33, 2026-12-30)
- [[score-and-align]] — `python -m src.section_changes score|align`: input hash, up-to-date rules, code versions, run on the stored IBM and Snap-on Filings with the results table (issue #41, 2026-12-31)
- [[change-alerts]] — Enrichment Scope seed, `annotate [--pay]`, cap and lock, `raw.llm_current`, `marts.change_alerts`, one dbt thread, input cap 32,000 and ranking by changed words, real run on 176 Filings, first paid run (issue #42, updated 2027-01-01)
- [[airflow-dags]] — `ingest_company` and `process_changes`: commands in their own environment, exit-code rules, one-slot SEC pool, paying off by default, Asset event grouping, CPU torch image (6.3 GB), CI import check, real Compose run with times, first real SEC download (issue #43, updated 2027-01-01)
