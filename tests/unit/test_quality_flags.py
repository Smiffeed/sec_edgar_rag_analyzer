"""Quality flags (issue #34): Python marks suspicious Sections, dbt decides. Synthetic documents; the real Filings are at the end."""

import csv
from pathlib import Path

import pytest

from src.extraction.sections import (
    CODE_VERSION,
    END_WINDOW,
    LOST_TEXT_MIN_RATIO,
    QUALITY_FLAGS,
    START_WINDOW,
    _plain,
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
    assert int(CODE_VERSION.split("+")[0]) >= 3  # 3: the flag lost_text


# --- a later Item's heading inside a Section -------------------------------------------------------------------------------
BODY = "Our business is selling widgets to customers around the world through many channels."


def later(text, key="part_i_item_1a"):
    """Flags of a Section with `text` when its Item is followed in the document by nothing else."""
    document = f"<html><body>{heading('1A', 'Risk Factors')}<p>{text.replace(chr(10), '</p><p>')}</p><p>SIGNATURES</p></body></html>"
    return flags(document, [(key, "I", text)])[("10-K", "1A")]


def test_a_later_items_heading_at_the_start_of_a_line_fails_the_section():
    assert "later_item_heading" in later(f"{BODY}\nItem 7. Management's Discussion and Analysis\n{BODY}")
    assert "later_item_heading" in later(f"{BODY}\nITEM 9A CONTROLS AND PROCEDURES\n{BODY}")
    assert "later_item_heading" in later(f"{BODY}.\nItem 7A.\nQuantitative and Qualitative Disclosures\n{BODY}")  # heading alone on its line


@pytest.mark.parametrize("before", ["45", "Table of Contents", "Silver ($/oz) 24.10 25.00 $25.00", "Page 45 of 130"])
def test_an_item_number_and_its_title_alone_on_a_line_is_a_heading_after_a_page_number_or_a_table_row(before):
    heading_line = "ITEM 7A. QUANTITATIVE AND QUALITATIVE DISCLOSURES ABOUT MARKET RISK"
    assert "later_item_heading" in later(f"{BODY}\n{before}\n{heading_line}\n{BODY}")


@pytest.mark.parametrize(
    "text",
    [
        f"{BODY} For market risk, see\nItem 7A. Quantitative and Qualitative Disclosures About Market Risk",  # wrapped sentence
        f"{BODY} See “\nItem 7A. Quantitative and Qualitative Disclosures About Market Risk\n.” for the risks.",  # an opening quote
        f"{BODY}\n45\nItem 7A. Quantitative and Qualitative Disclosures About Market Risk\n” for the risks.",  # the next line closes it
        f"{BODY}\n45\nItem 7A of this report describes our market risk in detail.",  # not only the Item number and its title
        f"{BODY}\nRevenue grew.\nItem 7A of this report describes our market risk in detail.",  # a sentence that starts with Item
    ],
)
def test_a_reference_is_no_heading_even_when_its_line_holds_only_the_item_and_its_title(text):
    assert "later_item_heading" not in later(text)


@pytest.mark.parametrize(
    "text",
    [
        f"{BODY} For market risk see Item 7A for details.",  # a reference in the middle of a sentence
        f"{BODY} For market risk, see\nItem 7A. Quantitative and Qualitative Disclosures About Market Risk of this report.",  # wrapped
        f"{BODY}\nSee “\nItem 7. Management's Discussion\n.” for a discussion of the risks.",  # a link
        f"{BODY}\nItem 7. Management's Discussion and Analysis 42\nItem 7A. Quantitative and Qualitative Disclosures 51\n{BODY}",  # contents
        f"{BODY}\nItem 1A. Risk Factors\n{BODY}",  # its own heading again
        f"Item 1. Business\n{BODY}",  # an earlier Item
    ],
)
def test_a_reference_a_contents_line_or_an_earlier_or_own_item_is_no_later_heading(text):
    assert "later_item_heading" not in later(text)


@pytest.mark.parametrize("item", ["1B. Unresolved Staff Comments", "2. Properties", "4. Mine Safety Disclosures", "8. Financial Statements"])
def test_a_later_item_that_is_not_scored_counts_too(item):
    assert "later_item_heading" in later(f"{BODY}\nItem {item}\n{BODY}")


def test_a_section_under_a_joined_heading_gets_no_later_heading_for_the_numbers_in_its_own_heading():
    for own in ("Items 1 and 2. Business and Properties", "ITEMS 1. AND 2. BUSINESS AND PROPERTIES", "Item 1 and 2. Business and Properties"):
        text = f"{own}\n{BODY}"
        document = doc(own, BODY, "Item 1A. Risk Factors")
        assert "later_item_heading" not in flags(document, [("part_i_item_1", "I", text)])[("10-K", "1")]


def test_in_a_10q_the_later_items_are_those_of_the_same_part_and_part_one_also_sees_a_part_two_heading():
    def section(part, key, text):
        item = key.rsplit("_", 1)[1].upper()
        document = f"<p>Item {item}. x</p><p>{text}</p><p>SIGNATURES</p>"
        return flags(document, [(key, part, text)], "10-Q")[("10-Q", part, item)]

    assert "later_item_heading" in section("II", "part_ii_item_1", f"{BODY}\nItem 1A. Risk Factors\n{BODY}")
    assert "later_item_heading" in section("II", "part_ii_item_1", f"{BODY}\nItem 2. Unregistered Sales\n{BODY}")  # not scored
    assert "later_item_heading" not in section("II", "part_ii_item_1a", f"{BODY}\nItem 1. Legal Proceedings\n{BODY}")  # earlier
    assert "later_item_heading" in section("I", "part_i_item_2", f"{BODY}\nItem 4. Controls and Procedures\n{BODY}")  # not scored
    assert "later_item_heading" in section("I", "part_i_item_2", f"{BODY}\n45\nPART II\n{BODY}")
    assert "later_item_heading" in section("I", "part_i_item_2", f"{BODY}\nPART II - OTHER INFORMATION\n{BODY}")
    assert "later_item_heading" not in section("II", "part_ii_item_1", f"{BODY}\nPART II\n{BODY}")  # a Part II Section may repeat it
    assert "later_item_heading" not in section("I", "part_i_item_2", f"{BODY} The risks are listed in Part II of this report.")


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


def test_inline_tags_join_their_text_and_block_tags_separate_it():
    assert "Analysis of Financial" in _plain("<p>Management&#8217;s Discussion and Analysis o</font><font>f Financial Condition</p>")
    assert "Item 1A" in _plain("<p>I</span><span>tem 1A. Risk</p>")
    assert _plain("<p>Item 1</p><p>Business</p>").split("\x1e")[:2] == ["Item 1", "Business"]
    assert _plain("<td>one</td><td>two</td>") == "one\x1etwo"


def test_a_tag_inside_a_word_does_not_hide_the_heading_or_the_section_start():
    document = doc("I</span><span>tem 1A. Ris</font><font>k Factors", PROSE, "Item 1B. Unresolved Staff Comments")
    assert one(document, "part_i_item_1a", PROSE) == set()
    glued = "<p>ITEM 7A. QUANTITATIVE AND QUALITATIVE DISCLOSURES ABOUT MARK</font><font>ET RISK We do not hedge.</p><p>ITEM 8.</p>"
    assert one(glued, "part_ii_item_7a", "ITEM 7A. QUANTITATIVE AND QUALITATIVE DISCLOSURES ABOUT MARKET RISK We do not hedge.") == set()


# --- joined Items: "Items 1 and 2" only at the start of a block ------------------------------------------------------------
@pytest.mark.parametrize("joined", ["ITEMS 1. AND 2. BUSINESS AND PROPERTIES", "Items 1 and 2. Business and Properties", "Items 1, 2 & 3"])
def test_a_joined_heading_at_the_start_of_a_block_is_the_heading_of_each_item_it_names(joined):
    assert one(doc(joined, PROSE, "Item 1A. Risk Factors"), "part_i_item_1", PROSE) == set()


def test_a_joined_heading_works_for_any_numbers():
    assert one(doc("Items 7. and 7A. Management's Discussion and Analysis", PROSE, "Item 8. Financial Statements"),
               "part_ii_item_7", PROSE) == set()


def test_a_joined_heading_must_name_the_items_section_and_stand_at_the_start_of_a_block():
    assert one(doc("Items 3 and 4. Other", PROSE, "Item 1A. Risk Factors"), "part_i_item_1", PROSE) == {"no_start_heading"}
    cross_reference = "See Part I, Items 1 and 2. Business and Properties for the description of our assets"
    assert one(doc(cross_reference, PROSE, "Item 1A. Risk Factors"), "part_i_item_1", PROSE) == {"no_start_heading"}
    assert one(doc("Item I. Business", PROSE, "Item 1A. Risk Factors"), "part_i_item_1", PROSE) == {"no_start_heading"}  # no Roman numerals


def test_a_joined_heading_after_the_end_ends_the_section_only_at_the_start_of_a_block():
    assert one(doc("Item 9B. Other Information", PROSE, "ITEMS 10, 11, 12 and 13"), "part_ii_item_9b", PROSE) == set()
    assert one(doc("Item 9B. Other Information", PROSE, "These are discussed in Items 10, 11, 12 and 13 of this report"),
               "part_ii_item_9b", PROSE) == {"no_end_heading"}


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

    from src.engine.filing_comparison import SCORED_SECTIONS
    from src.extraction.sections import split_filing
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


# --- text lost in extraction (the words of the Section against the words of the document between its start and end) -----------
RISKS = [f"Risk number {n} could harm our business and results of operations in several important ways, see note {n} below." for n in range(40)]


def lost(kept):
    """Flags of a Section made of the paragraphs in `kept` (indexes of RISKS), in a document that holds all 40 of them."""
    document = doc("Item 1A. Risk Factors", *RISKS, "Item 1B. Unresolved Staff Comments")
    return one(document, "part_i_item_1a", " ".join(RISKS[n] for n in kept))


def test_a_section_that_lost_more_than_a_twentieth_of_its_words_gets_the_warning_flag_lost_text():
    assert LOST_TEXT_MIN_RATIO == 0.95
    assert lost([n for n in range(40) if n not in {10, 15, 20, 25, 30}]) == {"lost_text"}  # 5 of 40 paragraphs: 12.5%, like Tetra Tech
    assert lost([n for n in range(40) if n not in {10, 20, 30}]) == {"lost_text"}  # 7.5%


def test_a_section_that_lost_a_few_words_has_no_flag_and_neither_has_one_that_lost_none():
    assert lost(range(40)) == set()
    assert lost([n for n in range(40) if n != 20]) == set()  # 2.5%: the page numbers and headers edgartools drops on purpose


def test_the_flag_needs_every_place_to_be_below_the_limit_so_a_repeated_last_sentence_cannot_invent_a_loss():
    # The last words of the Section come again after its true end, so one place gives a longer span (ratio 0.81) and one the right
    # span (1.0): only a loss that every place shows is a loss. `any` instead of `all` (or the last place only) flags this one.
    others = [f"Unrelated paragraph {n} says something else entirely about the offices and the staff of the company." for n in range(6)]
    document = doc("Item 1A. Risk Factors", *RISKS[:30], *others, RISKS[29], "Item 1B. Unresolved Staff Comments")
    assert one(document, "part_i_item_1a", " ".join(RISKS[:30])) == set()


def test_lost_text_only_warns_in_the_seed():
    with SEED.open() as f:
        assert {row["flag"]: row["outcome"] for row in csv.DictReader(f)}["lost_text"] == "warn"


def test_tetra_techs_risk_factors_of_fiscal_2015_warn_that_they_lost_their_bold_headlines():
    """Item 1A of the 10-K FY2015 (edgartools repository, tests/fixtures/heldout_retired) loses 11% of its words; no other scored Section does."""
    import gzip

    from src.engine.filing_comparison import SCORED_SECTIONS
    from src.extraction.sections import split_filing
    from tests.unit.test_section_extraction import FILINGS, needs_edgar

    needs_edgar()
    split = split_filing(gzip.decompress((FILINGS / "tetratech-10k-fy2015.htm.gz").read_bytes()).decode("utf-8", "replace"), "10-K")
    scored = SCORED_SECTIONS["10-K"]
    assert {sid for sid, s in split.sections.items() if sid in scored and "lost_text" in s.quality_flags} == {("10-K", "1A")}
    assert set(split.sections[("10-K", "1A")].quality_flags) == {"lost_text"}  # a warning: nothing fails it


# --- no quadratic time ------------------------------------------------------------------------------------------------------
def test_long_runs_of_spaces_and_unclosed_tags_take_no_time():
    import time

    from src.extraction.sections import _has_later_heading

    started = time.monotonic()
    _has_later_heading("Item 7A.  Quantitative" + " " * 60_000 + "x\n" + BODY, "10-K", ("10-K", "1A"))
    _has_later_heading("Item 7A." + "\xa0" * 60_000 + "x", "10-K", ("10-K", "1A"))
    unclosed = "<b " * 200_000  # a tag that never closes, 600 kB
    assert "word" in _plain(f"{unclosed} word")
    assert _plain("x <x " + "y " * 1000 + "word").endswith("word")  # a stray "<" in plain text is no tag
    assert time.monotonic() - started < 5  # about 0.1 s now; 7 s and 50 s before the regular expressions were fixed
