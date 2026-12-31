"""`python -m src.section_changes annotate` (issue #42): the free run, the paid run, the cap, the lock and what dbt makes of the results.

No call is ever paid: the client is the real one, the transport a function (tests/integration/alert_data.py). One full dbt build
for the file; the standard Filings are loaded, scored and aligned again for every test, and a test that needs the mart runs only
`dbt build --select change_alerts`.
"""

import math
import re
from dataclasses import replace

import pytest

pytest.importorskip("psycopg", reason="psycopg is not installed (integration dependency group)")

from src.adapters.openrouter import (
    OpenRouterSettings,
    load_annotation_settings,
    openrouter_client,
)
from src.section_changes import __main__ as step
from src.section_changes import annotate
from src.storage import raw
from src.storage.llm_ledger import PostgresLedger
from tests.integration import alert_data as data
from tests.integration.alert_data import ENV, PASSING, Transport
from tests.integration.database import connect_test_database, run_dbt, run_dbt_build


@pytest.fixture(scope="module")
def built(database_url):
    with connect_test_database(database_url) as conn:
        run_dbt_build(conn)  # the only full build of this file: the views the steps read
        conn.commit()
        yield conn


@pytest.fixture
def world(built, database_url):
    data.wipe(built)
    data.load(built)
    data.score_and_align(database_url)
    yield built
    data.wipe(built)


@pytest.fixture(autouse=True)
def no_real_client(monkeypatch):
    """Whatever a test does, the real transport is never reached: a call to it would be a paid call."""
    import http.client

    def refuse(*args, **kwargs):
        raise AssertionError("a test reached the network")

    monkeypatch.setattr(http.client, "HTTPSConnection", refuse)


def run(database_url, *argv, transport=None, env=ENV):
    return step.main(["annotate", *argv], {"DATABASE_URL": database_url, **env}, transport)


def table(conn, name, columns="*", order="1"):
    rows = conn.execute(f"SELECT {columns} FROM raw.{name} ORDER BY {order}").fetchall()
    conn.commit()
    return rows


def mart(conn):
    """Build the mart alone (the views are live) and read it."""
    result = run_dbt(conn, "build", "--select", "change_alerts")
    assert result.returncode == 0, result.stdout[-2500:]
    rows = conn.execute(
        "SELECT accession_number, section_id, summary, categories, input_truncated, cost_usd, model_id FROM marts.change_alerts "
        "ORDER BY accession_number, section_id"
    ).fetchall()
    conn.commit()
    return rows


def printed(capsys):
    return capsys.readouterr().out


def number(out, label):
    return float(re.search(rf"{label}: \$?([\d.]+)", out).group(1))


# --- the Enrichment Scope -------------------------------------------------------------------------------------------------
def test_change_scores_are_made_for_every_filing_and_only_the_ones_inside_the_scope_are_aligned_and_pass(world):
    scored = {r[0] for r in table(world, "change_scores", "accession_number")}
    assert scored == set(data.SECTION_CHANGES)  # Boeing, IBM FY2010 (before its start year) and the third company too
    assert {r[0] for r in table(world, "passages", "DISTINCT accession_number")} == {"a-boeing-23", "a-ibm-11"}
    rows = world.execute("SELECT accession_number, section_id, in_enrichment_scope, passes_alert_gate FROM staging.stg_alert_gate").fetchall()
    world.commit()
    assert {(a, s) for a, s, _, passes in rows if passes} == PASSING
    assert {a for a, _, inside, _ in rows if inside} == {"a-boeing-23", "a-ibm-11"}  # the start year itself is inside
    assert {a for a, _, inside, _ in rows} == set(data.SECTION_CHANGES)  # outside rows stay: one row per scored Section Change


def test_a_filing_without_a_fiscal_year_or_before_its_start_year_is_outside_and_the_rule_is_one_view(world):
    inside = world.execute("SELECT accession_number, company, start_year FROM staging.stg_enrichment_filings").fetchall()
    world.commit()
    assert {a for a, _, _ in inside} == {"a-boeing-22", "a-boeing-23", "a-ibm-11"}  # no a-no-year, no a-ibm-09/10, no third company
    assert {(c, y) for _, c, y in inside} == {("Boeing", 2022), ("IBM", 2011)}


def test_a_passage_set_of_an_outside_filing_never_passes_the_gate(world):
    """Alignment is not the only door: passages that exist for an outside Filing still do not open the gate."""
    raw.replace_passages(world, "a-ibm-10", ("10-K", "1A"), [{
        "kind": "added", "current_text": "x " * 100, "predecessor_text": None, "word_count": 100, "code_version": "t",
        "input_hash": world.execute("SELECT input_hash FROM raw.change_scores WHERE accession_number = 'a-ibm-10' AND section_id = '10-K/1A'").fetchone()[0],
    }])
    world.commit()
    row = world.execute("SELECT change_score, changed_words, in_enrichment_scope, passes_alert_gate FROM staging.stg_alert_gate "
                        "WHERE accession_number = 'a-ibm-10' AND section_id = '10-K/1A'").fetchone()
    world.commit()
    assert row[0] > 0.2 and row[1] == 100 and row[2:] == (False, False)  # a high score and enough words, and outside


# --- the free run ---------------------------------------------------------------------------------------------------------
def test_without_pay_it_prints_the_numbers_builds_no_client_makes_no_call_and_writes_nothing(world, database_url, monkeypatch, capsys):
    from src.adapters import openrouter

    def no_client(*args, **kwargs):
        raise AssertionError("the free run built a client")

    monkeypatch.setattr(openrouter, "openrouter_client", no_client)
    free_env = {k: v for k, v in ENV.items() if k != "LLM_API_KEY"}  # no key: the free run does not need it
    assert run(database_url, env=free_env) == 0
    out = printed(capsys)
    assert re.search(r"pass the alert gate: 5\b", out) and re.search(r"already have a result: 0\b", out)
    assert re.search(r"calls it would make: 5\b", out) and "cut at the input cap: 1" in out
    assert 0 < number(out, "estimated cost") < 0.01 and number(out, "spent so far") == 0 and number(out, "spending cap") == 5.0
    assert "--pay" in out and "$" in out and "LLM_API_KEY" not in out
    assert table(world, "llm_results") == [] and table(world, "llm_current") == []  # nothing written


def test_the_printed_estimate_is_the_estimate_of_the_budget_guard(world, database_url, capsys):
    from src.engine.alert_annotation import estimate_calls, plan_calls

    assert run(database_url) == 0
    out = printed(capsys)
    with data.autocommit(database_url) as c:
        settings = load_annotation_settings(ENV)
        inputs, _, failed = annotate.read_inputs(c)
        calls, estimate = estimate_calls(plan_calls(inputs, settings), PostgresLedger(c), settings)
    assert not failed and calls == 5
    assert f"estimated cost: ${estimate:.4f}" in out


# --- the paid run ---------------------------------------------------------------------------------------------------------
def test_a_paid_run_pays_each_section_change_once_and_a_rerun_pays_nothing(world, database_url, capsys):
    transport = Transport()
    assert run(database_url, "--pay", transport=transport) == 0
    out = printed(capsys)
    assert transport.calls == 5 and "paid this run: 5 calls, $0.0020" in out and "5 alerts, 0 rejections" in out
    results = table(world, "llm_results", "accession_number, section_id, cost_usd, result ->> 'type'")
    assert {(a, s) for a, s, _, _ in results} == PASSING and {c for _, _, c, _ in results} == {0.0004}
    # one current row per Section Change, for the Change Score of its texts
    current = table(world, "llm_current", "accession_number, section_id, input_hash")
    scores = table(world, "change_scores", "accession_number, section_id, input_hash")
    assert current == [r for r in scores if (r[0], r[1]) in PASSING]

    assert run(database_url, "--pay", transport=transport) == 0
    out = printed(capsys)
    assert transport.calls == 5 and "paid this run: 0 calls, $0.0000" in out  # unchanged Section Changes cost nothing
    assert table(world, "llm_current", "accession_number, section_id, input_hash") == current


def test_a_prompt_has_only_the_passages_of_the_current_change_score(world, database_url):
    world.execute(
        "INSERT INTO raw.passages SELECT accession_number, section_id, 99, 'added', 'STALE PASSAGE FROM OTHER TEXTS', NULL, 50, code_version, 'old-hash' "
        "FROM raw.passages WHERE accession_number = 'a-ibm-11' AND section_id = '10-K/1A' AND position = 0"
    )
    world.commit()
    transport = Transport()
    assert run(database_url, "--pay", transport=transport) == 0
    assert transport.calls == 5 and not any("STALE PASSAGE" in p for p in transport.prompts)


def test_the_largest_prompt_is_cut_at_the_input_cap_and_the_flag_is_kept(world, database_url):
    transport = Transport()
    assert run(database_url, "--pay", transport=transport) == 0
    flags = {(a, s): cut for a, s, cut in table(world, "llm_results", "accession_number, section_id, input_truncated")}
    assert flags == {key: key == ("a-boeing-23", "10-K/7A") for key in PASSING}
    assert max(len(p) for p in transport.prompts) <= 32000 * 4


def test_a_rejected_reply_is_counted_and_paid_but_is_not_an_alert(world, database_url, capsys):
    transport = Transport(reject=(f"The {data.IBM} 1A number",))  # the prompt of IBM's Item 1A only
    assert run(database_url, "--pay", transport=transport) == 0
    out = printed(capsys)
    assert "paid this run: 5 calls" in out and "4 alerts, 1 rejections" in out
    kinds = table(world, "llm_results", "accession_number || ' ' || section_id, result ->> 'type', cost_usd")
    assert [k for _, k, _ in kinds].count("rejection") == 1 and all(c == 0.0004 for _, _, c in kinds)  # the rejection kept its cost
    assert run(database_url, "--pay", transport=transport) == 0 and transport.calls == 5  # and is not paid again
    rows = mart(world)
    assert {(r[0], r[1]) for r in rows} == PASSING - {("a-ibm-11", "10-K/1A")}  # no alert for it
    shown = world.execute("SELECT kind, reason, cost_usd FROM staging.stg_annotation_results WHERE kind = 'rejection'").fetchall()
    world.commit()
    assert [(k, c) for k, _, c in shown] == [("rejection", 0.0004)] and shown[0][1]


# --- the cap --------------------------------------------------------------------------------------------------------------
def pre_spend(conn, usd):
    """A result paid by an earlier run for another Section Change."""
    conn.execute(
        "INSERT INTO raw.llm_results VALUES ('earlier', '10-K/1A', 'p', 'm', false, '{}', %s)", (usd,)
    )
    conn.commit()


def test_a_run_that_would_pass_the_cap_across_runs_stops_before_the_first_call(world, database_url, capsys):
    pre_spend(world, 4.9999)  # everything ever paid counts, not only this run's
    transport = Transport()
    assert run(database_url, "--pay", transport=transport) == 1
    out = printed(capsys)
    assert transport.calls == 0 and "stopped" in out and "$5.00 cap" in out
    assert table(world, "llm_results", "count(*)") == [(1,)]


def test_a_batch_landing_exactly_on_the_cap_runs_and_one_step_below_does_not(world, database_url):
    settings = load_annotation_settings(ENV)
    with data.autocommit(database_url) as c:
        report = annotate.run(c, settings)
    exact = report.spent + report.estimate
    with data.autocommit(database_url) as c:
        transport = Transport()
        below = annotate.run(c, replace(settings, budget_cap_usd=math.nextafter(exact, 0)), _client(transport))
        assert transport.calls == 0 and below.stopped and "cap" in below.stopped
        at_the_cap = annotate.run(c, replace(settings, budget_cap_usd=exact), _client(transport))
    assert transport.calls == 5 and not at_the_cap.stopped


def _client(transport):
    return openrouter_client(OpenRouterSettings("https://openrouter.ai/api/v1", ENV["LLM_API_KEY"], load_annotation_settings(ENV)), transport)


def test_a_client_error_stops_the_run_keeps_what_was_paid_and_a_rerun_pays_only_for_the_rest(world, database_url, capsys):
    transport = Transport(fail_on=3)
    assert run(database_url, "--pay", transport=transport) == 1
    out = printed(capsys)
    assert transport.calls == 3 and "stopped: OpenRouter: HTTP 500: upstream unavailable" in out and "paid this run: 2 calls, $0.0008" in out
    assert data.KEY not in out and "Management reported" not in out and "FILING TEXT" not in out and "You annotate" not in out
    assert len(table(world, "llm_results")) == 2 and len(table(world, "llm_current")) == 2  # also when the run stops early

    again = Transport()
    assert run(database_url, "--pay", transport=again) == 0
    assert again.calls == 3 and len(table(world, "llm_results")) == 5 and len(table(world, "llm_current")) == 5


# --- one paid run at a time -----------------------------------------------------------------------------------------------
def test_a_second_paid_run_stops_at_once_while_one_holds_the_lock(world, database_url, capsys):
    with data.autocommit(database_url) as other:
        other.execute("SELECT pg_advisory_lock(%s)", (annotate.LOCK_KEY,))
        transport = Transport()
        assert run(database_url, "--pay", transport=transport) == 1
        out = printed(capsys)
        assert transport.calls == 0 and len(out.splitlines()) == 1 and "another" in out and "annotate" in out
        assert run(database_url) == 0  # a free run changes nothing, so it does not wait
        other.execute("SELECT pg_advisory_unlock(%s)", (annotate.LOCK_KEY,))
    assert run(database_url, "--pay", transport=transport) == 0 and transport.calls == 5  # free again


# --- passages of another code version -------------------------------------------------------------------------------------
def test_passages_of_an_older_code_version_are_reported_with_align_it_again_and_the_others_go_on(world, database_url, capsys):
    world.execute("UPDATE raw.passages SET code_version = '1+old' WHERE accession_number = 'a-ibm-11' AND section_id = '10-K/7A'")
    world.commit()
    assert run(database_url) == 1  # also the free run reports it, and exits non-zero like score and align
    out = printed(capsys)
    assert "pass the alert gate: 5" in out and "calls it would make: 4" in out
    assert re.search(r"failed a-ibm-11 10-K/7A: .*align it again", out)
    transport = Transport()
    assert run(database_url, "--pay", transport=transport) == 1
    assert transport.calls == 4 and "a-ibm-11 10-K/7A" in printed(capsys)
    assert {(a, s) for a, s, *_ in table(world, "llm_current")} == PASSING - {("a-ibm-11", "10-K/7A")}


# --- what dbt makes of it -------------------------------------------------------------------------------------------------
def test_a_text_changed_after_its_alert_was_paid_drops_it_until_annotated_again_and_only_the_latest_result_shows(world, database_url):
    assert run(database_url, "--pay", transport=Transport(label="first")) == 0
    assert len(mart(world)) == 5

    world.execute("UPDATE raw.sections SET text = text || ' Management reported one more development.' "
                  "WHERE accession_number = 'a-ibm-11' AND section_id = '10-K/1A'")
    world.commit()
    data.score_and_align(database_url)  # the score and the passages are made again for the new text; no new annotation
    rows = mart(world)
    assert {(r[0], r[1]) for r in rows} == PASSING - {("a-ibm-11", "10-K/1A")}  # the old alert is gone

    second = Transport(label="second")
    assert run(database_url, "--pay", transport=second) == 0
    assert second.calls == 1  # the others are unchanged
    rows = mart(world)
    assert {(r[0], r[1]) for r in rows} == PASSING and len(rows) == 5
    assert len(table(world, "llm_results")) == 6  # both results are kept, and one row shows
    (changed,) = [r for r in rows if (r[0], r[1]) == ("a-ibm-11", "10-K/1A")]
    assert changed[2].startswith("second summary")


def test_an_alert_whose_section_change_no_longer_passes_is_not_in_the_mart(world, database_url):
    assert run(database_url, "--pay", transport=Transport()) == 0
    assert len(mart(world)) == 5
    world.execute(  # the Section is back to its Predecessor's text: score 0
        "UPDATE raw.sections SET text = (SELECT text FROM raw.sections WHERE accession_number = 'a-boeing-22' AND section_id = '10-K/9A') "
        "WHERE accession_number = 'a-boeing-23' AND section_id = '10-K/9A'"
    )
    world.commit()
    data.score_and_align(database_url)
    assert {(r[0], r[1]) for r in mart(world)} == PASSING - {("a-boeing-23", "10-K/9A")}
    assert len(table(world, "llm_results")) == 5  # the paid result stays


def test_the_mart_rows_carry_the_company_filing_section_score_summary_categories_model_and_cost(world, database_url):
    assert run(database_url, "--pay", transport=Transport()) == 0
    assert len(mart(world)) == 5
    rows = world.execute(
        "SELECT company, cik, form, fiscal_year, fiscal_period, filing_date, source_url, change_score, changed_words, "
        "summary, categories, model_id, cost_usd, input_truncated FROM marts.change_alerts WHERE accession_number = 'a-boeing-23' "
        "AND section_id = '10-K/1A'"
    ).fetchall()
    world.commit()
    (company, cik, form, year, period, filed, url, value, words, summary, categories, model, cost, cut) = rows[0]
    assert (company, cik, form, year, period) == ("Boeing", 12927, "10-K", 2023, "FY") and filed.year == 2024
    assert url == "https://example.com/a-boeing-23" and 0.2 < value < 0.3 and words > 25
    assert summary.startswith("first summary") and categories == ["Business change", "Other"]  # the unknown one became Other
    assert (model, cost, cut) == ("openai/gpt-4o-mini-2024-07-18", 0.0004, False)


# --- review of PR #47 ------------------------------------------------------------------------------------------------------
def test_a_rerun_marks_the_results_that_a_killed_run_paid_for_with_no_new_call(world, database_url):
    """A run killed before it wrote raw.llm_current paid for its results; the next run writes them down without paying again."""
    assert run(database_url, "--pay", transport=Transport()) == 0
    world.execute("DELETE FROM raw.llm_current")  # what a kill between the last payment and the marks leaves
    world.commit()
    rerun = Transport()
    assert run(database_url, "--pay", transport=rerun) == 0
    assert rerun.calls == 0 and len(table(world, "llm_current")) == 5
    assert {(r[0], r[1]) for r in mart(world)} == PASSING  # and the mart shows them


def test_an_alert_leaves_the_mart_when_its_section_change_no_longer_passes_the_gate_at_the_same_input_hash(world, database_url):
    assert run(database_url, "--pay", transport=Transport()) == 0
    assert len(mart(world)) == 5
    before = table(world, "llm_current", "accession_number, section_id, input_hash")
    world.execute("DELETE FROM raw.passages WHERE accession_number = 'a-boeing-23' AND section_id = '10-K/9A'")  # no changed words: below the gate
    world.commit()
    assert {(r[0], r[1]) for r in mart(world)} == PASSING - {("a-boeing-23", "10-K/9A")}
    assert table(world, "llm_current", "accession_number, section_id, input_hash") == before  # the hash is the same: only the gate drops it


def test_the_text_of_an_unexpected_exception_never_reaches_the_output(world, database_url, capsys):
    import json

    def transport(url, headers, body):  # an exception whose text holds the key and the prompt
        raise RuntimeError(headers["Authorization"] + json.loads(body)["messages"][0]["content"])

    assert run(database_url, "--pay", transport=transport) == 1
    out = printed(capsys)
    assert "stopped: RuntimeError" in out
    assert data.KEY not in out and "You annotate" not in out and "FILING TEXT" not in out and "Management reported" not in out
    assert table(world, "llm_results") == []


def test_a_lost_database_during_a_paid_run_says_what_is_known_and_exits_1_without_a_traceback(world, database_url, capsys):
    base = Transport()

    def transport(url, headers, body):
        if base.calls == 2:  # the third call: its database connection is killed from outside
            with data.autocommit(database_url) as other:
                other.execute("SELECT pg_terminate_backend(pid) FROM pg_locks WHERE locktype = 'advisory' AND objid = %s", (annotate.LOCK_KEY,))
        return base(url, headers, body)

    assert run(database_url, "--pay", transport=transport) == 1
    out = printed(capsys)
    assert "Traceback" not in out and data.KEY not in out
    assert re.search(r"stopped: database connection lost", out) and "calls may have been made" in out
    assert "2 recorded as paid by this run" in out and "a rerun pays only for what is not recorded" in out
    assert len(table(world, "llm_results")) == 2  # the third call was paid and its record lost
    again = Transport()
    assert run(database_url, "--pay", transport=again) == 0 and again.calls == 3


def test_an_abbreviated_pay_flag_pays_nothing(world, database_url):
    transport = Transport()
    with pytest.raises(SystemExit) as exit_:
        run(database_url, "--pa", transport=transport)
    assert exit_.value.code == 2 and transport.calls == 0 and table(world, "llm_results") == []
