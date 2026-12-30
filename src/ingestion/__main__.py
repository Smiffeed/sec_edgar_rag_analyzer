"""`python -m src.ingestion --cik <cik> --start-year <y> [--end-year <y>]`: store a company's Filings and write `raw.filings`.

Needs DATABASE_URL, and COMPANY and EMAIL (the contact SEC asks for). Settings: FILINGS_ROOT (default data/filings),
RAW_FILES_MAX_GB (25) and DISK_FREE_MIN_GB (15). Exits non-zero when a Filing failed or the step stopped.
"""

import argparse
import os
import sys
from collections.abc import Mapping, Sequence

from src.ingestion.download import DiskLimit, Settings, run_company
from src.ingestion.sec import (
    ContactMissing,
    SecClient,
    SecError,
    cik_number,
    user_agent,
)


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] = os.environ, client: SecClient | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.ingestion")
    parser.add_argument("--cik", type=cik_number, required=True)
    parser.add_argument("--start-year", type=int, required=True)
    parser.add_argument("--end-year", type=int)
    args = parser.parse_args(argv)
    try:
        client = client or SecClient(user_agent(env))
        settings = Settings.from_env(env)
        import psycopg  # only here, so the rest of the package imports without it

        from src.storage import raw

        with psycopg.connect(env["DATABASE_URL"]) as conn:
            raw.apply_schema(conn)  # adds raw.filings.accepted_at to an older table
            known = {
                number: (year, period) for number, year, period in conn.execute(
                    "SELECT accession_number, fiscal_year, fiscal_period FROM raw.filings WHERE cik = %s", (args.cik,)
                )
            }
            conn.commit()  # no open transaction, so each upsert below commits by itself
            result = run_company(
                args.cik, args.start_year, args.end_year, client=client, settings=settings,
                known=known, save_row=lambda row: raw.upsert_filings(conn, [row]),  # commits per Filing
                save_labels=lambda *label: raw.update_filing_labels(conn, *label),
            )
    except (ContactMissing, DiskLimit, SecError) as error:
        print(error, file=sys.stderr)
        return 2
    print(result.summary())
    return 1 if result.failed or result.stopped else 0


if __name__ == "__main__":
    sys.exit(main())
