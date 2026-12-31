"""Score threshold and alert gate (issue #13): load `raw` like Python would, run dbt, check the rows.

Real Change Scores and passages (`compare_filings`, `align_passages` with a fake embedder) for the two text
examples; hand-set numbers for the rest. Two dbt runs: the committed settings, then another `min_changed_words` via `--vars`.
The score thresholds are read from the seed `scored_sections` (one per Section id, issue #45).
"""

import csv
import json
import math
from datetime import UTC, date, datetime
from pathlib import Path

import pytest

pytest.importorskip("psycopg", reason="psycopg is not installed (integration dependency group)")

from src.engine.filing_comparison import Filing, compare_filings
from src.engine.passage_alignment import align_passages
from src.section_changes.common import input_hash
from src.storage import raw
from tests.integration.database import connect_test_database, run_dbt_build

SEED = Path(__file__).parents[2] / "dbt" / "seeds" / "scored_sections.csv"
THRESHOLDS = {row["section_id"]: float(row["score_threshold"]) for row in csv.DictReader(SEED.open())}
# Companies of the seed enrichment_scope (all from 2022: the Filings of 2023 are inside) and one that is in no list
COMPANY_1, COMPANY_2, COMPANY_3, COMPANY_4, OUTSIDE = 12927, 21344, 34088, 78003, 999999
ITEM_3 = ("10-K", "3")
RISK_FACTORS = ("10-Q", "II", "1A")

NO_CHANGES = "There have been no material changes to the risk factors disclosed in our Annual Report on Form 10-K."
TWO_NEW_RISK_FACTORS = (
    "Our largest customer has notified us that it intends to move a substantial portion of its purchases to a "
    "competitor beginning next fiscal year, which could materially reduce our revenue and operating margin. "
    "We depend on a single contract manufacturer for key components, and any disruption at its facilities "
    "could delay product shipments and harm our results of operations."
)


def one_hot_embedder(sentences):
    """Every sentence gets its own axis, so no two sentences are ever paired as modified."""
    return [[float(i == j) for j in range(len(sentences))] for i in range(len(sentences))]


def filing_row(accession, cik, form, year, period):
    return {
        "accession_number": accession, "cik": cik, "form": form, "fiscal_year": year, "fiscal_period": period,
        "filing_date": date(year + 1, 3, 1), "accepted_at": None, "raw_file_path": f"{accession}.html.gz", "file_hash": "h",
        "source_url": "https://example.com/x", "fetched_at": datetime(2026, 1, 1, tzinfo=UTC), "quality_flags": [],
    }


def section_row(accession, section_id, text="some text", pointer=False):
    return {
        "accession_number": accession, "section_id": section_id, "text": text,
        "is_pointer": pointer, "word_count": len(text.split()), "quality_flags": [],
    }


def score_row(accession, section_id, score, predecessor, input_hash="h"):
    return {
        "accession_number": accession, "section_id": section_id, "predecessor_accession_number": predecessor,
        "change_score": score, "code_version": "test", "input_hash": input_hash,
    }


def passage(kind, words, input_hash="h"):
    text = " ".join(["word"] * words)
    return {
        "kind": kind, "current_text": None if kind == "removed" else text,
        "predecessor_text": None if kind == "added" else "old text",
        "word_count": words, "code_version": "test", "input_hash": input_hash,
    }


def compared(accession, predecessor, form, section_id, text, predecessor_text):
    """The Section Change a real run would store: Change Score from `compare_filings`, passages from `align_passages`."""
    current = Filing(accession, form, {section_id: text})
    (change,) = compare_filings(current, Filing(predecessor, form, {section_id: predecessor_text}))
    alignment = align_passages(text, predecessor_text, one_hot_embedder)
    passages = [
        {"kind": p.kind, "current_text": p.current_text, "predecessor_text": p.predecessor_text,
         "word_count": p.word_count, "code_version": "test", "input_hash": "h"}
        for p in alignment.passages
    ]
    return score_row(accession, section_id, change.change_score, predecessor), passages


# (section id, Change Score, passages): company 1, a 10-K whose Predecessor has every one of these Sections.
HAND_SET = {
    ("10-K", "1"): (THRESHOLDS["10-K/1"], [passage("added", 25)]),  # exactly at both limits: passes
    ("10-K", "1A"): (THRESHOLDS["10-K/1"], [passage("added", 24)]),  # the same score is enough here, one word short
    ("10-K", "7"): (math.nextafter(THRESHOLDS["10-K/7"], 0), [passage("added", 25)]),  # a hair under its score threshold
    ("10-K", "7A"): (THRESHOLDS["10-K/1"], [passage("added", 100), passage("modified", 100)]),  # the score that passes 10-K/1 is too low here
    ("10-K", "9A"): (0.9, [passage("removed", 80), passage("removed", 80)]),  # only removed passages: their words count
}


@pytest.fixture(scope="module")
def gate(database_url):
    with connect_test_database(database_url) as conn:
        raw.upsert_filings(conn, [
            filing_row("0001-a", COMPANY_1, "10-K", 2022, "FY"), filing_row("0001-b", COMPANY_1, "10-K", 2023, "FY"),
            filing_row("0002-a", COMPANY_2, "10-Q", 2022, "Q2"), filing_row("0002-b", COMPANY_2, "10-Q", 2023, "Q2"),
            filing_row("0003-a", COMPANY_3, "10-K", 2022, "FY"), filing_row("0003-b", COMPANY_3, "10-K", 2023, "FY"),
            filing_row("0004-a", COMPANY_4, "10-K", 2022, "FY"), filing_row("0004-b", COMPANY_4, "10-K", 2023, "FY"),
            filing_row("0005-a", OUTSIDE, "10-K", 2022, "FY"), filing_row("0005-b", OUTSIDE, "10-K", 2023, "FY"),
        ])
        score_rows, passage_sets = [], {}

        def store(score, passages):
            score_rows.append(score)
            passage_sets[(score["accession_number"], score["section_id"])] = passages

        # 1: Item 3 "None." -> "See Note 12.", and the hand-set Sections
        sections = [section_row("0001-a", ITEM_3, "None."), section_row("0001-b", ITEM_3, "See Note 12.")]
        store(*compared("0001-b", "0001-a", "10-K", ITEM_3, "See Note 12.", "None."))
        for section_id, (score, passages) in HAND_SET.items():
            sections += [section_row("0001-a", section_id), section_row("0001-b", section_id)]
            store(score_row("0001-b", section_id, score, "0001-a"), passages)
        # 2: a 10-Q Risk Factors Section; a Section with a score but no passages; Not comparable Sections that
        # kept a score from an earlier run: a pointer Section and a new Section
        sections += [
            section_row("0002-a", RISK_FACTORS, NO_CHANGES), section_row("0002-b", RISK_FACTORS, TWO_NEW_RISK_FACTORS),
            section_row("0002-a", ("10-Q", "I", "2")), section_row("0002-b", ("10-Q", "I", "2")),
            section_row("0002-a", ("10-Q", "II", "1"), pointer=True), section_row("0002-b", ("10-Q", "II", "1")),
            section_row("0002-b", ("10-Q", "I", "3")),
        ]
        store(*compared("0002-b", "0002-a", "10-Q", RISK_FACTORS, TWO_NEW_RISK_FACTORS, NO_CHANGES))
        store(score_row("0002-b", ("10-Q", "I", "2"), 0.9, "0002-a"), [])
        store(score_row("0002-b", ("10-Q", "II", "1"), 0.9, "0002-a"), [passage("added", 100)])
        store(score_row("0002-b", ("10-Q", "I", "3"), 0.9, "0002-a"), [passage("added", 100)])
        # 3: a score made against an older pairing than the one dbt gives now
        sections += [
            section_row("0003-a", ("10-K", "1")), section_row("0003-b", ("10-K", "1")),
            section_row("0003-a", ("10-K", "7")), section_row("0003-b", ("10-K", "7")),  # a Filing needs two good Sections
        ]
        store(score_row("0003-b", ("10-K", "1"), 0.9, "0000-old"), [passage("added", 100)])

        # 4: input_hash is the hash of the Section text pair. Score rewritten against a new Predecessor (1) or for
        # changed Section text (1A): the passages still carry the old hash. A dropped Section (3) with a leftover score.
        sections += [
            section_row("0004-a", ("10-K", "1")), section_row("0004-b", ("10-K", "1")),
            section_row("0004-a", ("10-K", "1A")), section_row("0004-b", ("10-K", "1A")),
            section_row("0004-a", ("10-K", "3")),
        ]
        store(score_row("0004-b", ("10-K", "1"), 0.9, "0004-a", input_hash="new-pair"), [passage("added", 100, "old-pair")])
        store(score_row("0004-b", ("10-K", "1A"), 0.9, "0004-a", input_hash="new-text"), [passage("added", 100, "old-text")])
        store(score_row("0004-b", ("10-K", "3"), 0.9, "0004-a"), [passage("added", 100)])

        # 5: a company in no list: a high score and plenty of words, and the gate lists it and never lets it pass
        sections += [
            section_row("0005-a", ("10-K", "1")), section_row("0005-b", ("10-K", "1")),
            section_row("0005-a", ("10-K", "1A")), section_row("0005-b", ("10-K", "1A")),
        ]
        store(score_row("0005-b", ("10-K", "1A"), 0.9, "0005-a"), [passage("added", 100)])

        # The gate ignores a score whose input_hash is not the hash of the texts now stored, so every score that has both texts
        # gets the real hash; a passage that carried the placeholder of its score gets it too, one with another stays stale.
        texts = {(r["accession_number"], r["section_id"]): r["text"] for r in sections}
        for score in score_rows:
            key = (score["accession_number"], score["section_id"])
            predecessor_key = (score["predecessor_accession_number"], score["section_id"])
            if key in texts and predecessor_key in texts:
                placeholder, score["input_hash"] = score["input_hash"], input_hash(texts[key], texts[predecessor_key])
                for p in passage_sets[key]:
                    if p["input_hash"] == placeholder:
                        p["input_hash"] = score["input_hash"]
        raw.upsert_sections(conn, sections)
        raw.upsert_change_scores(conn, score_rows)
        for (accession, section_id), passages in passage_sets.items():
            raw.replace_passages(conn, accession, section_id, passages)
        conn.commit()

        def read():
            rows = conn.execute(
                "SELECT accession_number, section_id, predecessor_accession_number, not_comparable_reason, "
                "change_score, changed_words, passes_alert_gate FROM staging.stg_alert_gate"
            ).fetchall()
            to_align = {tuple(r) for r in conn.execute(
                "SELECT accession_number, section_id FROM staging.stg_section_changes_to_align"
            )}
            conn.commit()  # an open transaction would block the next dbt run from replacing the views
            return {(r[0], r[1]): r[2:] for r in rows}, to_align

        # a database made before issue #45 holds the seed without the score_threshold column: the build must replace it
        conn.execute("CREATE SCHEMA IF NOT EXISTS staging")
        conn.execute("CREATE TABLE staging.scored_sections (form text, section_id text)")
        conn.commit()
        run_dbt_build(conn)
        defaults = read()
        run_dbt_build(conn, "--vars", json.dumps({"min_changed_words": 3}))
        return defaults, read(), compared("0001-b", "0001-a", "10-K", ITEM_3, "See Note 12.", "None.")


def passes(gate_rows, accession, section_id):
    return gate_rows[(accession, section_id)][-1]


def test_item_3_none_to_see_note_does_not_pass_despite_a_high_score(gate):
    defaults, _, (score, passages) = gate
    assert score["change_score"] == 1.0  # real score from compare_filings
    assert [p["word_count"] for p in passages] == [2, 1]  # "See Note" added (12 is a number), "None" removed
    _, _, change_score, words, ok = defaults[0][("0001-b", "10-K/3")]
    assert (change_score, words, ok) == (1.0, 3, False)  # 2 + 1 words
    assert ("0001-b", "10-K/3") in defaults[1]  # still aligned: the score threshold only


def test_10_q_risk_factors_going_from_no_changes_to_two_new_risk_factors_passes(gate):
    defaults, _, _ = gate
    _, _, change_score, words, ok = defaults[0][("0002-b", "10-Q/II/1A")]
    assert change_score >= THRESHOLDS["10-Q/II/1A"] and words == 77 and ok  # 33 + 26 added, 18 removed


def test_low_score_with_many_changed_words_does_not_pass(gate):
    defaults, _, _ = gate
    assert defaults[0][("0001-b", "10-K/7A")][-3:] == (THRESHOLDS["10-K/1"], 200, False)
    assert ("0001-b", "10-K/7A") not in defaults[1]


def test_not_comparable_section_changes_never_pass(gate):
    for result in gate[:2]:
        gate_rows, to_align = result
        for key in [("0002-b", "10-Q/II/1"), ("0002-b", "10-Q/I/3"), ("0004-b", "10-K/3")]:  # leftover scores
            assert gate_rows[key][1] in {"pointer Section", "new Section", "dropped Section"}
            assert gate_rows[key][-1] is False
            assert key not in to_align
        assert not [r for r in gate_rows.values() if r[-1] and r[1] is not None]


def test_values_exactly_at_each_limit_pass_and_one_step_below_does_not(gate):
    defaults, _, _ = gate
    assert passes(defaults[0], "0001-b", "10-K/1")  # score exactly at its threshold, 25 words
    assert not passes(defaults[0], "0001-b", "10-K/1A")  # 24 words
    assert not passes(defaults[0], "0001-b", "10-K/7")  # score one step below its threshold
    assert {("0001-b", "10-K/1"), ("0001-b", "10-K/1A")} <= defaults[1]  # inclusive score threshold
    assert ("0001-b", "10-K/7") not in defaults[1]


def test_a_score_against_an_older_pairing_is_ignored(gate):
    defaults, rerun, _ = gate
    for gate_rows, to_align in (defaults, rerun):
        assert ("0003-b", "10-K/1") not in gate_rows
        assert ("0003-b", "10-K/1") not in to_align


def test_removed_passages_count_their_words_and_no_passages_count_as_zero_and_do_not_pass(gate):
    defaults, _, _ = gate
    assert defaults[0][("0001-b", "10-K/9A")][-2:] == (160, True)  # score 0.9, two removed passages of 80 words
    assert defaults[0][("0002-b", "10-Q/I/2")][-2:] == (0, False)  # score 0.9, no passages


def test_the_gate_has_one_row_per_current_score_and_the_alignment_keeps_the_score_threshold_only(gate):
    defaults, _, _ = gate
    assert len(defaults[0]) == 14  # 1: six, 2: four, 3: none (stale), 4: three, 5: one (outside)
    assert defaults[1] == {
        ("0001-b", "10-K/1"), ("0001-b", "10-K/1A"), ("0001-b", "10-K/3"), ("0001-b", "10-K/9A"),
        ("0002-b", "10-Q/I/2"), ("0002-b", "10-Q/II/1A"), ("0004-b", "10-K/1"), ("0004-b", "10-K/1A"),
    }


def test_another_min_changed_words_through_vars_changes_the_result_without_code_changes(gate):
    defaults, rerun, _ = gate
    assert not passes(defaults[0], "0001-b", "10-K/3") and passes(rerun[0], "0001-b", "10-K/3")  # 1.0 and 3 words
    assert not passes(defaults[0], "0001-b", "10-K/1A") and passes(rerun[0], "0001-b", "10-K/1A")  # 24 words
    assert not passes(rerun[0], "0001-b", "10-K/7A")  # the score is still below its threshold
    assert rerun[1] == defaults[1]  # min_changed_words does not change what is aligned
    assert ("0002-b", "10-Q/II/1") not in rerun[1]  # still Not comparable


def test_the_same_score_passes_for_one_section_id_and_not_for_another(gate):
    defaults, _, _ = gate
    score = THRESHOLDS["10-K/1"]
    assert defaults[0][("0001-b", "10-K/1")][2] == defaults[0][("0001-b", "10-K/7A")][2] == score
    assert passes(defaults[0], "0001-b", "10-K/1") and not passes(defaults[0], "0001-b", "10-K/7A")  # 200 words either way
    assert ("0001-b", "10-K/1") in defaults[1] and ("0001-b", "10-K/7A") not in defaults[1]


def test_passages_of_another_input_hash_do_not_count(gate):
    defaults, rerun, _ = gate
    for gate_rows, _ in (defaults, rerun):
        for section_id in ("10-K/1", "10-K/1A"):  # new Predecessor / changed Section text, alignment not rerun
            assert gate_rows[("0004-b", section_id)][-3:] == (0.9, 0, False)
    assert defaults[1] >= {("0004-b", "10-K/1"), ("0004-b", "10-K/1A")}  # the score threshold still picks them


def test_a_filing_outside_the_enrichment_scope_is_listed_with_its_score_but_never_passes_and_is_not_aligned(gate):
    defaults, rerun, _ = gate
    for gate_rows, to_align in (defaults, rerun):
        assert gate_rows[("0005-b", "10-K/1A")][-3:] == (0.9, 100, False)  # the score and the words are above their limits
        assert ("0005-b", "10-K/1A") not in to_align
