"""Split the main document of one Filing into Sections (issue #33), with edgartools behind our own ids.

Takes the text of the document and its form, nothing about SEC, and reads no file and makes no request.
edgartools is imported only in `_found`; `normalize` is plain Python, so it is tested without the library.
Section ids are the engine's tuples: ("10-K", "1A") or ("10-Q", "II", "1A"); a 10-K405 is folded to 10-K.
"""

import os
import re
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field

EDGARTOOLS_VERSION = "6.7.0"  # the pin in pyproject.toml (group `extraction`); a test compares it with the installed one
CODE_VERSION = f"1+edgartools-{EDGARTOOLS_VERSION}"  # raise the first number when this module changes what it stores

# Longest Section, in words, that can be a pointer. Real pointers (IBM 2010 and 2011, Snap-on 2000 and 2001, Medicis 1999) have
# 24 to 52 words; the shortest Section that holds content next to a reference has 65 (Snap-on 2001 Item 3: an arbitration,
# then "see the Annual Report"). 58 sits between them, with a small margin on both sides: a Section of 53 to 64 words would
# need a look. Both sides are quoted in tests/unit/test_section_extraction.py.
POINTER_MAX_WORDS = 58
# A pointer sends the reader to the annual report (to shareholders) or to its exhibit (EX-13). "Annual Report on Form 10-K"
# is the Filing itself, not a pointer.
_REPORT_REFERENCE = re.compile(r"annual\s+report(?!\s+on\s+form)|exhibit\s+13|\bex-13\b", re.IGNORECASE)

# Keys that edgartools gives instead of "part_<part>_item_<item>", checked on real Filings (see the wiki page).
FRIENDLY_ITEMS = {
    "business": "1", "properties": "2", "legal_proceedings": "3", "mda": "7", "market_risk": "7A",
    "financial_statements": "8", "controls_procedures": "9A",
}
_PART_KEY = re.compile(r"part_(i{1,3}|iv)_item_(\d{1,2}[a-c]?)")
_PARTS_OF_10Q = {"I", "II"}
SectionId = tuple[str, ...]


@dataclass(frozen=True)
class Section:
    text: str
    is_pointer: bool
    quality_flags: tuple[str, ...] = ()

    @property
    def word_count(self) -> int:
        return len(self.text.split())


@dataclass
class Split:
    sections: dict[SectionId, Section] = field(default_factory=dict)
    dropped: list[str] = field(default_factory=list)  # keys of edgartools that are no Item, or have no known Part


def is_pointer(text: str) -> bool:
    return len(text.split()) <= POINTER_MAX_WORDS and bool(_REPORT_REFERENCE.search(text))


def normalize(found: Sequence[tuple[str, str | None, str]], form: str) -> Split:
    """`found` holds edgartools' (key, part, text) per Section, in its order."""
    form = "10-K" if form == "10-K405" else form
    if form not in ("10-K", "10-Q"):
        raise ValueError(f"Cannot split a {form!r} Filing: only 10-K, 10-K405 and 10-Q")
    split = Split()
    for key, part, text in found:
        keyed = _PART_KEY.fullmatch(key)
        if keyed:
            part, item = keyed.group(1).upper(), keyed.group(2).upper()
        elif key in FRIENDLY_ITEMS:
            item = FRIENDLY_ITEMS[key]
        else:
            split.dropped.append(key)
            continue
        if form == "10-Q" and part not in _PARTS_OF_10Q:
            split.dropped.append(key)  # an Item without a known Part is never guessed
            continue
        section_id = (form, part, item) if form == "10-Q" else (form, item)
        section = Section(text, is_pointer(text))
        old = split.sections.get(section_id)
        if old is not None:
            section = max(old, section, key=lambda s: len(s.text))
            section = Section(section.text, section.is_pointer, ("duplicate_section_id",))
        split.sections[section_id] = section
    return split


def _found(document: str, form: str) -> list[tuple[str, str | None, str]]:
    # edgartools writes caches under the home folder; give it a folder of its own that goes away with the call.
    with tempfile.TemporaryDirectory() as folder:
        os.environ["EDGAR_LOCAL_DATA_DIR"], os.environ["EDGAR_CACHE_DIR"] = f"{folder}/data", f"{folder}/cache"
        from edgar.documents import (  # the only import of edgartools
            ParserConfig,
            parse_html,
        )

        sections = parse_html(document, ParserConfig(form=form)).sections
        return [(key, section.part, section.text()) for key, section in sections.items()]


# Some stored documents still wear SGML's <DOCUMENT> ... <TEXT> wrapper, which makes edgartools find no Section in plain text.
_SGML_WRAPPER = re.compile(r"\s*<DOCUMENT>.*?<TEXT>(.*?)(?:</TEXT>.*)?", re.DOTALL)


def split_filing(document: str, form: str) -> Split:
    """The Sections of one Filing; raises ValueError when the form is not a Filing's or nothing was split."""
    form = "10-K" if form == "10-K405" else form
    if wrapped := _SGML_WRAPPER.fullmatch(document):
        document = wrapped.group(1)
    split = normalize(_found(document, form), form)
    if not split.sections:
        raise ValueError(f"No Section found (dropped keys: {', '.join(split.dropped) or 'none'})")
    return split
