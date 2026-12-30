"""Split the main document of one Filing into Sections (issue #33), with edgartools behind our own ids.

Takes the text of the document and its form, nothing about SEC, and reads no file and makes no request.
edgartools is imported only in `_found`; `normalize` is plain Python, so it is tested without the library.
Section ids are the engine's tuples: ("10-K", "1A") or ("10-Q", "II", "1A"); a 10-K405 is folded to 10-K.
"""

import html
import os
import re
import tempfile
from collections.abc import Sequence
from dataclasses import dataclass, field, replace

EDGARTOOLS_VERSION = "6.7.0"  # the pin in pyproject.toml (group `extraction`); a test compares it with the installed one
CODE_VERSION = f"3+edgartools-{EDGARTOOLS_VERSION}"  # raise the first number when this module changes what it stores

# Longest Section, in words, that can be a pointer. Real pointers (IBM 2010 and 2011, Snap-on 2000 and 2001, Medicis 1999) have
# 24 to 52 words; the shortest Section that holds content next to a reference has 65 (Snap-on 2001 Item 3: an arbitration,
# then "see the Annual Report"). 58 sits between them, with a small margin on both sides: a Section of 53 to 64 words would
# need a look. Both sides are quoted in tests/unit/test_section_extraction.py.
POINTER_MAX_WORDS = 58
# A pointer sends the reader to the annual report (to shareholders) or to its exhibit (EX-13). "Annual Report on Form 10-K"
# is the Filing itself, not a pointer.
_REPORT_REFERENCE = re.compile(r"annual\s+report(?!\s+on\s+form)|exhibit\s+13|\bex-13\b", re.IGNORECASE)

# Keys that edgartools gives a 10-K instead of "part_<part>_item_<item>", seen on real Filings (see the wiki page). A test
# compares them with edgartools' own table. A 10-Q gets no such key from edgartools 6.7.0; one that appeared would be dropped,
# because the Item number of a 10-K is not that of a 10-Q.
FRIENDLY_ITEMS = {
    "business": "1", "risk_factors": "1A", "unresolved_staff_comments": "1B", "properties": "2", "legal_proceedings": "3",
    "mda": "7", "market_risk": "7A", "financial_statements": "8", "controls_procedures": "9A",
}
_PART_KEY = re.compile(r"part_(i{1,3}|iv)_item_(\d{1,2}[a-c]?)")
_PARTS_OF_10Q = {"I", "II"}
SectionId = tuple[str, ...]

# The flags Python can write in raw.sections.quality_flags; dbt (seed section_quality_flags.csv) says which fail a Section.
QUALITY_FLAGS = ("duplicate_section_id", "later_item_heading", "no_start_heading", "no_end_heading", "not_located", "lost_text")
# Characters of the tag-stripped document looked at around a Section found in it: just before its first words (its own Item's
# heading), just after its last words (the next Item, Part or signature heading). Measured on real Filings, see the wiki.
START_WINDOW = 120
END_WINDOW = 150
_SNIPPET_WORDS = 8  # words of the Section's start and end looked up in the document
_WORD = re.compile(r"[A-Za-z0-9]+")
_NOT_ALNUM = re.compile(r"[^A-Za-z0-9]")
_SKIP_WORDS = 3  # words skipped at a time when the first words of a Section are not found in the document
# The end of a Section is looked for where its length says: from 75% of it to 125% of it after the start (the text of
# edgartools is shorter or longer than the document by a few percent: tables, lost headlines), with a few hundred characters
# of room on both sides.
_LENGTH_MIN = 0.75
_LENGTH_MAX = 1.25
_ROOM_BEFORE = 100
_ROOM_AFTER = 400
_START_WORDS = 20  # words of the Section's text that count with the window before it: edgartools may keep the heading in the text
_MAX_PLACES = 10  # places kept for one Section's start or end
# A Section with fewer words than this share of the document's words between its start and its end has lost text (warning only).
# Measured on 381 scored Sections of 82 files (about 73 distinct Filings, duplicates included; see the wiki): all but one lie at
# 0.97 or above (page numbers, repeated headers and table layout cost 0 to 3%), Tetra Tech FY2015 Item 1A (its bold risk
# headlines are lost) at 0.89. 0.95 sits between.
LOST_TEXT_MIN_RATIO = 0.95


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
        elif form == "10-K" and key in FRIENDLY_ITEMS:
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
    # edgartools writes caches under the home folder; give it a folder of its own that goes away with the call, and put the
    # environment back as it was, also after an error.
    names = ("EDGAR_LOCAL_DATA_DIR", "EDGAR_CACHE_DIR")
    before = {name: os.environ.get(name) for name in names}
    try:
        with tempfile.TemporaryDirectory() as folder:
            os.environ[names[0]], os.environ[names[1]] = f"{folder}/data", f"{folder}/cache"
            from edgar.documents import (  # the only import of edgartools
                ParserConfig,
                parse_html,
            )

            sections = parse_html(document, ParserConfig(form=form)).sections
            return [(key, section.part, section.text()) for key, section in sections.items()]
    finally:
        for name, value in before.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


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
    return flag_sections(document, form, split)


# --- Quality flags (issue #34): Python marks, dbt decides --------------------------------------------------------------------

_TAG = re.compile(r"</?[A-Za-z][^<>]*>|<!--.*?-->", re.DOTALL)  # [^<>]: an unclosed "<b" ends at the next "<", not at the end
_BLOCK = "\x1e"  # marks the end of a block in the plain document; no stored filing holds it
_BLOCK_TAG = re.compile(r"</?(?:p|div|br|tr|td|th|li|ul|ol|table|h[1-6]|hr|center)\b[^<>]*>", re.IGNORECASE)
_HTML_BLOCK = re.compile(r"<(?:p|div|br|tr|td|table)\b", re.IGNORECASE)
_TERMINAL = ".!?:;)”’"
_CLOSING = ".,;:)”’\"'"
# A heading at the start of a line: "Item 7A." / "ITEM 7A QUANTITATIVE ..." / "Item 7A" alone, not "see Item 7A for details".
_LINE_HEADING = re.compile(r"\s*item\s*(\d{1,2}[A-C]?)(?![0-9A-Za-z])(\s*\([A-Za-z]\))?(?=\s*(?:[.:\-–—]|$)|\s+(?-i:[A-Z]))", re.IGNORECASE)
_AFTER_END = re.compile(r"\bitem\s*\d{1,2}[a-c]?(?![0-9a-z])|\bpart\s+(?:i{1,3}|iv)\b|\bsignatures?\b", re.IGNORECASE)

# The usual title of each Item, as a pattern, one table per form (Item numbers differ between a 10-K and a 10-Q). Common
# wordings only. A title counts as a heading only when it is all a block holds, beside an Item number, punctuation or "(continued)".
_TITLES = {
    "10-K": {
        ("1",): r"(?:description of )?business", ("1A",): "risk factors", ("1B",): "unresolved staff comments",
        ("1C",): "cybersecurity", ("2",): r"(?:description of )?propert(?:y|ies)", ("3",): "legal proceedings",
        ("4",): r"mine safety disclosures|submission of matters to a vote of security holders|reserved|removed and reserved",
        ("5",): r"market for .{0,150}", ("6",): r"selected (?:consolidated )?financial data|reserved",
        ("7",): r"management.?s discussion and analysis(?: of financial condition and results of operations)?",
        ("7A",): "quantitative and qualitative disclosures? about market risk",
        ("8",): r"(?:consolidated )?financial statements(?: and supplementary data)?",
        ("9",): r"changes in and disagreements with accountants.{0,80}", ("9A",): "controls and procedures",
        ("9B",): "other information", ("10",): r"directors, executive officers.{0,80}", ("11",): "executive compensation",
        ("12",): r"security ownership.{0,120}", ("13",): r"certain relationships.{0,80}",
        ("14",): r"principal account(?:ant|ing) fees and services", ("15",): r"exhibits.{0,80}",
    },
    "10-Q": {
        ("I", "1"): r"(?:condensed )?(?:consolidated )?financial statements(?: \(unaudited\))?",
        ("I", "2"): r"management.?s discussion and analysis(?: of financial condition and results of operations)?",
        ("I", "3"): "quantitative and qualitative disclosures? about market risk", ("I", "4"): "controls and procedures",
        ("II", "1"): "legal proceedings", ("II", "1A"): "risk factors",
        ("II", "2"): r"unregistered sales of equity securities(?: and use of proceeds)?", ("II", "3"): "defaults upon senior securities",
        ("II", "4"): "mine safety disclosures", ("II", "5"): "other information", ("II", "6"): r"exhibits.{0,80}",
    },
}
_NUMBER = r"(?:part\s+(?:i{1,3}|iv)\W*)?(?:items?\s*\d{1,2}[a-c]?(?:\([a-z]\))?\W*)?"
_TITLE_TAIL = r"\W*(?:\(continued\)\W*)?"
_TITLE_ONLY = {
    form: {key: re.compile(rf"\W*(?:{title}){_TITLE_TAIL}", re.IGNORECASE) for key, title in titles.items()}
    for form, titles in _TITLES.items()
}
_TITLE_BLOCKS = {
    form: {key: re.compile(rf"{_NUMBER}(?:{title}){_TITLE_TAIL}", re.IGNORECASE) for key, title in titles.items()}
    for form, titles in _TITLES.items()
}
# "Items 1 and 2.", "ITEMS 7. AND 7A.", "Items 10, 11, 12 and 13": any joined numbers, only at the start of a block.
_JOINED_ITEMS = re.compile(
    r"items\s*(\d{1,2}[a-c]?(?![0-9a-z])(?:[\s.,&]*(?:and\s+)?\d{1,2}[a-c]?(?![0-9a-z]))+)", re.IGNORECASE
)
_PART_TWO_LINE = re.compile(r"\s*part\s+ii\b\W*(?:other\s+information)?\W*", re.IGNORECASE)


def _heading_title(blocks: Sequence[str], form: str, items: Sequence[tuple[str, ...]]) -> bool:
    titles = _TITLE_BLOCKS[form]
    return any(titles[item].fullmatch(block.strip()) for item in items if item in titles for block in blocks)  # no title: none counts


def _joined_numbers(block: str) -> set[str]:
    """The Item numbers named by a block that starts with "Items 1 and 2"; none when it starts with anything else."""
    found = _JOINED_ITEMS.match(block.lstrip())
    return {number.upper() for number in re.findall(r"\d{1,2}[a-c]?", found.group(1), re.IGNORECASE)} if found else set()


def _order(key: tuple[str, ...]) -> tuple:
    """Sort key of an Item in _TITLES: the Part (10-Q) and the number, "7A" after "7"."""
    item = key[-1]
    return (*key[:-1], int(item[:-1] if item[-1].isalpha() else item), item[-1] if item[-1].isalpha() else "")


def _later_items(form: str, section_id: SectionId) -> set[str]:
    """Every later Item (scored or not): in a 10-K all of them, in a 10-Q those of the same Part."""
    key = section_id[1:]
    return {k[-1] for k in _TITLES[form] if k[:-1] == key[:-1] and _order(k) > _order(key)}


def _ends_with_page_number(rest: str) -> bool:
    """A table of contents entry ends with its page, after spaces or three dots (no regular expression: a run of spaces is linear)."""
    rest = rest.rstrip()
    digits = len(rest) - len(rest.rstrip("0123456789"))
    before = rest[:len(rest) - digits]
    return 0 < digits and (before[-1:].isspace() or before.endswith("..."))


def _opens_a_sentence_or_link(line_before: str) -> bool:
    """The line before ends in an opening quote or in a lowercase word: what follows is the middle of a sentence."""
    line_before = line_before.rstrip()
    return line_before[-1] in "“‘(" or line_before.split()[-1][0].islower()


def _has_later_heading(text: str, form: str, section_id: SectionId) -> bool:
    items = _later_items(form, section_id)
    part_two = form == "10-Q" and section_id[1] == "I"
    lines = [line for line in text.split("\n") if line.strip()]  # edgartools puts blank lines and link text on lines of their own
    for i, line in enumerate(lines):
        if i + 1 < len(lines) and lines[i + 1].lstrip()[0] in _CLOSING:
            continue  # a link: "See “Item 7A.” for ..."
        after_a_sentence = i == 0 or lines[i - 1].rstrip()[-1] in _TERMINAL
        found = _LINE_HEADING.match(line)
        if found and found.group(1).upper() in items and not _ends_with_page_number(line[found.end():]):
            # Mid-sentence ("... see\nItem 7A") unless the line holds only the Item number and its usual title.
            title = _TITLE_ONLY[form].get((*section_id[1:-1], found.group(1).upper()))
            if after_a_sentence or (title and title.fullmatch(line[found.end():]) and not _opens_a_sentence_or_link(lines[i - 1])):
                return True
        if part_two and _PART_TWO_LINE.fullmatch(line) and (after_a_sentence or not _opens_a_sentence_or_link(lines[i - 1])):
            return True
    return False


def _plain(document: str) -> str:
    """The document without tags, spaces collapsed; a block (paragraph, cell, line of a plain-text file) ends with _BLOCK."""
    if not _HTML_BLOCK.search(document[:300_000]):
        document = document.replace("\n", _BLOCK)  # a plain-text file: every line is a block
    text = html.unescape(_TAG.sub("", _BLOCK_TAG.sub(_BLOCK, document)))  # an inline tag joins its text, as a browser shows it
    return re.sub(rf" ?{_BLOCK}[ {_BLOCK}]*", _BLOCK, re.sub(rf"[^\S{_BLOCK}]+", " ", text)).strip()


def _places(squashed: str, text: str) -> tuple[list[int], list[int], list[tuple[int, int]]]:
    """Where in the document the first words of `text` start and where its last words end, the ends only if they fit its length.

    `squashed` is the plain document with every character that is no letter or digit made a space, so the match ignores
    punctuation, rules and quotes (edgartools and the HTML disagree on them) and keeps the document's positions. Words can
    repeat (a risk factor's last sentence, "None."), so every place is kept and a check passes if any place does. When the
    first words are not found (edgartools glues a heading to its title: "ITEM 7AQUANTITATIVE"), the words after them are
    looked for and the start is moved back by what was skipped. The third result holds each start with the ends found for it.
    """
    words = _WORD.findall(text)
    if not words:
        return [], [], []
    length = len(" ".join(text.split()))
    tail = re.compile(" +".join(words[-_SNIPPET_WORDS:]))
    for skip in range(0, len(words), _SKIP_WORDS):
        if skip and len(words) < skip + _SNIPPET_WORDS:
            break
        head = re.compile(" +".join(words[skip:skip + _SNIPPET_WORDS]))
        starts, ends, spans = [], [], []
        for found in head.finditer(squashed):
            if len(starts) == _MAX_PLACES:
                break
            before = len(ends)
            for last in tail.finditer(squashed, found.start() + int(length * _LENGTH_MIN) - _ROOM_BEFORE, found.start() + int(length * _LENGTH_MAX) + _ROOM_AFTER):
                ends.append(last.end())
            if len(ends) > before:
                starts.append(max(0, found.start() - len(" ".join(words[:skip])) - 1))
                spans += [(starts[-1], end) for end in ends[before:]]
        if starts or skip >= 2 * _SKIP_WORDS:
            return starts, ends[:_MAX_PLACES * 2], spans
    return [], [], []


def flag_sections(document: str, form: str, split: Split) -> Split:
    """`split` with the quality flags of each Section added: Python marks suspicious Sections, dbt decides what that means."""
    form = "10-K" if form == "10-K405" else form
    plain = _plain(document)
    squashed = _NOT_ALNUM.sub(" ", plain)
    split.sections = {sid: _flagged(plain, squashed, form, sid, section) for sid, section in split.sections.items()}
    return split


def _flagged(plain: str, squashed: str, form: str, section_id: SectionId, section: Section) -> Section:
    flags = list(section.quality_flags)
    if _has_later_heading(section.text, form, section_id):
        flags.append("later_item_heading")
    starts, ends, spans = _places(squashed, section.text)
    if not ends:
        flags.append("not_located")  # only a warning: our search failed, not necessarily the split
    else:
        own = re.compile(rf"\bitem\s*{section_id[-1]}(?![0-9a-z])", re.IGNORECASE)
        own_title = [section_id[1:]]  # the key of this Item in _TITLES
        other_titles = [item for item in _TITLES[form] if item != own_title[0]]
        first_words = len(" ".join(section.text.split()[:_START_WORDS]))
        if not any(_has_own_heading(plain, start, first_words, own, form, own_title, section_id[-1]) for start in starts):
            flags.append("no_start_heading")
        if not any(_has_end_heading(plain, end, form, other_titles) for end in ends):
            flags.append("no_end_heading")
        # shortcut: a Section that lost more than a quarter of its words is not located at its end (the end is searched within
        # 75% to 125% of its length), so it gets not_located instead; widen the length range if that shows up on real Filings.
        words = len(_WORD.findall(section.text))
        if all(words < LOST_TEXT_MIN_RATIO * len(_WORD.findall(plain[start:end])) for start, end in spans):  # any place may be the right one
            flags.append("lost_text")
    return replace(section, quality_flags=tuple(flags))


def _has_own_heading(
    plain: str, start: int, first_words: int, own: re.Pattern, form: str, own_title: Sequence[tuple], own_number: str
) -> bool:
    if own.search(plain[max(0, start - START_WINDOW):start + first_words].replace(_BLOCK, " ")):
        return True
    low = plain.rfind(_BLOCK, 0, max(0, start - START_WINDOW)) + 1  # whole blocks: a title must be all a block holds
    high = plain.find(_BLOCK, start + first_words)
    blocks = plain[low:high if high != -1 else len(plain)].split(_BLOCK)
    return _heading_title(blocks, form, own_title) or any(own_number in _joined_numbers(block) for block in blocks)


def _has_end_heading(plain: str, end: int, form: str, other_titles: Sequence[tuple]) -> bool:
    after = plain[end:end + END_WINDOW]
    if not _WORD.search(after) or _AFTER_END.search(after.replace(_BLOCK, " ")):  # the end of the document, or a heading
        return True
    high = plain.find(_BLOCK, end + END_WINDOW)
    blocks = plain[end:high if high != -1 else len(plain)].split(_BLOCK)[1:]  # the first block is the rest of the Section's last
    return _heading_title(blocks, form, other_titles) or any(_joined_numbers(block) for block in blocks)
