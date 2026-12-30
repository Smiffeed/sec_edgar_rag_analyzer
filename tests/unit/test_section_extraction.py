"""Section extraction (issue #33): our ids and pointer marks over what edgartools returns.

`normalize` and `is_pointer` need no library. The tests on files split real, trimmed Filings in tests/fixtures/filings/
(Henry Schein 10-Ks of 2022 and 2023; an NVIDIA 10-Q) with edgartools installed (group `extraction`).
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

# Real pointers: Items 7, 7A and 8 of a 1999 10-K (Medicis).
POINTERS = [
    ("Item 7: Management’s Discussion and Analysis of Financial Condition and Results of Operations\n\n"
    "Information required by this item is incorporated by reference on pages 14-21 of the 1999 Annual Report to Shareholders."),
    ("Item 7A:  Quantitative and Qualitative Disclosures about Market Risk\n\nInformation required by this item is "
    "incorporated by reference from the discussion under the heading Market Risk and Risk Management Policies on page 21 "
    "of the 1999 Annual Report to Shareholders."),
    ("Item 8:  Financial Statements and Supplementary Data\n\nInformation required by this item is incorporated by reference "
    "from the Independent Auditors Report found on page 22 and from the Consolidated Financial Statements and Supplementary "
    "Data on pages 23-40 of the 1999 Annual Report to Shareholders."),
]
# Short or not, these name no annual report to shareholders: a note, a 10-K, a proxy statement.
NOT_POINTERS = [
    ("Legal Proceedings For a discussion of Legal Proceedings, see Note 15 – Commitments and Contingencies of the Notes to "
    "the Consolidated Financial Statements included under Item 8."),
    "There have been no material changes to the risk factors disclosed in our Annual Report on Form 10-K.",
    "The information required by this item is incorporated by reference to the Proxy Statement for the annual meeting.",
]


def load(name):
    return gzip.decompress((FILINGS / name).read_bytes()).decode("utf-8", "replace")


@pytest.mark.parametrize("text", POINTERS)
def test_a_short_reference_to_the_annual_report_is_a_pointer(text):
    assert len(text.split()) <= POINTER_MAX_WORDS
    assert is_pointer(text)


@pytest.mark.parametrize("text", NOT_POINTERS)
def test_a_short_section_that_names_no_annual_report_is_not_a_pointer(text):
    assert not is_pointer(text)


def test_a_long_section_that_mentions_the_annual_report_is_not_a_pointer():
    text = POINTERS[0] + " word" * POINTER_MAX_WORDS
    assert not is_pointer(text)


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
def schein():
    pytest.importorskip("edgar")
    return {year: split_filing(load(f"hsic-10k-{year}.htm.gz"), "10-K") for year in (2022, 2023)}


def test_a_10k_is_split_into_item_sections_with_no_network_and_no_identity(no_network):
    pytest.importorskip("edgar")
    split = split_filing(load("hsic-10k-2022.htm.gz"), "10-K")
    scored = [("10-K", item) for item in ("1", "1A", "3", "7", "7A", "9A")]
    assert all(section_id in split.sections for section_id in scored)
    assert split.dropped == ["part_iv_signatures"]  # the signatures page is no Item


def test_scored_sections_start_and_end_where_the_filing_says(schein):
    sections = schein[2022].sections
    assert sections[("10-K", "1")].text.startswith("Business") and sections[("10-K", "1")].text.rstrip().endswith("2003.")
    assert sections[("10-K", "1A")].text.startswith("Our business operations could be affected")
    assert sections[("10-K", "7")].text.startswith("Management’s Discussion and Analysis")
    assert sections[("10-K", "7A")].text.startswith("Quantitative and Qualitative Disclosures About Market Risk")
    assert sections[("10-K", "9A")].text.startswith("Controls and Procedures")
    assert "Item 8" in sections[("10-K", "3")].text and not sections[("10-K", "3")].is_pointer  # a note, not the annual report
    assert not any(section.is_pointer for section in sections.values())


def test_a_newer_10k_has_the_item_the_older_one_lacks_under_the_same_id_form(schein):
    assert ("10-K", "1C") in schein[2023].sections and ("10-K", "1C") not in schein[2022].sections


def test_a_10q_keeps_both_parts_of_the_same_item(no_network):
    pytest.importorskip("edgar")
    split = split_filing(load("nvda-10q-2025.htm.gz"), "10-Q")
    assert split.sections[("10-Q", "I", "1")].text.startswith("Item 1.\xa0Financial Statements")
    assert split.sections[("10-Q", "II", "1")].text.startswith("Item 1. Legal Proceedings")
    assert split.sections[("10-Q", "II", "1A")].text.startswith("Item 1A. Risk Factors")
    assert split.sections[("10-Q", "I", "2")].text.startswith("Item 2. Management")


def test_a_document_with_no_section_is_an_error_not_an_empty_split():
    pytest.importorskip("edgar")
    with pytest.raises(ValueError, match="No Section found"):
        split_filing("<html><body><p>nothing here</p></body></html>", "10-K")
