"""Score and align (issue #41): the pieces that need no database."""

import subprocess
import sys

import pytest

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
        "bad = [m for m in ('src.adapters.embedder', 'src.section_changes.align', 'sentence_transformers', "
        "'src.section_changes.annotate', 'src.adapters.openrouter', 'src.engine.alert_annotation', 'src.storage.llm_ledger') if m in sys.modules]; "
        "assert not bad, bad"
    )
    subprocess.run([sys.executable, "-c", code], check=True)


def test_a_missing_database_url_and_a_refused_connection_each_give_one_clear_line_and_exit_1(capsys):
    from src.section_changes.__main__ import main

    assert main(["score"], {}) == 1
    assert capsys.readouterr().out.splitlines() == ["failed: DATABASE_URL is not set"]
    assert main(["align"], {"DATABASE_URL": "postgresql://nobody:x@127.0.0.1:1/none?connect_timeout=2"}) == 1
    lines = capsys.readouterr().out.splitlines()
    assert len(lines) == 1 and lines[0].startswith("failed: database connection: ")


def test_found_is_the_number_listed_also_when_the_run_ends_early():
    from src.section_changes.common import LOST_CONNECTION, run_each

    def work(row):
        raise LOST_CONNECTION[0]("gone")

    result = run_each("scored", [("a", "1"), ("a", "2"), ("a", "3")], work)
    assert (result.found, result.skipped, len(result.done), len(result.failed)) == (3, 0, 0, 1)


# --- annotate (issue #42) -------------------------------------------------------------------------------------------------
LLM_ENV = {
    "DATABASE_URL": "postgresql://nobody:x@127.0.0.1:1/none?connect_timeout=2",
    "LLM_MODEL": "openai/gpt-4o-mini", "LLM_INPUT_PRICE_PER_MILLION": "0.15", "LLM_OUTPUT_PRICE_PER_MILLION": "0.60",
}


def test_the_free_run_needs_the_model_and_the_prices_but_no_key(capsys):
    from src.section_changes.__main__ import main

    assert main(["annotate"], {"DATABASE_URL": LLM_ENV["DATABASE_URL"]}) == 1
    (line,) = capsys.readouterr().out.splitlines()
    assert line.startswith("failed: Missing environment variables: LLM_MODEL") and "LLM_API_KEY" not in line
    assert main(["annotate"], LLM_ENV) == 1  # model and prices are enough to go on to the database, which is refused here
    assert capsys.readouterr().out.startswith("failed: database connection: ")


def test_the_paid_run_also_needs_the_key_and_says_so_before_it_connects(capsys):
    from src.section_changes.__main__ import main

    assert main(["annotate", "--pay"], LLM_ENV) == 1
    (line,) = capsys.readouterr().out.splitlines()
    assert line.startswith("failed: Missing environment variables: LLM_API_KEY")


def test_pay_belongs_to_annotate_only():
    from src.section_changes.__main__ import main

    for command in ("score", "align"):
        with pytest.raises(SystemExit) as exit_:
            main([command, "--pay"], LLM_ENV)
        assert exit_.value.code == 2


def test_the_advisory_lock_key_is_not_the_schema_lock():
    from src.section_changes import annotate

    assert annotate.LOCK_KEY != 2300001  # the key of src/storage/schema.sql


def test_the_pay_flag_must_be_typed_in_full():
    from src.section_changes.__main__ import main

    for flag in ("--pa", "--p"):
        with pytest.raises(SystemExit) as exit_:
            main(["annotate", flag], LLM_ENV)
        assert exit_.value.code == 2
