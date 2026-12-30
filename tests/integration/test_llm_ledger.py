from dataclasses import replace

import psycopg
import pytest

from src.engine.alert_annotation import (
    AnnotationSettings,
    BudgetExceeded,
    CacheKey,
    ChangeAlert,
    LlmResponse,
    Rejection,
    SectionChangeInput,
    annotate_alerts,
)
from src.engine.passage_alignment import Passage
from src.storage.llm_ledger import PostgresLedger

KEY = CacheKey("0001-23-000001", ("10-K", "1A"), "a" * 64, "model-x", False)
ALERT = ChangeAlert("0001-23-000001", ("10-K", "1A"), "Cyber risk added.", ("New risk", "Controls"), "model-x-2024", 0.002, False)
REJECTION = Rejection("0001-23-000001", ("10-Q", "II", "1A"), "response is not JSON", "model-x-2024", 0.003)
GOOD = '{"summary": "Cyber risk added.", "categories": ["New risk"]}'
SETTINGS = AnnotationSettings("model-x", 1.0, 2.0, budget_cap_usd=1.0)
CHANGE = SectionChangeInput("0001-23-000001", ("10-K", "1A"), (Passage("added", "A new risk.", None, 3),))


def test_nothing_is_spent_and_nothing_is_cached_at_first(conn):
    ledger = PostgresLedger(conn)
    assert ledger.spent_usd() == 0.0
    assert ledger.lookup(KEY) is None


@pytest.mark.parametrize("result", [ALERT, REJECTION])
def test_lookup_returns_an_equal_object_of_the_same_type(conn, result):
    key = KEY._replace(section_id=result.section_id)
    PostgresLedger(conn).record(key, result, result.cost_usd)
    found = PostgresLedger(conn).lookup(key)
    assert found == result
    assert type(found) is type(result)
    assert isinstance(found.section_id, tuple)
    if isinstance(found, ChangeAlert):
        assert isinstance(found.categories, tuple)


def test_the_key_includes_the_truncation_flag_and_the_model(conn):
    ledger = PostgresLedger(conn)
    ledger.record(KEY, ALERT, 0.002)
    assert ledger.lookup(KEY._replace(input_truncated=True)) is None
    assert ledger.lookup(KEY._replace(model_id="other")) is None
    assert ledger.lookup(KEY._replace(prompt_hash="b" * 64)) is None


def test_spent_is_the_sum_over_all_rows(conn):
    ledger = PostgresLedger(conn)
    ledger.record(KEY, ALERT, 0.25)
    ledger.record(KEY._replace(prompt_hash="b" * 64), REJECTION, 0.5)
    assert ledger.spent_usd() == 0.75


def test_a_record_is_committed_when_it_returns(conn, database_url):
    PostgresLedger(conn).record(KEY, ALERT, 0.002)
    with psycopg.connect(database_url) as other:
        assert PostgresLedger(other).spent_usd() == 0.002
        assert PostgresLedger(other).lookup(KEY) == ALERT


def test_no_transaction_is_left_open_after_a_read_or_a_record(conn):
    ledger = PostgresLedger(conn)
    for action in (ledger.spent_usd, lambda: ledger.lookup(KEY), lambda: ledger.record(KEY, ALERT, 0.1)):
        action()
        assert conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE


def test_two_connections_paying_for_the_same_key_both_count_and_one_result_stays(conn, database_url):
    first = replace(REJECTION, reason="first")
    second = replace(REJECTION, reason="second")
    key = KEY._replace(section_id=REJECTION.section_id)
    PostgresLedger(conn).record(key, first, 0.25)
    with psycopg.connect(database_url) as other:
        PostgresLedger(other).record(key, second, 0.5)
    ledger = PostgresLedger(conn)
    assert ledger.spent_usd() == 0.75
    assert ledger.lookup(key) == first
    assert conn.execute("SELECT count(*) FROM raw.llm_results").fetchone() == (1,)


def test_a_connection_with_a_transaction_open_is_refused(conn):
    conn.execute("SELECT 1")  # opens a transaction: a rollback later would lose recorded money
    ledger = PostgresLedger(conn)
    for action in (ledger.spent_usd, lambda: ledger.lookup(KEY), lambda: ledger.record(KEY, ALERT, 0.1)):
        with pytest.raises(RuntimeError, match="transaction"):
            action()
    conn.rollback()
    assert PostgresLedger(conn).spent_usd() == 0.0


@pytest.mark.parametrize("cost", [float("nan"), float("inf"), -0.1])
def test_a_cost_that_is_not_a_finite_amount_of_zero_or_more_is_refused(conn, cost):
    with pytest.raises(ValueError, match="cost"):
        PostgresLedger(conn).record(KEY, ALERT, cost)
    assert PostgresLedger(conn).spent_usd() == 0.0


def test_a_failed_record_leaves_the_connection_usable_and_the_total_unchanged(conn):
    ledger = PostgresLedger(conn)
    ledger.record(KEY, ALERT, 0.5)
    with pytest.raises(psycopg.Error):
        ledger.record(KEY._replace(model_id="a\x00b"), ALERT, 0.25)  # NUL cannot be stored in text
    assert conn.info.transaction_status == psycopg.pq.TransactionStatus.IDLE
    assert ledger.spent_usd() == 0.5


# annotate_alerts against the stored ledger


class CountingClient:
    def __init__(self, cost=0.125):
        self.calls, self.cost = 0, cost

    def __call__(self, prompt):
        self.calls += 1
        return LlmResponse(GOOD, "model-x-2024", self.cost)


def test_a_cached_rerun_makes_no_call_and_returns_the_same_alert(conn):
    client = CountingClient()
    first = annotate_alerts([CHANGE], client, PostgresLedger(conn), SETTINGS)
    again = annotate_alerts([CHANGE], client, PostgresLedger(conn), SETTINGS)
    assert client.calls == 1
    assert again == first
    assert len(first.alerts) == 1


def test_the_spend_survives_a_new_connection(conn, database_url):
    annotate_alerts([CHANGE], CountingClient(0.125), PostgresLedger(conn), SETTINGS)
    with psycopg.connect(database_url) as other:
        client = CountingClient()
        result = annotate_alerts([CHANGE], client, PostgresLedger(other), SETTINGS)
        assert client.calls == 0
        assert len(result.alerts) == 1
        assert PostgresLedger(other).spent_usd() == 0.125


def test_a_full_budget_refuses_before_any_call(conn):
    PostgresLedger(conn).record(KEY._replace(prompt_hash="c" * 64), ALERT, 1.0)  # the whole cap
    client = CountingClient()
    with pytest.raises(BudgetExceeded):
        annotate_alerts([CHANGE], client, PostgresLedger(conn), SETTINGS)
    assert client.calls == 0
    assert PostgresLedger(conn).spent_usd() == 1.0


def test_the_ledger_total_rises_by_the_reported_cost(conn):
    ledger = PostgresLedger(conn)
    before = ledger.spent_usd()
    annotate_alerts([CHANGE], CountingClient(0.0625), ledger, SETTINGS)
    assert ledger.spent_usd() == before + 0.0625
