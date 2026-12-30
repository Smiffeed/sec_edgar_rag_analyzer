"""Section extraction (issue #33): our ids and pointer marks over what edgartools returns.

`normalize` and `is_pointer` need no library. The tests on files split real, trimmed Filings in tests/fixtures/filings/
(Henry Schein and IBM 10-Ks and 10-Qs, Snap-on plain-text ones) with edgartools installed (group `extraction`).
"""

import gzip
import socket
from importlib.metadata import version
from pathlib import Path

import pytest

from src.extraction.sections import (
    CODE_VERSION,
    EDGARTOOLS_VERSION,
    POINTER_MAX_WORDS,
    is_pointer,
    normalize,
    split_filing,
)

FILINGS = Path(__file__).parents[1] / "fixtures" / "filings"

# Real pointers, 24 to 52 words: IBM's 10-K for 2011 (Items 7 and 8), Snap-on's 10-K405 for 2000 (Items 3 and 7) and 2001
# (Item 7), Medicis 1999 (Item 7A).
POINTERS = [
    (
        "Item 7. Management's Discussion and Analysis of Financial Condition and Results of Operations:\n\n"
        "Refer to pages 18 through 67 of IBM's 2011 Annual Report to Stockholders, which are incorporated herein by reference."
    ),
    (
        "Item 8. Financial Statements and Supplementary Data:\n\nRefer to pages 70 through 139 of IBM's 2011 Annual Report to "
        "Stockholders, which are incorporated herein by reference. Also refer to\nthe Financial Statement Schedule on page S-1 "
        "of this Form 10-K."
    ),
    (
        "Item 7: Management's Discussion and Analysis of Financial Condition and Results\nof Operations\n\nThe information "
        'required by Item 7 is contained in the section entitled\n"Management\'s Discussion and Analysis" on pages 17 through '
        "27 of Snap-on's 2001\nAnnual Report and is incorporated herein by reference."
    ),
    (
        "Item 7: Management's Discussion and Analysis of Financial Condition and Results\nof Operations\n\nThe information "
        'required by Item 7 is contained in the section entitled\n"Management\'s Discussion and Analysis of Results of '
        'Operations and Financial\nCondition" on pages 17 through 26 of Snap-on\'s 2000 Annual Report and is\nincorporated '
        "herein by reference."
    ),
    (
        "Item 3: Legal Proceedings\n\nSnap-on is involved in a suit with SPX Corporation. Further information is\ndescribed in "
        'Note 14 entitled "Commitments and Contingencies" on page 41 of\nSnap-on\'s 2000 Annual Report, which is incorporated '
        "herein by reference."
    ),
    (
        "Item 7A:  Quantitative and Qualitative Disclosures about Market Risk\n\nInformation required by this item is "
        "incorporated by reference from the discussion under the heading Market Risk and Risk Management Policies on page 21 "
        "of the 1999 Annual Report to Shareholders."
    ),
]
# Not pointers. The first two name the annual report and are longer than any pointer: content first, a reference after it
# (Snap-on Item 3, 65 words; IBM Item 9A, 144 words). The others are short and name no annual report.
NOT_POINTERS = [
    (
        "Item 3: Legal Proceedings\n\nDuring 2001, Snap-on entered into a binding arbitration process with SPX\nCorporation "
        "related to infringement of patents. The arbitrator ruled in favor of\nSPX and Snap-on paid damages of $44.0 million "
        'in January 2002 to SPX. Further\ninformation is described in Note 15 entitled "Commitments and Contingencies" on\n'
        "page 42 of Snap-on's 2001 Annual Report, which is incorporated herein by\nreference."
    ),
    (
        "Item 9A. Controls and Procedures:\n\nThe company's management evaluated, with the participation of the Chief Executive "
        "Officer and Chief Financial Officer, the effectiveness of the company's disclosure controls and procedures as of the end "
        "of the period covered by this report. Based on that evaluation, the Chief Executive Officer and Chief Financial Officer "
        "have concluded that the company's disclosure controls and procedures were effective as of the end of the period covered "
        'by this report.\n\nRefer to "Report of Management" and "Report of Independent Registered Public Accounting Firm" on '
        "pages 68 and 69 of IBM's 2011 Annual Report to Stockholders, which are incorporated herein by reference. There has been "
        "no change in the company's internal control over financial reporting that occurred during the fourth fiscal quarter that "
        "has materially affected, or is reasonably likely to materially affect, the company's internal control over financial "
        "reporting."
    ),
    (
        "Legal Proceedings For a discussion of Legal Proceedings, see Note 15 – Commitments and Contingencies of the Notes to "
        "the Consolidated Financial Statements included under Item 8."
    ),
    "There have been no material changes to the risk factors disclosed in our Annual Report on Form 10-K.",
    "The information required by this item is incorporated by reference to the Proxy Statement for the annual meeting.",
]


def load(name):
    return gzip.decompress((FILINGS / name).read_bytes()).decode("utf-8", "replace")


@pytest.mark.parametrize("text", POINTERS)
def test_a_short_reference_to_the_annual_report_is_a_pointer(text):
    assert is_pointer(text)


@pytest.mark.parametrize("text", NOT_POINTERS)
def test_a_section_with_content_or_no_annual_report_is_not_a_pointer(text):
    assert not is_pointer(text)


def test_the_limit_sits_between_the_longest_pointer_and_the_shortest_content_with_a_reference():
    longest_pointer = max(len(t.split()) for t in POINTERS)
    shortest_content = min(len(t.split()) for t in NOT_POINTERS[:2])
    assert longest_pointer <= POINTER_MAX_WORDS < shortest_content


def test_keys_become_item_ids_whatever_edgartools_calls_them():
    split = normalize(
        [("business", "I", "b"), ("part_i_item_1a", "I", "r"), ("mda", "II", "m"), ("part_ii_item_7a", "II", "a"),
         ("controls_procedures", "II", "c")],
        "10-K405",
    )
    assert list(split.sections) == [("10-K", "1"), ("10-K", "1A"), ("10-K", "7"), ("10-K", "7A"), ("10-K", "9A")]
    assert split.dropped == []


def test_a_key_that_is_no_item_is_dropped_and_listed():
    split = normalize([("part_i_item_1", "I", "b"), ("cybersecurity", None, "x"), ("part_iv_signatures", None, "s")], "10-K")
    assert list(split.sections) == [("10-K", "1")]
    assert split.dropped == ["cybersecurity", "part_iv_signatures"]


def test_10q_ids_keep_the_part_so_the_same_item_in_both_parts_stays_apart():
    split = normalize([("part_i_item_1", "I", "statements"), ("part_ii_item_1", "II", "legal")], "10-Q")
    assert {k: v.text for k, v in split.sections.items()} == {("10-Q", "I", "1"): "statements", ("10-Q", "II", "1"): "legal"}


def test_a_10q_item_whose_part_is_unknown_is_dropped_never_guessed():
    split = normalize([("mda", None, "m"), ("legal_proceedings", "II", "l")], "10-Q")
    assert list(split.sections) == [("10-Q", "II", "3")]
    assert split.dropped == ["mda"]


def test_two_keys_with_one_section_id_keep_the_longer_text_and_say_so():
    split = normalize([("business", "I", "short"), ("part_i_item_1", "I", "a longer text")], "10-K")
    (section,) = split.sections.values()
    assert section.text == "a longer text" and section.quality_flags == ("duplicate_section_id",)
    again = normalize([("part_i_item_1", "I", "a longer text"), ("business", "I", "short")], "10-K")
    assert again.sections == split.sections


@pytest.mark.parametrize("form", ["10-K/A", "8-K"])
def test_only_10k_10k405_and_10q_can_be_split(form):
    with pytest.raises(ValueError, match="only 10-K"):
        normalize([], form)


def test_the_code_version_names_the_installed_edgartools():
    pytest.importorskip("edgar")
    assert version("edgartools") == EDGARTOOLS_VERSION and EDGARTOOLS_VERSION in CODE_VERSION


@pytest.fixture
def no_network(monkeypatch):
    def refuse(*args, **kwargs):
        raise AssertionError("a network call during extraction")

    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.delenv("EDGAR_IDENTITY", raising=False)


@pytest.fixture(scope="module")
def split():
    """Every fixture split once: name -> Split. Needs edgartools."""
    pytest.importorskip("edgar")
    forms = {"10k405": "10-K405", "10k": "10-K", "10q": "10-Q"}
    return {
        path.name.split(".")[0]: split_filing(load(path.name), forms[path.name.split("-")[1]])
        for path in sorted(FILINGS.glob("*.gz"))
    }


def text(split, name, *section_id):
    return split[name].sections[section_id].text


def test_a_10k_is_split_with_no_network_and_no_identity(no_network):
    pytest.importorskip("edgar")
    sections = split_filing(load("hsic-10k-2022.htm.gz"), "10-K").sections
    assert all(("10-K", item) in sections for item in ("1", "1A", "3", "7", "7A", "9A"))


def test_scored_sections_of_a_10k_start_and_end_where_the_filing_says(split):
    sections = split["hsic-10k-2022"].sections
    assert sections[("10-K", "1")].text.startswith("Business") and sections[("10-K", "1")].text.rstrip().endswith("2003.")
    assert sections[("10-K", "1A")].text.startswith("Our business operations could be affected")
    assert sections[("10-K", "7")].text.startswith("Management’s Discussion and Analysis")
    assert sections[("10-K", "7A")].text.startswith("Quantitative and Qualitative Disclosures About Market Risk")
    assert sections[("10-K", "9A")].text.startswith("Controls and Procedures")
    assert not any(section.is_pointer for section in sections.values())


def test_a_newer_10k_has_the_item_the_older_one_lacks(split):
    assert ("10-K", "1C") in split["hsic-10k-2023"].sections and ("10-K", "1C") not in split["hsic-10k-2022"].sections


def test_ibm_2012_item_7_is_a_pointer_and_the_wrong_cybersecurity_key_is_dropped(split):
    ibm, predecessor = split["ibm-10k-fy2011"], split["ibm-10k-fy2010"]
    for item in ("3", "6", "7", "7A", "8"):  # refer to the annual report (EX-13)
        assert ibm.sections[("10-K", item)].is_pointer and predecessor.sections[("10-K", item)].is_pointer
    assert ibm.sections[("10-K", "7")].text.endswith("incorporated herein by reference.")
    assert not ibm.sections[("10-K", "9A")].is_pointer  # content, then a reference
    assert not ibm.sections[("10-K", "1")].is_pointer and not ibm.sections[("10-K", "1A")].is_pointer
    assert "cybersecurity" in ibm.dropped and "cybersecurity" not in predecessor.dropped  # a sub-heading of Item 1A
    assert ("10-K", "1C") not in ibm.sections
    assert ibm.dropped == ["exhibit_index", "part_iv_signatures", "cybersecurity"]


def test_a_plain_text_10k405_before_2005_gives_10k_ids_and_a_pointer(no_network, split):
    snap, predecessor = split["snapon-10k405-fy2001"], split["snapon-10k405-fy2000"]
    assert [i for i in snap.sections if i[1] in ("1", "3", "7")] == [("10-K", "1"), ("10-K", "3"), ("10-K", "7")]
    assert text(split, "snapon-10k405-fy2001", "10-K", "1").startswith("Item 1: Business")
    assert text(split, "snapon-10k405-fy2001", "10-K", "1").rstrip().endswith("manufacturing activities.")
    assert snap.sections[("10-K", "7")].is_pointer  # "Snap-on's 2001 Annual Report ... incorporated herein by reference"
    assert not snap.sections[("10-K", "3")].is_pointer  # an arbitration, then a reference to a Note
    assert predecessor.sections[("10-K", "3")].is_pointer and predecessor.sections[("10-K", "7")].is_pointer  # 38 and 52 words


@pytest.mark.xfail(strict=True, reason="edgartools finds no Item 7A in Snap-on's 10-K405 although its text has one")
def test_item_7a_of_the_plain_text_10k405_is_found(split):
    assert ("10-K", "7A") in split["snapon-10k405-fy2001"].sections


def test_a_10q_keeps_both_parts_of_the_same_item(split):
    ibm = split["ibm-10q-2010q1"].sections
    assert " ".join(ibm[("10-Q", "I", "1")].text.split()).startswith("ITEM 1. Consolidated Financial Statements")
    assert " ".join(ibm[("10-Q", "II", "1")].text.split()).endswith("Refer to Note 15 on pages 30 to 32 of this Form 10-Q.")
    assert " ".join(ibm[("10-Q", "I", "2")].text.split()).startswith("ITEM 2. MANAGEMENT’S DISCUSSION")


def test_plain_text_10qs_split_by_part_and_a_missing_heading_is_missing_not_guessed(split):
    q1_2001, q1_2000 = split["snapon-10q-2001q1"].sections, split["snapon-10q-2000q1"].sections
    assert q1_2001[("10-Q", "I", "2")].text.startswith("Item 2: Management's Discussion") and ("10-Q", "I", "3") in q1_2001
    assert ("10-Q", "I", "3") in q1_2000 and ("10-Q", "I", "2") not in q1_2000  # its MD&A heading has no "Item 2"


@pytest.mark.xfail(strict=True, reason="edgartools gives Item 1A's wording to Part II Item 1 in IBM's 10-Q of Q1 2011")
def test_part_ii_item_1_of_ibm_q1_2011_is_legal_proceedings(split):
    assert "Legal Proceedings" in text(split, "ibm-10q-2011q1", "10-Q", "II", "1")[:80]


def test_the_stored_sgml_wrapper_is_taken_off_before_splitting(split):
    assert "<DOCUMENT>" in load("snapon-10k405-fy2001.txt.gz")[:20] and split["snapon-10k405-fy2001"].sections


def test_a_document_with_no_section_is_an_error_not_an_empty_split():
    pytest.importorskip("edgar")
    with pytest.raises(ValueError, match="No Section found"):
        split_filing("<html><body><p>nothing here</p></body></html>", "10-K")
