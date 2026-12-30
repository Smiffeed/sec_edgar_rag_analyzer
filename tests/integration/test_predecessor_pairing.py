"""Predecessor pairing and Not comparable reasons (issue #11): load `raw`, run dbt once, check the rows."""

from datetime import UTC, date, datetime

import pytest

pytest.importorskip("psycopg", reason="psycopg is not installed (integration dependency group)")

from src.storage import raw
from tests.integration.database import connect_test_database, run_dbt_build

# Accession numbers are "<cik>-<year>-<n>": readable in assertions.


def filing(cik, n, form, year, period, filed, accession=None):
    accession = accession or f"{cik:04d}-{n}"
    return {
        "accession_number": accession, "cik": cik, "form": form, "fiscal_year": year, "fiscal_period": period,
        "filing_date": filed, "accepted_at": None, "raw_file_path": f"{accession}.html.gz", "file_hash": "h",
        "source_url": "https://example.com/x", "fetched_at": datetime(2026, 1, 1, tzinfo=UTC),
        "quality_flags": [],
    }


def section(accession, section_id, pointer=False):
    return {
        "accession_number": accession, "section_id": section_id, "text": "some text",
        "is_pointer": pointer, "word_count": 2, "quality_flags": [],
    }


def d(year, month=3, day=1):
    return date(year, month, day)


FILINGS = [
    # 1: Q2 pairs with last year's Q2, not with this year's Q1
    filing(1, "a", "10-Q", 2023, "Q2", d(2023, 8)),
    filing(1, "b", "10-Q", 2024, "Q1", d(2024, 5)),
    filing(1, "c", "10-Q", 2024, "Q2", d(2024, 8)),
    # 2: 10-K405 counts as 10-K on either side
    filing(2, "a", "10-K", 1999, "FY", d(2000)),
    filing(2, "b", "10-K405", 2000, "FY", d(2001)),
    filing(2, "c", "10-K", 2001, "FY", d(2002)),
    # 3: amendments, 10-KT and 10-KSB are never paired and never a Predecessor
    filing(3, "a", "10-K", 2022, "FY", d(2023)),
    filing(3, "amend", "10-K/A", 2022, "FY", d(2023, 6)),
    filing(3, "b", "10-K", 2023, "FY", d(2024)),
    filing(3, "late-amend", "10-K/A", 2024, "FY", d(2025)),
    filing(3, "q", "10-Q/A", 2023, "Q1", d(2023, 7)),
    filing(3, "kt", "10-KT", 2023, "FY", d(2023, 9)),
    filing(3, "ksb", "10-KSB", 2023, "FY", d(2023, 10)),
    filing(3, "8k", "8-K", 2023, "FY", d(2023, 11)),
    # 4: the only earlier Filing is an amendment, so no Predecessor
    filing(4, "amend", "10-K/A", 2022, "FY", d(2023)),
    filing(4, "b", "10-K", 2023, "FY", d(2024)),
    # 5: a first Filing, with a pointer Section and an Item 1C
    filing(5, "a", "10-K", 2020, "FY", d(2021)),
    # 6: Section reasons
    filing(6, "a", "10-K", 2021, "FY", d(2022)),
    filing(6, "b", "10-K", 2022, "FY", d(2023)),
    # 7: a gap: year N and N-2 only
    filing(7, "a", "10-K", 2020, "FY", d(2021)),
    filing(7, "b", "10-K", 2022, "FY", d(2023)),
    # 8: three originals for one period; earliest date, then lowest accession, wins
    filing(8, "x", "10-K", 2022, "FY", d(2023, 3, 10), accession="0008-1"),
    filing(8, "y", "10-K", 2022, "FY", d(2023, 3, 1), accession="0008-9"),
    filing(8, "z", "10-K", 2022, "FY", d(2023, 3, 1), accession="0008-5"),
    filing(8, "n", "10-K", 2023, "FY", d(2024)),
    # 9: no fiscal period or no fiscal year: no Predecessor, and not duplicates of each other
    filing(9, "a", "10-Q", 2023, None, d(2023, 5)),
    filing(9, "b", "10-Q", 2023, None, d(2023, 6)),
    filing(9, "c", "10-K", None, "FY", d(2024)),
    # 10: same period as company 6, but another company
    filing(10, "a", "10-K", 2023, "FY", d(2024)),
    # 11: an unknown fiscal period value: the accepted_values test warns, the build still passes
    filing(11, "a", "10-Q", 2023, "H1", d(2023, 8)),
    # 12: a Filing with no Sections, whose Predecessor has some
    filing(12, "a", "10-K", 2021, "FY", d(2022)),
    filing(12, "b", "10-K", 2022, "FY", d(2023)),
]

# A Filing needs two scored Sections that pass, or it fails its data quality check (issue #34): most have a second one here.
SECTIONS = [
    section("0003-a", ("10-K", "1")),
    section("0003-a", ("10-K", "7")),
    section("0003-b", ("10-K", "1")),
    section("0003-b", ("10-K", "7")),
    section("0003-amend", ("10-K", "1")),
    section("0005-a", ("10-K", "1")),
    section("0005-a", ("10-K", "7"), pointer=True),
    section("0005-a", ("10-K", "1C")),
    # 6: previous Filing
    section("0006-a", ("10-K", "1")),
    section("0006-a", ("10-K", "1A")),
    section("0006-a", ("10-K", "3"), pointer=True),  # dropped, although it is a pointer
    section("0006-a", ("10-K", "7"), pointer=True),
    section("0006-a", ("10-K", "9A")),
    section("0006-a", ("10-K", "1C")),
    # 6: current Filing
    section("0006-b", ("10-K", "1")),
    section("0006-b", ("10-K", "1A"), pointer=True),
    section("0006-b", ("10-K", "7")),
    section("0006-b", ("10-K", "7A"), pointer=True),  # new, although it is a pointer
    section("0006-b", ("10-K", "9A")),
    section("0006-b", ("10-K", "1C")),
    section("0006-b", ("10-K", "1B")),  # outside the scored set, only here
    section("0001-a", ("10-Q", "II", "1A")),
    section("0001-a", ("10-Q", "I", "2")),
    section("0001-c", ("10-Q", "II", "1A")),
    section("0001-c", ("10-Q", "I", "2")),
    section("0002-b", ("10-K405", "1")),
    section("0002-b", ("10-K405", "7")),
    section("0002-c", ("10-K", "1")),
    section("0002-c", ("10-K", "7")),
    section("0007-b", ("10-K", "1")),
    section("0007-b", ("10-K", "7")),
    section("0008-n", ("10-K", "1")),
    section("0008-n", ("10-K", "7")),
    section("0008-5", ("10-K", "1")),
    section("0008-5", ("10-K", "7")),
    section("0008-1", ("10-K", "1")),
    section("0008-9", ("10-K", "1")),
    section("0009-a", ("10-Q", "I", "2")),
    section("0009-a", ("10-Q", "II", "1")),
    section("0007-a", ("10-K", "3")),  # two years back: must not leak into 0007-b
    section("0007-a", ("10-K", "7")),
    section("0012-a", ("10-K", "1")),
    section("0012-a", ("10-K", "7A"), pointer=True),
    section("0012-a", ("10-K", "1C")),
]


@pytest.fixture(scope="module")
def pairing(database_url):
    with connect_test_database(database_url) as conn:
        raw.upsert_filings(conn, FILINGS)
        raw.upsert_sections(conn, SECTIONS)
        conn.commit()
        output = run_dbt_build(conn)
        predecessors = dict(conn.execute(
            "SELECT accession_number, predecessor_accession_number FROM staging.stg_filing_predecessors"
        ).fetchall())
        changes = {
            (acc, sid): (pred, reason) for acc, sid, pred, reason in conn.execute(
                "SELECT accession_number, section_id, predecessor_accession_number, not_comparable_reason "
                "FROM staging.stg_section_changes"
            )
        }
        return predecessors, changes, output


def test_q2_pairs_with_prior_year_q2(pairing):
    predecessors, _, _ = pairing
    assert predecessors["0001-c"] == "0001-a"
    assert predecessors["0001-b"] is None  # no Q1 of the year before
    assert predecessors["0001-a"] is None


def test_10_k405_counts_as_10_k_on_either_side(pairing):
    predecessors, _, _ = pairing
    assert predecessors["0002-b"] == "0002-a"
    assert predecessors["0002-c"] == "0002-b"
    _, changes, _ = pairing
    assert changes[("0002-c", "10-K/1")] == ("0002-b", None)  # 10-K405 Section stored as 10-K


def test_amendments_and_other_forms_are_skipped(pairing):
    predecessors, changes, _ = pairing
    for accession in ("0003-amend", "0003-late-amend", "0003-q", "0003-kt", "0003-ksb", "0003-8k", "0004-amend"):
        assert accession not in predecessors
    assert all(acc not in {"0003-amend"} for acc, _ in changes)
    assert predecessors["0003-b"] == "0003-a"  # the 10-K/A filed in between is skipped
    assert predecessors["0004-b"] is None  # a 10-K/A is never a Predecessor
    assert changes[("0003-b", "10-K/1")] == ("0003-a", None)


def test_first_filing_has_no_predecessor(pairing):
    predecessors, changes, _ = pairing
    assert predecessors["0005-a"] is None
    assert changes[("0005-a", "10-K/1")] == (None, "no Predecessor")


def test_pointer_section_without_predecessor_is_no_predecessor(pairing):
    _, changes, _ = pairing
    assert changes[("0005-a", "10-K/7")] == (None, "no Predecessor")


def test_section_reasons(pairing):
    _, changes, _ = pairing
    assert {sid: v for (acc, sid), v in changes.items() if acc == "0006-b"} == {
        "10-K/1": ("0006-a", None),
        "10-K/1A": ("0006-a", "pointer Section"),  # pointer in the current Filing
        "10-K/3": ("0006-a", "dropped Section"),  # pointer in the Predecessor, but dropped wins
        "10-K/7": ("0006-a", "pointer Section"),  # pointer in the Predecessor only
        "10-K/7A": ("0006-a", "new Section"),  # pointer, but new wins
        "10-K/9A": ("0006-a", None),
    }


def test_sections_outside_scored_set_give_no_row(pairing):
    _, changes, _ = pairing
    assert not [k for k in changes if k[1] in {"10-K/1C", "10-K/1B"}]


def test_predecessor_gap_is_not_bridged(pairing):
    predecessors, changes, _ = pairing
    assert predecessors["0007-b"] is None
    assert changes[("0007-b", "10-K/1")] == (None, "no Predecessor")


def test_other_company_same_period_is_not_a_predecessor(pairing):
    predecessors, _, _ = pairing
    assert predecessors["0010-a"] is None


def test_two_originals_for_one_period(pairing):
    predecessors, changes, output = pairing
    assert predecessors["0008-5"] is None
    assert predecessors["0008-n"] == "0008-5"
    assert "0008-1" not in predecessors and "0008-9" not in predecessors
    assert [k for k in changes if k[0] in {"0008-1", "0008-9"}] == []
    assert changes[("0008-5", "10-K/1")] == (None, "no Predecessor")
    assert changes[("0008-n", "10-K/1")] == ("0008-5", None)
    assert "WARN 1 unique_stg_comparable_filings_comparison_key" in output  # a warning, not an error


def test_missing_fiscal_period_or_year_has_no_predecessor(pairing):
    predecessors, changes, _ = pairing
    assert predecessors["0009-a"] is None and predecessors["0009-b"] is None and predecessors["0009-c"] is None
    assert changes[("0009-a", "10-Q/I/2")] == (None, "no Predecessor")


def test_unknown_fiscal_period_warns_without_failing_the_build(pairing):
    predecessors, _, output = pairing
    assert predecessors["0011-a"] is None  # still a Filing that can be compared
    assert "WARN 1 accepted_values_stg_filings_fiscal_period" in output


def test_filing_without_sections_drops_every_scored_section_of_its_predecessor(pairing):
    _, changes, _ = pairing
    assert {k: v for k, v in changes.items() if k[0] == "0012-b"} == {
        ("0012-b", "10-K/1"): ("0012-a", "dropped Section"),
        ("0012-b", "10-K/7A"): ("0012-a", "dropped Section"),  # a pointer, but dropped wins
    }


def test_filing_without_predecessor_has_rows_only_for_its_own_sections(pairing):
    predecessors, changes, _ = pairing
    for accession, sections in {"0005-a": {"10-K/1", "10-K/7"}, "0007-b": {"10-K/1", "10-K/7"}}.items():
        assert predecessors[accession] is None
        assert {sid for acc, sid in changes if acc == accession} == sections
