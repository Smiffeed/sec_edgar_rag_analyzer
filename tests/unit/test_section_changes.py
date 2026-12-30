"""Score and align (issue #41): the pieces that need no database."""

import subprocess
import sys

from src.adapters.embedder import MODEL_ID, REVISION
from src.engine.passage_alignment import ALIGNMENT_THRESHOLD
from src.section_changes import align
from src.section_changes.common import Result, input_hash


def test_the_input_hash_depends_on_both_texts_and_on_which_is_which():
    assert input_hash("a", "b") == input_hash("a", "b")
    assert input_hash("a", "b") != input_hash("b", "a")
    assert input_hash("a", "b") != input_hash("a", "c")
    assert len(input_hash("a", "b")) == 64  # SHA-256, hex


def test_the_input_hash_cannot_confuse_where_one_text_ends_and_the_other_starts():
    assert input_hash("ab", "c") != input_hash("a", "bc")
    assert input_hash("", "abc") != input_hash("abc", "")
    assert input_hash("a\0", "b") != input_hash("a", "\0b")
    assert input_hash("1:a", "b") != input_hash("1", "a:b")


def test_the_passage_code_version_covers_the_model_its_revision_and_the_alignment_threshold(monkeypatch):
    version = align.code_version()
    assert MODEL_ID in version and REVISION in version and str(ALIGNMENT_THRESHOLD) in version
    monkeypatch.setattr(align, "ALIGNMENT_THRESHOLD", 0.9)
    assert align.code_version() != version
    monkeypatch.setattr(align, "MODEL_ID", "another/model")
    assert "another/model" in align.code_version()


def test_the_summary_names_the_step_and_lists_every_failure():
    result = Result("scored")
    result.found, result.skipped = 3, 1
    result.done.append("a 10-K/1: 0.5")
    result.failed.append(("b 10-K/7", "ValueError: boom"))
    assert result.summary().splitlines() == [
        "found 3, scored 1, skipped 1, failed 1", "  a 10-K/1: 0.5", "  failed b 10-K/7: ValueError: boom",
    ]


def test_scoring_imports_neither_the_embedder_nor_the_alignment_nor_the_model_library():
    code = (
        "import sys; import src.section_changes.score, src.section_changes.__main__; "
        "bad = [m for m in ('src.adapters.embedder', 'src.section_changes.align', 'sentence_transformers') if m in sys.modules]; "
        "assert not bad, bad"
    )
    subprocess.run([sys.executable, "-c", code], check=True)
