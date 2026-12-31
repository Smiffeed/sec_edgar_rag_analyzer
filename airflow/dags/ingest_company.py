"""One company, from nothing to extracted Sections (issue #43); then `process_changes` starts through an Asset."""

from datetime import UTC, datetime

from pipeline_commands import SEC_POOL, python, run

from airflow.exceptions import AirflowFailException
from airflow.sdk import Asset, Param, dag, task

EXTRACTED_FILINGS = Asset("extracted_filings")  # process_changes is scheduled on it

YEARS = {"type": "integer", "minimum": 1993, "maximum": 2100}  # EDGAR holds nothing earlier


@dag(
    dag_id="ingest_company",
    schedule=None,
    start_date=datetime(2026, 1, 1, tzinfo=UTC),
    catchup=False,
    is_paused_upon_creation=False,
    max_active_runs=4,
    tags=["sec", "ingestion"],
    doc_md="""Downloads one company's Filings from SEC (pool `sec_requests`, one slot), splits them into Sections, then
`process_changes` pairs, scores and aligns them. A company outside the Enrichment Scope (dbt seed `enrichment_scope`) is
downloaded and scored but gives no Change Alerts. A failed Filing does not hide the stored ones: the run goes on and ends red.""",
    params={
        "cik": Param(type="integer", minimum=1, maximum=9_999_999_999, description="CIK of the company, as a number"),
        "start_year": Param(**YEARS, description="First fiscal year to score; the year before it is fetched for Predecessors"),
        "end_year": Param(None, type=["integer", "null"], minimum=1993, maximum=2100, description="Last fiscal year; empty means the newest"),
    },
)
def ingest_company():
    @task(pool=SEC_POOL)
    def download(params=None) -> int:
        # `int()`: a trigger may write 2022.0, which the schema accepts as an integer and argparse does not
        cik, start, end = int(params["cik"]), int(params["start_year"]), params["end_year"]
        if end is not None and int(end) < start:
            raise AirflowFailException(f"end_year {int(end)} is before start_year {start}")  # no request to SEC
        years = ["--end-year", str(int(end))] if end is not None else []
        # exit 1 = a Filing failed, or the step stopped on a 403, or it crashed: the stored ones go on, the run ends red;
        # exit 2 = contact missing, disk limit or another SEC error: nothing goes on
        return run(python("src.ingestion", "--cik", str(cik), "--start-year", str(start), *years), ok=(0, 1))

    @task
    def extract(downloaded: int, params=None) -> int:
        return run(python("src.extraction", "--cik", str(int(params["cik"]))), ok=(0, 1))  # exit 1 = a Filing failed, the others are stored

    @task(outlets=[EXTRACTED_FILINGS])
    def start_process_changes():
        """Nothing to do: the task's success is the Asset event."""

    @task
    def show_failed_filings(downloaded: int, extracted: int):
        if downloaded or extracted:
            raise AirflowFailException(f"download exit {downloaded}, extraction exit {extracted}: the log of the step holds the reason")

    downloaded = download()
    extracted = extract(downloaded)
    extracted >> start_process_changes()
    show_failed_filings(downloaded, extracted)


ingest_company()
