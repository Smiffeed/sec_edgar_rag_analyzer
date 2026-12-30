from datetime import UTC, date, datetime

import pytest

pytest.importorskip("psycopg", reason="psycopg is not installed (integration dependency group)")

from src.engine.filing_comparison import Filing, compare_filings
from src.storage import raw


def filing_row(accession, form="10-K"):
    return {
        "accession_number": accession, "cik": 320193, "form": form, "fiscal_year": 2001,
        "fiscal_period": "FY", "filing_date": date(2001, 12, 1), "raw_file_path": f"{accession}.html.gz",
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
