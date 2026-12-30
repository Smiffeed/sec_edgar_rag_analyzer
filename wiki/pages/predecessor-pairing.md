# Predecessor pairing and Not comparable reasons

Built in issue #11, all dbt SQL in `staging` (ADR 0002). Terms: `GLOSSARY.md`.

- **Models**: `stg_comparable_filings` (10-K, 10-K405 mapped to 10-K, 10-Q only; every other form is absent, so never paired and never a Predecessor) -> `stg_filing_predecessors` (one row per counted Filing, its Predecessor or null) -> `stg_section_changes` (accession number + Section id, Predecessor, `not_comparable_reason`; null reason = Python can score it).
- **Fiscal period convention**: `FY`, `Q1`, `Q2`, `Q3` (set in `schema.sql`, `accepted_values` at `warn`). No fiscal year or period: no Predecessor. Never falls back to two years back.
- **Duplicates**: of several originals for one CIK, form, year and period, the earliest filing date, then the lowest accession number, counts; the rest get no rows. A `warn` test on `comparison_key` reports them.
- **Reason order**: `no Predecessor`, then `failed quality check` (issue #34, see [[data-quality-gates]]), then `new Section` / `dropped Section`, then `pointer Section`. So a pointer Section that is new, dropped or without a Predecessor gets the earlier reason.
- **Scored set in SQL**: seed `dbt/seeds/scored_sections.csv`; `tests/unit/test_scored_sections_seed.py` fails when it differs from `SCORED_SECTIONS`. Edit both together.
- **Quality**: `stg_section_changes` joins `stg_filing_quality` and `stg_section_quality`; a failed Filing still pairs as the Predecessor. A Filing needs two scored Sections that pass, so integration fixtures give every Filing two.
- **Tests**: `tests/integration/test_predecessor_pairing.py` loads one fixture set through `src/storage/raw.py`, runs `dbt build` once (connection taken from `TEST_DATABASE_URL`), then checks rows.
