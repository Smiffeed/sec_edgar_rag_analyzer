"""The two DAGs of issue #43: they import, their steps run in order, and each step is one command of the repository.

Needs the Airflow of the image (the version in the FROM line of Dockerfile.airflow; uv.lock pins another one, whose DagBag
differs, so the test skips there). CI runs it in its own environment with REQUIRE_AIRFLOW=1: another or no Airflow fails.
"""

import itertools
import os
import re
import sys
import tempfile
from pathlib import Path

import pytest

DAGS = Path(__file__).parents[2] / "airflow" / "dags"
REQUIRED = os.environ.get("REQUIRE_AIRFLOW") == "1"

os.environ.setdefault("AIRFLOW_HOME", tempfile.mkdtemp())
os.environ.setdefault("AIRFLOW__CORE__LOAD_EXAMPLES", "false")
sys.path.insert(0, str(DAGS))  # the DAG files import pipeline_commands, as in the image

# The repository's own folder `airflow/` would hide the installed package from the repository root (pytest puts the root on
# the path): import the real one with the root off the path, once, before anything else does.
ROOT = str(Path(__file__).parents[2])
saved_path = list(sys.path)
sys.path[:] = [p for p in sys.path if p not in ("", ".", ROOT)]
IMAGE_AIRFLOW = re.search(r"^FROM apache/airflow:(\S+)", (Path(ROOT) / "Dockerfile.airflow").read_text(), re.MULTILINE).group(1)
try:
    import airflow
    import airflow.sdk

    if airflow.__version__ != IMAGE_AIRFLOW:
        raise ImportError(f"Airflow {airflow.__version__} is installed, the image has {IMAGE_AIRFLOW}")
except ImportError:
    if REQUIRED:
        raise
    pytest.skip("the Airflow of the image is not installed", allow_module_level=True)
finally:
    sys.path[:] = saved_path

import pipeline_commands as commands

from airflow.sdk import Asset

try:
    from airflow.dag_processing.dagbag import DagBag
except ImportError:  # Airflow 3.1 keeps it in models
    from airflow.models.dagbag import DagBag


def load(name: str):
    bag = DagBag(dag_folder=str(DAGS / f"{name}.py"), include_examples=False)
    assert bag.import_errors == {}
    return bag.dags[name]


@pytest.fixture
def ran(monkeypatch):
    """Every command a task runs, instead of running it; `codes` sets the exit code of a command by its last words."""
    commands_run, codes = [], {}

    class Child:
        def __init__(self, command, cwd, env, stdout, stderr, text):
            commands_run.append((command, env))
            self.stdout = iter(["a line of output\n"])
            self.returncode = next((c for tail, c in codes.items() if tuple(command[-len(tail):]) == tail), 0)

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    monkeypatch.setattr(commands.subprocess, "Popen", Child)
    return commands_run, codes


def test_ingest_company_imports_and_orders_its_steps():
    dag = load("ingest_company")
    assert dag.max_active_runs == 4
    assert dag.task_dict["extract"].upstream_task_ids == {"download"}
    assert dag.task_dict["start_process_changes"].upstream_task_ids == {"extract"}
    assert dag.task_dict["show_failed_filings"].upstream_task_ids == {"download", "extract"}
    assert dag.task_dict["start_process_changes"].outlets == [Asset("extracted_filings")]
    assert dag.is_paused_upon_creation is False


def test_only_the_download_calls_sec_and_uses_the_one_slot_pool():
    dag = load("ingest_company")
    assert {t.task_id for t in dag.tasks if t.pool == commands.SEC_POOL} == {"download"}
    assert "airflow pools set sec_requests 1 " in (DAGS.parents[1] / "docker-compose.yaml").read_text()
    assert commands.SEC_POOL == "sec_requests"


def test_ingest_company_parameters_are_integers_with_limits():
    params = load("ingest_company").params
    assert set(params) == {"cik", "start_year", "end_year"}
    cik, start, end = (params.get_param(k).schema for k in ("cik", "start_year", "end_year"))
    assert cik["type"] == "integer" and (cik["minimum"], cik["maximum"]) == (1, 9_999_999_999)
    assert start["type"] == "integer" and (start["minimum"], start["maximum"]) == (1993, 2100)
    assert end["type"] == ["integer", "null"] and (end["minimum"], end["maximum"]) == (1993, 2100)
    assert params.get_param("end_year").value is None
    assert "Enrichment Scope" in load("ingest_company").doc_md


def test_parameters_reach_the_command_as_separate_arguments(ran):
    commands_run, _ = ran
    dag = load("ingest_company")
    dag.task_dict["download"].python_callable(params={"cik": 12927, "start_year": 2022, "end_year": 2024})
    dag.task_dict["extract"].python_callable(0, params={"cik": 12927})
    download, extract = (c for c, _ in commands_run)
    assert download[1:] == ["-m", "src.ingestion", "--cik", "12927", "--start-year", "2022", "--end-year", "2024"]
    assert extract[1:] == ["-m", "src.extraction", "--cik", "12927"]
    dag.task_dict["download"].python_callable(params={"cik": 1, "start_year": 2022, "end_year": None})
    assert "--end-year" not in commands_run[-1][0]


def test_a_download_that_failed_some_filings_goes_on_and_ends_red_but_a_stop_goes_no_further(ran):
    _, codes = ran
    dag = load("ingest_company")
    params = {"cik": 1, "start_year": 2022, "end_year": None}
    codes[("--start-year", "2022")] = 1
    assert dag.task_dict["download"].python_callable(params=params) == 1  # the task passes; extraction and the Asset follow
    codes[("--start-year", "2022")] = 2
    with pytest.raises(Exception, match="exit 2"):
        dag.task_dict["download"].python_callable(params=params)
    codes[("src.extraction", "--cik", "1")] = 1
    assert dag.task_dict["extract"].python_callable(0, params={"cik": 1}) == 1
    with pytest.raises(Exception, match="some Filings failed"):  # the run ends red when either exit was 1
        dag.task_dict["show_failed_filings"].python_callable(1, 0)
    dag.task_dict["show_failed_filings"].python_callable(0, 0)


def test_process_changes_runs_one_at_a_time_after_the_asset_in_the_order_of_adr_0002():
    dag = load("process_changes")
    assert dag.max_active_runs == 1
    assert dag.is_paused_upon_creation is False
    assert "Asset(name='extracted_filings'" in repr(dag.timetable.asset_condition)  # the one Asset, nothing else
    order = ["dbt_build_pairs", "score", "align", "annotate", "dbt_build_marts"]
    for before, after in itertools.pairwise(order):
        assert dag.task_dict[after].upstream_task_ids == {before}
    assert dag.task_dict[order[0]].upstream_task_ids == set()
    assert not any(t.pool == commands.SEC_POOL for t in dag.tasks)


def test_each_step_is_one_command_and_both_dbt_calls_are_complete_builds(ran):
    commands_run, _ = ran
    dag = load("process_changes")
    for task_id in ("dbt_build_pairs", "score", "align", "annotate", "dbt_build_marts"):
        dag.task_dict[task_id].python_callable()
    steps = [c[1:] if c[0].endswith("python") else c for c, _ in commands_run]
    dbt = ["/opt/pipeline/bin/dbt", "build", "--project-dir", "dbt", "--profiles-dir", "dbt"]  # no --select: quality checks run
    assert steps == [dbt, ["-m", "src.section_changes", "score"], ["-m", "src.section_changes", "align"],
                     ["-m", "src.section_changes", "annotate"], dbt]


def test_a_failed_step_fails_its_task(ran):
    _, codes = ran
    codes[tuple(commands.DBT_BUILD[1:])] = 1  # a quality stop: dbt exits non-zero, so score and what follows do not run
    with pytest.raises(Exception, match="exit 1"):
        load("process_changes").task_dict["dbt_build_pairs"].python_callable()


@pytest.mark.parametrize("value", [None, "", "false", "True", "TRUE", "1", "yes", "true ", " true", "on"])
def test_paying_is_off_unless_the_setting_is_exactly_true(value, ran):
    env = {} if value is None else {"ANNOTATE_PAY": value}
    assert commands.annotate_command(env) == ["/opt/pipeline/bin/python", "-m", "src.section_changes", "annotate"]


def test_the_exact_value_pays():
    assert commands.annotate_command({"ANNOTATE_PAY": "true"})[-1] == "--pay"


def test_the_llm_key_reaches_only_a_paid_annotate_and_the_model_is_read_from_the_cache_only(monkeypatch):
    monkeypatch.setenv("LLM_API_KEY", "invented")
    free, paid = commands.annotate_command({}), commands.annotate_command({"ANNOTATE_PAY": "true"})
    others = [commands.python("src.ingestion"), commands.python("src.section_changes", "score"), commands.python("src.section_changes", "align"),
              commands.DBT_BUILD, free]
    assert all("LLM_API_KEY" not in commands.child_env(command) for command in others)
    assert commands.child_env(paid)["LLM_API_KEY"] == "invented"
    assert commands.child_env(commands.python("src.section_changes", "align"))["HF_HUB_OFFLINE"] == "1"
    assert "HF_HUB_OFFLINE" not in commands.child_env(free)


def test_the_environment_is_not_printed(ran, capsys, monkeypatch):
    monkeypatch.setenv("EMAIL", "invented@example.org")
    monkeypatch.setenv("LLM_API_KEY", "invented-key")
    load("process_changes").task_dict["annotate"].python_callable()
    assert "invented" not in capsys.readouterr().out


def test_compose_has_no_celery_and_the_image_holds_no_secret():
    root = DAGS.parents[1]
    compose = (root / "docker-compose.yaml").read_text().lower()
    assert "localexecutor" in compose
    assert not any(word in compose for word in ("redis", "celery", "flower"))
    assert (root / ".dockerignore").read_text().startswith("*\n")  # only what is listed is copied into the image: no .env
