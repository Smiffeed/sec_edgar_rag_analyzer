"""Manual smoke run on one real Section pair (Henry Schein, 10-K Item 7A, FY2022 against FY2023).

Not part of CI: the `live` marker is deselected by default. The full run pays OpenRouter about $0.001.

    set -a; . ./.env; set +a      # LLM_API_KEY, LLM_MODEL and both prices; never print this file
    TEST_DATABASE_URL=postgresql://USER:PASSWORD@localhost:PORT/test \
        uv run --group embeddings pytest tests/live -m live -s

The free half needs no key: `-k "embedder or free"`.
"""

import os
import time
from collections import Counter
from pathlib import Path

import pytest

from src.adapters.embedder import embed
from src.adapters.openrouter import MissingSettings, load_settings, openrouter_client
from src.engine.alert_annotation import SectionChangeInput, annotate_alerts
from src.engine.filing_comparison import Filing, compare_filings
from src.engine.passage_alignment import align_passages

pytestmark = pytest.mark.live

PAIR = Path(__file__).parents[1] / "fixtures" / "henry_schein"
SECTION_ID = ("10-K", "7A")
CURRENT, PREDECESSOR = "smoke-hsic-fy2023", "smoke-hsic-fy2022"
BUDGET_CAP_USD = 0.01


def compare_real_pair():
    current, predecessor = (PAIR / f"item_7a_fy{year}.txt" for year in (2023, 2022))
    texts = current.read_text(), predecessor.read_text()
    (change,) = compare_filings(
        Filing(CURRENT, "10-K", {SECTION_ID: texts[0]}), Filing(PREDECESSOR, "10-K", {SECTION_ID: texts[1]})
    )
    started = time.perf_counter()
    alignment = align_passages(texts[0], texts[1], embed)
    seconds = time.perf_counter() - started
    kinds = Counter(p.kind for p in alignment.passages)
    print(f"\nChange Score {change.change_score:.4f}; passages {dict(kinds)}; aligned in {seconds:.1f} s")
    return change, alignment


def test_the_real_embedder_alone():
    started = time.perf_counter()
    vectors = embed(["Revenue grew nine percent.", "Sales increased by 9%.", "The warehouse caught fire."])
    print(f"\nembedded 3 sentences, {len(vectors[0])} dimensions, {time.perf_counter() - started:.1f} s")
    assert [len(v) for v in vectors] == [1024] * 3
    dot = lambda a, b: sum(x * y for x, y in zip(a, b, strict=True))  # vectors are unit length
    assert dot(vectors[0], vectors[1]) > dot(vectors[0], vectors[2])


def test_free_half_scores_and_aligns_the_real_pair_with_the_real_embedder():
    change, alignment = compare_real_pair()
    kinds = {p.kind for p in alignment.passages}
    assert 0 < change.change_score < 1
    assert {"added", "modified"} <= kinds


def test_the_whole_path_annotates_one_real_pair_and_records_its_cost():
    try:  # fails with the clear message before any model loads
        settings = load_settings(budget_cap_usd=BUDGET_CAP_USD)
    except MissingSettings as error:
        pytest.fail(str(error), pytrace=False)
    database_url = os.environ.get("TEST_DATABASE_URL")
    if not database_url:
        pytest.fail("TEST_DATABASE_URL is not set: the smoke run records its spend in a database named 'test'")
    from src.storage.llm_ledger import PostgresLedger
    from tests.integration.database import connect_test_database

    change, alignment = compare_real_pair()
    with connect_test_database(database_url) as conn:  # refuses any database not named `test`
        ledger = PostgresLedger(conn)
        before = ledger.spent_usd()
        result = annotate_alerts(
            [SectionChangeInput(change.accession_number, change.section_id, alignment.passages)],
            openrouter_client(settings),
            ledger,
            settings.annotation,
        )
        spent = ledger.spent_usd() - before
    for found in (*result.alerts, *result.rejections):
        print(f"{type(found).__name__}: {found}")
    print(f"cost ${spent:.6f} (cap ${BUDGET_CAP_USD})")
    assert len(result.alerts) == 1 and not result.rejections
    assert spent == pytest.approx(result.alerts[0].cost_usd, abs=1e-12)
    assert 0 < spent <= BUDGET_CAP_USD
