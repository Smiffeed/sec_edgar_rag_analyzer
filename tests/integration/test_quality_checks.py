"""Quality checks (issue #34): flags in `raw` -> dbt -> failed Sections and Filings, Not comparable reasons, warnings, the stop.

Two dbt runs on one dataset (limits as committed), then the share of failed Filings at exactly 5%, exactly 20%, 4 failed above
20% (warns) and exactly 5 failed above 20% (stops): a build, two tests, a build.
"""

import json
import re
from datetime import UTC, date, datetime

import pytest

pytest.importorskip("psycopg", reason="psycopg is not installed (integration dependency group)")

from src.storage import raw
from tests.integration.database import connect_test_database, run_dbt, run_dbt_build

TEN_K = ("1", "1A", "3", "7", "7A", "9A")


def filing(accession, cik, form, year, period, flags=()):
    return {
        "accession_number": accession, "cik": cik, "form": form, "fiscal_year": year, "fiscal_period": period,
        "filing_date": date(year + 1, 3, 1), "accepted_at": None, "raw_file_path": f"{accession}.gz", "file_hash": "h",
        "source_url": "https://example.com/x", "fetched_at": datetime(2026, 1, 1, tzinfo=UTC), "quality_flags": list(flags),
    }


def section(accession, section_id, words=100, flags=(), pointer=False):
    return {
        "accession_number": accession, "section_id": section_id, "text": " ".join(["word"] * words), "is_pointer": pointer,
        "word_count": words, "quality_flags": list(flags),
    }


def good(accession, form="10-K", items=TEN_K):
    return [section(accession, (form, item)) for item in items]


def read(conn, query):
    rows = conn.execute(query).fetchall()
    conn.commit()  # an open transaction would block the next dbt run from replacing the views
    return rows


FILINGS, SECTIONS = [], []


def add(accession, cik, year, sections, form="10-K", period="FY", flags=()):
    FILINGS.append(filing(accession, cik, form, year, period, flags))
    SECTIONS.extend(sections)


# 1: every failing flag, and a warning flag, one Section each: only 9A passes, so the Filing fails too
add("1-21", 1, 2021, good("1-21"))
add("1-22", 1, 2022, [
    section("1-22", ("10-K", "1"), words=0), section("1-22", ("10-K", "1A"), flags=["duplicate_section_id"]),
    section("1-22", ("10-K", "3"), flags=["later_item_heading"]), section("1-22", ("10-K", "7"), flags=["no_start_heading"]),
    section("1-22", ("10-K", "7A"), flags=["no_end_heading"]), section("1-22", ("10-K", "9A"), flags=["not_located"]),
])
# 2: one failed Section in a Filing that passes; the next year's Section Change has a failed Predecessor Section
add("2-21", 2, 2021, good("2-21"))
add("2-22", 2, 2022, [section("2-22", ("10-K", "1"), words=0)] + good("2-22", items=TEN_K[1:]))
add("2-23", 2, 2023, good("2-23"))
# 3: a failed Predecessor Filing (one Section, no Item 1 or 7) with one good Section
add("3-21", 3, 2021, [section("3-21", ("10-K", "3"))])
add("3-22", 3, 2022, good("3-22"))
# 4: extraction failed (no Sections, flag in raw.filings)
add("4-21", 4, 2021, [], flags=["extraction_failed", "other_flag"])
add("4-22", 4, 2022, good("4-22"))
# 5: not extracted yet (no Sections, no flag): neither passed nor failed; its neighbours are not failed either
add("5-21", 5, 2021, good("5-21"))
add("5-22", 5, 2022, [])
add("5-23", 5, 2023, good("5-23"))
# 6: no Item 1 and no Item 7 although 3 Sections pass; 9: exactly 2 Sections pass, with Item 7: passes
add("6-22", 6, 2022, good("6-22", items=("1A", "3", "7A")))
add("9-22", 9, 2022, good("9-22", items=("7", "9A")))
# 10, 11: a 10-Q needs 2 Sections too, but no Item 1 or 7
add("10-22", 10, 2022, good("10-22", "10-Q", ("I/2", "II/1")), form="10-Q", period="Q1")
add("11-22", 11, 2022, good("11-22", "10-Q", ("I/2",)), form="10-Q", period="Q1")
# 8: warnings only: 49 words warns, 50 does not, a short pointer does not; exactly 5 times as long does not, 5.01 does;
# a Section of the Predecessor missing from a Filing that passed
add("8-21", 8, 2021, [
    section("8-21", ("10-K", "1")), section("8-21", ("10-K", "1A"), words=49), section("8-21", ("10-K", "3"), words=50),
    section("8-21", ("10-K", "7")), section("8-21", ("10-K", "7A"), words=100), section("8-21", ("10-K", "9A"), words=10, pointer=True),
])
add("8-22", 8, 2022, [
    section("8-22", ("10-K", "1")), section("8-22", ("10-K", "1A"), words=49), section("8-22", ("10-K", "3"), words=50),
    section("8-22", ("10-K", "7"), words=500), section("8-22", ("10-K", "7A"), words=501),
])
# enough passing Filings that the failed ones are between 5% and 20%
for n in range(18):
    add(f"f{n}-22", 100 + n, 2022, good(f"f{n}-22"))


def sections_of(rows):
    return {(a, s): (passed, failing, warning) for a, s, passed, failing, warning in rows}


@pytest.fixture(scope="module")
def built(database_url):
    with connect_test_database(database_url) as conn:
        raw.upsert_filings(conn, FILINGS)
        raw.upsert_sections(conn, SECTIONS)
        conn.commit()
        result = run_dbt(conn, "build")
        yield {
            "result": result,
            "sections": sections_of(read(
                conn, "SELECT accession_number, section_id, passed, failing_flags, warning_flags FROM staging.stg_section_quality"
            )),
            "filings": {r[0]: r[1:] for r in read(
                conn, "SELECT accession_number, status, failure_reasons, scored_sections_found, scored_sections_passed, "
                "scored_sections_failed FROM staging.stg_filing_quality"
            )},
            "changes": {(a, s): reason for a, s, reason in read(
                conn, "SELECT accession_number, section_id, not_comparable_reason FROM staging.stg_section_changes"
            )},
        }


def test_the_build_with_warnings_succeeds(built):
    assert built["result"].returncode == 0, built["result"].stdout[-3000:]


def test_empty_duplicate_later_item_and_boundary_flags_each_fail_a_section_and_a_warning_flag_does_not(built):
    sections = built["sections"]
    assert sections[("1-22", "10-K/1")] == (False, [], [])  # 0 words
    for item, flag in (("1A", "duplicate_section_id"), ("3", "later_item_heading"), ("7", "no_start_heading"), ("7A", "no_end_heading")):
        assert sections[("1-22", f"10-K/{item}")] == (False, [flag], [])
    assert sections[("1-22", "10-K/9A")] == (True, [], ["not_located"])
    assert sections[("8-21", "10-K/9A")][0]  # a pointer Section can pass


def test_a_filing_fails_for_each_of_its_three_reasons_and_not_at_the_limit(built):
    filings = built["filings"]
    assert filings["1-22"] == ("failed", ["too few scored Sections passed"], 6, 1, 5)
    assert filings["3-21"] == ("failed", ["too few scored Sections passed", "no Item 1 or Item 7 found"], 1, 1, 0)
    assert filings["4-21"] == ("failed", ["extraction failed"], 0, 0, 0)
    assert filings["6-22"] == ("failed", ["no Item 1 or Item 7 found"], 3, 3, 0)  # 3 pass, but neither Item 1 nor Item 7
    assert filings["9-22"] == ("passed", [], 2, 2, 0)  # exactly 2 pass, with Item 7
    assert filings["10-22"][0] == "passed" and filings["11-22"][:2] == ("failed", ["too few scored Sections passed"])
    assert filings["2-22"] == ("passed", [], 6, 5, 1)  # one failed Section does not fail the Filing


def test_a_filing_not_extracted_yet_is_neither_passed_nor_failed(built):
    assert built["filings"]["5-22"] == ("not extracted", [], 0, 0, 0)
    assert built["changes"][("5-22", "10-K/1")] == "dropped Section"  # not "failed quality check"
    assert built["changes"][("5-23", "10-K/1")] == "new Section"


def test_all_section_changes_of_a_failed_filing_are_not_comparable(built):
    changes = built["changes"]
    assert {changes[("1-22", f"10-K/{i}")] for i in TEN_K} == {"failed quality check"}
    assert {changes[("4-22", f"10-K/{i}")] for i in TEN_K} == {"failed quality check"}  # its Predecessor failed, no Sections


def test_a_section_or_its_predecessor_section_that_failed_is_not_comparable(built):
    changes = built["changes"]
    assert changes[("2-22", "10-K/1")] == "failed quality check"
    assert changes[("2-23", "10-K/1")] == "failed quality check"  # the Predecessor Section failed
    assert {changes[("2-22", f"10-K/{i}")] for i in TEN_K[1:]} == {None}
    assert {changes[("2-23", f"10-K/{i}")] for i in TEN_K[1:]} == {None}


def test_a_failed_predecessor_still_acts_as_predecessor_and_its_good_section_is_compared(built):
    changes = built["changes"]
    assert changes[("3-22", "10-K/3")] is None  # good on both sides
    assert {changes[("3-22", f"10-K/{i}")] for i in TEN_K if i != "3"} == {"failed quality check"}  # missing on a failed side
    assert changes[("4-22", "10-K/1")] == "failed quality check"  # nothing falls back two years


def test_no_predecessor_comes_before_failed_quality_check(built):
    changes = built["changes"]
    assert {r for (a, _), r in changes.items() if a in {"3-21", "11-22"}} == {"no Predecessor"}  # failed Filings with none
    assert changes[("1-21", "10-K/1")] == "no Predecessor"


def test_each_warning_warns_without_stopping_the_build(built):
    out = built["result"].stdout
    for name, rows in {"warn_short_section": 2, "warn_section_length_change": 1, "warn_suspected_missing_section": 1,
                       "warn_section_flags": 1}.items():
        assert f"WARN {rows} {name}" in out, name  # 49 words twice; 5.01 times; 8-22 lacks 9A; not_located once
    assert re.search(r"WARN \S+ failed_filing_share", out)  # 5 of 35 Filings failed: above 5%, below 20%


# --- the share of failed Filings ---------------------------------------------------------------------------------------------
def test_the_share_of_failed_filings_warns_above_5_and_stops_the_build_above_20_with_at_least_5_failed(database_url):
    with connect_test_database(database_url) as conn:
        raw.upsert_filings(conn, [filing(f"s{n}", 200 + n, "10-K", 2022, "FY") for n in range(20)])
        raw.upsert_sections(conn, [s for n in range(20) for s in good(f"s{n}")])
        conn.commit()

        def fail(count):
            for n in range(count):
                raw.set_extraction_failed(conn, f"s{n}", True)
            conn.commit()

        fail(1)  # 1 of 20: exactly 5%
        out = run_dbt_build(conn)
        assert "PASS failed_filing_share" in out

        fail(4)  # exactly 20%, 4 failed: warns, the build goes on
        result = run_dbt(conn, "test", "--select", "failed_filing_share")
        assert result.returncode == 0 and re.search(r"WARN \S+ failed_filing_share", result.stdout), result.stdout[-2000:]

        def remove(names):
            conn.execute("DELETE FROM raw.filings WHERE accession_number = ANY(%s)", (names,))
            conn.commit()

        def warns(*dbt_args):
            result = run_dbt(conn, "test", "--select", "failed_filing_share", *dbt_args)
            assert result.returncode == 0 and re.search(r"WARN \S+ failed_filing_share", result.stdout), result.stdout[-2000:]

        remove([f"s{n}" for n in range(10, 20)])  # the models are views: 4 of 10 = 40%, above 20% but 4 failed: warns, never stops
        warns()
        warns("--vars", json.dumps({"error_failed_filings_percent": 20.5}))  # a decimal limit does not let 4 failed stop it either

        raw.upsert_filings(conn, [filing(f"s{n}", 200 + n, "10-K", 2022, "FY") for n in range(20, 35)])
        raw.upsert_sections(conn, [s for n in range(20, 35) for s in good(f"s{n}")])
        fail(5)  # 5 of 25: exactly 20% with exactly 5 failed: the share is not above the limit, so it warns
        conn.commit()
        warns()
        remove([f"s{n}" for n in range(20, 35)])

        # 5 of 10 = 50%: exactly 5 failed and above 20%
        result = run_dbt(conn, "build")
        assert result.returncode != 0
        assert re.search(r"FAIL \d+ failed_filing_share", result.stdout), result.stdout[-2500:]
        for model in ("stg_section_changes", "stg_section_changes_to_align", "stg_alert_gate"):
            assert re.search(rf"SKIP relation staging\.{model}\b", result.stdout), model  # the models after it do not run
        assert not re.search(r"SKIP relation staging\.stg_filing_quality\b", result.stdout)  # the one it tests did


def test_a_stored_flag_that_the_seed_does_not_know_stops_the_build(database_url):
    with connect_test_database(database_url) as conn:
        raw.upsert_filings(conn, [filing("u1", 300, "10-K", 2022, "FY")])
        raw.upsert_sections(conn, [section("u1", ("10-K", "1"), flags=["a_new_flag_nobody_seeded"]), *good("u1")[1:]])
        conn.commit()
        result = run_dbt(conn, "build")
        assert result.returncode != 0
        assert re.search(r"FAIL \d+ section_flags_known", result.stdout), result.stdout[-2500:]
