# Ingestion and backfill

Decided 2026-12-28 in the wayfinder ticket [Incremental ingestion and backfill](https://github.com/Smiffeed/sec_edgar_rag_analyzer/issues/18) (full resolution in its last comment). No ADR: cheap to reverse.

- Terms: `GLOSSARY.md` (Filing now includes 10-K405).
- Ingestion is one DAG run per company, in parallel; change processing is a separate DAG with one run at a time, because parallel dbt runs would write the same tables.
- An Airflow pool caps tasks, not requests per second, so SEC calls use a one-slot pool plus a throttle inside the task.
- Extraction, not the SEC limit, is the likely backfill bottleneck.
- Full submissions would be about 744 GB for 500 companies (scaled from 20 mostly large ones), so only main documents are kept. Their gzipped size, 10-20 GB, is a guess until the 25-company stage measures it.
- SEC's `www` host returned 403 to a client without a contact in its User-Agent; `data.sec.gov` accepted it.

## Built in issue #43

`ingest_company` (up to 4 runs) and `process_changes` (one run at a time, started by an Asset) exist, with the one-slot SEC pool and LocalExecutor: see [[airflow-dags]]. Asset events that arrive while `process_changes` runs are grouped into one queued run (4 events gave 3 runs), so the worst case is one extra run that finds nothing to do. Not built: the `backfill` DAG, the daily check, the status row for the UI, XBRL.
