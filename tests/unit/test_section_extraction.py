"""Section extraction (issue #33): our ids and pointer marks over what edgartools returns.

`normalize` and `is_pointer` need no library. The tests on files split real, trimmed Filings in tests/fixtures/filings/
(Henry Schein and IBM 10-Ks and 10-Qs, Snap-on plain-text ones) with edgartools installed (group `extraction`).
"""

import gzip
import os
import shutil
import socket
from importlib.metadata import version
from pathlib import Path

import pytest

from src.extraction.__main__ import run_filings
from src.extraction.sections import (
    CODE_VERSION,
    EDGARTOOLS_VERSION,
    FRIENDLY_ITEMS,
    POINTER_MAX_WORDS,
    is_pointer,
    normalize,
    split_filing,
)

FILINGS = Path(__file__).parents[1] / "fixtures" / "filings"


def needs_edgar():
    """Skip without edgartools on a developer machine; fail in CI (GitHub sets CI) and where a database is required."""
    if os.environ.get("CI") == "true" or os.environ.get("REQUIRE_TEST_DATABASE") == "1":
        import edgar  # noqa: F401  (a missing edgartools must fail the run, not skip it)
    else:
        pytest.importorskip("edgar")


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
         ("controls_procedures", "II", "c"), ("risk_factors", "I", "risk factors"), ("unresolved_staff_comments", "I", "u")],
        "10-K405",
    )
    assert list(split.sections) == [("10-K", "1"), ("10-K", "1A"), ("10-K", "7"), ("10-K", "7A"), ("10-K", "9A"), ("10-K", "1B")]
    assert split.sections[("10-K", "1A")].text == "risk factors"  # `risk_factors` and `part_i_item_1a` are one Item: the longer text wins
    assert split.dropped == []


# Keys of edgartools' own table (TEN_K_FRIENDLY_ITEMS) that this module does not map to the same Item, and why. Every other
# key of the table must be mapped to the Item edgartools names.
DROPPED_ON_PURPOSE = {
    "cybersecurity": (
        "IBM 2012 gets it from a sub-heading of Item 1A; Item 1C does not exist before 2023 (Henry Schein 2023 has Item 1C "
        "as part_i_item_1c)"
    ),
    "controls_procedures_9a": "never seen on a real Filing; edgartools gives Item 9A as part_ii_item_9a",
}
NEVER_SEEN = [
    "mine_safety", "market_equity", "selected_financial_data", "other_information", "foreign_jurisdictions",
    "directors_officers", "executive_compensation", "security_ownership", "relationships_transactions", "accounting_fees",
    "exhibits", "summary",
]
DROPPED_ON_PURPOSE |= dict.fromkeys(
    NEVER_SEEN,
    "never seen as a key on a real Filing (edgartools gives the Item as part_<part>_item_<item>); map it when one is seen",
)
MAPPED_DIFFERENTLY = {
    "controls_procedures": ("9A", ("edgartools' table says Item 9, but it returned this key for 'ITEM 9A(T). CONTROLS AND "
                                  "PROCEDURES' (GAINSCO 10-K 2009); Item 9 has its own key, part_ii_item_9")),
}


def test_every_key_of_edgartools_table_is_mapped_to_its_item_or_dropped_on_purpose():
    needs_edgar()
    from edgar.documents.form_schema import TEN_K_FRIENDLY_ITEMS

    for key, item in TEN_K_FRIENDLY_ITEMS.items():
        if key in MAPPED_DIFFERENTLY:
            assert FRIENDLY_ITEMS[key] == MAPPED_DIFFERENTLY[key][0] != item
        elif key in DROPPED_ON_PURPOSE:
            assert key not in FRIENDLY_ITEMS, DROPPED_ON_PURPOSE[key]
        else:
            assert FRIENDLY_ITEMS.get(key) == item, f"{key} is neither mapped to Item {item} nor dropped on purpose"
    assert set(FRIENDLY_ITEMS) <= set(TEN_K_FRIENDLY_ITEMS)
    assert set(DROPPED_ON_PURPOSE) | set(MAPPED_DIFFERENTLY) <= set(TEN_K_FRIENDLY_ITEMS)


def test_a_key_that_is_no_item_is_dropped_and_listed():
    split = normalize([("part_i_item_1", "I", "b"), ("cybersecurity", None, "x"), ("part_iv_signatures", None, "s")], "10-K")
    assert list(split.sections) == [("10-K", "1")]
    assert split.dropped == ["cybersecurity", "part_iv_signatures"]


def test_10q_ids_keep_the_part_so_the_same_item_in_both_parts_stays_apart():
    split = normalize([("part_i_item_1", "I", "statements"), ("part_ii_item_1", "II", "legal")], "10-Q")
    assert {k: v.text for k, v in split.sections.items()} == {("10-Q", "I", "1"): "statements", ("10-Q", "II", "1"): "legal"}


def test_a_friendly_key_in_a_10q_is_dropped_and_listed_never_given_a_10k_item_number():
    split = normalize([("mda", "I", "m"), ("legal_proceedings", "II", "l"), ("part_ii_item_1a", "II", "r")], "10-Q")
    assert list(split.sections) == [("10-Q", "II", "1A")]
    assert split.dropped == ["mda", "legal_proceedings"]


def test_a_10q_item_of_part_iii_is_dropped_never_guessed():
    split = normalize([("part_i_item_2", "I", "m"), ("part_iii_item_10", "III", "x")], "10-Q")
    assert list(split.sections) == [("10-Q", "I", "2")] and split.dropped == ["part_iii_item_10"]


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
    needs_edgar()
    assert version("edgartools") == EDGARTOOLS_VERSION and EDGARTOOLS_VERSION in CODE_VERSION


@pytest.fixture
def network_attempts(monkeypatch):
    """Every attempt to open a connection or resolve a name is recorded and refused; a test asserts afterwards that none was made."""
    attempts = []

    def refuse(*args, **kwargs):
        attempts.append(args[1:] or kwargs)
        raise OSError("no network in tests")

    for name in ("connect", "connect_ex"):
        monkeypatch.setattr(socket.socket, name, refuse)
    monkeypatch.setattr(socket, "getaddrinfo", refuse)
    monkeypatch.delenv("EDGAR_IDENTITY", raising=False)
    return attempts


@pytest.fixture(scope="module")
def split():
    """Every fixture split once: name -> Split. Needs edgartools."""
    needs_edgar()
    forms = {"10k405": "10-K405", "10k": "10-K", "10q": "10-Q"}
    return {
        path.name.split(".")[0]: split_filing(load(path.name), forms[path.name.split("-")[1]])
        for path in sorted(FILINGS.glob("*.gz"))
    }


def text(split, name, *section_id):
    return split[name].sections[section_id].text


@pytest.mark.parametrize(
    ("name", "form"), [("hsic-10k-2022.htm.gz", "10-K"), ("snapon-10k405-fy2001.txt.gz", "10-K405"), ("ibm-10q-2010q1.htm.gz", "10-Q")]
)
def test_a_filing_is_split_with_no_network_attempt_and_no_identity(network_attempts, name, form):
    needs_edgar()
    assert split_filing(load(name), form).sections
    assert network_attempts == []  # also true when edgartools would swallow the error of an attempt


def test_the_environment_of_edgartools_is_put_back_after_a_call_and_after_an_error(monkeypatch):
    needs_edgar()
    monkeypatch.setenv("EDGAR_CACHE_DIR", "/kept/cache")
    monkeypatch.delenv("EDGAR_LOCAL_DATA_DIR", raising=False)
    split_filing(load("snapon-10k405-fy2001.txt.gz"), "10-K405")
    assert os.environ["EDGAR_CACHE_DIR"] == "/kept/cache" and "EDGAR_LOCAL_DATA_DIR" not in os.environ
    with pytest.raises(ValueError, match="No Section found"):
        split_filing("<html><body><p>nothing here</p></body></html>", "10-K")
    assert os.environ["EDGAR_CACHE_DIR"] == "/kept/cache" and "EDGAR_LOCAL_DATA_DIR" not in os.environ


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


def test_a_plain_text_10k405_before_2005_gives_10k_ids_and_a_pointer(split):
    snap, predecessor = split["snapon-10k405-fy2001"], split["snapon-10k405-fy2000"]
    assert [i for i in snap.sections if i[1] in ("1", "3", "7")] == [("10-K", "1"), ("10-K", "3"), ("10-K", "7")]
    assert text(split, "snapon-10k405-fy2001", "10-K", "1").startswith("Item 1: Business")
    assert text(split, "snapon-10k405-fy2001", "10-K", "1").rstrip().endswith("manufacturing activities.")
    assert snap.sections[("10-K", "7")].is_pointer  # "Snap-on's 2001 Annual Report ... incorporated herein by reference"
    assert not snap.sections[("10-K", "3")].is_pointer  # an arbitration, then a reference to a Note
    assert predecessor.sections[("10-K", "3")].is_pointer and predecessor.sections[("10-K", "7")].is_pointer  # 38 and 52 words


# The next three tests state what edgartools 6.7.0 does today on three real Filings, wrong as it is. They are limits of
# edgartools, not rules of ours (issue #34 decides what a wrong or missing Section means). If one fails after an upgrade of
# edgartools, look at the new result: it may be a fix, or a new way to be wrong.
def test_known_limit_snapon_10k405_has_no_item_7a_in_either_year(split):
    assert ("10-K", "7A") not in split["snapon-10k405-fy2001"].sections and ("10-K", "7A") not in split["snapon-10k405-fy2000"].sections
    assert "Item 7A" in load("snapon-10k405-fy2001.txt.gz")  # the document has it


def test_a_10q_keeps_both_parts_of_the_same_item(split):
    ibm = split["ibm-10q-2010q1"].sections
    assert " ".join(ibm[("10-Q", "I", "1")].text.split()).startswith("ITEM 1. Consolidated Financial Statements")
    assert " ".join(ibm[("10-Q", "II", "1")].text.split()).endswith("Refer to Note 15 on pages 30 to 32 of this Form 10-Q.")
    assert " ".join(ibm[("10-Q", "I", "2")].text.split()).startswith("ITEM 2. MANAGEMENT’S DISCUSSION")


def test_plain_text_10qs_split_by_part_and_a_missing_heading_is_missing_not_guessed(split):
    q1_2001, q1_2000 = split["snapon-10q-2001q1"].sections, split["snapon-10q-2000q1"].sections
    assert q1_2001[("10-Q", "I", "2")].text.startswith("Item 2: Management's Discussion") and ("10-Q", "I", "3") in q1_2001
    assert ("10-Q", "I", "3") in q1_2000 and ("10-Q", "I", "2") not in q1_2000  # its MD&A heading has no "Item 2"


def test_known_limit_ibm_q1_2011_part_ii_item_1_holds_the_end_of_part_i_item_2(split):
    q1_2011, q1_2010 = split["ibm-10q-2011q1"].sections, split["ibm-10q-2010q1"].sections
    forward_looking = q1_2011[("10-Q", "II", "1")].text
    assert forward_looking.startswith("Forward Looking and Cautionary Statements")  # Legal Proceedings is lost
    assert "Legal Proceedings" in q1_2010[("10-Q", "II", "1")].text
    # ... and Part I Item 2 of the same Filing is cut short: it lacks that text (and, with it, its own heading).
    def flat(section):
        return " ".join(section.text.lower().replace("-", " ").split())

    assert "forward looking and cautionary statements" not in flat(q1_2011[("10-Q", "I", "2")])
    assert "forward looking and cautionary statements" in flat(q1_2010[("10-Q", "I", "2")])


def test_the_stored_sgml_wrapper_is_taken_off_before_splitting(split):
    assert "<DOCUMENT>" in load("snapon-10k405-fy2001.txt.gz")[:20] and split["snapon-10k405-fy2001"].sections


def test_a_document_with_no_section_is_an_error_not_an_empty_split():
    needs_edgar()
    with pytest.raises(ValueError, match="No Section found"):
        split_filing("<html><body><p>nothing here</p></body></html>", "10-K")


def test_a_save_that_fails_twice_is_reported_and_the_other_filings_go_on(tmp_path):
    needs_edgar()
    shutil.copy(FILINGS / "snapon-10k405-fy2001.txt.gz", tmp_path / "good.gz")
    calls = []

    def save(accession, rows, failed):
        calls.append((accession, failed))
        raise ConnectionError("connection lost")

    result = run_filings([("a", "10-K405", "good.gz", False), ("b", "10-K405", "good.gz", False)], tmp_path, save)
    assert calls == [("a", False), ("a", True), ("b", False), ("b", True)]  # the write, then the removal and the mark, for each
    assert [accession for accession, _ in result.failed] == ["a", "b"] and "ConnectionError" in result.failed[0][1]
    assert "failed 2" in result.summary()
