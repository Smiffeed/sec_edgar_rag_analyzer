"""Stored Filings -> src.extraction -> raw.sections -> dbt -> compare_filings -> raw.change_scores (issue #33)."""

import json
import shutil
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

pytest.importorskip("psycopg", reason="psycopg is not installed (integration dependency group)")
pytest.importorskip("edgar", reason="edgartools is not installed (dependency group extraction)")

from src.engine.filing_comparison import Filing, compare_filings
from src.extraction import __main__ as step
from src.extraction.sections import CODE_VERSION, Section, Split
from src.storage import raw
from tests.integration.database import run_dbt_build

FIXTURES = Path(__file__).parents[1] / "fixtures" / "filings"
CIK = 1000228
OLD, NEW = "0000000001-23-000001", "0000000001-24-000001"  # the 10-Ks of 2022 and 2023, trimmed (not SEC's numbers)


def filing_row(accession, year, form="10-K", period="FY"):
    return {
        "accession_number": accession, "cik": CIK, "form": form, "fiscal_year": year, "fiscal_period": period,
        "filing_date": date(year + 1, 2, 28) if period == "FY" else date(year, 5, 1), "accepted_at": None,
        "raw_file_path": f"{CIK}/{accession}.gz", "file_hash": "h", "source_url": "https://example.com/x",
        "fetched_at": datetime(2026, 1, 1, tzinfo=UTC), "quality_flags": [],
    }


def store(root, accession, fixture="hsic-10k-2022.htm.gz"):
    target = root / str(CIK) / f"{accession}.gz"  # the fixtures are gzipped documents, as `src.ingestion` stores them
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(FIXTURES / fixture, target)


def section_ids(conn, accession):
    return {s for (s,) in conn.execute("SELECT section_id FROM raw.sections WHERE accession_number = %s", (accession,))}


def texts(conn, accession):
    rows = conn.execute("SELECT section_id, text FROM raw.sections WHERE accession_number = %s", (accession,))
    return {tuple(section_id.split("/")): text for section_id, text in rows}


def run(conn, database_url, root):
    conn.commit()  # an open read would block the ALTER TABLE that main runs
    return step.main(["--cik", str(CIK)], env={"DATABASE_URL": database_url, "FILINGS_ROOT": str(root)})


# (name, form, period, Predecessor fixture and year, Filing fixture and year, scored Section id -> reason or None when scored)
# IBM's 10-Q for Q1 2011 is split wrongly in both of its scored Sections (see the known-limit tests in
# tests/unit/test_section_extraction.py): both fail their quality check, so the Filing fails and nothing is scored.
PAIRS = [
    ("Henry Schein 10-K", "10-K", "FY", ("hsic-10k-2022.htm.gz", 2022), ("hsic-10k-2023.htm.gz", 2023),
     {"1": None, "1A": None, "3": None, "7": None, "7A": None, "9A": None}),
    ("IBM 10-K, Items 3, 7 and 7A only point to the annual report", "10-K", "FY",
     ("ibm-10k-fy2010.htm.gz", 2010), ("ibm-10k-fy2011.htm.gz", 2011),
     {"1": None, "1A": None, "3": "pointer Section", "7": "pointer Section", "7A": "pointer Section", "9A": None}),
    ("Snap-on 10-K405 in plain text", "10-K405", "FY", ("snapon-10k405-fy2000.txt.gz", 2000), ("snapon-10k405-fy2001.txt.gz", 2001),
     {"1": None, "3": "pointer Section", "7": "pointer Section"}),
    ("IBM 10-Q", "10-Q", "Q1", ("ibm-10q-2010q1.htm.gz", 2010), ("ibm-10q-2011q1.htm.gz", 2011),
     {"I/2": "failed quality check", "II/1": "failed quality check"}),
    # the Predecessor has no Item 2 heading, so one scored Section only and it fails: I/2 is missing from a failed Filing
    ("Snap-on 10-Q in plain text, no Item 2 heading in the Predecessor", "10-Q", "Q1",
     ("snapon-10q-2000q1.txt.gz", 2000), ("snapon-10q-2001q1.txt.gz", 2001), {"I/2": "failed quality check", "I/3": None}),
]


@pytest.mark.parametrize(("name", "form", "period", "old", "new", "reasons"), PAIRS, ids=[p[0] for p in PAIRS])
def test_two_stored_filings_reach_a_change_score(conn, database_url, tmp_path, name, form, period, old, new, reasons):
    (old_file, old_year), (new_file, new_year) = old, new
    store(tmp_path, OLD, old_file)
    store(tmp_path, NEW, new_file)
    raw.upsert_filings(conn, [filing_row(OLD, old_year, form, period), filing_row(NEW, new_year, form, period)])
    assert run(conn, database_url, tmp_path) == 0
    assert conn.execute("SELECT DISTINCT code_version FROM raw.sections").fetchall() == [(CODE_VERSION,)]

    # one Filing of two may fail its quality check here (50%): only the reasons are looked at, not the stop at 20%
    run_dbt_build(conn, "--vars", json.dumps({"error_failed_filings_percent": 100}))
    paired = {
        section_id: reason for section_id, reason in conn.execute(
            "SELECT section_id, not_comparable_reason FROM staging.stg_section_changes WHERE accession_number = %s "
            "AND predecessor_accession_number = %s", (NEW, OLD),
        )
    }
    prefix = "10-K/" if form != "10-Q" else "10-Q/"
    assert paired == {prefix + k: v for k, v in reasons.items()}

    changes = compare_filings(Filing(NEW, form, texts(conn, NEW)), Filing(OLD, form, texts(conn, OLD)))
    raw.upsert_change_scores(conn, [
        {"accession_number": c.accession_number, "section_id": c.section_id, "predecessor_accession_number": OLD,
         "change_score": c.change_score, "code_version": CODE_VERSION, "input_hash": "h"}
        for c in changes
    ])
    scores = dict(conn.execute("SELECT section_id, change_score FROM raw.change_scores").fetchall())
    scorable = {prefix + section_id for section_id, reason in reasons.items() if reason is None}
    assert scorable <= set(scores)
    assert all(0 <= score <= 1 for score in scores.values())
    if name == "Henry Schein 10-K":
        assert {"10-K/1C"} <= section_ids(conn, NEW) and 0 < scores["10-K/7"] < 1  # 1C is new in 2023, MD&A changed


def test_a_damaged_and_a_missing_file_are_reported_and_do_not_stop_the_good_ones(conn, database_url, tmp_path, capsys):
    store(tmp_path, "0000000001-21-000001")
    store(tmp_path, "0000000001-22-000001")
    store(tmp_path, "0000000001-22-000002")
    (tmp_path / str(CIK) / "0000000001-22-000001.gz").write_bytes(b"not gzip at all")
    (tmp_path / str(CIK) / "0000000001-22-000002.gz").unlink()
    raw.upsert_filings(conn, [
        filing_row("0000000001-21-000001", 2021), {**filing_row("0000000001-22-000001", 2022), "quality_flags": ["other"]},
        filing_row("0000000001-22-000002", 2022, form="10-Q", period="Q1"), filing_row(NEW, 2023),
    ])
    store(tmp_path, NEW, "hsic-10k-2023.htm.gz")
    raw.replace_sections(conn, "0000000001-22-000001", [
        {"section_id": ("10-K", "1"), "text": "left by an older run", "is_pointer": False, "word_count": 5, "quality_flags": []},
    ], "old")
    conn.commit()

    assert run(conn, database_url, tmp_path) == 1
    out = capsys.readouterr().out
    assert "failed 2" in out and "0000000001-22-000001" in out and "0000000001-22-000002" in out
    assert "extracted 2" in out
    assert len(section_ids(conn, "0000000001-21-000001")) > 15 and len(section_ids(conn, NEW)) > 15
    assert section_ids(conn, "0000000001-22-000001") == set() == section_ids(conn, "0000000001-22-000002")  # none kept
    flags = dict(conn.execute("SELECT accession_number, quality_flags FROM raw.filings").fetchall())
    assert flags["0000000001-22-000001"] == ["other", "extraction_failed"]  # marked, and the flag it had stays
    assert flags["0000000001-22-000002"] == ["extraction_failed"]
    assert flags["0000000001-21-000001"] == flags[NEW] == []  # extracted: not marked
    conn.commit()
    run_dbt_build(conn, "--vars", json.dumps({"error_failed_filings_percent": 100}))  # 2 of 4 failed here: only the status matters
    statuses = dict(conn.execute("SELECT accession_number, status FROM staging.stg_filing_quality").fetchall())
    assert statuses["0000000001-22-000001"] == "failed"  # dbt tells a failed Filing from one not extracted yet
    assert statuses["0000000001-21-000001"] == statuses[NEW] == "passed"
    conn.commit()


def test_a_later_success_removes_the_extraction_failed_flag_and_keeps_the_others(conn, database_url, tmp_path):
    raw.upsert_filings(conn, [{**filing_row(OLD, 2022), "quality_flags": ["other"]}])
    (tmp_path / str(CIK)).mkdir()
    (tmp_path / str(CIK) / f"{OLD}.gz").write_bytes(b"not gzip at all")
    assert run(conn, database_url, tmp_path) == 1
    assert conn.execute("SELECT quality_flags FROM raw.filings").fetchone() == (["other", "extraction_failed"],)

    store(tmp_path, OLD)  # the file is replaced by a good one
    assert run(conn, database_url, tmp_path) == 0
    assert conn.execute("SELECT quality_flags FROM raw.filings").fetchone() == (["other"],)
    assert len(section_ids(conn, OLD)) > 15


def test_a_connection_lost_between_the_two_writes_leaves_nothing_half_done_and_the_next_run_clears_the_flag(
    conn, database_url, tmp_path, monkeypatch,
):
    import psycopg

    raw.upsert_filings(conn, [filing_row(OLD, 2022)])
    (tmp_path / str(CIK)).mkdir()
    (tmp_path / str(CIK) / f"{OLD}.gz").write_bytes(b"not gzip at all")
    assert run(conn, database_url, tmp_path) == 1
    assert conn.execute("SELECT quality_flags FROM raw.filings").fetchone() == (["extraction_failed"],)

    store(tmp_path, OLD)  # the file is replaced by a good one, then the connection is lost between the two writes
    real = raw.set_extraction_failed

    def lost(*args, **kwargs):
        raise psycopg.OperationalError("connection lost")

    monkeypatch.setattr(raw, "set_extraction_failed", lost)
    assert run(conn, database_url, tmp_path) == 1
    assert section_ids(conn, OLD) == set()  # the Sections were rolled back with the flag: not new Sections with a stale flag
    assert conn.execute("SELECT quality_flags FROM raw.filings").fetchone() == (["extraction_failed"],)

    monkeypatch.setattr(raw, "set_extraction_failed", real)
    assert run(conn, database_url, tmp_path) == 0  # still no Section of this version: split again
    assert conn.execute("SELECT quality_flags FROM raw.filings").fetchone() == ([],)
    assert len(section_ids(conn, OLD)) > 15


def test_a_filing_downloaded_again_loses_its_flags_and_is_marked_again_by_the_next_failure(conn, database_url, tmp_path):
    raw.upsert_filings(conn, [{**filing_row(OLD, 2022), "quality_flags": ["other"]}])
    (tmp_path / str(CIK)).mkdir()
    (tmp_path / str(CIK) / f"{OLD}.gz").write_bytes(b"not gzip at all")
    assert run(conn, database_url, tmp_path) == 1
    assert conn.execute("SELECT quality_flags FROM raw.filings").fetchone() == (["other", "extraction_failed"],)

    raw.upsert_filings(conn, [filing_row(OLD, 2022)])  # what a new download writes: no flags at all
    conn.commit()
    assert conn.execute("SELECT quality_flags FROM raw.filings").fetchone() == ([],)  # "not extracted" until extracted again

    assert run(conn, database_url, tmp_path) == 1  # no Section of this version: split again, fails again
    assert conn.execute("SELECT quality_flags FROM raw.filings").fetchone() == (["extraction_failed"],)


def test_a_rerun_skips_current_filings_and_a_new_code_version_replaces_every_section(conn, database_url, tmp_path, monkeypatch, capsys):
    store(tmp_path, OLD)
    raw.upsert_filings(conn, [filing_row(OLD, 2022)])
    assert run(conn, database_url, tmp_path) == 0
    before = section_ids(conn, OLD)
    assert len(before) > 15
    capsys.readouterr()
    assert run(conn, database_url, tmp_path) == 0
    assert capsys.readouterr().out.startswith("found 1, extracted 0, skipped 1, failed 0")

    fewer = Split({("10-K", "1"): Section("only business now", False)}, ["x"])
    monkeypatch.setattr(step, "CODE_VERSION", "2+test")
    monkeypatch.setattr(step, "split_filing", lambda document, form: fewer)
    assert run(conn, database_url, tmp_path) == 0
    assert section_ids(conn, OLD) == {"10-K/1"}  # none left from the older version
    assert conn.execute("SELECT code_version, text FROM raw.sections").fetchall() == [("2+test", "only business now")]


def test_applying_the_schema_adds_code_version_to_a_table_that_lacks_it(conn):
    conn.execute("ALTER TABLE raw.sections DROP COLUMN code_version")
    conn.commit()
    raw.apply_schema(conn)
    raw.apply_schema(conn)
    assert conn.execute(
        "SELECT column_default FROM information_schema.columns WHERE table_schema = 'raw' AND table_name = 'sections' "
        "AND column_name = 'code_version'"
    ).fetchone() == ("''::text",)


def test_a_lost_connection_still_ends_with_the_summary_and_a_non_zero_exit(conn, database_url, tmp_path, monkeypatch, capsys):
    import psycopg

    store(tmp_path, OLD)
    raw.upsert_filings(conn, [filing_row(OLD, 2022)])

    def lost(*args, **kwargs):
        raise psycopg.OperationalError("connection lost")

    monkeypatch.setattr(raw, "replace_sections", lost)
    assert run(conn, database_url, tmp_path) == 1
    out = capsys.readouterr().out
    assert out.startswith("found 1, extracted 0, skipped 0, failed 1") and "its older Sections could not be removed" in out
