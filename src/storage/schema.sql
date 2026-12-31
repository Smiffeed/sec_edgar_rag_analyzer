-- Parallel applies wait here instead of failing on a concurrent CREATE; released at commit.
SELECT pg_advisory_xact_lock(2300001);

-- The `raw` schema (ADR 0002): Python is its only writer. Rerunnable: every statement is idempotent.
-- Section ids are text joined with "/" and folded (10-K405 stored as 10-K), e.g. '10-K/1A', '10-Q/II/1A'.
CREATE EXTENSION IF NOT EXISTS vector;
CREATE SCHEMA IF NOT EXISTS raw;

CREATE TABLE IF NOT EXISTS raw.filings (
    accession_number text PRIMARY KEY,
    cik              bigint      NOT NULL,
    form             text        NOT NULL,  -- as filed, e.g. 10-K405
    fiscal_year      integer,
    fiscal_period    text,  -- FY, Q1, Q2 or Q3; null when unknown (dbt warns on any other value)
    filing_date      date        NOT NULL,
    accepted_at      timestamptz,  -- when SEC accepted the Filing (UTC); older Filings carry only a date, at midnight Eastern
    raw_file_path    text        NOT NULL,
    file_hash        text        NOT NULL,
    source_url       text        NOT NULL,
    fetched_at       timestamptz NOT NULL,
    quality_flags    text[]      NOT NULL DEFAULT '{}'
);

CREATE TABLE IF NOT EXISTS raw.sections (
    accession_number text    NOT NULL,
    section_id       text    NOT NULL,
    text             text    NOT NULL,
    is_pointer       boolean NOT NULL DEFAULT false,
    word_count       integer NOT NULL,
    quality_flags    text[]  NOT NULL DEFAULT '{}',
    code_version     text    NOT NULL DEFAULT '',  -- the extraction code that split the Filing; '' = unknown
    PRIMARY KEY (accession_number, section_id)
);

-- CREATE TABLE IF NOT EXISTS leaves an existing table alone, so a column added later needs its own statement. Only an older
-- table gets it: ALTER TABLE ... ADD COLUMN IF NOT EXISTS locks the table exclusively even when the column exists, and that
-- deadlocked with a running extraction. Upgrading an old table locks raw.sections before raw.filings, the order of the extraction
-- (it writes the Sections, then the Filing), so the two cannot wait on each other.
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM information_schema.columns
                   WHERE table_schema = 'raw' AND table_name = 'sections' AND column_name = 'code_version') THEN
        ALTER TABLE raw.sections ADD COLUMN code_version text NOT NULL DEFAULT '';
    END IF;
END $$;
DO $$
BEGIN
    IF NOT EXISTS (SELECT FROM information_schema.columns
                   WHERE table_schema = 'raw' AND table_name = 'filings' AND column_name = 'accepted_at') THEN
        ALTER TABLE raw.filings ADD COLUMN accepted_at timestamptz;
    END IF;
END $$;

-- Convention: `input_hash` in change_scores and in passages is the hash of the same pair of Section texts
-- (current and Predecessor). dbt counts only the passages whose hash equals the Change Score's, and ignores a Change Score
-- whose hash is not the hash of the texts now in raw.sections (stg_alert_gate computes it in SQL: it must stay equal to
-- `input_hash` in src/section_changes/common.py).
CREATE TABLE IF NOT EXISTS raw.change_scores (
    accession_number             text             NOT NULL,
    section_id                   text             NOT NULL,
    predecessor_accession_number text             NOT NULL,
    change_score                 double precision NOT NULL,
    code_version                 text             NOT NULL,
    input_hash                   text             NOT NULL,
    PRIMARY KEY (accession_number, section_id)
);

CREATE TABLE IF NOT EXISTS raw.passages (
    accession_number text    NOT NULL,
    section_id       text    NOT NULL,
    position         integer NOT NULL,
    kind             text    NOT NULL CHECK (kind IN ('added', 'removed', 'modified')),
    current_text     text,
    predecessor_text text,
    word_count       integer NOT NULL,
    code_version     text    NOT NULL,
    input_hash       text    NOT NULL,
    PRIMARY KEY (accession_number, section_id, position)
);

-- Paid LLM results (Change Alerts and Rejections) and what they cost: one row per cache key. Only
-- src/storage/llm_ledger.py writes it, and a dbt full refresh never touches it (ADR 0002). Two processes that pay
-- for the same key keep one result and add both costs.
CREATE TABLE IF NOT EXISTS raw.llm_results (
    accession_number text             NOT NULL,
    section_id       text             NOT NULL,
    prompt_hash      text             NOT NULL,
    model_id         text             NOT NULL,
    input_truncated  boolean          NOT NULL,
    result           jsonb            NOT NULL,
    cost_usd         double precision NOT NULL CHECK (cost_usd >= 0),
    PRIMARY KEY (accession_number, section_id, prompt_hash, model_id, input_truncated)
);

-- Which result is the latest of each Section Change: its cache key in raw.llm_results and the input_hash of the Change Score it was
-- made for. Only Python knows the prompt, so only Python can say; dbt joins this to the results and shows one only when the
-- input_hash is the current Change Score's (stg_annotation_results). Written by src/storage/llm_ledger.py, like llm_results.
CREATE TABLE IF NOT EXISTS raw.llm_current (
    accession_number text    NOT NULL,
    section_id       text    NOT NULL,
    prompt_hash      text    NOT NULL,
    model_id         text    NOT NULL,
    input_truncated  boolean NOT NULL,
    input_hash       text    NOT NULL,
    PRIMARY KEY (accession_number, section_id)
);
