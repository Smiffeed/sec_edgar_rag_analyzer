"""Passage alignment: the added, removed and modified passages of one Section against its Predecessor.

Pure text logic: no gate, no status, no I/O. dbt decides which Section Changes reach it (ADR 0002).
Standard library only; the embedder is injected so tests never download a model.
"""

import difflib
import math
import re
from collections import defaultdict, deque
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Literal

PassageKind = Literal["added", "removed", "modified"]
Embedder = Callable[[list[str]], Sequence[Sequence[float]]]

# Placeholder until the evaluation tunes it: cosine similarity at or above it pairs two sentences as modified.
ALIGNMENT_THRESHOLD = 0.8

# A period after these (or after dotted initials such as "U.S.") does not end a sentence.
_ABBREVIATIONS = frozenset(
    {"inc", "corp", "co", "ltd", "llc", "lp", "no", "nos", "mr", "mrs", "ms", "dr", "st", "jr", "sr", "vs"}
    | {"approx", "sec", "reg"}
    | {"jan", "feb", "mar", "apr", "jun", "jul", "aug", "sep", "sept", "oct", "nov", "dec"}
)
_BLANK_LINE = re.compile(r"\n\s*\n")
# Sentence end, then whitespace, then something that can start a sentence.
_BOUNDARY = re.compile(r"""([.!?]["')\]\u201d\u2019]*)\s+(?=["'(\[\u201c\u2018]*[A-Z0-9$\u2022])""")
# A paragraph ending in one of these is finished. A comma or one of these words is not: the sentence goes on after the blank line.
_END_MARKS = ".!?:;)|\"'\u201d\u2019"
_OPEN_ENDED = re.compile(r"(?<!;)\s(?:a|an|and|as|at|by|for|from|in|of|on|or|the|to|with)$", re.IGNORECASE)  # "; and" ends a list item
_DOTTED_INITIALS = re.compile(r"(?:[A-Za-z]\.)+")
_NOT_LETTER = re.compile(r"[\W\d_]")


@dataclass(frozen=True)
class Passage:
    kind: PassageKind
    current_text: str | None  # None for removed
    predecessor_text: str | None  # None for added
    word_count: int  # changed words: added, its words; removed, the words of the Predecessor text; modified, the words that differ


@dataclass(frozen=True)
class PassageAlignment:
    passages: tuple[Passage, ...]
    word_count: int  # changed words of all passages


def _is_abbreviation(token: str) -> bool:
    token = token.lstrip("\"'([")
    return bool(_DOTTED_INITIALS.fullmatch(token)) or token.rstrip(".").lower() in _ABBREVIATIONS


def _goes_on(tail: str, after: str) -> bool:
    """Whether the sentence goes on in the paragraph `after`. `tail` is the last six characters of the text before it (the longest listed word and its space).

    It goes on when that text has no end mark and `after` starts with a lowercase letter, or with a letter or digit after a comma, a "$"
    or a word that cannot end a sentence (a bullet or "(" after "...; and" starts a list item, not the rest of the sentence).
    """
    if tail[-1] in _END_MARKS:
        return False
    return after[0].islower() or after[0].isalnum() and (tail[-1] in ",$" or bool(_OPEN_ENDED.search(tail)))


def _paragraphs(text: str) -> list[str]:
    """The blank-line paragraphs, joined where a blank line fell in the middle of a sentence (headings and list items stay apart)."""
    paragraphs: list[str] = []
    parts: list[str] = []  # the paragraphs of the sentence being joined, so each is copied once
    tail = ""
    for paragraph in filter(None, (p.strip() for p in _BLANK_LINE.split(text))):
        if parts and _goes_on(tail, paragraph):
            parts.append(paragraph)
            tail = (tail + " " + paragraph)[-6:]
        else:
            if parts:
                paragraphs.append(" ".join(parts))
            parts, tail = [paragraph], paragraph[-6:]
    if parts:
        paragraphs.append(" ".join(parts))
    return paragraphs


def split_sentences(text: str) -> list[str]:
    # shortcut: regex splitter, so a sentence ending in an abbreviation ("... in the U.S. The") or in a
    # single letter ("Class B. Each share") stays joined; upgrade if the evaluation shows it matters.
    sentences = []
    for paragraph in _paragraphs(text):
        start = 0
        for match in _BOUNDARY.finditer(paragraph):
            token = paragraph[start : match.end(1)].split()[-1]
            if match.group(1)[0] == "." and _is_abbreviation(token):
                continue
            sentences.append(paragraph[start : match.end(1)])
            start = match.end()
        sentences.append(paragraph[start:])
    return [s.strip() for s in sentences if s.strip()]


def _words(text: str) -> list[str]:
    """The words of a text: whitespace-separated tokens with at least one letter, folded to letters only (digits, case and punctuation dropped)."""
    return [word for token in text.split() if (word := _NOT_LETTER.sub("", token).casefold())]


def _differing_words(current: str, predecessor: str) -> int:
    """Words that differ between two texts, from a word-by-word comparison; a replaced run counts the longer side."""
    ops = difflib.SequenceMatcher(None, _words(predecessor), _words(current), autojunk=False).get_opcodes()
    return sum(max(i2 - i1, j2 - j1) for tag, i1, i2, j1, j2 in ops if tag != "equal")


def _key(sentence: str) -> str:
    return " ".join(sentence.split()).casefold()


def _unit(vector: Sequence[float]) -> list[float]:
    vector = [float(x) for x in vector]  # plain floats: numpy rows are as fast as lists
    norm = math.sqrt(math.sumprod(vector, vector))
    return [x / norm for x in vector] if norm else [0.0] * len(vector)


def _pair(
    current: list[str], predecessor: list[str], embedder: Embedder, threshold: float
) -> dict[int, int]:
    """One-to-one pairs {current index: predecessor index}, most similar first, ties by sentence order."""
    vectors = embedder(current + predecessor)
    if len(vectors) != len(current) + len(predecessor):
        raise ValueError("The embedder must return one vector per sentence")
    units = [_unit(v) for v in vectors]
    old = units[len(current) :]
    # shortcut: pairing time grows with current x Predecessor unmatched sentences, about 3 s at 500 x 500;
    # upgrade to a matrix library or a nearest-neighbour index if Sections get much larger.
    # Rounding makes identical or scaled-equal vectors tie, so ties fall back to sentence order.
    candidates = sorted(
        (-similarity, i, j)
        for i, a in enumerate(units[: len(current)])
        for j, b in enumerate(old)
        if (similarity := round(math.sumprod(a, b), 9)) >= threshold
    )
    pairs: dict[int, int] = {}
    taken: set[int] = set()
    for _, i, j in candidates:
        if i not in pairs and j not in taken:
            pairs[i] = j
            taken.add(j)
    return pairs


def align_passages(
    current_text: str,
    predecessor_text: str,
    embedder: Embedder,
    *,
    alignment_threshold: float = ALIGNMENT_THRESHOLD,
) -> PassageAlignment:
    """Added and modified passages in current order, then removed ones in Predecessor order."""
    unmatched_old = dict(enumerate(split_sentences(predecessor_text)))
    by_key: defaultdict[str, deque[int]] = defaultdict(deque)
    for index, sentence in unmatched_old.items():
        by_key[_key(sentence)].append(index)

    unmatched_new = []
    for sentence in split_sentences(current_text):
        candidates = by_key.get(_key(sentence))
        if candidates:  # identical after normalising whitespace and case: unchanged
            del unmatched_old[candidates.popleft()]
        else:
            unmatched_new.append(sentence)

    old_indexes = list(unmatched_old)
    pairs: dict[int, int] = {}
    if unmatched_new and old_indexes:
        pairs = _pair(unmatched_new, [unmatched_old[j] for j in old_indexes], embedder, alignment_threshold)

    passages = []
    for i, sentence in enumerate(unmatched_new):
        if i in pairs:
            before = unmatched_old[old_indexes[pairs[i]]]
            passages.append(Passage("modified", sentence, before, _differing_words(sentence, before)))
        else:
            passages.append(Passage("added", sentence, None, len(_words(sentence))))
    paired = {old_indexes[j] for j in pairs.values()}
    passages += [Passage("removed", None, unmatched_old[j], len(_words(unmatched_old[j]))) for j in old_indexes if j not in paired]
    return PassageAlignment(tuple(passages), sum(p.word_count for p in passages))
