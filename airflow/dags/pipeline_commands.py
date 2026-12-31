"""Run one pipeline command (issue #43). The two DAG files hold only the order; every step is a command of the repository.

The commands run in their own environment inside the image (`/opt/pipeline`, installed from uv.lock), not in Airflow's. Values
that come from a trigger are separate arguments, never part of a shell line. Imports only Airflow and the standard library.
"""

import os
import subprocess

from airflow.exceptions import AirflowFailException

SEC_POOL = "sec_requests"  # one slot, created by airflow-init; every task that calls SEC uses it
PIPELINE_BIN = "/opt/pipeline/bin"
WORKDIR = "/opt/airflow"  # holds src/ and dbt/

DBT_BUILD = [f"{PIPELINE_BIN}/dbt", "build", "--project-dir", "dbt", "--profiles-dir", "dbt"]  # a complete build: tests included


def python(*args: str) -> list[str]:
    return [f"{PIPELINE_BIN}/python", "-m", *args]


def pay_enabled(env=os.environ) -> bool:
    """Paying is off unless ANNOTATE_PAY is exactly `true`."""
    return env.get("ANNOTATE_PAY") == "true"


def annotate_command(env=os.environ) -> list[str]:
    return python("src.section_changes", "annotate", *(["--pay"] if pay_enabled(env) else []))


def child_env(command: list[str], env=os.environ) -> dict[str, str]:
    """The environment of a step: the LLM key only for a paid `annotate`; the embedding model only from the cache."""
    child = {k: v for k, v in env.items() if k != "LLM_API_KEY" or "--pay" in command}
    if command[-2:] == ["src.section_changes", "align"]:
        child["HF_HUB_OFFLINE"] = "1"
    return child


def run(command: list[str], ok: tuple[int, ...] = (0,)) -> int:
    """Run the command, its output in the task log. An exit code outside `ok` fails the task, with no retry."""
    print("+", " ".join(command), flush=True)  # the arguments only, never the environment
    # stdout and stderr in one stream, line by line into the task log (a child's own output does not reach it otherwise)
    with subprocess.Popen(command, cwd=WORKDIR, env=child_env(command), stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True) as child:  # a list, no shell
        for line in child.stdout:
            print(line, end="", flush=True)
    code = child.returncode
    if code not in ok:
        raise AirflowFailException(f"exit {code}: {' '.join(command)}")
    return code
