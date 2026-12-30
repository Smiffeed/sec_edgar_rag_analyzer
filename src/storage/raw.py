"""The only writer of the `raw` schema (ADR 0002). Every load is an upsert on the natural key.

Rows are dicts keyed by column name. `section_id` is the engine's tuple; it is stored as text
(folded, joined with "/") by `section_id_text`, so callers never build the text form themselves.

Each writer commits only when the connection has no transaction open. If the caller already has
one open, the writer joins it and the caller must commit, or the rows are lost.
"""

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

import psycopg
from psycopg import sql

from src.storage.section_id import section_id_text

# table -> (columns, key columns); also the allow-list for the identifiers used in the SQL below.
TABLES: dict[str, tuple[tuple[str, ...], tuple[str, ...]]] = {
    "filings": (
        ("accession_number", "cik", "form", "fiscal_year", "fiscal_period", "filing_date",
         "accepted_at", "raw_file_path", "file_hash", "source_url", "fetched_at", "quality_flags"),
        ("accession_number",),
    ),
    "sections": (
        ("accession_number", "section_id", "text", "is_pointer", "word_count", "quality_flags"),
        ("accession_number", "section_id"),
    ),
    "change_scores": (
        ("accession_number", "section_id", "predecessor_accession_number", "change_score",
         "code_version", "input_hash"),
        ("accession_number", "section_id"),
    ),
    "passages": (
        ("accession_number", "section_id", "position", "kind", "current_text", "predecessor_text",
         "word_count", "code_version", "input_hash"),
        ("accession_number", "section_id", "position"),
    ),
}


def apply_schema(conn: psycopg.Connection) -> None:
    """Create the `vector` extension, the `raw` schema and its tables; safe to run again."""
    conn.execute((Path(__file__).parent / "schema.sql").read_text())
    conn.commit()


def _insert(
    conn: psycopg.Connection, table: str, rows: Iterable[Mapping[str, Any]], *, upsert: bool,
    extra_columns: tuple[str, ...] = (),
) -> None:
    columns, key = TABLES[table]
    columns += extra_columns
    rows = [dict(row) for row in rows]
    for row in rows:
        if "section_id" in row:
            row["section_id"] = section_id_text(row["section_id"])
    # Same key order in every load, so two overlapping loads cannot lock rows in opposite orders.
    rows.sort(key=lambda row: tuple(row[k] for k in key))
    query = sql.SQL("INSERT INTO raw.{} ({}) VALUES ({})").format(
        sql.Identifier(table),
        sql.SQL(", ").join(map(sql.Identifier, columns)),
        sql.SQL(", ").join(map(sql.Placeholder, columns)),
    )
    if upsert:
        query += sql.SQL(" ON CONFLICT ({}) DO UPDATE SET {}").format(
            sql.SQL(", ").join(map(sql.Identifier, key)),
            sql.SQL(", ").join(
                sql.SQL("{0} = EXCLUDED.{0}").format(sql.Identifier(c)) for c in columns if c not in key
            ),
        )
    with conn.cursor() as cur:
        cur.executemany(query, rows)  # a missing column raises; nothing is written


def upsert_filings(conn: psycopg.Connection, rows: Iterable[Mapping[str, Any]]) -> None:
    with conn.transaction():
        _insert(conn, "filings", rows, upsert=True)


def update_filing_labels(
    conn: psycopg.Connection, accession_number: str, fiscal_year: int | None, fiscal_period: str | None
) -> None:
    """Correct the fiscal year and period of a stored Filing; every other column of its row stays as written."""
    with conn.transaction():
        conn.execute(
            "UPDATE raw.filings SET fiscal_year = %s, fiscal_period = %s WHERE accession_number = %s",
            (fiscal_year, fiscal_period, accession_number),
        )


def upsert_sections(conn: psycopg.Connection, rows: Iterable[Mapping[str, Any]]) -> None:
    with conn.transaction():
        _insert(conn, "sections", rows, upsert=True)


def upsert_change_scores(conn: psycopg.Connection, rows: Iterable[Mapping[str, Any]]) -> None:
    with conn.transaction():
        _insert(conn, "change_scores", rows, upsert=True)


def replace_passages(
    conn: psycopg.Connection,
    accession_number: str,
    section_id: tuple[str, ...],
    passages: Iterable[Mapping[str, Any]],
) -> None:
    """Replace the whole passage set of one Section Change in one transaction (no stale rows)."""
    section_text = section_id_text(section_id)
    rows = [
        {**p, "accession_number": accession_number, "section_id": section_id, "position": i}
        for i, p in enumerate(passages)
    ]
    with conn.transaction():
        conn.execute(
            "DELETE FROM raw.passages WHERE accession_number = %s AND section_id = %s",
            (accession_number, section_text),
        )
        _insert(conn, "passages", rows, upsert=False)


def replace_sections(
    conn: psycopg.Connection, accession_number: str, sections: Iterable[Mapping[str, Any]], code_version: str
) -> None:
    """Replace all Sections of one Filing in one transaction; none is left from an earlier run (none given: all go)."""
    rows = [{**s, "accession_number": accession_number, "code_version": code_version} for s in sections]
    with conn.transaction():
        conn.execute("DELETE FROM raw.sections WHERE accession_number = %s", (accession_number,))
        _insert(conn, "sections", rows, upsert=False, extra_columns=("code_version",))


def set_extraction_failed(conn: psycopg.Connection, accession_number: str, failed: bool) -> None:
    """Mark a Filing whose extraction failed with the flag `extraction_failed` (a later success removes it); other flags stay."""
    with conn.transaction():
        conn.execute(
            "UPDATE raw.filings SET quality_flags = array_remove(quality_flags, 'extraction_failed') "
            "|| CASE WHEN %s THEN ARRAY['extraction_failed'] ELSE ARRAY[]::text[] END WHERE accession_number = %s",
            (failed, accession_number),
        )
