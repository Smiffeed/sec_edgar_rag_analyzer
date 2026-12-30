"""`align`: write `raw.passages` for the Section Changes dbt says to align (issue #41). No LLM, no cost.

Reads `staging.stg_section_changes_to_align` (can be scored, score at or above the score threshold: dbt decides, ADR 0002) and
applies no threshold itself. Passages carry the `input_hash` of the Change Score they were made for, which is what the alert gate
counts. The embedder is injected; the command passes the real one, which loads its model on first use.
"""

import psycopg

from src.adapters.embedder import MODEL_ID, REVISION
from src.engine.passage_alignment import ALIGNMENT_THRESHOLD, Embedder, align_passages
from src.section_changes.common import (
    Result,
    StopRun,
    input_hash,
    require_autocommit,
    run_each,
    section_texts,
    section_tuple,
)
from src.storage import raw

ALIGN_CODE_VERSION = "2"  # raise by hand when the alignment, or what is stored with it, changes


def code_version() -> str:
    """Also covers the model, its revision and the alignment threshold: changing any of them aligns again."""
    return f"{ALIGN_CODE_VERSION}+{MODEL_ID}@{REVISION}+threshold-{ALIGNMENT_THRESHOLD}"


def run(conn: psycopg.Connection, embedder: Embedder) -> Result:
    """Align each Section Change whose passages are missing or were made from other texts or with other code."""
    require_autocommit(conn)
    # shortcut: a Section Change that gave no passages has nothing stored to compare, so it is aligned again on every run;
    # keep a marker row if that ever costs real time.
    section_changes = conn.execute(
        "SELECT change.accession_number, change.section_id, change.predecessor_accession_number, score.input_hash, "
        "stored.input_hash, stored.code_version "
        "FROM staging.stg_section_changes_to_align AS change "
        "INNER JOIN raw.change_scores AS score ON score.accession_number = change.accession_number "
        "AND score.section_id = change.section_id "
        "LEFT JOIN LATERAL (SELECT passage.input_hash, passage.code_version FROM raw.passages AS passage "
        "WHERE passage.accession_number = change.accession_number AND passage.section_id = change.section_id LIMIT 1) AS stored "
        "ON true ORDER BY change.accession_number, change.section_id"
    ).fetchall()
    loaded = False  # the model is loaded by the first call, so nothing is loaded when every Section Change is up to date

    def embed(sentences: list[str]):
        nonlocal loaded
        try:
            vectors = embedder(sentences)
        except (ImportError, OSError) as error:
            if loaded:
                raise  # the model works: this is an error of this Section Change only
            raise StopRun(
                "cannot load the embedder: install the `embeddings` group (uv run --group embeddings ...) or check the model "
                f"cache; no Section Change can be aligned ({type(error).__name__}: {str(error)[:150]})"
            ) from error
        loaded = True
        return vectors

    def work(row: tuple) -> str | None:
        accession, section_id, predecessor, score_hash, *stored = row
        text, predecessor_text = section_texts(conn, accession, predecessor, section_id)
        digest = input_hash(text, predecessor_text)
        if digest != score_hash:
            raise ValueError("the text changed since its Change Score was made: score it again")
        version = code_version()
        if stored == [digest, version]:
            return None
        alignment = align_passages(text, predecessor_text, embed, alignment_threshold=ALIGNMENT_THRESHOLD)
        raw.replace_passages(conn, accession, section_tuple(section_id), [
            {"kind": p.kind, "current_text": p.current_text, "predecessor_text": p.predecessor_text,
             "word_count": p.word_count, "code_version": version, "input_hash": digest}
            for p in alignment.passages
        ])
        return f"{accession} {section_id}: {len(alignment.passages)} passages, {alignment.word_count} changed words"

    return run_each("aligned", section_changes, work)
