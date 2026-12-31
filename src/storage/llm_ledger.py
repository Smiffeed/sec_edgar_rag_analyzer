"""The stored Ledger (the port in src/engine/alert_annotation.py): paid LLM results and their cost in `raw.llm_results`,
and which of them is the latest of each Section Change in `raw.llm_current`.

Every call runs in its own transaction and commits before it returns, so money already spent is never lost to a
later rollback. A connection that already has a transaction open is refused for the same reason, and because a
read transaction left open would block dbt.
"""

import math
from dataclasses import asdict

import psycopg
from psycopg.types.json import Jsonb

from src.engine.alert_annotation import CacheKey, ChangeAlert, Rejection
from src.storage.section_id import section_id_text


def _key_values(key: CacheKey) -> tuple:
    return key.accession_number, section_id_text(key.section_id), key.prompt_hash, key.model_id, key.input_truncated


class PostgresLedger:
    def __init__(self, conn: psycopg.Connection):
        self._conn = conn
        self.recorded = 0  # results this object has stored: what a run knows it paid for when its connection is lost

    def _run(self, query: str, params: tuple = ()):
        if self._conn.info.transaction_status != psycopg.pq.TransactionStatus.IDLE:
            raise RuntimeError("The ledger needs a connection with no transaction open: commit or roll back first")
        with self._conn.transaction():  # begins and commits, also for a read
            return self._conn.execute(query, params).fetchall()

    def spent_usd(self) -> float:
        return float(self._run("SELECT coalesce(sum(cost_usd), 0) FROM raw.llm_results")[0][0])

    def lookup(self, key: CacheKey) -> ChangeAlert | Rejection | None:
        rows = self._run(
            "SELECT result FROM raw.llm_results "
            "WHERE (accession_number, section_id, prompt_hash, model_id, input_truncated) = (%s, %s, %s, %s, %s)",
            _key_values(key),
        )
        if not rows:
            return None
        data = rows[0][0]
        kind = ChangeAlert if data.pop("type") == "alert" else Rejection
        if kind is ChangeAlert:
            data["categories"] = tuple(data["categories"])
        return kind(**data | {"section_id": tuple(data["section_id"])})

    def record(self, key: CacheKey, result: ChangeAlert | Rejection, cost_usd: float) -> None:
        if not isinstance(cost_usd, int | float) or not math.isfinite(cost_usd) or cost_usd < 0:
            raise ValueError(f"cost must be a finite amount of 0 or more, got {cost_usd!r}")
        data = asdict(result) | {"type": "alert" if isinstance(result, ChangeAlert) else "rejection"}
        # On conflict keep the first result and add this cost: both processes paid.
        self._run(
            "INSERT INTO raw.llm_results "
            "(accession_number, section_id, prompt_hash, model_id, input_truncated, result, cost_usd) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (accession_number, section_id, prompt_hash, model_id, input_truncated) "
            "DO UPDATE SET cost_usd = raw.llm_results.cost_usd + EXCLUDED.cost_usd RETURNING 1",
            (*_key_values(key), Jsonb(data), cost_usd),
        )
        self.recorded += 1

    def mark_current(self, key: CacheKey, input_hash: str) -> None:
        """Say that the result under `key` is the latest of its Section Change, made for the Change Score with this `input_hash`."""
        self._run(
            "INSERT INTO raw.llm_current (accession_number, section_id, prompt_hash, model_id, input_truncated, input_hash) "
            "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT (accession_number, section_id) DO UPDATE SET "
            "prompt_hash = EXCLUDED.prompt_hash, model_id = EXCLUDED.model_id, input_truncated = EXCLUDED.input_truncated, "
            "input_hash = EXCLUDED.input_hash RETURNING 1",
            (*_key_values(key), input_hash),
        )
