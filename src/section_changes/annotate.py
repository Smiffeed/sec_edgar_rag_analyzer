"""`annotate`: send the Section Changes that pass the alert gate to the LLM, through the budget guard and the ledger (issue #42).

Reads `staging.stg_alert_gate` where `passes_alert_gate` (dbt decides, ADR 0002: inside the Enrichment Scope, score and changed
words at their limits) and the passages of each from `raw.passages`, then calls `annotate_alerts`. Without a client nothing is paid:
it reports how many calls it would make and what they are estimated to cost, with the same `estimate_calls` the budget guard uses.
With one, a Postgres advisory lock allows one paid run at a time, and every Section Change that has a result afterwards (paid now or
before, also when the run stops early) is written to `raw.llm_current` for the Change Score it was made for. dbt cannot know which
prompt is the current one, so Python writes it down.
"""

from dataclasses import dataclass, field

import psycopg

from src.adapters.openrouter import OpenRouterError
from src.engine.alert_annotation import (
    AnnotationSettings,
    BudgetExceeded,
    ChangeAlert,
    LlmClient,
    SectionChangeInput,
    annotate_alerts,
    estimate_calls,
    estimate_tokens,
    plan_calls,
)
from src.engine.passage_alignment import Passage
from src.section_changes import align
from src.section_changes.common import (
    LOST_CONNECTION,
    require_autocommit,
    section_tuple,
)
from src.storage.llm_ledger import PostgresLedger

LOCK_KEY = 2300042  # the advisory lock of a paid run (src/storage/schema.sql uses 2300001)


class Busy(Exception):
    """Another paid run holds the lock."""


@dataclass
class Report:
    passing: int = 0  # Section Changes that pass the alert gate
    failed: list[tuple[str, str]] = field(default_factory=list)  # ("<accession> <section id>", reason): cannot be annotated
    cached: int = 0  # already have a result for their current prompt
    calls: int = 0  # calls the uncached ones need
    estimate: float = 0.0
    cut: int = 0  # prompts cut at the input cap
    largest_tokens: int = 0
    spent: float = 0.0  # everything in raw.llm_results before this run
    cap: float = 0.0
    pay: bool = False
    paid_calls: int = 0
    paid_usd: float = 0.0
    alerts: int = 0  # results now, of the Section Changes above
    rejections: int = 0
    stopped: str | None = None  # why a paid run ended early
    lost: bool = False  # the database was lost during the paid run: the numbers below are not known

    def summary(self) -> str:
        lines = [
            f"Section Changes that pass the alert gate: {self.passing}",
            f"already have a result: {self.cached}",
            f"{'calls to make' if self.pay else 'calls it would make'}: {self.calls} (cut at the input cap: {self.cut}, largest prompt: {self.largest_tokens} tokens)",
            f"estimated cost: ${self.estimate:.4f}",
            f"spent so far: ${self.spent:.4f}",
            f"spending cap: ${self.cap:.2f}",
        ]
        if self.lost:
            lines += [f"stopped: {self.stopped}", f"calls may have been made; {self.paid_calls} recorded as paid by this run; a rerun pays only for what is not recorded"]
        elif self.pay:
            lines += [
                f"paid this run: {self.paid_calls} calls, ${self.paid_usd:.4f}",
                f"results now: {self.alerts} alerts, {self.rejections} rejections",
            ]
            if self.stopped:
                lines.append(f"stopped: {self.stopped}")
        else:
            lines.append("no call made: add --pay to pay for the calls above")
        return "\n".join(lines + [f"  failed {name}: {reason}" for name, reason in self.failed])


def read_inputs(conn: psycopg.Connection):
    """(Section Changes to annotate, the input_hash of the Change Score of each, the ones that cannot be annotated)."""
    version = align.code_version()
    rows = conn.execute(
        "SELECT accession_number, section_id, input_hash FROM staging.stg_alert_gate WHERE passes_alert_gate "
        "ORDER BY accession_number, section_id"
    ).fetchall()
    inputs, hashes, failed = [], {}, []
    for accession, section_id, digest in rows:
        stored = conn.execute(  # only the passages made for the current Change Score, as the gate counts them
            "SELECT kind, current_text, predecessor_text, word_count, code_version FROM raw.passages "
            "WHERE accession_number = %s AND section_id = %s AND input_hash = %s ORDER BY position",
            (accession, section_id, digest),
        ).fetchall()
        if not stored or any(row[4] != version for row in stored):
            failed.append((f"{accession} {section_id}", "the passages are missing or were made by another code version: align it again"))
            continue
        change = SectionChangeInput(accession, section_tuple(section_id), tuple(Passage(*row[:4]) for row in stored))
        inputs.append(change)
        hashes[(accession, change.section_id)] = digest
    return inputs, hashes, failed


def _stopped(error: Exception) -> str:
    # Only these carry text that cannot hold the key or the prompt (the client strips both); any other error is named by its type.
    if isinstance(error, OpenRouterError | BudgetExceeded):
        return str(error)
    return f"{type(error).__name__} (its text is left out: it could hold the prompt)"


def run(conn: psycopg.Connection, settings: AnnotationSettings, client: LlmClient | None = None) -> Report:
    """Report the calls; with a `client`, make them. Raises Busy when another paid run holds the lock."""
    require_autocommit(conn)  # the ledger refuses an open transaction
    if client is not None and not conn.execute("SELECT pg_try_advisory_lock(%s)", (LOCK_KEY,)).fetchone()[0]:
        raise Busy("another annotate run holds the lock: wait for it to finish")
    try:
        return _run(conn, settings, client)
    finally:
        if client is not None:
            try:
                conn.execute("SELECT pg_advisory_unlock(%s)", (LOCK_KEY,))
            except psycopg.Error:
                pass  # a lost connection already freed it


def _run(conn: psycopg.Connection, settings: AnnotationSettings, client: LlmClient | None) -> Report:
    ledger = PostgresLedger(conn)
    inputs, hashes, failed = read_inputs(conn)
    plans = plan_calls(inputs, settings)
    before = {plan.key for plan in plans if ledger.lookup(plan.key) is not None}
    calls, estimate = estimate_calls(plans, ledger, settings)
    report = Report(
        passing=len(inputs) + len(failed), failed=failed, cached=len(before), calls=calls, estimate=estimate,
        cut=sum(plan.truncated for plan in plans), largest_tokens=max((estimate_tokens(plan.prompt) for plan in plans), default=0),
        spent=ledger.spent_usd(), cap=settings.budget_cap_usd, pay=client is not None,
    )
    if client is None:
        return report
    try:
        annotate_alerts(inputs, client, ledger, settings)
    except LOST_CONNECTION as error:  # nothing can be read or marked now: say what is known
        report.stopped = f"database connection lost ({type(error).__name__})"
        report.lost, report.paid_calls = True, ledger.recorded
        return report
    except Exception as error:  # noqa: BLE001  whatever the client raises: what was paid stays recorded, then the run ends here
        report.stopped = _stopped(error)
    # shortcut: a Ctrl-C skips this; the next run finds the paid results in the ledger and writes them down then.
    for plan in plans:
        if (result := ledger.lookup(plan.key)) is not None:
            ledger.mark_current(plan.key, hashes[(plan.change.accession_number, plan.change.section_id)])
            report.alerts += isinstance(result, ChangeAlert)
            report.rejections += not isinstance(result, ChangeAlert)
            report.paid_calls += plan.key not in before
    report.paid_usd = ledger.spent_usd() - report.spent
    return report
