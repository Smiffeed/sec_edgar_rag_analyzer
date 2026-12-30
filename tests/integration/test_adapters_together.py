"""openrouter_client, PostgresLedger and annotate_alerts together on the real Section pair, with no network and no model."""

import json
import math
import re
import zlib
from pathlib import Path

import pytest

from src.adapters.openrouter import OpenRouterSettings, openrouter_client
from src.engine.alert_annotation import (
    AnnotationSettings,
    ChangeAlert,
    SectionChangeInput,
    annotate_alerts,
)
from src.engine.filing_comparison import Filing, compare_filings
from src.engine.passage_alignment import align_passages
from src.storage.llm_ledger import PostgresLedger

PAIR = Path(__file__).parents[1] / "fixtures" / "henry_schein"
SECTION_ID = ("10-K", "7A")
MODEL = "openai/gpt-4o-mini"
SETTINGS = OpenRouterSettings(
    "https://openrouter.ai/api/v1", "sk-or-test-key", AnnotationSettings(MODEL, 0.15, 0.60, budget_cap_usd=0.01)
)
ANSWER = json.dumps({"summary": "Rates and balances moved.", "categories": ["Liquidity & capital"]})


def embed(sentences):
    """A bag-of-words vector of unit length: no model, close enough for sentences that changed a few words."""
    vectors = []
    for sentence in sentences:
        vector = [0.0] * 256
        for word in re.findall(r"[a-z]+", sentence.lower()):
            vector[zlib.crc32(word.encode()) % 256] += 1.0
        norm = math.sqrt(sum(x * x for x in vector)) or 1.0
        vectors.append([x / norm for x in vector])
    return vectors


class FakeTransport:
    def __init__(self, model="openai/gpt-4o-mini-2024-07-18", cost=0.0004):
        self.model, self.cost, self.calls = model, cost, 0

    def __call__(self, url, headers, payload):
        self.calls += 1
        reply = {
            "model": self.model,
            "choices": [{"finish_reason": "stop", "index": 0, "message": {"role": "assistant", "content": ANSWER}}],
            "usage": {"prompt_tokens": 2700, "completion_tokens": 40, "cost": self.cost},
        }
        return 200, json.dumps(reply).encode()


@pytest.fixture(scope="module")
def pair():
    texts = [(PAIR / f"item_7a_fy{year}.txt").read_text() for year in (2023, 2022)]
    (change,) = compare_filings(
        Filing("current", "10-K", {SECTION_ID: texts[0]}), Filing("previous", "10-K", {SECTION_ID: texts[1]})
    )
    alignment = align_passages(texts[0], texts[1], embed)
    return SectionChangeInput(change.accession_number, change.section_id, alignment.passages), change


def test_the_real_pair_goes_through_client_ledger_and_engine(conn, pair):
    section_change, change = pair
    assert 0 < change.change_score < 1
    assert {p.kind for p in section_change.passages} >= {"added", "removed"}
    transport = FakeTransport()
    ledger = PostgresLedger(conn)

    first = annotate_alerts([section_change], openrouter_client(SETTINGS, transport), ledger, SETTINGS.annotation)
    again = annotate_alerts([section_change], openrouter_client(SETTINGS, transport), ledger, SETTINGS.annotation)

    (alert,) = first.alerts
    assert (alert.model_id, alert.cost_usd, alert.categories) == (
        "openai/gpt-4o-mini-2024-07-18",
        0.0004,
        ("Liquidity & capital",),
    )
    assert ledger.spent_usd() == 0.0004
    assert transport.calls == 1  # the rerun came from the ledger
    assert again == first


@pytest.mark.parametrize("model", ["m\x00x", "m\ud800x", 123, {"a": 1}])
def test_a_reply_cannot_make_the_ledger_fail_after_a_paid_call(conn, pair, model):
    section_change, _ = pair
    ledger = PostgresLedger(conn)
    result = annotate_alerts([section_change], openrouter_client(SETTINGS, FakeTransport(model=model)), ledger, SETTINGS.annotation)
    (alert,) = result.alerts
    assert isinstance(alert, ChangeAlert) and alert.model_id == MODEL
    assert ledger.spent_usd() == 0.0004
    assert annotate_alerts([section_change], openrouter_client(SETTINGS, FakeTransport()), ledger, SETTINGS.annotation).alerts == (alert,)
