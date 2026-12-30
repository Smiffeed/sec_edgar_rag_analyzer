"""Saved SEC responses -> src.ingestion -> raw.filings -> dbt -> a Predecessor in stg_filing_predecessors (issue #32)."""

import gzip
from datetime import datetime

import pytest

pytest.importorskip("psycopg", reason="psycopg is not installed (integration dependency group)")

from src.ingestion.__main__ import main
from src.ingestion.download import Settings, run_company
from src.ingestion.sec import document_url
from src.storage import raw
from tests.fakes import MYLAN, accession, mylan_fake, mylan_rows
from tests.integration.database import run_dbt_build


def download(conn, fake, root, known, start=2009, end=2010):
    return run_company(
        MYLAN, start, end, client=fake.client, settings=Settings(root=root, min_free_gb=0), known=known,
        save_row=lambda row: raw.upsert_filings(conn, [row]),
        save_labels=lambda *label: raw.update_filing_labels(conn, *label),
    )


def stored_labels(conn):
    return {n: (y, p) for n, y, p in conn.execute("SELECT accession_number, fiscal_year, fiscal_period FROM raw.filings")}


def test_downloaded_filings_reach_raw_filings_and_pair_with_their_predecessors(conn, tmp_path):
    fake = mylan_fake()
    first = download(conn, fake, tmp_path, {})
    known = stored_labels(conn)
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


def test_a_label_corrected_by_a_later_run_gives_the_right_predecessor(conn, tmp_path):
    q1_2007, q1_2009 = accession("10-Q", "2007-06-30"), accession("10-Q", "2009-03-31")
    download(conn, mylan_fake(until="2007-11-30"), tmp_path, {}, start=2008, end=2008)  # the 10-KT is not filed yet
    assert stored_labels(conn)[q1_2007] == (2008, "Q1")
    before = conn.execute("SELECT fetched_at, file_hash, raw_file_path FROM raw.filings WHERE accession_number = %s", (q1_2007,)).fetchone()

    known = stored_labels(conn)
    later = download(conn, mylan_fake(), tmp_path, known)  # fiscal years 2008 to 2010, the full listing
    assert later.corrected == 2 and stored_labels(conn)[q1_2007] == (None, None)
    assert conn.execute("SELECT fetched_at, file_hash, raw_file_path FROM raw.filings WHERE accession_number = %s", (q1_2007,)).fetchone() == before

    run_dbt_build(conn)
    pairs = dict(conn.execute("SELECT accession_number, predecessor_accession_number FROM staging.stg_filing_predecessors").fetchall())
    assert pairs[q1_2009] == accession("10-Q", "2008-03-31")
    assert q1_2007 not in pairs or pairs[q1_2007] is None


def test_main_runs_the_whole_step_against_the_database_and_a_rerun_changes_nothing(conn, database_url, tmp_path, capsys):
    conn.execute("ALTER TABLE raw.filings DROP COLUMN accepted_at")  # an older table: main applies the schema first
    conn.commit()
    env = {"DATABASE_URL": database_url, "FILINGS_ROOT": str(tmp_path), "DISK_FREE_MIN_GB": "0"}
    argv = ["--cik", str(MYLAN), "--start-year", "2009", "--end-year", "2010"]
    fake = mylan_fake()
    assert main(argv, env=env, client=fake.client) == 0
    out = capsys.readouterr().out
    count = conn.execute("SELECT count(*) FROM raw.filings WHERE accepted_at IS NOT NULL").fetchone()[0]  # committed per Filing
    path = conn.execute("SELECT raw_file_path FROM raw.filings WHERE accession_number = %s", (accession("10-K", "2009-12-31"),)).fetchone()[0]
    conn.commit()  # an open read would block the ALTER TABLE that main runs next
    assert out.startswith(f"found {count}, stored {count}, corrected 0, skipped 0, failed 0") and count > 10
    assert gzip.decompress((tmp_path / path).read_bytes()).startswith(b"<html>")

    requests = len(fake.calls)
    assert main(argv, env=env, client=fake.client) == 0
    assert capsys.readouterr().out.startswith(f"found {count}, stored 0, corrected 0, skipped {count}, failed 0")
    assert len(fake.calls) == requests + 2  # only the two `submissions` files

    last = next(r for r in mylan_rows() if r["accessionNumber"] == accession("10-Q", "2010-09-30"))
    bad = mylan_fake({document_url(MYLAN, last["accessionNumber"], last["primaryDocument"]): 500})
    conn.execute("DELETE FROM raw.filings WHERE accession_number = %s", (accession("10-Q", "2010-09-30"),))
    conn.commit()
    (tmp_path / "69499" / f"{accession('10-Q', '2010-09-30')}.gz").unlink()
    assert main(argv, env=env, client=bad.client) == 1  # a failed Filing: non-zero, the others are kept
    assert "failed 1" in capsys.readouterr().out
