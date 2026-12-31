"""Score and align (issue #41): stored Filings -> src.extraction -> dbt -> score -> align -> stg_alert_gate, with a fake embedder.

One dbt build for the whole file: the `built` fixture extracts two stored Snap-on Filings, builds, scores and aligns them.
The staging models are views, so the other tests load their own small Filings into `raw` (accession numbers "h-...") and the
views show them without another build.
"""

import shutil
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

pytest.importorskip("psycopg", reason="psycopg is not installed (integration dependency group)")
pytest.importorskip("edgar", reason="edgartools is not installed (dependency group extraction)")

import psycopg

from src.adapters import embedder as real_embedder
from src.engine.filing_comparison import change_score
from src.extraction import __main__ as extraction
from src.section_changes import __main__ as step
from src.section_changes import align, score
from src.section_changes.common import input_hash
from src.storage import raw
from tests.integration.database import connect_test_database, run_dbt_build

FIXTURES = Path(__file__).parents[1] / "fixtures" / "filings"
CIK = 91440
BOEING = 12927  # in the Enrichment Scope from 2022, so the hand-made Filings of 2023 are inside
OLD, NEW = "0000000001-00-000001", "0000000001-01-000001"  # Snap-on's 10-Qs for Q1 2000 and Q1 2001, plain text (not SEC's numbers)


def one_hot(sentences):
    """Every sentence gets its own axis, so no two sentences are ever paired as modified."""
    return [[float(i == j) for j in range(len(sentences))] for i in range(len(sentences))]


class Spy:
    """An embedder that remembers what it was asked and can refuse a marked sentence."""

    def __init__(self, poison=None):
        self.calls, self.poison = [], poison

    def __call__(self, sentences):
        self.calls.append(list(sentences))
        if self.poison and any(self.poison in s for s in sentences):
            raise ValueError("cannot embed " + self.poison)
        return one_hot(sentences)

    @property
    def sentences(self):
        return [s for call in self.calls for s in call]


def filing_row(accession, cik, year, form="10-K", period="FY"):
    return {
        "accession_number": accession, "cik": cik, "form": form, "fiscal_year": year, "fiscal_period": period,
        "filing_date": date(year + 1, 2, 28), "accepted_at": None, "raw_file_path": f"{cik}/{accession}.gz", "file_hash": "h",
        "source_url": "https://example.com/x", "fetched_at": datetime(2026, 1, 1, tzinfo=UTC), "quality_flags": [],
    }


def section_row(accession, item, text, pointer=False):
    return {
        "accession_number": accession, "section_id": ("10-K", item), "text": text, "is_pointer": pointer,
        "word_count": len(text.split()), "quality_flags": [],
    }


def stored(root, accession, fixture):
    target = root / str(CIK) / f"{accession}.gz"  # the fixtures are gzipped documents, as `src.ingestion` stores them
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy(FIXTURES / fixture, target)


def connect(url):
    return psycopg.connect(url, autocommit=True)  # what the command uses: no transaction open between two writes


def run_score(url):
    with connect(url) as c:
        return score.run(c)


def run_align(url, embedder):
    with connect(url) as c:
        return align.run(c, embedder)


@pytest.fixture(scope="module")
def built(database_url, tmp_path_factory):
    with connect_test_database(database_url) as conn:
        root = tmp_path_factory.mktemp("filings")
        stored(root, OLD, "snapon-10q-2000q1.txt.gz")
        stored(root, NEW, "snapon-10q-2001q1.txt.gz")
        raw.upsert_filings(conn, [filing_row(OLD, CIK, 2000, "10-Q", "Q1"), filing_row(NEW, CIK, 2001, "10-Q", "Q1")])
        conn.commit()
        assert extraction.main(["--cik", str(CIK)], env={"DATABASE_URL": database_url, "FILINGS_ROOT": str(root)}) == 0
        run_dbt_build(conn)  # the only dbt build of this file
        conn.commit()
        assert not run_score(database_url).failed
        assert not run_align(database_url, one_hot).failed
        yield conn


def test_stored_filings_go_through_every_step_to_the_alert_gate(built):
    rows = built.execute(
        "SELECT accession_number, section_id, not_comparable_reason, change_score, changed_words, passes_alert_gate "
        "FROM staging.stg_alert_gate WHERE accession_number = %s", (NEW,),
    ).fetchall()
    built.commit()
    # Item 2 of the older Filing has no heading, so only the market risk Section can be scored (see the extraction pipeline test)
    [(_, section_id, reason, value, words, passes)] = rows
    assert (section_id, reason) == ("10-Q/I/3", None) and value >= 0.1
    assert words > 0 and passes  # the gate counts the passages: their hash is the Change Score's
    passage_rows = built.execute("SELECT kind, input_hash FROM raw.passages WHERE accession_number = %s", (NEW,)).fetchall()
    stored_hash = built.execute("SELECT input_hash FROM raw.change_scores WHERE accession_number = %s", (NEW,)).fetchone()[0]
    built.commit()
    assert passage_rows and {h for _, h in passage_rows} == {stored_hash}


# --- small hand-made Filings ---------------------------------------------------------------------------------------------
def prose(tag, count=30, replaced=0):
    """`count` sentences; the first `replaced` of them say something else (30 with 15 replaced: a Change Score of 0.24)."""
    return " ".join(
        f"Management reported {tag} development {i} concerning unrelated litigation exposure and insurance recoveries."
        if i < replaced else f"The {tag} number {i} is described in this sentence of the report."
        for i in range(count)
    )


# Section id -> (Predecessor text, current text)
SECTIONS = {
    "1": (prose("business"), prose("business")),  # score 0: scored, not aligned
    "1A": (prose("risk"), prose("risk", replaced=15)),
    "7": (prose("results", 200), prose("results", 200).replace("number 5 ", "number five ")),  # one word of 2,400: under 0.1
    "7A": (prose("market"), prose("market", replaced=15)),
    "9A": (prose("controls"), prose("controls", replaced=15)),
}
A, B = "h-a", "h-b"


def load(conn):
    raw.upsert_filings(conn, [filing_row(A, BOEING, 2022), filing_row(B, BOEING, 2023)])
    raw.upsert_sections(conn, [section_row(A, item, old) for item, (old, _) in SECTIONS.items()])
    raw.upsert_sections(conn, [section_row(B, item, new) for item, (_, new) in SECTIONS.items()])
    raw.upsert_sections(conn, [
        section_row(A, "3", "See the annual report to shareholders.", pointer=True),  # pointer: not comparable
        section_row(B, "3", "See the annual report to shareholders.", pointer=True),
        section_row(B, "1C", prose("cyber")),  # new Section: not comparable
    ])
    conn.commit()


def wipe(conn):
    for table in ("filings", "sections", "change_scores", "passages"):
        conn.execute(f"DELETE FROM raw.{table} WHERE accession_number LIKE 'h-%'")
    conn.commit()


@pytest.fixture
def hand(built):
    wipe(built)
    load(built)
    yield built
    wipe(built)


def mine(result):
    return sorted(line.split(":")[0] for line in result.done if line.startswith("h-"))


def scores(conn, accession=B):
    rows = conn.execute(
        "SELECT section_id, predecessor_accession_number, change_score, code_version, input_hash FROM raw.change_scores "
        "WHERE accession_number = %s ORDER BY section_id", (accession,),
    ).fetchall()
    conn.commit()
    return {r[0]: r[1:] for r in rows}


def passages(conn, section_id):
    rows = conn.execute(
        "SELECT position, kind, current_text, input_hash, code_version FROM raw.passages WHERE accession_number = %s "
        "AND section_id = %s ORDER BY position", (B, section_id),
    ).fetchall()
    conn.commit()
    return rows


def test_every_scorable_section_change_gets_one_change_score_with_the_code_version_and_the_hash_of_both_texts(hand, database_url):
    result = run_score(database_url)
    assert mine(result) == [f"h-b 10-K/{item}" for item in SECTIONS]
    stored_scores = scores(hand)
    assert set(stored_scores) == {f"10-K/{item}" for item in SECTIONS}  # no pointer Section, no new Section, no first Filing
    assert not scores(hand, A)
    for item, (old, new) in SECTIONS.items():
        assert stored_scores[f"10-K/{item}"] == (A, change_score(new, old), score.SCORE_CODE_VERSION, input_hash(new, old))


def test_only_the_section_changes_dbt_says_to_align_are_aligned_with_the_embedder_and_their_passages_carry_the_score_hash(hand, database_url):
    run_score(database_url)
    spy = Spy()
    result = run_align(database_url, spy)
    to_align = {r for r in hand.execute(
        "SELECT section_id FROM staging.stg_section_changes_to_align WHERE accession_number = %s", (B,)
    ).fetchall()}
    hand.commit()
    assert to_align == {("10-K/1A",), ("10-K/7A",), ("10-K/9A",)}
    assert mine(result) == ["h-b 10-K/1A", "h-b 10-K/7A", "h-b 10-K/9A"]
    stored = hand.execute("SELECT DISTINCT section_id FROM raw.passages WHERE accession_number LIKE 'h-%'").fetchall()
    assert {r for r in stored} == to_align
    assert not any("business" in s or "results" in s for s in spy.sentences)  # the others never reach the embedder
    for item in ("1A", "7A", "9A"):
        rows = passages(hand, f"10-K/{item}")
        assert rows and {(r[3], r[4]) for r in rows} == {(scores(hand)[f"10-K/{item}"][3], align.code_version())}
    gate = dict(hand.execute(
        "SELECT section_id, changed_words FROM staging.stg_alert_gate WHERE accession_number = %s", (B,)
    ).fetchall())
    hand.commit()
    assert gate["10-K/1A"] > 0 and gate["10-K/1"] == 0  # the gate counts the passages


def test_the_real_embedder_is_what_the_align_command_uses_and_is_not_asked_when_there_is_nothing_to_align(hand, database_url, monkeypatch, capsys):
    called = []
    monkeypatch.setattr(real_embedder, "embed", lambda sentences: called.append(sentences) or one_hot(sentences))
    env = {"DATABASE_URL": database_url}
    assert step.main(["align"], env) == 0  # nothing of this test is scored yet, and the Filings of `built` are up to date
    assert not called and ", aligned 0," in capsys.readouterr().out
    assert step.main(["score"], env) == 0
    assert step.main(["align"], env) == 0
    assert called  # the stored passages came from the module the command imports


def test_a_rerun_skips_what_is_up_to_date_and_writes_nothing(hand, database_url, monkeypatch):
    run_score(database_url)
    run_align(database_url, one_hot)
    before = hand.execute("SELECT count(*) FROM raw.passages").fetchone()
    hand.commit()

    def nothing_may_be_written(*args, **kwargs):
        raise AssertionError("an up-to-date Section Change was written again")

    monkeypatch.setattr(raw, "upsert_change_scores", nothing_may_be_written)
    monkeypatch.setattr(raw, "replace_passages", nothing_may_be_written)
    spy = Spy()
    first, second = run_score(database_url), run_align(database_url, spy)
    assert first.done == [] and first.skipped == first.found and not first.failed
    assert second.done == [] and second.skipped == second.found and not second.failed and not spy.calls
    assert hand.execute("SELECT count(*) FROM raw.passages").fetchone() == before
    hand.commit()


def test_a_changed_section_text_is_scored_and_aligned_again_and_the_others_are_not(hand, database_url):
    run_score(database_url)
    run_align(database_url, one_hot)
    old_hash = scores(hand)["10-K/1A"][3]
    hand.execute("UPDATE raw.sections SET text = %s WHERE accession_number = %s AND section_id = '10-K/1A'",
                 (prose("risk", replaced=20), B))
    hand.commit()
    assert mine(run_score(database_url)) == ["h-b 10-K/1A"]
    assert scores(hand)["10-K/1A"][3] == input_hash(prose("risk", replaced=20), SECTIONS["1A"][0]) != old_hash
    assert mine(run_align(database_url, one_hot)) == ["h-b 10-K/1A"]
    assert {r[3] for r in passages(hand, "10-K/1A")} == {scores(hand)["10-K/1A"][3]}


def test_a_changed_predecessor_scores_every_section_change_again_and_aligns_only_the_ones_whose_texts_changed(hand, database_url):
    run_score(database_url)
    run_align(database_url, one_hot)
    # the Filing that is the Predecessor is replaced by another one for the same fiscal year, with one Section text changed
    for table in ("filings", "sections"):
        hand.execute(f"DELETE FROM raw.{table} WHERE accession_number = %s", (A,))
    raw.upsert_filings(hand, [filing_row("h-a2", BOEING, 2022)])
    raw.upsert_sections(hand, [section_row("h-a2", item, old if item != "1A" else prose("risk", count=25)) for item, (old, _) in SECTIONS.items()])
    raw.upsert_sections(hand, [section_row("h-a2", "3", "See the annual report to shareholders.", pointer=True)])
    hand.commit()
    assert mine(run_score(database_url)) == [f"h-b 10-K/{item}" for item in SECTIONS]  # same texts, another Predecessor
    assert {v[0] for v in scores(hand).values()} == {"h-a2"}
    assert mine(run_align(database_url, one_hot)) == ["h-b 10-K/1A"]  # the pair of texts of the others did not change


def test_a_raised_code_version_scores_and_aligns_again(hand, database_url, monkeypatch):
    run_score(database_url)
    run_align(database_url, one_hot)
    monkeypatch.setattr(score, "SCORE_CODE_VERSION", "raised")
    assert mine(run_score(database_url)) == [f"h-b 10-K/{item}" for item in SECTIONS]
    assert {v[2] for v in scores(hand).values()} == {"raised"}
    assert mine(run_align(database_url, one_hot)) == []  # the score hash did not change
    monkeypatch.setattr(align, "ALIGNMENT_THRESHOLD", 0.85)  # the threshold is part of the passages' code version
    assert mine(run_align(database_url, one_hot)) == ["h-b 10-K/1A", "h-b 10-K/7A", "h-b 10-K/9A"]
    assert {r[4] for r in passages(hand, "10-K/1A")} == {align.code_version()} and "0.85" in align.code_version()


def test_a_text_that_changed_between_score_and_align_is_reported_and_gets_no_passages_while_the_others_are_aligned(hand, database_url):
    run_score(database_url)
    hand.execute("UPDATE raw.sections SET text = %s WHERE accession_number = %s AND section_id = '10-K/7A'",
                 (prose("market", replaced=20), B))
    hand.commit()
    result = run_align(database_url, one_hot)
    assert [(f, "score it again" in r) for f, r in result.failed] == [("h-b 10-K/7A", True)]
    assert mine(result) == ["h-b 10-K/1A", "h-b 10-K/9A"]
    assert not passages(hand, "10-K/7A") and passages(hand, "10-K/1A")
    assert mine(run_score(database_url)) == ["h-b 10-K/7A"]  # the advice works
    assert not run_align(database_url, one_hot).failed and passages(hand, "10-K/7A")


def gate_row(conn, section_id="10-K/1A"):
    row = conn.execute(
        "SELECT change_score, changed_words, passes_alert_gate FROM staging.stg_alert_gate "
        "WHERE accession_number = %s AND section_id = %s", (B, section_id),
    ).fetchone()
    conn.commit()
    return row


def set_text(conn, accession, section_id, new_text):
    conn.execute("UPDATE raw.sections SET text = %s WHERE accession_number = %s AND section_id = %s", (new_text, accession, section_id))
    conn.commit()


def test_a_change_score_made_for_other_texts_than_the_ones_now_stored_is_stale_and_has_no_row_in_the_gate(hand, database_url):
    run_score(database_url)
    run_align(database_url, one_hot)
    assert gate_row(hand)[2] is True
    set_text(hand, B, "10-K/1A", prose("risk", replaced=20))  # the current side changed, nothing run again
    assert gate_row(hand) is None
    assert gate_row(hand, "10-K/9A")[2] is True  # the others are untouched
    result = run_align(database_url, one_hot)  # the alignment still says what to do: dbt's view is the same as before
    assert [(f, "score it again" in r) for f, r in result.failed] == [("h-b 10-K/1A", True)]
    run_score(database_url)
    assert gate_row(hand)[:2] == (change_score(prose("risk", replaced=20), SECTIONS["1A"][0]), 0)  # the row is back, not yet aligned
    run_align(database_url, one_hot)
    assert gate_row(hand)[1] > 0 and gate_row(hand)[2] is True

    set_text(hand, A, "10-K/1A", prose("risk", count=25))  # the Predecessor side changed, nothing run again
    assert gate_row(hand) is None
    run_score(database_url)
    assert gate_row(hand) is not None


def test_the_hash_in_dbt_is_the_hash_of_the_python_function_also_for_an_emoji_and_an_accented_letter(hand, database_url):
    # stg_alert_gate computes the same SHA-256 in SQL as common.input_hash; the two must stay equal, or no row ever passes.
    set_text(hand, B, "10-K/1A", prose("risk", replaced=15) + " Our caf\u00e9 in Z\u00fcrich lost \U0001f600 customers.")
    set_text(hand, A, "10-K/1A", prose("risk") + " Na\u00efve r\u00e9sum\u00e9 \u2028 line separator.")
    run_score(database_url)
    run_align(database_url, one_hot)
    row = gate_row(hand)
    assert row is not None and row[2] is True


def test_one_section_change_that_fails_is_reported_with_its_reason_and_the_rest_continue(hand, database_url, monkeypatch):
    hand.execute("UPDATE raw.sections SET text = text || ' POISON' WHERE accession_number = %s AND section_id = '10-K/7A'", (B,))
    hand.commit()
    real = score.change_score

    def failing(current, predecessor):
        if "results" in current:
            raise ValueError("cannot score this one")
        return real(current, predecessor)

    monkeypatch.setattr(score, "change_score", failing)
    result = run_score(database_url)
    assert [f for f, _ in result.failed] == ["h-b 10-K/7"] and "ValueError: cannot score this one" in result.failed[0][1]
    assert set(scores(hand)) == {f"10-K/{item}" for item in SECTIONS if item != "7"}  # the ones after it were scored

    result = run_align(database_url, Spy(poison="POISON"))  # 1A, 7A, 9A: the one in the middle fails
    assert [f for f, _ in result.failed] == ["h-b 10-K/7A"] and "cannot embed POISON" in result.failed[0][1]
    assert passages(hand, "10-K/1A") and passages(hand, "10-K/9A") and not passages(hand, "10-K/7A")
    assert step.main(["score"], {"DATABASE_URL": database_url}) == 1  # the command exits non-zero


def test_fewer_passages_on_a_second_alignment_leave_none_of_the_first_behind(hand, database_url):
    run_score(database_url)
    run_align(database_url, one_hot)
    first = passages(hand, "10-K/1A")
    hand.execute("UPDATE raw.sections SET text = %s WHERE accession_number = %s AND section_id = '10-K/1A'",
                 (prose("risk", replaced=12), B))  # 12 new sentences instead of 15: fewer added and removed passages
    hand.commit()
    run_score(database_url)
    run_align(database_url, one_hot)
    second = passages(hand, "10-K/1A")
    assert 0 < len(second) < len(first)
    assert [r[0] for r in second] == list(range(len(second)))  # positions 0..n-1: none left over


def test_a_lost_connection_ends_the_run_with_its_summary_and_a_non_zero_exit_not_a_traceback(hand, database_url, monkeypatch, capsys):
    def lost(*args, **kwargs):
        raise psycopg.OperationalError("connection lost")

    monkeypatch.setattr(raw, "upsert_change_scores", lost)
    assert step.main(["score"], {"DATABASE_URL": database_url}) == 1
    out = capsys.readouterr().out
    assert out.startswith("found ") and "failed 1" in out and "connection lost" in out  # it stopped at the first one
    monkeypatch.undo()
    assert step.main(["score"], {"DATABASE_URL": database_url}) == 0
    monkeypatch.setattr(real_embedder, "embed", one_hot)
    monkeypatch.setattr(raw, "replace_passages", lost)
    assert step.main(["align"], {"DATABASE_URL": database_url}) == 1
    assert "connection lost" in capsys.readouterr().out


def listed(conn):
    (count,) = conn.execute("SELECT count(*) FROM staging.stg_section_changes WHERE not_comparable_reason IS NULL").fetchone()
    conn.commit()
    return count


def test_the_summary_after_a_lost_connection_counts_the_section_changes_listed(hand, database_url, monkeypatch, capsys):
    def lost(*args, **kwargs):
        raise psycopg.OperationalError("connection lost")

    monkeypatch.setattr(raw, "upsert_change_scores", lost)
    assert step.main(["score"], {"DATABASE_URL": database_url}) == 1
    assert capsys.readouterr().out.startswith(f"found {listed(hand)}, scored 0, skipped ")  # not only the ones reached


def test_a_missing_staging_schema_gives_one_clear_line_and_exit_1(hand, database_url, capsys):
    hand.execute("ALTER SCHEMA staging RENAME TO staging_off")
    hand.commit()
    try:
        for command in ("score", "align"):
            assert step.main([command], {"DATABASE_URL": database_url}) == 1
            lines = capsys.readouterr().out.splitlines()
            assert len(lines) == 1 and "python -m src.storage" in lines[0] and "dbt build" in lines[0]
    finally:
        hand.execute("ALTER SCHEMA staging_off RENAME TO staging")
        hand.commit()


def test_an_embedder_that_cannot_be_loaded_ends_the_run_at_once_with_one_clear_line_and_exit_1(hand, database_url, monkeypatch, capsys):
    run_score(database_url)
    for error in (ImportError("No module named 'sentence_transformers'"), OSError("We couldn't connect to huggingface.co")):
        calls = []

        def unavailable(sentences, error=error, calls=calls):
            calls.append(sentences)
            raise error

        result = run_align(database_url, unavailable)
        assert len(calls) == 1  # not retried for each Section Change
        assert [f for f, _ in result.failed] == ["h-b 10-K/1A"]  # the first one needing it; the run ended there
        assert "embeddings" in result.failed[0][1] and "model cache" in result.failed[0][1]
        assert (result.found, result.skipped, result.done) == (4, 1, [])  # the Snap-on one is up to date; 7A and 9A were never tried
        assert not passages(hand, "10-K/1A")
    monkeypatch.setattr(real_embedder, "embed", unavailable)
    assert step.main(["align"], {"DATABASE_URL": database_url}) == 1
    assert "embeddings" in capsys.readouterr().out


def test_an_error_while_embedding_one_section_change_does_not_stop_the_others_even_when_it_looks_like_a_load_error(hand, database_url):
    run_score(database_url)
    calls = []

    def flaky(sentences):
        calls.append(sentences)
        if any("market" in s for s in sentences):
            raise OSError("disk trouble on this one")  # after the first success the model is known to be loaded
        return one_hot(sentences)

    result = run_align(database_url, flaky)
    assert [f for f, _ in result.failed] == ["h-b 10-K/7A"]
    assert passages(hand, "10-K/1A") and passages(hand, "10-K/9A")


def test_an_unknown_command_or_none_is_refused(database_url):
    for argv in ([], ["sum"], ["score", "--all"]):
        with pytest.raises(SystemExit) as stopped:
            step.main(argv, {"DATABASE_URL": database_url})
        assert stopped.value.code == 2
