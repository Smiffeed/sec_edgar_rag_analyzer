"""`score`: write `raw.change_scores` for the Section Changes dbt says can be scored (issue #41). No model, no cost.

Python repeats no dbt rule: it reads `staging.stg_section_changes` where `not_comparable_reason` is null (ADR 0002) and scores
each with `change_score`. Imports neither the embedder nor the alignment.
"""

import psycopg

from src.engine.filing_comparison import change_score
from src.section_changes.common import (
    Result,
    input_hash,
    require_autocommit,
    run_each,
    section_texts,
    section_tuple,
)
from src.storage import raw

SCORE_CODE_VERSION = "1"  # raise by hand when the scoring, or what is stored with it, changes


def run(conn: psycopg.Connection) -> Result:
    """Score each Section Change whose stored Change Score is missing or made from other texts, another Predecessor or another code."""
    require_autocommit(conn)
    section_changes = conn.execute(
        "SELECT change.accession_number, change.section_id, change.predecessor_accession_number, "
        "stored.predecessor_accession_number, stored.input_hash, stored.code_version "
        "FROM staging.stg_section_changes AS change "
        "LEFT JOIN raw.change_scores AS stored ON stored.accession_number = change.accession_number "
        "AND stored.section_id = change.section_id "
        "WHERE change.not_comparable_reason IS NULL ORDER BY change.accession_number, change.section_id"
    ).fetchall()

    def work(row: tuple) -> str | None:
        accession, section_id, predecessor, *stored = row
        text, predecessor_text = section_texts(conn, accession, predecessor, section_id)
        digest = input_hash(text, predecessor_text)
        if stored == [predecessor, digest, SCORE_CODE_VERSION]:
            return None
        value = change_score(text, predecessor_text)
        raw.upsert_change_scores(conn, [{
            "accession_number": accession, "section_id": section_tuple(section_id), "predecessor_accession_number": predecessor,
            "change_score": value, "code_version": SCORE_CODE_VERSION, "input_hash": digest,
        }])
        return f"{accession} {section_id}: {value:.3f}"

    return run_each("scored", section_changes, work)
