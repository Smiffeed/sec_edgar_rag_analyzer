# Postgres with pgvector is the only database, dbt for relational logic, Python for text logic

All structured data (Filings, Sections, Section Changes, Change Scores, Change Alerts, chat embeddings) lives in one Postgres database with pgvector, separate from Airflow's metadata database. The original Filing files stay on disk, gzipped and immutable, at a path built from CIK and accession number. dbt owns the relational logic; Python owns the text logic; Airflow orders the two. The structured data is small (an estimated single-digit GB of Section text for the S&P 500 since 2001) and written by parallel Airflow workers, so keys, upserts and concurrent writers matter more than scan speed.

## Considered Options

- **DuckDB over Parquet**: faster scans, but a DuckDB file allows one writing process, which clashes with parallel Airflow workers. Used only to read the Parquet snapshot in the hosted demo.
- **Delta or Iceberg lakehouse**: the closest match to Databricks, but far more machinery than a few GB needs.
- **Keeping ChromaDB**: a second store that cannot join or filter against Filings and Sections in SQL. Its current contents are not migrated.
- **Raw HTML in Postgres**: would make the database many times larger for files that are only read again on re-extraction.
- **Python only, no dbt**: loses the tested, documented lineage from raw data to marts.

## Consequences

- Every schema has exactly one writer: `raw` (Python), `staging` and `marts` (dbt), `app` (Streamlit, holds the Watchlist). A dbt full refresh can therefore never delete paid LLM output or a Watchlist.
- dbt cannot run Python models on Postgres, so a run alternates between the two: extract, pair Predecessors (dbt), score, apply the score threshold (dbt), align, apply the alert gate (dbt), summarise, build marts (dbt).
- Rows use natural keys and upserts: a Filing is its accession number, a Section adds its Section id, a Section Change is the current Filing's accession number plus Section id. Companies are keyed on CIK, never ticker.
- Only the latest result is kept, stamped with a code version and input hash. Older results are rebuilt from raw files and git, not queried.
- Passages, summaries and chat embeddings exist only inside the Enrichment Scope. Summarising every alert in a full S&P 500 backfill would break the $5 LLM cap.
