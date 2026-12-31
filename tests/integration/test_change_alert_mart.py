"""The Change Alert mart and what a dbt build may and may not touch (issue #42). Four dbt runs for the whole file, in order.

Filings from tests/integration/alert_data.py go through `score`, `align` and a paid `annotate` with a transport that returns
OpenRouter-shaped replies (nothing reaches the network); then the mart is built, a full refresh runs, and a build that the share of
failed Filings stops runs last.
"""

import re

import pytest

pytest.importorskip("psycopg", reason="psycopg is not installed (integration dependency group)")

from src.section_changes import __main__ as step
from src.storage import raw
from tests.integration import alert_data as data
from tests.integration.alert_data import ENV, PASSING, Transport
from tests.integration.database import connect_test_database, run_dbt, run_dbt_build

MART = "SELECT * FROM marts.change_alerts ORDER BY accession_number, section_id"
PAID = "SELECT * FROM raw.llm_results ORDER BY accession_number, section_id, prompt_hash"
CURRENT = "SELECT * FROM raw.llm_current ORDER BY accession_number, section_id"


def rows(conn, query):
    result = conn.execute(query).fetchall()
    conn.commit()
    return result


@pytest.fixture(scope="module")
def story(database_url):
    with connect_test_database(database_url) as conn:
        data.load(conn)
        out = {"conn": conn, "first_build": run_dbt_build(conn)}
        conn.commit()
        data.score_and_align(database_url)
        transport = Transport(reject=(f"The {data.IBM} 1A number",))  # one rejected reply
        assert step.main(["annotate", "--pay"], {"DATABASE_URL": database_url, **ENV}, transport) == 0
        out["calls"] = transport.calls
        out["build"] = run_dbt_build(conn)  # the mart, from the results
        out["mart"], out["paid"], out["current"] = rows(conn, MART), rows(conn, PAID), rows(conn, CURRENT)
        out["refresh"] = run_dbt_build(conn, "--full-refresh")
        out["mart_after_refresh"], out["paid_after_refresh"] = rows(conn, MART), rows(conn, PAID)
        out["current_after_refresh"] = rows(conn, CURRENT)
        # a build that the share of failed Filings stops: 5 failed of 12 Filings
        raw.upsert_filings(conn, [data.filing_row(f"f-{n}", 600 + n, 2022) for n in range(5)])
        for n in range(5):
            raw.set_extraction_failed(conn, f"f-{n}", True)
        conn.commit()
        out["stopped"] = run_dbt(conn, "build")
        out["mart_after_stop"], out["paid_after_stop"] = rows(conn, MART), rows(conn, PAID)
        yield out


def test_the_mart_is_a_table_in_marts_with_one_row_per_change_alert_and_none_for_the_rejected_reply(story):
    assert story["calls"] == 5
    assert {(r[0], r[8]) for r in story["mart"]} == {(a, s) for a, s in PASSING if (a, s) != ("a-ibm-11", "10-K/1A")}  # accession, section_id
    conn = story["conn"]
    assert rows(conn, "SELECT relkind FROM pg_class WHERE oid = 'marts.change_alerts'::regclass") == [("r",)]  # a table
    assert rows(conn, "SELECT count(*) FROM pg_namespace WHERE nspname = 'staging_marts'") == [(0,)]  # the schema is marts, not staging_marts
    assert len(story["paid"]) == 5 and sum(1 for r in story["paid"] if r[5]["type"] == "rejection") == 1  # the rejected reply is kept and paid


def test_every_column_of_the_issue_is_in_the_mart_with_its_type(story):
    columns = dict(rows(story["conn"], "SELECT column_name, data_type FROM information_schema.columns WHERE table_schema = 'marts' AND table_name = 'change_alerts'"))
    assert columns == {
        "accession_number": "text", "cik": "bigint", "company": "text", "form": "text", "fiscal_year": "integer", "fiscal_period": "text",
        "filing_date": "date", "source_url": "text", "section_id": "text", "change_score": "double precision", "changed_words": "bigint",
        "summary": "text", "categories": "ARRAY", "model_id": "text", "cost_usd": "double precision", "input_truncated": "boolean",
    }


def test_the_dbt_tests_of_the_mart_run_in_the_build_and_pass(story):
    assert re.search(r"Done\. PASS=\d+ WARN=0 ERROR=0 SKIP=0", story["build"])
    for test in ("unique_change_alerts", "accepted_values_change_alerts", "change_alert_categories_known", "not_null_change_alerts_summary"):
        assert re.search(rf"PASS {test}", story["build"]), test  # the one row, 1 to 3 known categories and a summary are tested


def test_a_full_refresh_leaves_every_paid_result_and_the_choice_of_the_current_one_untouched(story):
    assert story["refresh"] and len(story["paid_after_refresh"]) == 5
    assert story["paid_after_refresh"] == story["paid"] and story["current_after_refresh"] == story["current"]
    assert story["mart_after_refresh"] == story["mart"]  # and the mart is made again from them


def test_a_build_stopped_by_failed_filings_leaves_the_old_mart_in_place(story):
    result = story["stopped"]
    assert result.returncode != 0 and re.search(r"FAIL \d+ failed_filing_share", result.stdout), result.stdout[-2500:]
    assert re.search(r"SKIP relation marts\.change_alerts\b", result.stdout)  # the mart was not even tried
    assert story["mart_after_stop"] == story["mart"] and len(story["mart_after_stop"]) == 4
    assert story["paid_after_stop"] == story["paid"]
