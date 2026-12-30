# Filing download

Built in issue #32 (`src/ingestion/`), inside the plan of [[ingestion-and-backfill]]. No Airflow yet: a DAG calls it later. Terms: `GLOSSARY.md`.

- **Run**: `uv run --env-file .env python -m src.ingestion --cik <cik> --start-year <y> [--end-year <y>]`. The years are the fiscal years to score; the year before the start is fetched too, for Predecessors. Prints found, stored, skipped and failed (with each reason); exits non-zero on any failure or when it stops (a 403, or a disk limit).
- **What counts**: only 10-K, 10-K405 and 10-Q as SEC names the form (amendments, 10-KT and 10-KSB are never downloaded). Older Filings come from the extra `submissions` files, fetched only when their dates can matter. When SEC names no main document, the `<DOCUMENT>` of the Filing's form is cut from the full submission file (no exhibits).
- **Storage**: `<FILINGS_ROOT>/<cik>/<accession number>.gz`, written to a temporary file and renamed; `raw_file_path` is relative to the root. `file_hash` is the SHA-256 of the uncompressed document. A row is written and committed per Filing; "already stored" means row and file both exist. A file without a row (crash) is reused without a request.
- **Settings**: `COMPANY` and `EMAIL` (the contact, sent only in the User-Agent; the placeholders of `.env.example` count as missing), `DATABASE_URL`, `FILINGS_ROOT` (default `data/filings`), `RAW_FILES_MAX_GB` (25), `DISK_FREE_MIN_GB` (15). The limits are checked before the company is downloaded.
- **SEC requests**: one throttle (8 per second) for the process, retries included; 429, 5xx and timeouts retry after 2, 4, 8, 16, 32 s (a `Retry-After` replaces the wait, capped at 60 s); 403 stops the step. Only URLs built from a checked CIK, accession number and file name on `data.sec.gov` / `www.sec.gov` are requested.
- **Not verified live**: downloading documents from `www.sec.gov` (it refuses a client without a contact). Tests use saved `submissions` responses (`tests/fixtures/sec/`, trimmed to the needed rows and fields) and invented documents.

## Fiscal year and period (`src/ingestion/fiscal.py`)

- A report date moves to the nearest month end. A company's year ends are the report dates of its own 10-K, 10-K405 and 10-KT. A fiscal year is named by the calendar year in which it ends, whatever the company calls it. A 10-K is `FY`.
- A 10-Q is `Q1`, `Q2` or `Q3` when its month end is 3, 6 or 9 months after the last year end, else empty. With no earlier year end it uses the next 10-K's, then SEC's `fiscalYearEnd`. When the next year end comes less than 12 months after the last (a changed year end), the quarter is empty.
- A report date that is missing, not before the filing date or over a year before it is unusable (SEC data holds some): that Filing has no label and is no year end. Empty year and period mean no Predecessor, never a wrong one.
- Checked on real `submissions` data of 11 companies (Apple, Microsoft, Intel, Cisco, Walmart, Home Depot, Target, FedEx, Kellanova, Mylan, Time Warner; 52/53-week years, January year ends, Kellanova's years ending around 1 January, Mylan's changed year end with a 10-KT). 1,311 Filings: no two Filings for one period; empty labels and missing Predecessors, all explained: first-year 10-Qs with no earlier year; Walmart's 10-K filed 2009-04-01 with report date equal to the filing date, which leaves three 2009 10-Qs and the 2010 and 2011 Filings paired to them empty; Cisco's 1995 10-K with the same flaw; Mylan's two 2007 10-Qs cut short by the 10-KT, and one 2012 10-Q whose report date is a year early; a FedEx 10-Q for 2026-09-30 (its year end looks changed, no 10-KT yet).

## Acceptance time

`acceptanceDateTime` ends in `Z` and is real UTC, so `accepted_at` stores it as given. Checked on 34,597 rows of the first ten of them: since 2005, over 99.9% of 14,900 winter and summer rows fall between 06:00 and 22:00 Eastern when read as UTC, against 50% (winter) and 75% (summer) if the digits were Eastern. Before 2005 SEC has only a date: those rows sit at midnight Eastern (05:00Z in winter, 04:00Z in summer), so their time of day means nothing.
