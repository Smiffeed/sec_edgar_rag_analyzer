# Project Wiki Log (`sec_edgar_rag_analyzer`)

> Append-only changelog. Prefix format: `## [YYYY-MM-DD] <init|ingest|query|lint> | <Title>`

## [2026-12-23] init | Lightweight Project Wiki initialized
- Created `wiki/index.md`, `wiki/log.md`, `wiki/pages/`, and added the `## Project Wiki` section to `CLAUDE.md` (with `AGENTS.md` pointing to `@CLAUDE.md`).

## [2026-12-24] ingest | Change Score definition
- Added `wiki/pages/change-score-definition.md` pointing to ADR 0001 and the resolved wayfinder ticket.

## [2026-12-24] ingest | Storage architecture
- Added `wiki/pages/storage-architecture.md` pointing to ADR 0002 and the resolved wayfinder ticket.

## [2026-12-24] ingest | Evaluation design
- Added `wiki/pages/evaluation-design.md` pointing to the resolved wayfinder ticket.

## [2026-12-25] ingest | Change monitor screens
- Added `wiki/pages/change-monitor-screens.md` pointing to the resolved wayfinder ticket and prototype branch.

## [2026-12-28] ingest | Ingestion and backfill
- Added `wiki/pages/ingestion-and-backfill.md` pointing to the resolved wayfinder ticket.

## [2026-12-28] ingest | Data quality gates
- Added `wiki/pages/data-quality-gates.md` pointing to the resolved wayfinder ticket.

## [2026-12-30] ingest | Filing comparison entry point
- Updated `wiki/pages/change-score-definition.md`: entry point, Python/dbt split under ADR 0002, text cleanup rule.

## [2026-12-30] lint | Wiki pruned
- Removed text repeated from ADRs and the `filing_comparison.py` docstring in `change-score-definition.md` and `storage-architecture.md`.

## [2026-12-30] ingest | Passage alignment
- Added `wiki/pages/passage-alignment.md`: entry point, pairing rules, splitting limits, timing.

## [2026-12-30] ingest | Postgres and dbt foundation
- Added `wiki/pages/postgres-dbt-foundation.md` (issue #23): sec-db service, raw tables and writer, stg_filings, CI integration job.

## [2026-12-30] ingest | Alert annotation
- Added `wiki/pages/alert-annotation.md` (issue #14): entry point, prompt rules, validation, rejections.

## [2026-12-30] ingest | Predecessor pairing
- Added `wiki/pages/predecessor-pairing.md` (issue #11): staging models, fiscal period convention, duplicate rule, reason order, scored-set seed.

## [2026-12-30] ingest | Annotation budget guard
- Extended `wiki/pages/alert-annotation.md` (issue #15): settings, ledger port, cache key, budget check, input cap and truncation flag.

## [2026-12-30] ingest | Alert gate
- Added `wiki/pages/alert-gate.md` (issue #13): dbt variables, `stg_section_changes_to_align`, `stg_alert_gate`, stale-score rule; corrected `predecessor-pairing` (quality-check reason and >20% rule not built).

## [2026-12-30] ingest | Filing download
- Added `wiki/pages/filing-download.md` (issue #32): command and settings, storage and rerun rules, SEC request rules, fiscal year and period rule with its check on real data, acceptance time finding.

## [2026-12-30] ingest | Filing download label correction
- Updated `wiki/pages/filing-download.md` (PR #35 review): stored labels are corrected from later listings, temporary file and fsync, compressed bodies refused, mid-month year ends noted.

## [2026-12-30] ingest | Production adapters
- Added `wiki/pages/production-adapters.md` (issue #16): embedder, OpenRouter client (cost from `usage.cost`), `raw.llm_results` ledger, smoke run command, real-pair Change Score and passage counts.

## [2026-12-30] ingest | Production adapters review fixes
- Updated `wiki/pages/production-adapters.md` (PR #36 review): provider price limit and BYOK cost, paid replies without text become Rejections, reply model id checked, key checked, `uv --env-file` smoke command, live test keeps the client cost, end-to-end integration test.

## [2026-12-30] ingest | Filing download: 404 on the main document
- Updated `wiki/pages/filing-download.md` (issue #37): live run result, a 404 on the named main document falls back to the full submission (`source_url` is its address), and a file without a row is now fetched again instead of reused.
## [2026-12-30] ingest | Section extraction
- Added `wiki/pages/section-extraction.md` (issue #33): wrapper, id and pointer rules (limit 58 words, tuned on IBM, Snap-on and Medicis), no-network check of edgartools, fixtures and how they were trimmed, and the check of every scored Section on real Filings (IBM Q1 2011 Part II Item 1 wrong; Snap-on Item 7A missing).

## [2026-12-30] ingest | Section extraction review
- Updated `wiki/pages/section-extraction.md` (PR #39 review): `risk_factors` and `unresolved_staff_comments` mapped, friendly keys only in a 10-K and compared with edgartools' table, known wrong splits as ordinary tests, counts over 31 Filings, Tetra Tech Item 1A loses headlines, IBM Q1 2011 Item 2 cut short.

## [2026-12-30] ingest | Quality checks
- Updated `wiki/pages/data-quality-gates.md` (issue #34): flags, heading check with its windows and title table, dbt models, limits, warnings and the stop at 20%, counts on 81 real Filings, false rejects and layouts without "Item" headings; touched `section-extraction.md` (code version 2, `extraction_failed`) and `predecessor-pairing.md` (new reason and order).

## [2026-12-30] ingest | Quality checks review
- Updated `wiki/pages/data-quality-gates.md` (PR #40 review): the later-Item rule, joined Items, one transaction, no quadratic patterns, the stop only for a full `dbt build`, new count over 98 Filings (25 failing Sections, 29 before), known gaps.

## [2026-12-31] ingest | Score and align
- Added `wiki/pages/score-and-align.md` (issue #41): the two commands, `input_hash`, up-to-date rules, code versions, the real run on 16 stored IBM and Snap-on Filings (13 Section Changes scored, 3 aligned and passing the gate), times, passages read; updated `data-quality-gates.md` (stop only with at least 5 failed Filings, `lost_text` flag and its measurement over 381 Sections), `section-extraction.md` (code version 3), `alert-gate.md` (pointer).

## [2026-12-31] ingest | Score thresholds per Section id, changed words
- Updated `wiki/pages/alert-gate.md` (issue #45): one score threshold per Section id in the seed `scored_sections`, starting values, the real run on 176 stored Filings (43 -> 100 Section Changes pass, per Section id and company, 24 passages read), the unstable thresholds, Walmart FY2024 Item 1A
- Updated `wiki/pages/passage-alignment.md` (changed-word count, blank-line joins with per-company sentence counts and the 40 joins read), `postgres-dbt-foundation.md` (no lock in `apply_schema`), `score-and-align.md`, `evaluation-design.md` (one threshold per Section id instead of one global pair)

## [2026-12-31] ingest | Review fixes of PR #46
- Updated `wiki/pages/alert-gate.md` (thresholds rounded down, 114 reach alignment, 105 pass, `dbt build` not `dbt seed` alone, the 5 new passes read), `passage-alignment.md` ("$" joins, linear time, the review's counts of wrong joins and known limits), `score-and-align.md` (order of a run after a code upgrade), `postgres-dbt-foundation.md` (lock order of an upgrade)

## [2026-12-31] ingest | Change Alerts (issue #42)
- New `wiki/pages/change-alerts.md`: Enrichment Scope, `annotate`, which result is current, the mart, one dbt thread, the real-data run

## [2026-12-31] ingest | Input cap 32,000 and ranking by changed words (issue #42)
- Updated `wiki/pages/alert-annotation.md` (cap, ranking, one build of the prompt), `change-alerts.md` (free run 105 calls, $0.1509, none cut, largest 31,613 tokens; Boeing FY2024 1A holds its 13 Spirit passages)

## [2026-12-31] ingest | Review fixes of PR #47 (issue #42)
- Updated `wiki/pages/change-alerts.md` (limits of the guarantees: killed run, lost database, overrun of the cap, cost of 0, stopped build, passages hash, real token count)

## [2026-12-31] ingest | Airflow DAGs (issue #43)
- New `wiki/pages/airflow-dags.md`: the two DAGs, exit-code rules, pool, paying setting, Asset event grouping, CPU torch image and why it differs from the lock, CI check, real Compose run with times; updated `ingestion-and-backfill.md`

## [2026-12-31] ingest | Review fixes of PR #48 (issue #43)
- Updated `wiki/pages/airflow-dags.md`: a stopped task stops its command, loopback-only API and its default login, `check_failed_filings`, a 403 exits 1, limits (paying spellings, `up -d`, call in flight, missing pool, trigger by hand), first start on a machine with an older project, what was shown in Compose

## [2027-01-01] ingest | Limits for workers, loopback for every port
- New `docs/agents/worker-limits.md`; `wiki/pages/airflow-dags.md`: the chat page and Chroma are on the loopback too; `.agents/`: the old teaching instructions and handovers are gone

## [2027-01-01] cleanup | Old course files in `.agents/`
- Deleted the tutor skills, the finished TODO and the old architecture page (they describe the first chat app); `.agents/PROJECT_CRITERIA.md` stays, it holds the grading criteria of the course

## [2027-01-01] ingest | First paid run and first real download through Airflow
- `wiki/pages/change-alerts.md`: 24 Boeing summaries for $0.0418 and what is wrong with them; `wiki/pages/airflow-dags.md`: the real run with times and the same scores as on the host; `wiki/pages/filing-download.md`: `file_hash` differs at every download
