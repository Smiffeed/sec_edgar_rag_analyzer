"""Discover a company's Filings in SEC's `submissions` JSON and store each main document (issue #32).

A Filing is a 10-K, 10-K405 or 10-Q exactly as SEC names the form: amendments, 10-KT and 10-KSB are not.
Each document is stored once, gzipped, at `<cik>/<accession number>.gz` under the root folder; the same
relative path goes into `raw.filings`. The database is reached through `known` and `save_row`, so this
module needs no psycopg.
"""

import gzip
import hashlib
import json
import os
import re
import shutil
import tempfile
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime
from pathlib import Path

from src.ingestion.fiscal import fiscal_labels
from src.ingestion.sec import (
    SecClient,
    SecError,
    SecForbidden,
    SecNotFound,
    document_url,
    submissions_url,
)

FORMS = {"10-K", "10-K405", "10-Q"}
COLUMNS = ("accessionNumber", "form", "filingDate", "reportDate", "acceptanceDateTime", "primaryDocument")
GB = 1024**3


class DiskLimit(Exception):
    pass


@dataclass(frozen=True)
class Settings:
    root: Path = Path("data/filings")
    max_raw_gb: float = 25
    min_free_gb: float = 15

    @classmethod
    def from_env(cls, env: Mapping[str, str]) -> "Settings":
        return cls(
            Path(env.get("FILINGS_ROOT", cls.root)),
            float(env.get("RAW_FILES_MAX_GB", cls.max_raw_gb)),
            float(env.get("DISK_FREE_MIN_GB", cls.min_free_gb)),
        )


@dataclass
class Result:
    found: int = 0
    stored: int = 0
    corrected: int = 0  # stored Filings whose fiscal year or period changed
    skipped: int = 0
    failed: list[tuple[str, str]] = field(default_factory=list)  # (accession number, reason)
    stopped: str | None = None  # why the step stopped before the end, if it did

    def summary(self) -> str:
        lines = [f"found {self.found}, stored {self.stored}, corrected {self.corrected}, skipped {self.skipped}, failed {len(self.failed)}"]
        lines += [f"  failed {accession}: {reason}" for accession, reason in self.failed]
        return "\n".join(lines + ([f"stopped: {self.stopped}"] if self.stopped else []))


def check_disk(settings: Settings) -> None:
    settings.root.mkdir(parents=True, exist_ok=True)
    used = sum(p.stat().st_size for p in settings.root.rglob("*") if p.is_file())
    free = shutil.disk_usage(settings.root).free
    if used > settings.max_raw_gb * GB:
        raise DiskLimit(f"Raw files take {used / GB:.1f} GB, over the limit of {settings.max_raw_gb} GB (RAW_FILES_MAX_GB)")
    if free < settings.min_free_gb * GB:
        raise DiskLimit(f"Only {free / GB:.1f} GB of disk is free, under the minimum of {settings.min_free_gb} GB (DISK_FREE_MIN_GB)")


def _rows(columns: Mapping[str, list[str]]) -> list[dict[str, str]]:
    return [dict(zip(COLUMNS, values, strict=True)) for values in zip(*(columns[c] for c in COLUMNS), strict=True)]


def list_filings(
    client: SecClient, cik: int, start_year: int, end_year: int | None, known: Mapping[str, tuple[int | None, str | None]],
) -> list[dict]:
    """The Filings of fiscal years `start_year - 1` to `end_year`, newest SEC files and older ones alike.

    A stored Filing is also listed when the fiscal year in the database is in the years, even if today's label is not:
    its label has to be corrected.
    """
    main = json.loads(client.get(submissions_url(cik)))
    rows = _rows(main["filings"]["recent"])
    since = f"{start_year - 3}-01-01"  # earlier year ends are not needed to label these Filings
    for extra in main["filings"]["files"]:
        if extra["filingTo"] >= since:
            rows += _rows(json.loads(client.get(submissions_url(cik, extra["name"]))))
    labels = fiscal_labels(rows, main.get("fiscalYearEnd", ""))
    wanted = []
    for row in rows:
        if row["form"] not in FORMS:
            continue
        year, period = labels[row["accessionNumber"]]
        # No fiscal year: the calendar year of the report date (or the filing date) decides, and the Filing is still stored.
        years = (year or int((row["reportDate"] or row["filingDate"])[:4]), known.get(row["accessionNumber"], (None,))[0])
        if any(y and start_year - 1 <= y <= (end_year or 9999) for y in years):
            wanted.append({**row, "fiscal_year": year, "fiscal_period": period})
    return wanted


def main_document(submission: bytes, form: str) -> bytes:
    """The text of the `<DOCUMENT>` of a full submission file whose `<TYPE>` is the Filing's form, without exhibits."""
    for block in re.findall(rb"<DOCUMENT>(.*?)</DOCUMENT>", submission, re.DOTALL):
        kind = re.search(rb"<TYPE>([^\s<]+)", block)
        if kind and kind.group(1).decode("ascii", "replace") == form:
            text = re.search(rb"<TEXT>(.*?)</TEXT>", block, re.DOTALL)
            return text.group(1).strip() if text else block.strip()
    raise SecError(f"The full submission file holds no {form} document")


def _fetch_main(client: SecClient, cik: int, accession: str, primary: str, form: str) -> tuple[str, bytes]:
    """(address, text) of the main document: the named file, or the full submission when there is no name or the name is a 404."""
    url = document_url(cik, accession, primary)
    if primary:
        try:
            return url, client.get(url)
        except SecNotFound:  # some 2000-2001 Filings: `submissions` names a file that does not exist
            url = document_url(cik, accession, "")
            try:
                return url, main_document(client.get(url), form)
            except SecNotFound as error:
                raise SecError(f"Neither the main document nor the full submission file exists ({error})") from error
    return url, main_document(client.get(url), form)


def _save(target: Path, document: bytes) -> None:
    """Write to a temporary file of its own, flush it to disk, then rename: no partial or empty document at the final path."""
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor, temporary = tempfile.mkstemp(dir=target.parent, suffix=".tmp")
    try:
        with os.fdopen(descriptor, "wb") as file:
            os.fchmod(file.fileno(), 0o644)  # readable from containers that mount the folder
            file.write(gzip.compress(document, mtime=0))
            file.flush()
            os.fsync(file.fileno())
        os.replace(temporary, target)
    except BaseException:
        Path(temporary).unlink(missing_ok=True)
        raise


def run_company(
    cik: int, start_year: int, end_year: int | None, *, client: SecClient, settings: Settings,
    known: dict[str, tuple[int | None, str | None]], save_row: Callable[[dict], None],
    save_labels: Callable[[str, int | None, str | None], None], now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> Result:
    """Store the main document of each Filing and save one row per Filing.

    `known` maps the accession numbers that have a row to their stored (fiscal year, fiscal period). A stored Filing whose
    label is now different is not downloaded again: `save_labels` corrects its two label columns and nothing else.
    """
    check_disk(settings)
    result = Result()
    try:
        filings = list_filings(client, cik, start_year, end_year, known)
        result.found = len(filings)
        for filing in filings:
            accession, form = filing["accessionNumber"], filing["form"]
            path = f"{cik}/{accession}.gz"
            target = settings.root / path
            label = (filing["fiscal_year"], filing["fiscal_period"])
            if accession in known and target.exists():
                if known[accession] == label:
                    result.skipped += 1
                else:
                    save_labels(accession, *label)
                    known[accession] = label
                    result.corrected += 1
                continue
            try:
                # A file without its row (crash) is fetched again: it does not say which address it came from.
                url, document = _fetch_main(client, cik, accession, filing["primaryDocument"], form)
                _save(target, document)
            except SecError as error:
                result.failed.append((accession, str(error)))
                continue
            accepted = filing["acceptanceDateTime"]  # SEC's "Z" is real UTC (wiki/pages/filing-download.md)
            save_row({
                "accession_number": accession, "cik": cik, "form": form,
                "fiscal_year": label[0], "fiscal_period": label[1],
                "filing_date": date.fromisoformat(filing["filingDate"]),
                "accepted_at": datetime.fromisoformat(accepted) if accepted else None,
                "raw_file_path": path, "file_hash": hashlib.sha256(document).hexdigest(), "source_url": url,
                "fetched_at": now(), "quality_flags": [],
            })
            known[accession] = label
            result.stored += 1
    except SecForbidden as error:
        result.stopped = str(error)
    return result
