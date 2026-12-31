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
        end = [] if params["end_year"] is None else ["--end-year", str(params["end_year"])]
        # exit 1 = some Filings failed, the stored ones go on; exit 2 = the step stopped (contact, 403, disk): nothing goes on
        return run(python("src.ingestion", "--cik", str(params["cik"]), "--start-year", str(params["start_year"]), *end), ok=(0, 1))

    @task
    def extract(downloaded: int, params=None) -> int:
        return run(python("src.extraction", "--cik", str(params["cik"])), ok=(0, 1))  # exit 1 = a Filing failed, the others are stored

    @task(outlets=[EXTRACTED_FILINGS])
    def start_process_changes():
        """Nothing to do: the task's success is the Asset event."""

    @task
    def show_failed_filings(downloaded: int, extracted: int):
        if downloaded or extracted:
            raise AirflowFailException(f"some Filings failed: download exit {downloaded}, extraction exit {extracted}")

    downloaded = download()
    extracted = extract(downloaded)
    extracted >> start_process_changes()
    show_failed_filings(downloaded, extracted)


ingest_company()
