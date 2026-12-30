"""Saved SEC responses -> src.ingestion -> raw.filings -> dbt -> a Predecessor in stg_filing_predecessors (issue #32)."""

from datetime import datetime

import pytest

pytest.importorskip("psycopg", reason="psycopg is not installed (integration dependency group)")

from src.ingestion.download import Settings, run_company
from src.storage import raw
from tests.fakes import MYLAN, accession, mylan_fake, mylan_rows
from tests.integration.database import run_dbt_build


def download(conn, fake, root, known):
    return run_company(
        MYLAN, 2009, 2010, client=fake.client, settings=Settings(root=root, min_free_gb=0), known=known,
        save_row=lambda row: raw.upsert_filings(conn, [row]),
    )


def test_downloaded_filings_reach_raw_filings_and_pair_with_their_predecessors(conn, tmp_path):
    fake = mylan_fake()
    first = download(conn, fake, tmp_path, set())
    known = {r[0] for r in conn.execute("SELECT accession_number FROM raw.filings")}
    assert len(known) == first.stored > 10
    rows = conn.execute(
        "SELECT form, fiscal_year, fiscal_period, accepted_at, raw_file_path FROM raw.filings WHERE accession_number = %s",
        (accession("10-Q", "2009-03-31"),),
    ).fetchall()
    source = next(r for r in mylan_rows() if r["accessionNumber"] == accession("10-Q", "2009-03-31"))
    assert rows[0][:3] == ("10-Q", 2009, "Q1") and rows[0][3] == datetime.fromisoformat(source["acceptanceDateTime"])
    assert rows[0][3].tzinfo is not None and (tmp_path / rows[0][4]).is_file()

    again = download(conn, fake, tmp_path, known)  # a rerun finds the rows and the files
    assert (again.stored, again.skipped) == (0, first.stored)
    assert conn.execute("SELECT count(*) FROM raw.filings").fetchone()[0] == first.stored

    run_dbt_build(conn)
    pairs = dict(conn.execute("SELECT accession_number, predecessor_accession_number FROM staging.stg_filing_predecessors").fetchall())
    assert pairs[accession("10-Q", "2009-03-31")] == accession("10-Q", "2008-03-31")
    assert pairs[accession("10-K", "2009-12-31")] == accession("10-K", "2008-12-31")
    assert pairs[accession("10-Q", "2010-09-30")] == accession("10-Q", "2009-09-30")
    assert pairs[accession("10-K", "2008-12-31")] is None  # its Predecessor year is the transition year
    assert conn.execute("SELECT count(*) FROM staging.stg_filings WHERE accepted_at IS NULL").fetchone()[0] == 0


def test_applying_the_schema_adds_accepted_at_to_a_table_that_lacks_it(conn):
    conn.execute("ALTER TABLE raw.filings DROP COLUMN accepted_at")
    conn.commit()
    raw.apply_schema(conn)
    raw.apply_schema(conn)  # and again: nothing to add
    columns = [r[0] for r in conn.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = 'raw' AND table_name = 'filings'")]
    assert "accepted_at" in columns
