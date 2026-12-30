"""Filing comparison: Change Score of each scored Section against the Predecessor.

Text logic only. dbt pairs the Predecessor and decides Not comparable (ADR 0002).

Section id: a tuple `(form, [part,] item)`, e.g. ("10-K", "1A") or ("10-Q", "II", "1A");
a 10-K405 id is folded to form "10-K" so it matches the same Section of a 10-K.
Results carry the folded id, so raw Sections must be stored with the folded id for the
scores to join back in dbt.
"""

import math
import re
from collections import Counter
from dataclasses import dataclass

SectionId = tuple[str, ...]

# The one place that defines which Sections get a Change Score.
SCORED_SECTIONS: dict[str, frozenset[SectionId]] = {
    "10-K": frozenset(("10-K", item) for item in ("1", "1A", "3", "7", "7A", "9A")),
    "10-Q": frozenset(
        ("10-Q", part, item) for part, item in (("I", "2"), ("I", "3"), ("II", "1"), ("II", "1A"))
    ),
}


@dataclass(frozen=True)
class Filing:
    accession_number: str
    form: str
    sections: dict[SectionId, str]  # Section id -> Section text


@dataclass(frozen=True)
class SectionChange:
    accession_number: str
    predecessor_accession_number: str
    section_id: SectionId
    change_score: float


def _form(form: str) -> str:
    form = "10-K" if form == "10-K405" else form
    if form not in SCORED_SECTIONS:
        raise ValueError(f"Cannot compare a {form!r} Filing: only 10-K, 10-K405 and 10-Q")
    return form


def _by_section_id(filing: Filing) -> dict[SectionId, str]:
    folded: dict[SectionId, str] = {}
    for section_id, text in filing.sections.items():
        key = (_form(section_id[0]), *section_id[1:])
        if key in folded:
            raise ValueError(f"Filing {filing.accession_number!r} holds two Sections that fold to {key}")
        folded[key] = text
    return folded


def change_score(text: str, predecessor_text: str) -> float:
    """1 - cosine similarity of raw term-count vectors (ADR 0001)."""
    a = Counter(re.findall(r"\w+", text.lower()))
    b = Counter(re.findall(r"\w+", predecessor_text.lower()))
    if not a or not b:
        return 0.0 if not a and not b else 1.0
    dot = sum(n * b[term] for term, n in a.items())
    # One sqrt of an integer product: identical texts give exactly dot / sqrt(dot**2) = 1.0.
    cosine = dot / math.sqrt(sum(n * n for n in a.values()) * sum(n * n for n in b.values()))
    return min(1.0, max(0.0, 1.0 - cosine))


def compare_filings(filing: Filing, predecessor: Filing | None) -> list[SectionChange]:
    """One SectionChange per scored Section present in both Filings, ordered by Section id."""
    form = _form(filing.form)
    if predecessor is None:
        return []
    if _form(predecessor.form) != form:
        raise ValueError(f"Predecessor form {predecessor.form!r} differs from {filing.form!r}")
    current, previous = _by_section_id(filing), _by_section_id(predecessor)
    return [
        SectionChange(
            filing.accession_number,
            predecessor.accession_number,
            section_id,
            change_score(current[section_id], previous[section_id]),
        )
        for section_id in sorted(SCORED_SECTIONS[form] & current.keys() & previous.keys())
    ]
