"""Discover and download Filings from saved SEC responses (Mylan: a 10-KT, extra `submissions` file) into a temp folder."""

import gzip
import hashlib
import json
import os
from datetime import UTC, date, datetime

import pytest

from src.ingestion.__main__ import main
from src.ingestion.download import DiskLimit, Result, Settings, _save, run_company
from src.ingestion.sec import document_url, submissions_url
from tests.fakes import (
    MYLAN,
    MYLAN_EXTRA,
    accession,
    document,
    fixture,
    mylan_fake,
    mylan_rows,
)


def settings(tmp_path, **changes):
    return Settings(root=tmp_path / "filings", min_free_gb=0, **changes)  # the machine's free disk must not matter


def run(fake, tmp_path, start=2009, end=None, known=None, rows=None, corrections=None, **changes):
    rows = [] if rows is None else rows
    result = run_company(
        MYLAN, start, end, client=fake.client, settings=settings(tmp_path, **changes),
        known={} if known is None else known, save_row=rows.append,
        save_labels=lambda *correction: corrections.append(correction) if corrections is not None else None,
        now=lambda: datetime(2026, 1, 1, tzinfo=UTC),
    )
    return result, rows


def labels(rows):
    """What the database would hand back as `known`: accession number -> stored (fiscal year, fiscal period)."""
    return {r["accession_number"]: (r["fiscal_year"], r["fiscal_period"]) for r in rows}


def doc_urls(fake):
    return [u for u in fake.urls() if "/Archives/" in u]


def test_stores_each_main_document_once_with_the_row_that_describes_it(tmp_path):
    fake = mylan_fake()
    result, rows = run(fake, tmp_path)
    q1 = next(r for r in rows if r["accession_number"] == accession("10-Q", "2009-03-31"))
    path = tmp_path / "filings" / "69499" / f"{q1['accession_number']}.gz"
    stored = gzip.decompress(path.read_bytes())
    assert stored == b"<html>" + q1["accession_number"].encode() + b" 10-Q</html>"
    source = next(r for r in mylan_rows() if r["accessionNumber"] == q1["accession_number"])
    assert q1 == {
        "accession_number": source["accessionNumber"], "cik": MYLAN, "form": "10-Q", "fiscal_year": 2009, "fiscal_period": "Q1",
        "filing_date": date.fromisoformat(source["filingDate"]), "accepted_at": datetime.fromisoformat(source["acceptanceDateTime"]),
        "raw_file_path": f"69499/{source['accessionNumber']}.gz", "file_hash": hashlib.sha256(stored).hexdigest(),
        "source_url": document_url(MYLAN, source["accessionNumber"], source["primaryDocument"]),
        "fetched_at": datetime(2026, 1, 1, tzinfo=UTC), "quality_flags": [],
    }
    assert q1["accepted_at"].tzinfo is not None
    assert result.found == result.stored == len(rows) == len(list((tmp_path / "filings" / "69499").glob("*.gz")))
    assert not list((tmp_path / "filings").rglob("*.tmp"))
    assert len(doc_urls(fake)) == result.found  # one request per document, nothing else


def test_accepted_at_is_the_utc_time_that_sec_gives(tmp_path):
    _, rows = run(mylan_fake(), tmp_path)
    row = next(r for r in rows if r["accession_number"] == accession("10-K", "2009-12-31"))
    source = next(r for r in mylan_rows() if r["accessionNumber"] == row["accession_number"])["acceptanceDateTime"]
    assert source.endswith("Z") and row["accepted_at"] == datetime.fromisoformat(source).astimezone(UTC)
    assert row["accepted_at"].utcoffset().total_seconds() == 0


def test_only_10k_10k405_and_10q_are_downloaded_as_sec_names_them(tmp_path):
    main_file = fixture("mylan_submissions.json")
    recent = main_file["filings"]["recent"]
    for column, value in zip(
        ("accessionNumber", "filingDate", "reportDate", "acceptanceDateTime", "form", "primaryDocument"),
        ("0000069499-04-000001", "2004-05-20", "2004-03-31", "2004-05-20T12:00:00.000Z", "10-K405", "k405.htm"), strict=True,
    ):
        recent[column].append(value)
    for column, value in zip(recent, ("0000069499-05-000009", "2005-06-01", "2005-03-31", "2005-06-01T12:00:00.000Z", "10-KSB", "ksb.htm"), strict=True):
        recent[column].append(value)
    fake = mylan_fake({submissions_url(MYLAN): json.dumps(main_file).encode(),
                       document_url(MYLAN, "0000069499-04-000001", "k405.htm"): b"<html>405</html>"})
    _result, rows = run(fake, tmp_path, start=2005)
    assert {r["form"] for r in rows} == {"10-K", "10-Q", "10-K405"}
    assert next(r for r in rows if r["form"] == "10-K405")["fiscal_year"] == 2004
    skipped_accessions = {r["accessionNumber"] for r in mylan_rows() if r["form"] in ("10-K/A", "10-Q/A", "10-KT", "10-KT/A")}
    skipped_accessions |= {"0000069499-05-000009"}
    assert skipped_accessions and not {r["accession_number"] for r in rows} & skipped_accessions
    assert not any("ksb.htm" in u for u in fake.urls())


def test_older_filings_come_from_the_extra_submissions_files_when_the_years_need_them(tmp_path):
    fake = mylan_fake()
    _, rows = run(fake, tmp_path, start=2006)  # fiscal years 2005 to the end
    assert submissions_url(MYLAN, MYLAN_EXTRA) in fake.urls()
    assert accession("10-K", "2006-03-31") in {r["accession_number"] for r in rows}
    far = mylan_fake()
    run(far, tmp_path / "far", start=2012)  # older than the extra file needs
    assert submissions_url(MYLAN, MYLAN_EXTRA) not in far.urls()


def test_the_years_are_the_fiscal_years_to_score_plus_the_year_before(tmp_path):
    _, rows = run(mylan_fake(), tmp_path, start=2009, end=2009)
    assert {(r["fiscal_year"], r["form"]) for r in rows} >= {(2008, "10-K"), (2009, "10-K")}
    assert {r["fiscal_year"] for r in rows} == {2008, 2009}
    # the Predecessor year is fetched too: Q1 2008 sits beside Q1 2009
    assert {r["accession_number"] for r in rows} >= {accession("10-Q", "2008-03-31"), accession("10-Q", "2009-03-31")}


def test_a_filing_with_no_fiscal_year_is_stored_and_chosen_by_the_calendar_year_of_its_report_date(tmp_path):
    main_file = fixture("mylan_submissions.json")
    recent = main_file["filings"]["recent"]
    target = recent["form"].index("10-Q")
    recent["reportDate"][target] = ""  # SEC sometimes has none
    fake = mylan_fake({submissions_url(MYLAN): json.dumps(main_file).encode()})
    _, rows = run(fake, tmp_path, start=2009)
    row = next(r for r in rows if r["accession_number"] == recent["accessionNumber"][target])
    assert (row["fiscal_year"], row["fiscal_period"]) == (None, None)


def test_a_main_document_missing_from_sec_comes_from_the_full_submission_without_exhibits(tmp_path):
    main_file = fixture("mylan_submissions.json")
    recent = main_file["filings"]["recent"]
    target = recent["form"].index("10-Q")
    number, recent["primaryDocument"][target] = recent["accessionNumber"][target], ""
    full = (
        b"<SEC-DOCUMENT>\n<DOCUMENT>\n<TYPE>10-Q\n<SEQUENCE>1\n<TEXT>\n<html>main text</html>\n</TEXT>\n</DOCUMENT>\n"
        b"<DOCUMENT>\n<TYPE>EX-31\n<TEXT>\ncertification\n</TEXT>\n</DOCUMENT>\n</SEC-DOCUMENT>"
    )
    fake = mylan_fake({submissions_url(MYLAN): json.dumps(main_file).encode(), document_url(MYLAN, number, ""): full})
    result, rows = run(fake, tmp_path)
    row = next(r for r in rows if r["accession_number"] == number)
    assert gzip.decompress((tmp_path / "filings" / row["raw_file_path"]).read_bytes()) == b"<html>main text</html>"
    assert row["source_url"].endswith(f"/69499/{number}.txt")
    # no block of the right form: the Filing is reported as failed and the rest go on
    fake = mylan_fake({submissions_url(MYLAN): json.dumps(main_file).encode(), document_url(MYLAN, number, ""): full.replace(b"<TYPE>10-Q", b"<TYPE>8-K")})
    result, rows = run(fake, tmp_path / "again")
    assert [a for a, _ in result.failed] == [number] and "no 10-Q document" in result.failed[0][1]
    assert result.stored == result.found - 1


MAIN = b"<html>main text</html>"
FULL = (
    b"<SEC-DOCUMENT>\n<DOCUMENT>\n<TYPE>10-Q\n<SEQUENCE>1\n<TEXT>\n<html>main text</html>\n</TEXT>\n</DOCUMENT>\n"
    b"<DOCUMENT>\n<TYPE>EX-31\n<TEXT>\ncertification\n</TEXT>\n</DOCUMENT>\n</SEC-DOCUMENT>"
)


def source_row(number):
    return next(r for r in mylan_rows() if r["accessionNumber"] == number)


def named_url(number):
    return document_url(MYLAN, number, source_row(number)["primaryDocument"])


def old_filing_fake(named_missing, full=FULL):
    """A fake SEC where one 10-Q's named main document is 404 (or fine) and its full submission file is `full`."""
    number = accession("10-Q", "2009-06-30")
    changes = {document_url(MYLAN, number, ""): full}
    if named_missing:
        changes[named_url(number)] = 404
    return mylan_fake(changes), number


def test_a_404_on_the_named_main_document_takes_it_from_the_full_submission_without_exhibits(tmp_path):
    fake, number = old_filing_fake(True)
    result, rows = run(fake, tmp_path)
    row = next(r for r in rows if r["accession_number"] == number)
    assert gzip.decompress((tmp_path / "filings" / row["raw_file_path"]).read_bytes()) == MAIN
    assert row["source_url"] == document_url(MYLAN, number, "")  # the address the text really came from
    assert row["file_hash"] == hashlib.sha256(MAIN).hexdigest()
    assert result.stored == result.found and not result.failed
    assert fake.urls().index(named_url(number)) < fake.urls().index(document_url(MYLAN, number, ""))
    other = next(r for r in rows if r["accession_number"] != number)  # the others are untouched
    assert other["source_url"] == named_url(other["accession_number"])


def test_the_full_submission_is_not_asked_for_when_the_named_document_exists(tmp_path):
    fake, number = old_filing_fake(False)
    run(fake, tmp_path)
    assert document_url(MYLAN, number, "") not in fake.urls()


@pytest.mark.parametrize("status", [500, 410])
def test_only_a_404_falls_back_to_the_full_submission(tmp_path, status):
    fake, number = old_filing_fake(True)
    fake.routes[named_url(number)] = [status]
    result, _ = run(fake, tmp_path)
    assert [a for a, _ in result.failed] == [number] and f"HTTP {status}" in result.failed[0][1]
    assert document_url(MYLAN, number, "") not in fake.urls()


def test_a_403_on_the_named_document_still_stops_the_step_without_the_fallback(tmp_path):
    fake, number = old_filing_fake(True)
    fake.routes[named_url(number)] = 403
    result, _ = run(fake, tmp_path)
    assert "403" in result.stopped and document_url(MYLAN, number, "") not in fake.urls()


@pytest.mark.parametrize("full, reason", [(404, "full submission"), (FULL.replace(b"<TYPE>10-Q", b"<TYPE>8-K"), "no 10-Q document")])
def test_a_filing_fails_clearly_when_the_full_submission_is_missing_or_has_no_document_of_its_form(tmp_path, full, reason):
    fake, number = old_filing_fake(True, full)
    result, rows = run(fake, tmp_path)
    assert [a for a, _ in result.failed] == [number] and reason in result.failed[0][1]
    assert result.stored == result.found - 1 == len(rows)
    assert not (tmp_path / "filings" / "69499" / f"{number}.gz").exists()


def test_a_rerun_skips_filings_that_are_already_stored(tmp_path):
    fake = mylan_fake()
    first, rows = run(fake, tmp_path)
    known = labels(rows)
    before = len(doc_urls(fake))
    corrections = []
    second, more = run(fake, tmp_path, known=known, corrections=corrections)
    assert not corrections and second.corrected == 0  # nothing is written when nothing changed
    assert (second.found, second.stored, second.skipped) == (first.found, 0, first.found) and not more
    assert len(doc_urls(fake)) == before


@pytest.mark.parametrize("named_missing", [False, True])
def test_a_file_left_by_a_crash_without_its_row_is_fetched_again_so_source_url_and_hash_are_right(tmp_path, named_missing):
    fake, number = old_filing_fake(named_missing)
    leftover = tmp_path / "filings" / "69499" / f"{number}.gz"
    leftover.parent.mkdir(parents=True)
    leftover.write_bytes(gzip.compress(b"left by a crash"))
    result, rows = run(fake, tmp_path)
    row = next(r for r in rows if r["accession_number"] == number)
    stored = gzip.decompress(leftover.read_bytes())
    assert stored == (MAIN if named_missing else document(source_row(number)))
    assert row["file_hash"] == hashlib.sha256(stored).hexdigest()
    assert row["source_url"] == (document_url(MYLAN, number, "") if named_missing else named_url(number))
    assert fake.urls().count(named_url(number)) == 1 and fake.urls().count(document_url(MYLAN, number, "")) == named_missing
    assert result.stored == result.found == len(rows)


def test_a_row_whose_file_is_gone_is_downloaded_again(tmp_path):
    fake = mylan_fake()
    _, rows = run(fake, tmp_path)
    known = labels(rows)
    gone = rows[0]
    (tmp_path / "filings" / gone["raw_file_path"]).unlink()
    result, again = run(fake, tmp_path, known=known)
    assert (result.stored, result.skipped) == (1, result.found - 1)
    assert again[0]["accession_number"] == gone["accession_number"]
    assert (tmp_path / "filings" / gone["raw_file_path"]).exists()


def test_a_filing_that_still_fails_is_reported_and_the_rest_continue(tmp_path):
    bad = next(r for r in mylan_rows() if r["form"] == "10-Q" and r["reportDate"] == "2009-06-30")
    fake = mylan_fake({document_url(MYLAN, bad["accessionNumber"], bad["primaryDocument"]): [500]})
    result, rows = run(fake, tmp_path)
    assert [a for a, _ in result.failed] == [bad["accessionNumber"]] and "HTTP 500" in result.failed[0][1]
    assert result.stored == result.found - 1 == len(rows) and result.stopped is None
    assert not (tmp_path / "filings" / "69499" / f"{bad['accessionNumber']}.gz").exists()
    assert "failed 1" in result.summary() and bad["accessionNumber"] in result.summary()


def test_a_403_in_the_middle_stops_the_step_and_keeps_what_was_stored(tmp_path):
    order = [r for r in mylan_rows() if r["form"] in ("10-K", "10-Q") and r["reportDate"] >= "2008-01-01"]
    third = sorted(order, key=lambda r: r["filingDate"], reverse=True)[2]
    fake = mylan_fake({document_url(MYLAN, third["accessionNumber"], third["primaryDocument"]): 403})
    result, rows = run(fake, tmp_path)
    assert "403" in result.stopped and "contact" in result.stopped
    assert len(rows) == 2 and result.stored == 2
    assert len(doc_urls(fake)) == 3  # nothing was requested after the 403


def test_a_file_name_from_sec_that_leaves_the_folder_is_refused(tmp_path):
    main_file = fixture("mylan_submissions.json")
    recent = main_file["filings"]["recent"]
    recent["primaryDocument"][recent["form"].index("10-Q")] = "../../../escape.htm"
    fake = mylan_fake({submissions_url(MYLAN): json.dumps(main_file).encode()})
    result, _ = run(fake, tmp_path)
    assert len(result.failed) == 1 and "file name" in result.failed[0][1]
    assert not any("escape" in u for u in fake.urls())
    assert [p for p in tmp_path.rglob("*") if p.is_file() and "filings" not in p.parts] == []


def test_the_step_stops_before_downloading_when_raw_files_or_free_disk_cross_their_limits(tmp_path):
    root = tmp_path / "filings"
    root.mkdir()
    (root / "old.gz").write_bytes(b"x" * 1000)
    for changes, message in (({"max_raw_gb": 1e-7}, "RAW_FILES_MAX_GB"), ({"min_free_gb": 1e9}, "DISK_FREE_MIN_GB")):
        fake = mylan_fake()
        with pytest.raises(DiskLimit, match=message):
            run_company(MYLAN, 2009, None, client=fake.client, settings=Settings(root=root, **{"min_free_gb": 0, **changes}),
                        known={}, save_row=lambda row: None, save_labels=None)
        assert not fake.calls


def test_settings_come_from_named_variables_with_the_default_limits():
    assert Settings.from_env({}) == Settings()
    assert (Settings().max_raw_gb, Settings().min_free_gb, str(Settings().root)) == (25, 15, "data/filings")
    custom = Settings.from_env({"FILINGS_ROOT": "/x", "RAW_FILES_MAX_GB": "3", "DISK_FREE_MIN_GB": "2.5"})
    assert (str(custom.root), custom.max_raw_gb, custom.min_free_gb) == ("/x", 3, 2.5)


def test_the_summary_names_each_count_and_failure():
    result = Result(found=5, stored=2, corrected=3, skipped=1, failed=[("0000069499-09-000001", "HTTP 500 for u")], stopped="SEC answered 403")
    assert result.summary().splitlines() == [
        "found 5, stored 2, corrected 3, skipped 1, failed 1", "  failed 0000069499-09-000001: HTTP 500 for u", "stopped: SEC answered 403",
    ]


def test_the_command_fails_with_a_clear_message_when_the_contact_is_missing(capsys):
    code = main(["--cik", "69499", "--start-year", "2020"], env={"DATABASE_URL": "postgresql://unused"})
    assert code == 2 and "COMPANY and EMAIL" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["--cik", "not-a-number", "--start-year", "2020"], env={})



STUB_QUARTERS = (accession("10-Q", "2007-06-30"), accession("10-Q", "2007-09-30"))


@pytest.mark.parametrize("second_start", [2008, 2009])
def test_a_stored_label_is_corrected_when_a_later_listing_shows_the_year_ends_it_lacked(tmp_path, second_start):
    early = mylan_fake(until="2007-11-30")  # the 10-KT of the changed year end is not filed yet
    _, rows = run(early, tmp_path, start=2008)
    stored = labels(rows)
    assert [stored[a] for a in STUB_QUARTERS] == [(2008, "Q1"), (2008, "Q2")]
    full, corrections = mylan_fake(), []
    result, new_rows = run(full, tmp_path, start=second_start, known=stored, rows=[], corrections=corrections)
    assert sorted(corrections) == sorted((a, None, None) for a in STUB_QUARTERS)
    assert result.corrected == 2 and "corrected 2" in result.summary()
    assert all(r["accession_number"] not in STUB_QUARTERS for r in new_rows)  # no row is rewritten, no document fetched again
    assert not [u for u in full.urls() if "/Archives/" in u and any(a.replace("-", "") in u for a in STUB_QUARTERS)]
    assert all(stored[a] == (None, None) for a in STUB_QUARTERS)  # `known` follows the database
    again = []
    result, _ = run(mylan_fake(), tmp_path, start=second_start, known=stored, corrections=again)
    assert result.corrected == 0 and not again  # and the next run finds nothing to correct


def test_a_10q_left_empty_because_its_10k_was_late_is_labelled_by_a_later_run(tmp_path):
    late_10k = accession("10-K", "2008-12-31")
    main_file = fixture("mylan_submissions.json")
    recent = main_file["filings"]["recent"]
    gone = recent["accessionNumber"].index(late_10k)
    late = {name: [v for i, v in enumerate(values) if i != gone] for name, values in recent.items()}
    listed = {**main_file, "filings": {**main_file["filings"], "recent": late}}
    _, rows = run(mylan_fake({submissions_url(MYLAN): json.dumps(listed).encode()}), tmp_path, start=2009)
    stored = labels(rows)
    q1 = accession("10-Q", "2009-03-31")
    assert stored[q1] == (None, None) and late_10k not in stored
    corrections = []
    result, new_rows = run(mylan_fake(), tmp_path, start=2009, known=stored, corrections=corrections)
    assert (q1, 2009, "Q1") in corrections
    assert [r["accession_number"] for r in new_rows] == [late_10k]  # only the late 10-K is new
    assert result.stored == 1 and result.corrected == len(corrections) >= 3


def test_a_filing_outside_both_windows_keeps_its_label(tmp_path):
    early = mylan_fake(until="2007-11-30")
    _, rows = run(early, tmp_path, start=2008)
    stored = labels(rows)
    corrections = []
    run(mylan_fake(), tmp_path, start=2012, known=stored, corrections=corrections)  # its year ends were never read
    assert not corrections


def test_each_save_uses_its_own_temporary_file_in_the_target_folder_and_leaves_none_behind(tmp_path, monkeypatch):
    used = []
    real_replace = os.replace
    monkeypatch.setattr(os, "replace", lambda source, target: (used.append(source), real_replace(source, target))[1])
    _save(tmp_path / "69499" / "a.gz", b"one")
    _save(tmp_path / "69499" / "a.gz", b"two")
    assert len(set(used)) == 2 and all(os.path.dirname(u) == str(tmp_path / "69499") for u in used)
    assert gzip.decompress((tmp_path / "69499" / "a.gz").read_bytes()) == b"two"
    assert [p.name for p in (tmp_path / "69499").iterdir()] == ["a.gz"]


def test_a_failed_write_removes_its_temporary_file_and_leaves_the_old_document(tmp_path, monkeypatch):
    _save(tmp_path / "a.gz", b"old")

    def refuse(source, target):
        raise OSError("disk full")

    monkeypatch.setattr(os, "replace", refuse)
    with pytest.raises(OSError, match="disk full"):
        _save(tmp_path / "a.gz", b"new")
    assert [p.name for p in tmp_path.iterdir()] == ["a.gz"]
    assert gzip.decompress((tmp_path / "a.gz").read_bytes()) == b"old"


def test_the_document_is_flushed_to_disk_before_it_gets_its_final_name(tmp_path, monkeypatch):
    events = []
    real_fsync, real_replace = os.fsync, os.replace
    monkeypatch.setattr(os, "fsync", lambda fd: (events.append("fsync"), real_fsync(fd))[1])
    monkeypatch.setattr(os, "replace", lambda source, target: (events.append("replace"), real_replace(source, target))[1])
    _save(tmp_path / "a.gz", b"x")
    assert events == ["fsync", "replace"]
