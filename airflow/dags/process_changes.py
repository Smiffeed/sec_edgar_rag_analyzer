"""Everything pending, in the order of ADR 0002 (issue #43): pair and check quality, score, threshold, align, alert gate,
summarise, marts. Started by `ingest_company` through an Asset, or by hand. One run at a time, because two dbt runs would
write the same tables. A step that exits non-zero stops the ones after it."""

from datetime import UTC, datetime

from pipeline_commands import DBT_BUILD, STOP_TEST, annotate_command, python, run

from airflow.sdk import Asset, dag, task

EXTRACTED_FILINGS = Asset("extracted_filings")


@dag(
    dag_id="process_changes",
    schedule=[EXTRACTED_FILINGS],
    start_date=datetime(2026, 1, 1, tzinfo=UTC),
    catchup=False,
    is_paused_upon_creation=False,
    max_active_runs=1,
    tags=["sec", "processing"],
    doc_md="""Both `dbt build` steps are complete builds, so the quality checks always run: more than 20% and at least 5 failed
Filings stop the run before `score` and before `annotate`. `annotate` is free (it prints the calls and the estimate) unless the
environment setting `ANNOTATE_PAY` is exactly `true`. Only companies in the Enrichment Scope give Change Alerts.""",
)
def process_changes():
    @task
    def dbt_build_pairs():
        run(DBT_BUILD)  # Predecessor pairs and the quality checks

    @task
    def score():
        run(python("src.section_changes", "score"))

    @task
    def align():
        run(python("src.section_changes", "align"))  # dbt applied the score threshold in the build before

    @task
    def check_failed_filings():
        run(STOP_TEST)  # Filings that failed after the first build; the seconds before `annotate` reads its input stay open

    @task
    def annotate():
        run(annotate_command())  # the alert gate is in the build before; paid only by ANNOTATE_PAY=true

    @task
    def dbt_build_marts():
        run(DBT_BUILD)  # the views a stopped build dropped come back; the marts are built

    dbt_build_pairs() >> score() >> align() >> check_failed_filings() >> annotate() >> dbt_build_marts()


process_changes()
