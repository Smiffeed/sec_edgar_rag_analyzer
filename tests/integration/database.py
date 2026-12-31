import os
import subprocess
import sys
from pathlib import Path

import psycopg

from src.storage.raw import apply_schema


def connect_test_database(url):
    """Connect, refuse any database not named `test`, then reset the schemas this suite uses."""
    connection = psycopg.connect(url)
    if connection.info.dbname != "test":
        name = connection.info.dbname
        connection.close()
        raise RuntimeError(f"Refusing to reset schemas in database {name!r}: it must be named 'test'")
    connection.execute("DROP SCHEMA IF EXISTS raw, staging, marts CASCADE")
    apply_schema(connection)
    return connection


def run_dbt(connection, command, *dbt_args):
    """Run `dbt <command> [dbt_args]` against the database `connection` points at, whatever SEC_DB_* holds; the finished process."""
    info = connection.info
    env = {
        **os.environ,
        "SEC_DB_HOST": info.host, "SEC_DB_PORT": str(info.port), "SEC_DB_USER": info.user,
        "SEC_DB_PASSWORD": info.password or "", "SEC_DB_NAME": info.dbname,
    }
    dbt_dir = Path(__file__).parents[2] / "dbt"
    return subprocess.run(
        [Path(sys.executable).parent / "dbt", "--no-use-colors", command, "--project-dir", dbt_dir, "--profiles-dir", dbt_dir, *dbt_args],
        env=env, capture_output=True, text=True, check=False,
    )


def run_dbt_build(connection, *dbt_args):
    """Run `dbt build [dbt_args]` and require it to succeed. Returns its output."""
    result = run_dbt(connection, "build", *dbt_args)
    assert result.returncode == 0, result.stdout[-3000:] + result.stderr[-1000:]
    return result.stdout
