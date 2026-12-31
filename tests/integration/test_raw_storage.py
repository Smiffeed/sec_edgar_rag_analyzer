import os
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime

import pytest

psycopg = pytest.importorskip("psycopg", reason="psycopg is not installed (integration dependency group)")

from src.engine.filing_comparison import Filing, compare_filings
from src.storage import raw
from tests.integration.database import connect_test_database


def filing_row(accession, form="10-K"):
    return {
        "accession_number": accession, "cik": 320193, "form": form, "fiscal_year": 2001,
        "fiscal_period": "FY", "filing_date": date(2001, 12, 1), "accepted_at": datetime(2001, 12, 1, 21, 0, tzinfo=UTC), "raw_file_path": f"{accession}.html.gz",
        "file_hash": "abc", "source_url": "https://example.com/x",
        "fetched_at": datetime(2026, 1, 1, tzinfo=UTC), "quality_flags": [],
    }


def section_row(accession, section_id, text):
    return {
        "accession_number": accession, "section_id": section_id, "text": text,
        "is_pointer": False, "word_count": len(text.split()), "quality_flags": [],
    }


def passage(kind, current, predecessor):
    return {
        "kind": kind, "current_text": current, "predecessor_text": predecessor,
        "word_count": 1, "code_version": "v1", "input_hash": "h",
    }


def snapshot(conn):
    return {
        table: conn.execute(f"SELECT * FROM raw.{table} ORDER BY 1, 2").fetchall()
        for table in raw.TABLES
    }


def load_all(conn):
    old = Filing("0000320193-00-000001", "10-K405", {("10-K405", "1A"): "risk of fire"})
    new = Filing("0000320193-01-000002", "10-K", {("10-K", "1A"): "risk of flood and fire"})
    raw.upsert_filings(conn, [filing_row(old.accession_number, "10-K405"), filing_row(new.accession_number)])
    raw.upsert_sections(conn, [
        section_row(f.accession_number, sid, text) for f in (old, new) for sid, text in f.sections.items()
    ])
    changes = compare_filings(new, old)
    raw.upsert_change_scores(conn, [
        {
            "accession_number": c.accession_number, "section_id": c.section_id,
            "predecessor_accession_number": c.predecessor_accession_number,
            "change_score": c.change_score, "code_version": "v1", "input_hash": "h",
        }
        for c in changes
    ])
    raw.replace_passages(conn, new.accession_number, ("10-K", "1A"), [passage("added", "flood", None)])
    return old, new


def test_apply_schema_is_rerunnable(conn):
    raw.apply_schema(conn)
    raw.apply_schema(conn)


def test_loading_the_same_rows_twice_changes_nothing(conn):
    load_all(conn)
    first = snapshot(conn)
    load_all(conn)
    assert snapshot(conn) == first
    assert [len(rows) for rows in first.values()] == [2, 2, 1, 1]


def test_upsert_overwrites_the_row_with_the_same_key(conn):
    raw.upsert_filings(conn, [filing_row("a")])
    raw.upsert_filings(conn, [{**filing_row("a"), "file_hash": "new"}])
    assert conn.execute("SELECT file_hash FROM raw.filings").fetchall() == [("new",)]


def test_a_10_k405_section_is_stored_folded_so_change_scores_join_back(conn):
    old, _ = load_all(conn)
    assert conn.execute("SELECT section_id FROM raw.sections WHERE accession_number = %s", (old.accession_number,)
                        ).fetchall() == [("10-K/1A",)]
    assert conn.execute("SELECT form FROM raw.filings WHERE accession_number = %s", (old.accession_number,)
                        ).fetchall() == [("10-K405",)]
    joined = conn.execute(
        """SELECT count(*) FROM raw.change_scores c
           JOIN raw.sections s ON s.accession_number = c.accession_number AND s.section_id = c.section_id
           JOIN raw.sections p ON p.accession_number = c.predecessor_accession_number
                              AND p.section_id = c.section_id"""
    ).fetchone()
    assert joined == (1,)


def test_a_shorter_passage_rerun_leaves_no_stale_rows(conn):
    acc, sid = "0000320193-01-000002", ("10-Q", "II", "1A")
    raw.replace_passages(conn, acc, sid, [passage("added", "a", None), passage("removed", None, "b"),
                                          passage("modified", "c", "d")])
    raw.replace_passages(conn, acc, sid, [passage("modified", "c", "d")])
    assert conn.execute("SELECT section_id, position, kind FROM raw.passages").fetchall() == [
        ("10-Q/II/1A", 0, "modified")
    ]


def test_a_load_with_one_bad_row_writes_nothing(conn):
    bad = {**section_row("a", ("10-K", "1"), "x"), "text": None}  # NOT NULL violation
    with pytest.raises(psycopg.errors.NotNullViolation):
        raw.upsert_sections(conn, [section_row("a", ("10-K", "1A"), "x"), bad])
    conn.rollback()
    assert conn.execute("SELECT count(*) FROM raw.sections").fetchone() == (0,)


def test_a_failed_passage_replace_keeps_the_old_set(conn):
    acc, sid = "a", ("10-K", "1A")
    raw.replace_passages(conn, acc, sid, [passage("added", "a", None), passage("removed", None, "b")])
    with pytest.raises(psycopg.errors.CheckViolation):
        raw.replace_passages(conn, acc, sid, [passage("added", "c", None), passage("bogus", "d", None)])
    conn.rollback()
    assert conn.execute("SELECT position, kind FROM raw.passages ORDER BY position").fetchall() == [
        (0, "added"), (1, "removed")
    ]


def test_an_empty_passage_replace_clears_the_set(conn):
    raw.replace_passages(conn, "a", ("10-K", "1A"), [passage("added", "a", None)])
    raw.replace_passages(conn, "a", ("10-K", "1A"), [])
    assert conn.execute("SELECT count(*) FROM raw.passages").fetchone() == (0,)


def test_a_change_score_of_zero_comes_back_as_exactly_zero(conn):
    raw.upsert_change_scores(conn, [{
        "accession_number": "a", "section_id": ("10-K", "1A"), "predecessor_accession_number": "p",
        "change_score": 0.0, "code_version": "v1", "input_hash": "h",
    }])
    (score,) = conn.execute("SELECT change_score FROM raw.change_scores").fetchone()
    assert score == 0.0
    assert isinstance(score, float)


def test_an_upsert_updates_every_non_key_column(conn):
    first = filing_row("a")
    second = {
        **first, "cik": 1, "form": "10-Q", "fiscal_year": 2002, "fiscal_period": "Q1",
        "filing_date": date(2002, 5, 1), "accepted_at": datetime(2002, 5, 1, 13, 0, tzinfo=UTC), "raw_file_path": "new.html.gz", "file_hash": "new",
        "source_url": "https://example.com/new", "fetched_at": datetime(2027, 1, 1, tzinfo=UTC),
        "quality_flags": ["x"],
    }
    first_section = section_row("a", ("10-K", "1A"), "old text")
    second_section = {**first_section, "text": "new words here", "is_pointer": True, "word_count": 3,
                      "quality_flags": ["x"]}
    first_score = {"accession_number": "a", "section_id": ("10-K", "1A"), "predecessor_accession_number": "p",
                   "change_score": 0.5, "code_version": "v1", "input_hash": "h"}
    second_score = {**first_score, "predecessor_accession_number": "q", "change_score": 0.7,
                    "code_version": "v2", "input_hash": "g"}
    for table, upsert, (old, new) in (
        ("filings", raw.upsert_filings, (first, second)),
        ("sections", raw.upsert_sections, (first_section, second_section)),
        ("change_scores", raw.upsert_change_scores, (first_score, second_score)),
    ):
        columns, key = raw.TABLES[table]
        # the test itself must change every non-key column, or it proves nothing
        assert {c for c in columns if old[c] != new[c]} == set(columns) - set(key)
        upsert(conn, [old])
        upsert(conn, [new])
        stored = conn.execute(f"SELECT {', '.join(columns)} FROM raw.{table}").fetchall()
        expected = tuple("10-K/1A" if c == "section_id" else new[c] for c in columns)
        assert stored == [expected]


def test_a_database_not_named_test_is_refused(conn):
    other = psycopg.conninfo.make_conninfo(os.environ["TEST_DATABASE_URL"], dbname="postgres")
    with pytest.raises(RuntimeError, match="must be named 'test'"):
        connect_test_database(other)


def test_several_connections_applying_the_schema_at_once_all_succeed(conn):
    conn.execute("DROP SCHEMA IF EXISTS raw, staging, marts CASCADE")
    conn.execute("DROP EXTENSION IF EXISTS vector CASCADE")
    conn.commit()
    workers = 6

    def apply():
        with psycopg.connect(os.environ["TEST_DATABASE_URL"]) as other:
            raw.apply_schema(other)

    with ThreadPoolExecutor(workers) as pool:
        for future in [pool.submit(apply) for _ in range(workers)]:
            future.result()
    assert conn.execute("SELECT count(*) FROM raw.filings").fetchone() == (0,)


def test_applying_an_up_to_date_schema_takes_no_lock_that_waits_for_a_writer(conn):
    """`python -m src.extraction` holds locks on raw.filings and raw.sections while it writes; a command starting then must not deadlock."""
    conn.execute("SELECT 1")  # open the transaction, so the writers below join it and do not commit
    raw.upsert_filings(conn, [filing_row("0001-a")])
    raw.upsert_sections(conn, [section_row("0001-a", ("10-K", "1"), "some text")])
    with psycopg.connect(os.environ["TEST_DATABASE_URL"], options="-c lock_timeout=1000") as other:
        raw.apply_schema(other)  # raises LockNotAvailable when it waits on the writer for a second
    conn.rollback()


def test_upgrading_an_older_table_while_an_extraction_writes_does_not_deadlock(conn):
    """An extraction writes raw.sections, then raw.filings; the upgrade must take its locks in that order."""
    conn.execute("ALTER TABLE raw.filings DROP COLUMN accepted_at")
    conn.execute("ALTER TABLE raw.sections DROP COLUMN code_version")
    conn.commit()
    conn.execute("SELECT 1")
    conn.execute("INSERT INTO raw.sections (accession_number, section_id, text, word_count) VALUES ('0001-a', '10-K/1', 'x', 1)")

    def upgrade():
        with psycopg.connect(os.environ["TEST_DATABASE_URL"]) as other:
            raw.apply_schema(other)

    with ThreadPoolExecutor(1) as pool:
        future = pool.submit(upgrade)
        for _ in range(100):  # wait until the upgrade is blocked behind the writer
            if conn.execute("SELECT count(*) FROM pg_stat_activity WHERE wait_event_type = 'Lock'").fetchone()[0]:
                break
            time.sleep(0.1)
        time.sleep(1.5)  # longer than deadlock_timeout (1 s): a deadlock would be found and one side cancelled
        try:
            conn.execute(  # the extraction goes on to raw.filings (an old table: no accepted_at yet)
                "INSERT INTO raw.filings (accession_number, cik, form, filing_date, raw_file_path, file_hash, source_url, fetched_at) "
                "VALUES ('0001-a', 1, '10-K', '2001-12-01', 'x', 'h', 'https://example.com/x', now())"
            )
            conn.commit()
        finally:
            conn.rollback()  # on a deadlock, release the locks so the upgrade ends instead of hanging the test
        future.result(timeout=30)
    columns = {tuple(r) for r in conn.execute(
        "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'raw'")}
    assert {("filings", "accepted_at"), ("sections", "code_version")} <= columns


def test_an_older_table_still_gets_its_columns(conn):
    conn.execute("ALTER TABLE raw.filings DROP COLUMN accepted_at")
    conn.execute("ALTER TABLE raw.sections DROP COLUMN code_version")
    conn.commit()
    raw.apply_schema(conn)
    columns = {("filings", "accepted_at"), ("sections", "code_version")}
    found = set(conn.execute(
        "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'raw'"
    ).fetchall())
    assert columns <= found


def test_extraction_failed_is_set_once_removed_by_a_later_success_and_keeps_the_other_flags(conn):
    row = {
        "accession_number": "0001-a", "cik": 1, "form": "10-K", "fiscal_year": 2022, "fiscal_period": "FY",
        "filing_date": date(2023, 3, 1), "accepted_at": None, "raw_file_path": "a.gz", "file_hash": "h",
        "source_url": "https://example.com/x", "fetched_at": datetime(2026, 1, 1, tzinfo=UTC), "quality_flags": ["other"],
    }
    raw.upsert_filings(conn, [row])

    def flags():
        return conn.execute("SELECT quality_flags FROM raw.filings WHERE accession_number = '0001-a'").fetchone()[0]

    raw.set_extraction_failed(conn, "0001-a", True)
    raw.set_extraction_failed(conn, "0001-a", True)
    assert flags() == ["other", "extraction_failed"]  # not twice
    raw.set_extraction_failed(conn, "0001-a", False)
    assert flags() == ["other"]
    raw.set_extraction_failed(conn, "0001-a", False)  # nothing to remove
    assert flags() == ["other"]
