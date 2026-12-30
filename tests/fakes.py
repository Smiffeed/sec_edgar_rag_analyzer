"""Saved SEC responses and a fake SEC for tests: no network, and a clock that moves only when the code sleeps."""

import json
from pathlib import Path

from src.ingestion.download import COLUMNS
from src.ingestion.sec import SecClient, document_url, submissions_url

FIXTURES = Path(__file__).parent / "fixtures" / "sec"
MYLAN = 69499  # changed its year end in 2007 (10-KT); older Filings sit in an extra `submissions` file
MYLAN_EXTRA = "CIK0000069499-submissions-001.json"


def fixture(name):
    return json.loads((FIXTURES / name).read_text())


def rows_of(columns):
    return [dict(zip(COLUMNS, values, strict=True)) for values in zip(*(columns[c] for c in COLUMNS), strict=True)]


def mylan_rows():
    return rows_of(fixture("mylan_submissions.json")["filings"]["recent"]) + rows_of(fixture("mylan_submissions_001.json"))


def accession(form, report_date):
    return next(r["accessionNumber"] for r in mylan_rows() if r["form"] == form and r["reportDate"] == report_date)


def document(row):
    return f"<html>{row['accessionNumber']} {row['form']}</html>".encode()


class FakeSec:
    """`routes` maps a URL to bytes, a status, (status, headers), an exception, or a list of these used in order."""

    def __init__(self, routes=None):
        self.routes, self.calls, self.sleeps, self.now = dict(routes or {}), [], [], 0.0
        self.client = SecClient("Test Company test@invalid.example", self.fetch, lambda: self.now, self.sleep)

    def sleep(self, seconds):
        self.sleeps.append(seconds)
        self.now += seconds

    def fetch(self, url, headers, timeout):
        self.calls.append((url, dict(headers), self.now))
        route = self.routes.get(url, 404)
        if isinstance(route, list):
            route = route.pop(0) if len(route) > 1 else route[0]
        if isinstance(route, Exception):
            raise route
        if isinstance(route, int):
            return route, {}, b""
        if isinstance(route, tuple):
            return route[0], route[1], b""
        return 200, {}, route

    def urls(self):
        return [url for url, _, _ in self.calls]


def cut(columns, until):
    """The columns of a `submissions` file as SEC would have had them on `until`: only rows filed up to then."""
    keep = [i for i, filed in enumerate(columns["filingDate"]) if until is None or filed <= until]
    return {name: [values[i] for i in keep] for name, values in columns.items()}


def mylan_fake(changes=None, until=None):
    """Mylan's two saved `submissions` files (cut at `until`) and an invented document for every row; `changes` replace routes."""
    main_file, extra = fixture("mylan_submissions.json"), fixture("mylan_submissions_001.json")
    main_file["filings"]["recent"] = cut(main_file["filings"]["recent"], until)
    routes = {
        submissions_url(MYLAN): json.dumps(main_file).encode(),
        submissions_url(MYLAN, MYLAN_EXTRA): json.dumps(cut(extra, until)).encode(),
    }
    for row in mylan_rows():
        if row["form"] in ("10-K", "10-Q"):
            routes[document_url(MYLAN, row["accessionNumber"], row["primaryDocument"])] = document(row)
    return FakeSec({**routes, **(changes or {})})
