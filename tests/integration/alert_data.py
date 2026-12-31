"""Filings for the Change Alert tests (issue #42): inside and outside the Enrichment Scope, and a transport shaped like OpenRouter's reply.

Nothing here reaches the network: the transport is a function that returns what OpenRouter's documented reply looks like.
"""

import json
from datetime import UTC, date, datetime

import psycopg

from src.section_changes import align, score
from src.storage import raw

BOEING, IBM, OUTSIDE = 12927, 51143, 424242  # Boeing from 2022, IBM from 2011 (the seed enrichment_scope); the last is in no list
THRESHOLDS_PASS = ("1A", "7A", "9A")  # Item 7A is long enough to be cut at the input cap
KEY = "sk-or-invented-key-for-tests"
ENV = {
    "LLM_API_KEY": KEY, "LLM_MODEL": "openai/gpt-4o-mini",
    "LLM_INPUT_PRICE_PER_MILLION": "0.15", "LLM_OUTPUT_PRICE_PER_MILLION": "0.60",
}


def one_hot(sentences):
    """Every sentence gets its own axis, so no two sentences are ever paired as modified."""
    return [[float(i == j) for j in range(len(sentences))] for i in range(len(sentences))]


def prose(tag, count=30, replaced=0):
    """`count` sentences; the first `replaced` of them say something else (30 with 15 replaced: a Change Score of 0.24)."""
    return " ".join(
        f"Management reported {tag} development {i} concerning unrelated litigation exposure and insurance recoveries."
        if i < replaced else f"The {tag} number {i} is described in this sentence of the report."
        for i in range(count)
    )


def filing_row(accession, cik, year, period="FY"):
    return {
        "accession_number": accession, "cik": cik, "form": "10-K", "fiscal_year": year, "fiscal_period": None if year is None else period,
        "filing_date": date((year or 2020) + 1, 2, 28), "accepted_at": None, "raw_file_path": f"{cik}/{accession}.gz",
        "file_hash": "h", "source_url": f"https://example.com/{accession}", "fetched_at": datetime(2026, 1, 1, tzinfo=UTC),
        "quality_flags": [],
    }


def text(company, item, year):
    """Odd years differ from even years in half of the sentences (not Item 1); Boeing's 7A is huge, so its prompt is cut at the input cap."""
    changes = year % 2 and item != "1"  # Item 1 never changes: a Change Score of 0
    if item == "7A" and company == BOEING:  # 30 sentences of 600 words, 15 of them new: about 215,000 characters, over the 32,000-token cap
        return " ".join(
            " ".join(f"{'new' if changes and i < 15 else 'old'}{i}w{j}" for j in range(600)) + "." for i in range(30)
        )
    return prose(f"{company} {item}", 30, 15 if changes else 0)


# accession number -> (CIK, fiscal year, Items); a Filing needs two Sections that passed their quality check
FILINGS = {
    "a-boeing-22": (BOEING, 2022, ("1", *THRESHOLDS_PASS)), "a-boeing-23": (BOEING, 2023, ("1", *THRESHOLDS_PASS)),
    "a-ibm-09": (IBM, 2009, ("1", "1A", "7A")), "a-ibm-10": (IBM, 2010, ("1", "1A", "7A")), "a-ibm-11": (IBM, 2011, ("1", "1A", "7A")),
    "a-out-22": (OUTSIDE, 2022, ("1", "1A")), "a-out-23": (OUTSIDE, 2023, ("1", "1A")),
}
# What passes the alert gate: Boeing FY2023 (inside from 2022) and IBM FY2011 (the start year itself); IBM FY2010 is the year before
# its start and the Filings of the third company are in no list: their Change Scores are made, nothing else.
PASSING = {("a-boeing-23", f"10-K/{item}") for item in THRESHOLDS_PASS} | {("a-ibm-11", "10-K/1A"), ("a-ibm-11", "10-K/7A")}
SECTION_CHANGES = {"a-boeing-23": 4, "a-ibm-10": 3, "a-ibm-11": 3, "a-out-23": 2}  # Change Scores made, with the unchanged Item 1


def wipe(conn):
    for table in ("filings", "sections", "change_scores", "passages", "llm_results", "llm_current"):
        conn.execute(f"DELETE FROM raw.{table}")
    conn.commit()


def load(conn):
    """The standard Filings in `raw`, a Filing without a fiscal year included."""
    raw.upsert_filings(conn, [filing_row(a, cik, year) for a, (cik, year, _) in FILINGS.items()] + [filing_row("a-no-year", BOEING, None)])
    raw.upsert_sections(conn, [
        {"accession_number": a, "section_id": ("10-K", item), "text": (t := text(cik, item, year)), "is_pointer": False,
         "word_count": len(t.split()), "quality_flags": []}
        for a, (cik, year, items) in FILINGS.items() for item in items
    ])
    conn.commit()


def autocommit(url):
    return psycopg.connect(url, autocommit=True)  # what the commands use: no transaction open between two writes


def score_and_align(url):
    with autocommit(url) as c:
        assert not score.run(c).failed
        assert not align.run(c, one_hot).failed


def summary_for(prompt, label="first"):
    return f"{label} summary of {prompt.count('ADDED')} added and {prompt.count('REMOVED')} removed passages."


class Transport:
    """Shaped like OpenRouter's reply (`choices`, `usage.cost`); answers by the prompt and counts the calls."""

    def __init__(self, cost=0.0004, reject=(), fail_on=None, label="first"):
        self.prompts, self.cost, self.reject, self.fail_on, self.label = [], cost, reject, fail_on, label

    @property
    def calls(self):
        return len(self.prompts)

    def __call__(self, url, headers, body):
        prompt = json.loads(body)["messages"][0]["content"]
        self.prompts.append(prompt)
        if self.calls == self.fail_on:
            return 500, json.dumps({"error": {"code": 500, "message": "upstream unavailable"}}).encode()
        if any(marker in prompt for marker in self.reject):
            content = "Sorry, I cannot do that."
        else:
            content = json.dumps({"summary": summary_for(prompt, self.label), "categories": ["Business change", "new nonsense"]})
        reply = {
            "model": "openai/gpt-4o-mini-2024-07-18",
            "choices": [{"finish_reason": "stop", "index": 0, "message": {"role": "assistant", "content": content}}],
            "usage": {"prompt_tokens": 2700, "completion_tokens": 40, "cost": self.cost},
        }
        return 200, json.dumps(reply).encode()
