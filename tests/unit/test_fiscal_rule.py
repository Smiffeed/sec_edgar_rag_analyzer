"""Fiscal year and period: one rule for every year, on saved real SEC rows and a few made-up ones."""

import pytest

from src.ingestion.fiscal import fiscal_labels, month_index
from tests.fakes import fixture, mylan_rows, rows_of


def row(accession, form, filed, report):
    return {"accessionNumber": accession, "form": form, "filingDate": filed, "reportDate": report}


def test_report_dates_move_to_the_nearest_month_end():
    ends = {"2021-01-02": "2020-12", "2022-01-01": "2021-12", "2023-12-30": "2023-12", "2019-02-02": "2019-01",
            "2024-09-28": "2024-09", "2024-10-03": "2024-09", "2024-03-31": "2024-03", "2024-02-29": "2024-02"}
    for day, month in ends.items():
        index = month_index(day)
        assert f"{index // 12}-{index % 12 + 1:02d}" == month, day


def test_a_52_53_week_company_ending_around_1_january_gets_one_period_per_year_and_pairs_every_year():
    rows = rows_of(fixture("kellanova_submissions.json")["filings"]["recent"])  # year ends 2019-12-28 ... 2022-01-01
    labels = fiscal_labels(rows, "1228")
    by_report = {r["reportDate"]: labels[r["accessionNumber"]] for r in rows}
    assert by_report["2021-01-02"] == (2020, "FY")
    assert by_report["2022-01-01"] == (2021, "FY")
    assert by_report["2021-04-03"] == (2021, "Q1")
    assert by_report["2021-10-02"] == (2021, "Q3")
    assert len(set(labels.values())) == len(labels)  # no two Filings for one period


def test_a_changed_year_end_labels_around_the_transition_and_leaves_the_cut_short_quarters_empty():
    rows = mylan_rows()
    labels = fiscal_labels(rows, "1231")
    by_report = {(r["form"], r["reportDate"]): labels.get(r["accessionNumber"]) for r in rows}
    assert by_report[("10-K", "2007-03-31")] == (2007, "FY")
    assert by_report[("10-Q", "2006-09-30")] == (2007, "Q2")
    assert by_report[("10-Q", "2007-06-30")] == (None, None)  # Q1 of a year that the 10-KT cut short
    assert by_report[("10-Q", "2007-09-30")] == (None, None)
    assert ("10-KT", "2007-12-31") not in {k for k, v in by_report.items() if v}  # a 10-KT gets no label itself
    assert by_report[("10-Q", "2008-03-31")] == (2008, "Q1")
    assert by_report[("10-K", "2008-12-31")] == (2008, "FY")
    assert by_report[("10-Q", "2009-09-30")] == (2009, "Q3")
    labelled = [v for v in labels.values() if v != (None, None)]
    assert len(set(labelled)) == len(labelled)


def test_a_10q_with_no_earlier_10k_uses_the_next_10k_then_secs_year_end():
    rows = [row("a", "10-Q", "1995-03-13", "1995-01-29"), row("b", "10-Q", "1995-06-12", "1995-04-30"),
            row("c", "10-K", "1995-10-26", "1995-07-31"), row("d", "10-Q", "1995-12-10", "1995-10-31")]
    assert fiscal_labels(rows) == {"a": (1995, "Q2"), "b": (1995, "Q3"), "c": (1995, "FY"), "d": (1996, "Q1")}
    only_quarters = [row("a", "10-Q", "2020-05-05", "2020-03-31"), row("b", "10-Q", "2020-08-05", "2020-06-30")]
    assert fiscal_labels(only_quarters, "0925") == {"a": (2020, "Q2"), "b": (2020, "Q3")}
    assert fiscal_labels(only_quarters, "") == {"a": (None, None), "b": (None, None)}


def test_when_the_rule_cannot_decide_both_stay_empty():
    rows = [
        row("k", "10-K", "2020-02-20", "2019-12-31"),
        row("q5", "10-Q", "2020-06-01", "2020-05-31"),          # 5 months after the year end
        row("same", "10-Q", "2020-04-30", "2020-04-30"),        # report date is the filing date
        row("late", "10-Q", "2022-04-30", "2020-03-31"),        # report date more than a year before the filing
        row("none", "10-Q", "2020-04-30", ""),
        row("badk", "10-K", "2021-03-01", "2021-03-01"),
    ]
    labels = fiscal_labels(rows, "1231")
    assert labels["k"] == (2019, "FY")
    assert all(labels[a] == (None, None) for a in ("q5", "same", "late", "none", "badk"))


def test_a_month_between_year_ends_is_empty_after_a_missing_10k():
    rows = [row("k", "10-K", "2018-02-20", "2017-12-31"), row("q", "10-Q", "2019-05-05", "2019-03-31")]
    assert fiscal_labels(rows)["q"] == (None, None)  # 15 months after the last year end


@pytest.mark.parametrize("report", ["2019-03-31", "2019-04-02", "2019-03-30"])
def test_52_53_week_quarter_ends_land_on_the_same_month(report):
    rows = [row("k", "10-K", "2019-02-20", "2018-12-31"), row("q", "10-Q", "2019-05-20", report)]
    assert fiscal_labels(rows)["q"] == (2019, "Q1")
