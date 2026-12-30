"""What the score and align steps share (issue #41): the input hash, the loop that reports instead of stopping, the summary."""

import hashlib
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field

import psycopg

LOST_CONNECTION = (psycopg.OperationalError, psycopg.InterfaceError)


def input_hash(text: str, predecessor_text: str) -> str:
    """SHA-256 over the Section text and the Predecessor's, each after its length, so no two pairs of texts give one byte string.

    dbt/models/staging/stg_alert_gate.sql computes the same hash in SQL (8-byte big-endian length in bytes, then the UTF-8 bytes,
    for each text) to ignore a stale Change Score: the two must stay equal.
    """
    digest = hashlib.sha256()
    for part in (text, predecessor_text):
        data = part.encode()
        digest.update(len(data).to_bytes(8, "big") + data)
    return digest.hexdigest()


def section_tuple(section_id: str) -> tuple[str, ...]:
    """"10-K/1A" -> ("10-K", "1A"): the form the `raw` writers take."""
    return tuple(section_id.split("/"))


def section_texts(conn: psycopg.Connection, accession: str, predecessor: str, section_id: str) -> tuple[str, str]:
    rows = dict(conn.execute(
        "SELECT accession_number, text FROM raw.sections WHERE section_id = %s AND accession_number IN (%s, %s)",
        (section_id, accession, predecessor),
    ).fetchall())
    return rows[accession], rows[predecessor]


class StopRun(Exception):
    """Raised by a step when no later Section Change can work either (the embedder cannot be loaded): the run ends there."""


@dataclass
class Result:
    verb: str  # "scored" or "aligned"
    found: int = 0
    skipped: int = 0  # already up to date
    done: list[str] = field(default_factory=list)  # one line per Section Change written
    failed: list[tuple[str, str]] = field(default_factory=list)  # ("<accession> <section id>", reason)

    def summary(self) -> str:
        lines = [f"found {self.found}, {self.verb} {len(self.done)}, skipped {self.skipped}, failed {len(self.failed)}"]
        lines += [f"  {line}" for line in self.done]
        return "\n".join(lines + [f"  failed {name}: {reason}" for name, reason in self.failed])


def run_each(verb: str, section_changes: Iterable[tuple], work: Callable[[tuple], str | None]) -> Result:
    """`work(row)` returns a line for what it wrote, or None when the Section Change was up to date; row[:2] is (accession, section id).

    A Section Change that fails is reported with its reason and the next one goes on. A lost connection cannot be gone around:
    it is reported and the run ends there, so the caller can still print the summary. So does `StopRun`.
    """
    result = Result(verb)
    section_changes = list(section_changes)
    result.found = len(section_changes)  # the number listed, also when the run ends early
    for row in section_changes:
        name = f"{row[0]} {row[1]}"
        try:
            line = work(row)
        except LOST_CONNECTION as error:
            result.failed.append((name, f"database connection lost: {type(error).__name__}: {error}"[:300]))
            break
        except StopRun as error:
            result.failed.append((name, str(error)))
            break
        except Exception as error:  # noqa: BLE001  one Section Change must not stop the others, whatever the text work raises
            result.failed.append((name, f"{type(error).__name__}: {error}"[:300]))
            continue
        if line is None:
            result.skipped += 1
        else:
            result.done.append(line)
    return result


def require_autocommit(conn: psycopg.Connection) -> None:
    """No transaction may stay open between two writes (and none while embedding): the writers commit by themselves."""
    if not conn.autocommit:
        raise ValueError("The connection must use autocommit: the steps hold no transaction open")
