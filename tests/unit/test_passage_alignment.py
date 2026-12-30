import time

import pytest

from src.engine.passage_alignment import Passage, align_passages, split_sentences


class FakeEmbedder:
    """Maps each sentence to a chosen vector and records every call."""

    def __init__(self, vectors=None):
        self.vectors = vectors or {}
        self.calls = []

    def __call__(self, sentences):
        self.calls.append(list(sentences))
        return [self.vectors[s] for s in sentences]


def align(current, predecessor, vectors=None, **kwargs):
    embedder = FakeEmbedder(vectors)
    return align_passages(current, predecessor, embedder, **kwargs), embedder


def kinds(result):
    return [(p.kind, p.current_text, p.predecessor_text) for p in result.passages]


def test_inserted_sentence_is_added_and_deleted_sentence_is_removed():
    result, embedder = align("Keep this. New risk appears.", "Keep this.")
    assert kinds(result) == [("added", "New risk appears.", None)]
    result, embedder = align("Keep this.", "Keep this. Old risk faded.")
    assert kinds(result) == [("removed", None, "Old risk faded.")]
    assert embedder.calls == []  # one side has nothing unmatched


def test_reworded_sentence_above_threshold_is_modified_and_keeps_both_versions():
    vectors = {"Sales rose 5%.": [1, 0], "Sales grew 5%.": [1, 0.1]}
    result, _ = align("Sales grew 5%.", "Sales rose 5%.", vectors)
    assert kinds(result) == [("modified", "Sales grew 5%.", "Sales rose 5%.")]


def test_best_match_below_threshold_is_one_added_and_one_removed():
    vectors = {"New topic here.": [1, 0], "Old topic gone.": [0, 1]}
    result, _ = align("New topic here.", "Old topic gone.", vectors)
    assert kinds(result) == [("added", "New topic here.", None), ("removed", None, "Old topic gone.")]


def test_similarity_at_the_threshold_is_modified():
    vectors = {"a b.": [1, 0], "a c.": [1, 0]}
    result, _ = align("a b.", "a c.", vectors, alignment_threshold=1.0)
    assert [p.kind for p in result.passages] == ["modified"]


def test_identical_non_unit_vectors_match_at_threshold_one():
    vectors = {"New wording.": [3, 4, 5], "Old wording.": [3, 4, 5]}
    result, _ = align("New wording.", "Old wording.", vectors, alignment_threshold=1.0)
    assert [p.kind for p in result.passages] == ["modified"]


def test_scaled_equal_vectors_tie_in_sentence_order():
    vectors = {"A1.": [1, 1, 1], "A2.": [1, 1, 1], "B1.": [3, 3, 3], "B2.": [2, 2, 2]}
    result, _ = align("A1. A2.", "B1. B2.", vectors)
    assert kinds(result) == [("modified", "A1.", "B1."), ("modified", "A2.", "B2.")]


def test_near_miss_just_below_the_threshold_is_not_modified():
    vectors = {"New one.": [1, 0], "Old one.": [0.6, 0.8]}  # cosine 0.6
    result, _ = align("New one.", "Old one.", vectors, alignment_threshold=0.601)
    assert [p.kind for p in result.passages] == ["added", "removed"]
    result, _ = align("New one.", "Old one.", vectors, alignment_threshold=0.6)
    assert [p.kind for p in result.passages] == ["modified"]


def test_the_embedder_receives_exactly_the_unmatched_sentences_once():
    vectors = {"Changed now.": [1, 0], "Changed then.": [1, 0]}
    _, embedder = align("Same. Changed now.", "Same. Changed then.", vectors)
    assert embedder.calls == [["Changed now.", "Changed then."]]


def test_modified_passage_keeps_original_case_and_spacing_on_both_sides():
    vectors = {"Sales  GREW\nfast.": [1, 0], "sales rose  Fast.": [1, 0]}
    result, _ = align("Sales  GREW\nfast.", "sales rose  Fast.", vectors)
    assert kinds(result) == [("modified", "Sales  GREW\nfast.", "sales rose  Fast.")]


def test_whitespace_and_case_only_differences_are_not_changes():
    result, embedder = align("The  RISK\nrises.   Next one.", "the risk rises. Next ONE.")
    assert result.passages == ()
    assert result.word_count == 0
    assert embedder.calls == []


def test_identical_texts_have_no_passages_and_never_call_the_embedder():
    result, embedder = align("One. Two. Three.", "One. Two. Three.")
    assert result.passages == () and embedder.calls == []


def test_word_count_is_added_words_removed_words_and_only_the_words_that_differ_in_a_modified_passage():
    vectors = {
        "Revenue grew a lot this year.": [1, 0],
        "Revenue rose.": [1, 0.1],
        "Brand new sentence here.": [0, 1],
        "Gone sentence.": [-1, 0],
    }
    result, _ = align(
        "Revenue grew a lot this year. Brand new sentence here.",
        "Revenue rose. Gone sentence.",
        vectors,
    )
    # "grew a lot this year" replaces "rose": the longer side (5 words) counts
    assert [(p.kind, p.word_count) for p in result.passages] == [("modified", 5), ("added", 4), ("removed", 2)]
    assert result.word_count == 11


def test_a_modified_passage_where_only_numbers_changed_counts_zero_words():
    vectors = {"Sales were $1,200 million in 2024 (up 5%).": [1, 0], "Sales were $1,100 million in 2023 (up 3%).": [1, 0]}
    result, _ = align("Sales were $1,200 million in 2024 (up 5%).", "Sales were $1,100 million in 2023 (up 3%).", vectors)
    assert [(p.kind, p.word_count) for p in result.passages] == [("modified", 0)]
    assert result.word_count == 0


def test_a_modified_passage_counts_inserted_deleted_and_replaced_words_and_ignores_case_and_punctuation():
    vectors = {
        "We MAY lose, a key customer in Europe.": [1, 0],
        "We may lose a key customer.": [1, 0],
        "The plan covers five sites.": [0, 1],
        "The plan covers nine sites in total.": [0, 1],
    }
    result, _ = align(
        "We MAY lose, a key customer in Europe. The plan covers nine sites in total.",
        "We may lose a key customer. The plan covers five sites.",
        vectors,
    )
    # "in Europe" inserted: 2; "five" -> "nine" replaced: 1, "in total" inserted: 2
    assert [(p.kind, p.word_count) for p in result.passages] == [("modified", 2), ("modified", 3)]


def test_a_modified_passage_counts_the_words_deleted_as_well_as_the_words_inserted():
    vectors = {"We may lose a key customer.": [1, 0], "We may lose a key customer in Europe.": [1, 0],
               "The plan covers five big sites.": [0, 1], "The plan covers nine sites.": [0, 1]}
    result, _ = align("We may lose a key customer. The plan covers nine sites.",
                      "We may lose a key customer in Europe. The plan covers five big sites.", vectors)
    # "in Europe" deleted: 2; "five big" replaced by "nine": the longer side, 2
    assert [(p.kind, p.word_count) for p in result.passages] == [("modified", 2), ("modified", 2)]


def test_the_word_comparison_does_not_drop_common_words_as_junk_in_a_long_passage():
    before = " ".join(["the of"] * 150 + ["alpha beta"] + ["the of"] * 150)
    after = " ".join(["the of"] * 150 + ["gamma"] + ["the of"] * 150)
    result, _ = align(after, before, {before: [1, 0], after: [1, 0]})
    assert [(p.kind, p.word_count) for p in result.passages] == [("modified", 2)]  # two words replaced by one


def test_a_word_holds_at_least_one_letter():
    result, _ = align("Section 7 of 2024 $ 12 (a) 5% - 3", "")
    assert [p.word_count for p in result.passages] == [3]  # Section, of, a; the figures and marks are not words


def test_a_removal_of_25_words_counts_25_words():
    removed = " ".join(f"Word{chr(97 + i)}" for i in range(25)) + "."
    result, _ = align("Kept sentence.", f"Kept sentence. {removed}")
    assert [(p.kind, p.word_count) for p in result.passages] == [("removed", 25)]
    assert result.word_count == 25


def test_a_long_table_line_counts_its_words_not_its_figures():
    row = "Net sales " + " ".join(f"$ {1000 + i:,} {2000 + i:,} {3000 + i}%" for i in range(3000))
    changed = row.replace("$ 1,100", "$ 9,999", 1)  # figures only
    result, _ = align(changed, row, {row: [1, 0], changed: [1, 0]})
    assert [(p.kind, p.word_count) for p in result.passages] == [("modified", 0)]
    result, _ = align(row, "", {row: [1, 0]})
    assert [(p.kind, p.word_count) for p in result.passages] == [("added", 2)]  # "Net", "sales"


def test_a_sentence_repeated_now_but_once_before_is_one_unchanged_and_one_added():
    result, embedder = align("Same. Same.", "Same.")
    assert kinds(result) == [("added", "Same.", None)]
    assert embedder.calls == []
    result, _ = align("Same.", "Same. Same.")
    assert kinds(result) == [("removed", None, "Same.")]


def test_two_current_sentences_competing_for_one_predecessor_sentence():
    vectors = {
        "Closer reword.": [1, 0.05],
        "Looser reword.": [1, 0.3],
        "Original.": [1, 0],
    }
    result, _ = align("Looser reword. Closer reword.", "Original.", vectors, alignment_threshold=0.9)
    assert kinds(result) == [
        ("added", "Looser reword.", None),
        ("modified", "Closer reword.", "Original."),
    ]


def test_equal_similarity_goes_to_the_earlier_current_sentence_then_the_earlier_predecessor():
    vectors = {"A1.": [1, 0], "A2.": [1, 0], "B1.": [1, 0], "B2.": [1, 0]}
    result, _ = align("A1. A2.", "B1. B2.", vectors)
    assert kinds(result) == [("modified", "A1.", "B1."), ("modified", "A2.", "B2.")]


def test_passages_are_ordered_current_first_then_removed_in_predecessor_order():
    vectors = {"N1.": [1, 0], "N2.": [0, 1], "O1.": [-1, 0], "O2.": [0, -1], "Mid new.": [1, 1], "Mid old.": [1, 1]}
    result, _ = align("N1. Mid new. N2.", "O1. Mid old. O2.", vectors, alignment_threshold=0.99)
    assert kinds(result) == [
        ("added", "N1.", None),
        ("modified", "Mid new.", "Mid old."),
        ("added", "N2.", None),
        ("removed", None, "O1."),
        ("removed", None, "O2."),
    ]


def test_zero_vector_never_matches_at_the_default_threshold():
    vectors = {"Z.": [0, 0], "Y.": [0, 0]}
    result, _ = align("Z.", "Y.", vectors)
    assert [p.kind for p in result.passages] == ["added", "removed"]


def test_empty_texts():
    assert align("", "")[0].passages == ()
    only_new, embedder = align("One. Two.", "  \n\n ")
    assert [p.kind for p in only_new.passages] == ["added", "added"]
    assert only_new.word_count == 2 and embedder.calls == []
    only_old, embedder = align("", "One. Two.")
    assert [p.kind for p in only_old.passages] == ["removed", "removed"]
    assert only_old.word_count == 2 and embedder.calls == []  # the removed sentences count


def test_embedder_must_return_one_vector_per_sentence():
    with pytest.raises(ValueError):
        align_passages("A.", "B.", lambda sentences: [[1.0]])


@pytest.mark.parametrize(
    ("text", "sentences"),
    [
        ("Revenue was $1.2 million. Costs fell.", ["Revenue was $1.2 million.", "Costs fell."]),
        (
            "Acme Inc. grew in the U.S. Securities markets. See No. 5 below.",
            ["Acme Inc. grew in the U.S. Securities markets.", "See No. 5 below."],
        ),
        ("It rose! Did it fall? No change.", ["It rose!", "Did it fall?", "No change."]),
        (
            "He said \u201cSales rose.\u201d The board agreed.",
            ["He said \u201cSales rose.\u201d", "The board agreed."],
        ),
        (
            "Sales rose. \u201cThe board agreed,\u201d he said.",
            ["Sales rose.", "\u201cThe board agreed,\u201d he said."],
        ),
        ("The approx. 5 days passed. Done.", ["The approx. 5 days passed.", "Done."]),
        ("See Sec. 5 and Reg. S-K. Done.", ["See Sec. 5 and Reg. S-K.", "Done."]),
        ("Sales rose.\n\u2022 Costs fell.", ["Sales rose.", "\u2022 Costs fell."]),
        ("Sales rose. (1) Costs fell.", ["Sales rose.", "(1) Costs fell."]),
        ("Heading without period\n\nNext sentence.", ["Heading without period", "Next sentence."]),
        ("This sentence\ncontinues here. Done.", ["This sentence\ncontinues here.", "Done."]),
    ],
)
def test_sentence_splitting(text, sentences):
    result, _ = align(text, "")
    assert [p.current_text for p in result.passages] == sentences
    assert all(isinstance(p, Passage) for p in result.passages)


@pytest.mark.parametrize(
    ("text", "sentences"),
    [
        # a blank line in the middle of a sentence: no end mark before it, the sentence goes on after it
        ("We expect to\n\ncontinue investing in growth. Next.", ["We expect to continue investing in growth.", "Next."]),
        ("It rose\n\n\xa0 and then fell.\xa0", ["It rose and then fell."]),
        ("One\n\nsentence\n\nover three paragraphs.", ["One sentence over three paragraphs."]),
        ("A sentence ends here. And this one\n\ncontinues.", ["A sentence ends here.", "And this one continues."]),
        # an uppercase word after the break, but the text before cannot end a sentence
        ("Borrowings under the\n\nRevolving Credit Agreement rose.", ["Borrowings under the Revolving Credit Agreement rose."]),
        ("Sales for the year ended December 31,\n\n2023 rose.", ["Sales for the year ended December 31, 2023 rose."]),
        ("A swap on our variable rate $\n\n750\n\nmillion term loan.", ["A swap on our variable rate $ 750 million term loan."]),
        # headings and list items stay apart from the next paragraph
        ("Critical Accounting Policies\n\nOur policies follow GAAP.", ["Critical Accounting Policies", "Our policies follow GAAP."]),
        ("Our risks include:\n\nour ability to grow;\n\nour ability to hire.", ["Our risks include:", "our ability to grow;", "our ability to hire."]),
        ("\u2022 loss of customers\n\n\u2022 loss of data\n\n(a) a third item", ["\u2022 loss of customers", "\u2022 loss of data", "(a) a third item"]),
        ("Sales rose.\n\nand fell later.", ["Sales rose.", "and fell later."]),
        ("\u2022 loss of customers; and\n\n\u2022 loss of data", ["\u2022 loss of customers; and", "\u2022 loss of data"]),
        ("Debt rose in 2011; and\n\nLong-term debt increased.", ["Debt rose in 2011; and", "Long-term debt increased."]),
        ("(a) loss of customers, and\n\n(b) loss of data", ["(a) loss of customers, and", "(b) loss of data"]),
    ],
)
def test_a_blank_line_does_not_end_a_sentence_that_goes_on(text, sentences):
    result, _ = align(text, "")
    assert [p.current_text for p in result.passages] == sentences


def test_a_sentence_with_a_paragraph_break_in_the_middle_is_unchanged_against_the_same_sentence_without_it():
    result, embedder = align("Sales rose to\n\nthe highest level since 2019.", "Sales rose to the highest level since 2019.")
    assert result.passages == () and embedder.calls == []


def test_splitting_a_long_text_with_many_joined_paragraphs_takes_linear_time():
    started = time.perf_counter()
    chained = split_sentences("the Company of\n\n" * 300_000 + "The end.")  # every paragraph joins the next
    lowercase = split_sentences("word\n\n" * 300_000 + "end.")
    assert [len(chained), len(lowercase)] == [1, 1]
    assert time.perf_counter() - started < 20  # about 1 s; the quadratic version took hours on this size
