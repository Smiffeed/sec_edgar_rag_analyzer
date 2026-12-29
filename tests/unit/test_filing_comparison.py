import math

import pytest

from src.engine.filing_comparison import Filing, compare_filings

K = ("10-K", "1A")
Q = ("10-Q", "I", "2")


def k(accession, sections, form="10-K"):
    return Filing(accession, form, sections)


def scores(current, predecessor):
    return {r.section_id: r.change_score for r in compare_filings(current, predecessor)}


def test_identical_text_scores_zero():
    for text in ("Risks may rise.", "a b"):
        assert scores(k("c", {K: text}), k("p", {K: text}))[K] == 0


def test_no_shared_terms_scores_one():
    assert scores(k("c", {K: "alpha beta"}), k("p", {K: "gamma delta"}))[K] == pytest.approx(1)


def test_partial_overlap_hand_computed():
    # a=(x:1,y:1) b=(x:1,z:1): cos = 1/2
    assert scores(k("c", {K: "x y"}), k("p", {K: "x z"}))[K] == pytest.approx(0.5)


def test_raw_term_counts_are_used():
    # a=(x:2,y:1) b=(x:1,y:1): cos = 3/(sqrt5*sqrt2); a set-based score would be 0
    got = scores(k("c", {K: "x x y"}), k("p", {K: "x y"}))[K]
    assert got == pytest.approx(1 - 3 / math.sqrt(10))


def test_case_is_ignored_and_stop_words_are_kept():
    assert scores(k("c", {K: "The RISK"}), k("p", {K: "the risk"}))[K] == 0
    assert scores(k("c", {K: "the risk"}), k("p", {K: "risk"}))[K] > 0


def test_empty_texts():
    assert scores(k("c", {K: ""}), k("p", {K: "  ..."}))[K] == 0
    assert scores(k("c", {K: "word"}), k("p", {K: ""}))[K] == 1
    assert scores(k("c", {K: ""}), k("p", {K: "word"}))[K] == 1


def test_scores_stay_within_zero_and_one():
    text = " ".join(["alpha beta gamma"] * 1000)
    assert 0 <= scores(k("c", {K: text}), k("p", {K: text}))[K] <= 1


def test_only_scored_sections_produce_results():
    unscored = [("10-K", "8"), ("10-K", "1C"), ("10-K", "2"), ("10-K", "7A ")]
    text = {s: "same" for s in unscored}
    assert compare_filings(k("c", text), k("p", text)) == []
    scored = [("10-K", i) for i in ("1", "1A", "3", "7", "7A", "9A")]
    got = compare_filings(k("c", {s: "t" for s in scored}), k("p", {s: "t" for s in scored}))
    assert [r.section_id for r in got] == scored


def test_10q_scored_set():
    ids = [("10-Q", "I", "2"), ("10-Q", "I", "3"), ("10-Q", "II", "1"), ("10-Q", "II", "1A")]
    other = [("10-Q", "I", "1"), ("10-Q", "I", "4"), ("10-Q", "II", "2")]
    text = {s: "t" for s in ids + other}
    got = compare_filings(Filing("c", "10-Q", text), Filing("p", "10-Q", text))
    assert [r.section_id for r in got] == ids


def test_section_on_one_side_only_gives_no_result():
    got = compare_filings(k("c", {K: "a", ("10-K", "7"): "b"}), k("p", {K: "a", ("10-K", "3"): "c"}))
    assert [r.section_id for r in got] == [K]


def test_no_predecessor_gives_empty_result():
    assert compare_filings(k("c", {K: "a"}), None) == []


def test_10k405_uses_10k_scored_set_on_either_side():
    old = k("p", {("10-K405", "1A"): "x y", ("10-K405", "8"): "z"}, form="10-K405")
    new = k("c", {K: "x y", ("10-K", "8"): "z"})
    for cur, pred in ((new, old), (old, new)):
        got = compare_filings(cur, pred)
        assert [r.section_id for r in got] == [K]
        assert got[0].change_score == pytest.approx(0)


def test_other_forms_raise_value_error():
    for form in ("10-K/A", "10-KT", "8-K"):
        with pytest.raises(ValueError, match=form):
            compare_filings(Filing("c", form, {}), None)
        with pytest.raises(ValueError, match=form):
            compare_filings(k("c", {}), Filing("p", form, {}))


def test_forms_must_match_after_10k405_is_folded():
    with pytest.raises(ValueError):
        compare_filings(k("c", {}), Filing("p", "10-Q", {}))


def test_results_carry_accessions_section_id_and_score():
    (r,) = compare_filings(k("cur-1", {K: "x"}), k("pred-1", {K: "x"}))
    assert (r.accession_number, r.predecessor_accession_number, r.section_id) == ("cur-1", "pred-1", K)
    assert r.change_score == pytest.approx(0)


def test_deterministic_order_whatever_the_input_order():
    ids = [("10-K", "9A"), ("10-K", "1"), ("10-K", "7")]
    a = {s: "t" for s in ids}
    b = {s: "t" for s in reversed(ids)}
    assert compare_filings(k("c", a), k("p", a)) == compare_filings(k("c", b), k("p", b))
    assert [r.section_id for r in compare_filings(k("c", b), k("p", b))] == sorted(ids)


def test_punctuation_and_spacing_variants_do_not_change_the_score():
    plain = k("p", {K: "the company's year-end revenue was 2024 dollars"})
    fancy = k("c", {K: "the company\u2019s year\u2011end\u00a0revenue was 2024 dollars"})
    assert scores(fancy, plain)[K] == 0


def test_word_forms_are_not_stemmed():
    assert scores(k("c", {K: "risk"}), k("p", {K: "risks"}))[K] > 0


def test_two_ids_folding_to_the_same_section_raise():
    both = k("c", {("10-K405", "1A"): "a", ("10-K", "1A"): "b"})
    with pytest.raises(ValueError, match="1A"):
        compare_filings(both, k("p", {K: "a"}))
    with pytest.raises(ValueError, match="1A"):
        compare_filings(k("c", {K: "a"}), both)
