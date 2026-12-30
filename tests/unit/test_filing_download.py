"""Discover and download Filings from saved SEC responses (Mylan: a 10-KT, extra `submissions` file) into a temp folder."""

import gzip
import hashlib
import json
from datetime import UTC, date, datetime

import pytest

from src.ingestion.__main__ import main
from src.ingestion.download import DiskLimit, Result, Settings, run_company
from src.ingestion.sec import document_url, submissions_url
from tests.fakes import MYLAN, MYLAN_EXTRA, accession, fixture, mylan_fake, mylan_rows


def settings(tmp_path, **changes):
    return Settings(root=tmp_path / "filings", min_free_gb=0, **changes)  # the machine's free disk must not matter


def run(fake, tmp_path, start=2009, end=None, known=None, rows=None, **changes):
    rows = [] if rows is None else rows
    result = run_company(
        MYLAN, start, end, client=fake.client, settings=settings(tmp_path, **changes),
        known=set() if known is None else known, save_row=rows.append,
        now=lambda: datetime(2026, 1, 1, tzinfo=UTC),
    )
    return result, rows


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


def test_a_rerun_skips_filings_that_are_already_stored(tmp_path):
    fake = mylan_fake()
    first, rows = run(fake, tmp_path)
    known = {r["accession_number"] for r in rows}
    before = len(doc_urls(fake))
    second, more = run(fake, tmp_path, known=known)
    assert (second.found, second.stored, second.skipped) == (first.found, 0, first.found) and not more
    assert len(doc_urls(fake)) == before


def test_a_crash_between_the_file_and_the_row_is_repaired_by_the_rerun_without_a_new_request(tmp_path):
    fake = mylan_fake()
    saved = []

    def crash_on_third(row):
        if len(saved) == 2:
            raise RuntimeError("crash")
        saved.append(row)

    with pytest.raises(RuntimeError):
        run_company(MYLAN, 2009, None, client=fake.client, settings=settings(tmp_path), known=set(), save_row=crash_on_third)
    crashed = len(doc_urls(fake))
    result, rows = run(fake, tmp_path, known={r["accession_number"] for r in saved})
    assert result.stored == result.found - 2 and result.skipped == 2
    assert len(doc_urls(fake)) == crashed + result.found - 3  # the third file was already on disk
    row = next(r for r in rows if r["accession_number"] not in {s["accession_number"] for s in saved})
    stored = gzip.decompress((tmp_path / "filings" / row["raw_file_path"]).read_bytes())
    assert row["file_hash"] == hashlib.sha256(stored).hexdigest()


def test_a_row_whose_file_is_gone_is_downloaded_again(tmp_path):
    fake = mylan_fake()
    _, rows = run(fake, tmp_path)
    known = {r["accession_number"] for r in rows}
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
                        known=set(), save_row=lambda row: None)
        assert not fake.calls


def test_settings_come_from_named_variables_with_the_default_limits():
    assert Settings.from_env({}) == Settings()
    assert (Settings().max_raw_gb, Settings().min_free_gb, str(Settings().root)) == (25, 15, "data/filings")
    custom = Settings.from_env({"FILINGS_ROOT": "/x", "RAW_FILES_MAX_GB": "3", "DISK_FREE_MIN_GB": "2.5"})
    assert (str(custom.root), custom.max_raw_gb, custom.min_free_gb) == ("/x", 3, 2.5)


def test_the_summary_names_each_count_and_failure():
    result = Result(found=5, stored=2, skipped=1, failed=[("0000069499-09-000001", "HTTP 500 for u")], stopped="SEC answered 403")
    assert result.summary().splitlines() == [
        "found 5, stored 2, skipped 1, failed 1", "  failed 0000069499-09-000001: HTTP 500 for u", "stopped: SEC answered 403",
    ]


def test_the_command_fails_with_a_clear_message_when_the_contact_is_missing(capsys):
    code = main(["--cik", "69499", "--start-year", "2020"], env={"DATABASE_URL": "postgresql://unused"})
    assert code == 2 and "COMPANY and EMAIL" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        main(["--cik", "not-a-number", "--start-year", "2020"], env={})

