"""`python -m src.extraction --cik <cik>`: split a company's stored Filings into Sections and write `raw.sections` (issue #33).

Needs DATABASE_URL; reads only `<FILINGS_ROOT>/<raw_file_path>` (default data/filings), never the network. A Filing with no
Sections of the current code version is split again; its Sections are replaced in one transaction, one commit per Filing.
Exits non-zero when a Filing failed.
"""

import argparse
import gzip
import os
import sys
import time
from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path

from src.extraction.sections import CODE_VERSION, split_filing
from src.ingestion.sec import cik_number


@dataclass
class Result:
    found: int = 0
    skipped: int = 0  # already split by this code version
    extracted: list[str] = field(default_factory=list)  # one line per Filing: Sections, dropped keys, seconds
    failed: list[tuple[str, str]] = field(default_factory=list)  # (accession number, reason)

    def summary(self) -> str:
        lines = [f"found {self.found}, extracted {len(self.extracted)}, skipped {self.skipped}, failed {len(self.failed)}"]
        lines += [f"  {line}" for line in self.extracted]
        return "\n".join(lines + [f"  failed {accession}: {reason}" for accession, reason in self.failed])


def run_filings(
    filings: Iterable[tuple[str, str, str, bool]], root: Path, save: Callable[[str, list[dict], bool], None],
) -> Result:
    """`filings` holds (accession number, form, raw file path, already split by this code version).

    `save(accession, rows, failed)` replaces the Sections of the Filing and marks it failed or not (flag `extraction_failed`
    in raw.filings.quality_flags, so dbt can tell it from a Filing not extracted yet). A Filing that fails is saved with no
    rows, so no Section of an older run is left, and the others go on. When that save fails too (a lost connection) the
    reason says so and the mark is not written; the run still ends with its summary and a non-zero exit.
    """
    result = Result()
    for accession, form, path, current in filings:
        result.found += 1
        if current:
            result.skipped += 1
            continue
        started = time.monotonic()
        try:
            split = split_filing(gzip.decompress((root / path).read_bytes()).decode("utf-8", "replace"), form)
            rows = [
                {"section_id": section_id, "text": s.text, "is_pointer": s.is_pointer, "word_count": s.word_count,
                 "quality_flags": list(s.quality_flags)}
                for section_id, s in split.sections.items()
            ]
            save(accession, rows, False)
        except Exception as error:  # noqa: BLE001  one Filing must not stop the others, whatever edgartools raises
            reason = f"{type(error).__name__}: {error}"[:300] + f" (file {path})"
            try:
                save(accession, [], True)
            except Exception as again:  # noqa: BLE001  a lost connection: say so, and still end with the summary
                reason += f"; its older Sections could not be removed or the failure marked: {type(again).__name__}: {again}"[:300]
            result.failed.append((accession, reason))
            continue
        dropped = f", dropped {', '.join(split.dropped)}" if split.dropped else ""
        result.extracted.append(f"{accession} {form}: {len(rows)} Sections{dropped}, {time.monotonic() - started:.1f} s")
    return result


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] = os.environ) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.extraction")
    parser.add_argument("--cik", type=cik_number, required=True)
    args = parser.parse_args(argv)
    import psycopg  # only here, so the rest of the package imports without it

    from src.storage import raw

    with psycopg.connect(env["DATABASE_URL"]) as conn:
        raw.apply_schema(conn)  # adds raw.sections.code_version to an older table
        filings = conn.execute(
            "SELECT f.accession_number, f.form, f.raw_file_path, EXISTS ("
            "SELECT 1 FROM raw.sections s WHERE s.accession_number = f.accession_number AND s.code_version = %s) "
            "FROM raw.filings f WHERE f.cik = %s ORDER BY f.filing_date, f.accession_number",
            (CODE_VERSION, args.cik),
        ).fetchall()
        conn.commit()  # no open transaction, so each replace below commits by itself

        def save(accession: str, rows: list[dict], failed: bool) -> None:
            with conn.transaction():  # both writes or neither: no new Sections with a stale mark
                raw.replace_sections(conn, accession, rows, CODE_VERSION)
                raw.set_extraction_failed(conn, accession, failed)

        result = run_filings(filings, Path(env.get("FILINGS_ROOT", "data/filings")), save)
    print(result.summary())
    return 1 if result.failed else 0


if __name__ == "__main__":
    sys.exit(main())
