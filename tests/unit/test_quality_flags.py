"""Quality flags (issue #34): Python marks suspicious Sections, dbt decides. Synthetic documents; the real Filings are at the end."""

import csv
from pathlib import Path

import pytest

from src.extraction.sections import (
    CODE_VERSION,
    END_WINDOW,
    QUALITY_FLAGS,
    START_WINDOW,
    flag_sections,
    normalize,
)

SEED = Path(__file__).parents[2] / "dbt" / "seeds" / "section_quality_flags.csv"
PROSE = "The company sells widgets in many countries and keeps its books in dollars. " * 4


def heading(item, title):
    return f"<p>Item {item}. {title}</p>"


def flags(document, found, form="10-K"):
    """The flags of each Section after `found` (edgartools' (key, part, text)) is flagged against `document`."""
    split = flag_sections(document, form, normalize(found, form))
    return {section_id: set(section.quality_flags) for section_id, section in split.sections.items()}


def test_the_flags_python_writes_are_the_flags_the_dbt_seed_explains():
    with SEED.open() as f:
        assert {row["flag"] for row in csv.DictReader(f)} == set(QUALITY_FLAGS)


def test_the_first_number_of_the_code_version_was_raised_because_the_stored_text_changed_meaning():
    assert int(CODE_VERSION.split("+")[0]) >= 2


# --- later scored Item's heading inside a Section --------------------------------------------------------------------------
BODY = "Our business is selling widgets to customers around the world through many channels."


def later(text, key="part_i_item_1a"):
    """Flags of a Section with `text` when its Item is followed in the document by nothing else."""
    document = f"<html><body>{heading('1A', 'Risk Factors')}<p>{text.replace(chr(10), '</p><p>')}</p><p>SIGNATURES</p></body></html>"
    return flags(document, [(key, "I", text)])[("10-K", "1A")]


def test_a_later_scored_items_heading_at_the_start_of_a_line_fails_the_section():
    assert "later_item_heading" in later(f"{BODY}\nItem 7. Management's Discussion and Analysis\n{BODY}")
    assert "later_item_heading" in later(f"{BODY}\nITEM 9A CONTROLS AND PROCEDURES\n{BODY}")
    assert "later_item_heading" in later(f"{BODY}.\nItem 7A.\nQuantitative and Qualitative Disclosures\n{BODY}")  # heading alone on its line


@pytest.mark.parametrize(
    "text",
    [
        f"{BODY} For market risk see Item 7A for details.",  # a reference in the middle of a sentence
        f"{BODY} For market risk, see\nItem 7A. Quantitative and Qualitative Disclosures About Market Risk of this report.",  # wrapped
        f"{BODY}\nSee “\nItem 7. Management's Discussion\n.” for a discussion of the risks.",  # a link
        f"{BODY}\nItem 7. Management's Discussion and Analysis 42\nItem 7A. Quantitative and Qualitative Disclosures 51\n{BODY}",  # contents
        f"{BODY}\nItem 1B. Unresolved Staff Comments\n{BODY}",  # an Item that is not scored
        f"{BODY}\nItem 1A. Risk Factors\n{BODY}",  # its own heading again
        f"Item 1. Business\n{BODY}",  # an earlier Item
    ],
)
def test_a_reference_a_contents_line_or_an_earlier_or_own_item_is_no_later_heading(text):
    assert "later_item_heading" not in later(text)


def test_in_a_10q_the_later_items_follow_the_part_order():
    def part_two(text):
        document = f"<p>Item 1. Legal Proceedings</p><p>{text}</p><p>SIGNATURES</p>"
        return flags(document, [("part_ii_item_1", "II", text)], "10-Q")[("10-Q", "II", "1")]

    assert "later_item_heading" in part_two(f"{BODY}\nItem 1A. Risk Factors\n{BODY}")
    assert "later_item_heading" not in part_two(f"{BODY}\nItem 2. Unregistered Sales\n{BODY}")  # 2 is not scored in Part II


# --- the document around the Section ---------------------------------------------------------------------------------------
def doc(*blocks):
    return "<html><body>" + "".join(f"<p>{block}</p>" for block in blocks) + "</body></html>"


def one(document, item_key, text, form="10-K"):
    (result,) = flags(document, [(item_key, "I" if form == "10-Q" else None, text)], form).values()
    return result


def test_a_section_with_its_heading_before_it_and_the_next_heading_after_it_has_no_flag():
    document = doc("Item 1A. Risk Factors", PROSE, "Item 1B. Unresolved Staff Comments", "None.")
    assert one(document, "part_i_item_1a", PROSE) == set()


def test_the_heading_may_be_in_the_text_of_the_section():
    text = f"Item 1A. Risk Factors {PROSE}"
    document = doc(f"Item 1A. Risk Factors {PROSE}", "Item 1B. Unresolved Staff Comments")
    assert one(document, "part_i_item_1a", text) == set()


def test_no_heading_of_its_own_item_before_the_start_fails_the_start():
    document = doc("Item 2. Properties", PROSE, "Item 3. Legal Proceedings")
    assert one(document, "part_i_item_1a", PROSE) == {"no_start_heading"}


def test_a_heading_too_far_before_the_start_does_not_count():
    document = doc("Item 1A. Risk Factors", "x" * (START_WINDOW + 50), PROSE, "Item 1B. Unresolved Staff Comments")
    assert "no_start_heading" in one(document, "part_i_item_1a", PROSE)


def test_the_number_must_be_the_sections_own_item_not_a_longer_one():
    document = doc("Item 1A. Risk Factors", PROSE, "Item 1B. Unresolved Staff Comments")
    assert one(document, "part_i_item_1", PROSE) == {"no_start_heading"}  # "Item 1A" is not Item 1


@pytest.mark.parametrize("after", ["Item 1B. Unresolved Staff Comments", "PART II", "SIGNATURES", "Signature"])
def test_an_item_part_or_signature_heading_just_after_the_end_is_fine(after):
    assert one(doc("Item 1A. Risk Factors", PROSE, after), "part_i_item_1a", PROSE) == set()


def test_the_end_of_the_document_is_fine():
    assert one(doc("Item 1A. Risk Factors", PROSE), "part_i_item_1a", PROSE) == set()


def test_prose_after_the_end_fails_the_end():
    document = doc("Item 1A. Risk Factors", PROSE, "The board met in March to approve the budget for the next year.")
    assert one(document, "part_i_item_1a", PROSE) == {"no_end_heading"}


def test_a_heading_too_far_after_the_end_does_not_count():
    document = doc("Item 1A. Risk Factors", PROSE, "y" * (END_WINDOW + 50), "Item 1B. Unresolved Staff Comments")
    assert "no_end_heading" in one(document, "part_i_item_1a", PROSE)


def test_a_section_that_cannot_be_found_only_gets_not_located_never_a_failing_flag():
    document = doc("Item 2. Properties", "Completely different words appear here instead of the section text we look for.")
    assert one(document, "part_i_item_1a", PROSE) == {"not_located"}


def test_words_that_repeat_pass_when_any_place_is_followed_by_a_heading():
    last = "Disruptions in the financial markets may materially adversely affect the availability and cost of credit to us."
    text = f"{PROSE} {last}"
    document = doc("Item 1A. Risk Factors", f"{PROSE} {last}", "Another risk factor ends the same way. " + last,
                   "Item 1B. Unresolved Staff Comments")
    assert one(document, "part_i_item_1a", text + " Another risk factor ends the same way. " + last) == set()


def test_punctuation_and_glued_words_do_not_stop_the_section_from_being_found():
    document = doc("ITEM 7AQUANTITATIVE AND QUALITATIVE DISCLOSURES ABOUT MARKET RISK", "We do “not” hedge: foreign currency.", "ITEM 8.")
    text = "ITEM 7A QUANTITATIVE AND QUALITATIVE DISCLOSURES ABOUT MARKET RISK We do not hedge foreign currency."
    assert one(document, "part_ii_item_7a", text) == set()


# --- a usual title counts as a heading only when it is all a block holds ---------------------------------------------------
def test_the_usual_title_of_the_item_before_the_start_counts_as_its_heading():
    assert one(doc("RISK FACTORS", PROSE, "Item 1B. Unresolved Staff Comments"), "part_i_item_1a", PROSE) == set()
    assert one(doc("Item 1A.", "Risk Factors (continued)", PROSE, "Item 1B."), "part_i_item_1a", PROSE) == set()


def test_the_same_words_inside_a_sentence_do_not_count():
    document = doc("The board reviewed the risk factors", PROSE, "Item 1B. Unresolved Staff Comments")
    assert one(document, "part_i_item_1a", PROSE) == {"no_start_heading"}
    document = doc("Item 1A. Risk Factors", PROSE, "We describe our business and the risk factors elsewhere in this report today")
    assert one(document, "part_i_item_1a", PROSE) == {"no_end_heading"}


def test_the_title_of_another_item_after_the_end_counts_but_not_the_title_of_the_item_itself():
    assert one(doc("Item 1A. Risk Factors", PROSE, "UNRESOLVED STAFF COMMENTS"), "part_i_item_1a", PROSE) == set()
    assert one(doc("Item 1A. Risk Factors", PROSE, "Risk Factors"), "part_i_item_1a", PROSE) == {"no_end_heading"}


def test_a_title_table_is_per_form_so_a_10q_item_has_its_10q_title():
    document = doc("Legal Proceedings", PROSE, "Risk Factors")
    assert one(document, "part_ii_item_1", PROSE, "10-Q") == set()
    document = doc("Financial Statements", PROSE, "Risk Factors")  # Item 1 of a 10-K is the business, not the statements
    assert "no_start_heading" in one(document, "part_i_item_1", PROSE)


def test_a_plain_text_document_has_a_block_per_line():
    document = f"Item 1. Business\n\n{PROSE}\n\nITEM 2. PROPERTIES\n"
    assert one(document, "part_i_item_1", PROSE) == set()
    document = f"PART I\nBUSINESS\n{PROSE}\nPROPERTIES\n"
    assert one(document, "part_i_item_1", PROSE) == set()


def test_flags_that_were_already_there_stay():
    split = normalize([("part_i_item_1a", "I", PROSE), ("part_i_item_1a", "I", PROSE + "!")], "10-K")
    flagged = flag_sections(doc("Item 1A. Risk Factors", PROSE), "10-K", split)
    assert "duplicate_section_id" in flagged.sections[("10-K", "1A")].quality_flags


# --- real Filings ----------------------------------------------------------------------------------------------------------
def test_the_two_wrong_sections_of_ibm_q1_2011_fail_and_no_correct_scored_section_of_the_test_filings_does():
    import gzip

    from src.extraction.sections import SCORED_SECTIONS, split_filing
    from tests.unit.test_section_extraction import FILINGS, needs_edgar

    needs_edgar()
    failing = {"duplicate_section_id", "later_item_heading", "no_start_heading", "no_end_heading"}
    failed = {}
    for path in sorted(FILINGS.glob("*.gz")):
        form = {"10k405": "10-K405", "10k": "10-K", "10q": "10-Q"}[path.name.split("-")[1]]
        split = split_filing(gzip.decompress(path.read_bytes()).decode("utf-8", "replace"), form)
        scored = SCORED_SECTIONS["10-K" if form.startswith("10-K") else "10-Q"]
        for section_id, section in split.sections.items():
            if section_id in scored and failing & set(section.quality_flags):
                failed[(path.name.split(".")[0], "/".join(section_id))] = sorted(failing & set(section.quality_flags))
    assert failed == {
        ("ibm-10q-2011q1", "10-Q/I/2"): ["no_end_heading"],  # cut short, and has lost its own heading
        ("ibm-10q-2011q1", "10-Q/II/1"): ["no_start_heading"],  # holds the end of Part I Item 2
    }
