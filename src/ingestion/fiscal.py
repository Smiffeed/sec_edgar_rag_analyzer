"""Fiscal year and period of a Filing, by one rule for every year (see wiki/pages/filing-download.md).

A report date is moved to the nearest month end. The company's year ends are the report dates of its own
10-K, 10-K405 and 10-KT. A fiscal year is named by the calendar year in which it ends. A 10-K is `FY`;
a 10-Q is `Q1`, `Q2` or `Q3` when it ends 3, 6 or 9 months after the last year end, else it has no label.
"""

import calendar
from collections.abc import Iterable, Mapping
from datetime import date

YEAR_END_FORMS = {"10-K", "10-K405", "10-KT"}
QUARTERS = {3: "Q1", 6: "Q2", 9: "Q3"}
NONE = (None, None)


def month_index(day: str) -> int:
    """Months since year 0 of the month end nearest to an ISO date."""
    d = date.fromisoformat(day)
    index = d.year * 12 + d.month - 1
    return index if calendar.monthrange(d.year, d.month)[1] - d.day < d.day else index - 1


def _usable(row: Mapping[str, str]) -> int | None:
    """Month index of the report date; None when it is missing, not before the filing date or over a year before it.

    SEC data holds such dates (a report date equal to the filing date, a year typed wrongly).
    """
    report = row["reportDate"]
    if not report or not 0 < (date.fromisoformat(row["filingDate"]) - date.fromisoformat(report)).days <= 366:
        return None
    return month_index(report)


def fiscal_labels(
    rows: Iterable[Mapping[str, str]], sec_year_end: str = ""
) -> dict[str, tuple[int | None, str | None]]:
    """Map accession number -> (fiscal year, fiscal period) for each 10-K, 10-K405 and 10-Q in `rows`.

    `rows` are SEC `submissions` rows (accessionNumber, form, filingDate, reportDate) of one company;
    `sec_year_end` is SEC's `fiscalYearEnd` ("MMDD"), used only when the company has no 10-K at all.
    """
    rows = list(rows)
    months = {r["accessionNumber"]: _usable(r) for r in rows}
    year_ends = sorted({months[r["accessionNumber"]] for r in rows if r["form"] in YEAR_END_FORMS} - {None})
    sec_month = month_index(f"2001-{sec_year_end[:2]}-{sec_year_end[2:]}") % 12 if len(sec_year_end) == 4 else None
    labels = {}
    for r in rows:
        month, form = months[r["accessionNumber"]], r["form"]
        if form in ("10-K", "10-K405"):
            labels[r["accessionNumber"]] = NONE if month is None else (month // 12, "FY")
        elif form == "10-Q":
            labels[r["accessionNumber"]] = _quarter(month, year_ends, sec_month)
    return labels


def _quarter(month: int | None, year_ends: list[int], sec_month: int | None) -> tuple[int | None, str | None]:
    if month is None:
        return NONE
    earlier = [e for e in year_ends if e <= month]
    later = [e for e in year_ends if e > month]
    if earlier:
        anchor = earlier[-1]
    elif later:
        anchor = later[0] - 12
    elif sec_month is not None:
        anchor = month - (month - sec_month) % 12
    else:
        return NONE
    # The next year end comes before a full year has passed: the company changed its year end, so the quarter is undecided.
    if later and later[0] < anchor + 12:
        return NONE
    period = QUARTERS.get(month - anchor)
    return ((anchor + 12) // 12, period) if period else NONE
