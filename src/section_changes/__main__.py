"""`python -m src.section_changes score`, `... align` and `... annotate [--pay]`: the Python steps between dbt models (issues #41, #42).

Needs DATABASE_URL. `score` writes `raw.change_scores`, `align` writes `raw.passages`; both read the dbt views in `staging`
(views, so they show new rows without another dbt run) and write one Section Change at a time, one commit each. They print a
short summary and exit non-zero when a Section Change failed or the connection was lost. They do not check the stop on failed
Filings: that holds only through `dbt build`. `score` never loads the embedder or any LLM code; `align` uses the real embedder
(group `embeddings`). `annotate` without `--pay` pays nothing and builds no client (it needs LLM_MODEL and the two prices, no
key); with `--pay` it calls the model through the OpenRouter client and the stored ledger (needs LLM_API_KEY too).
"""

import argparse
import os
import sys
from collections.abc import Mapping, Sequence

import psycopg

from src.section_changes.common import LOST_CONNECTION


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] = os.environ, transport=None) -> int:
    """`transport` replaces the HTTP call of the paid run (tests); the command never passes one."""
    parser = argparse.ArgumentParser(prog="python -m src.section_changes", allow_abbrev=False)  # `--pa` must not pay
    parser.add_argument("command", choices=("score", "align", "annotate"))
    parser.add_argument("--pay", action="store_true", help="annotate only: make the calls; without it nothing is paid")
    args = parser.parse_args(argv)
    if args.pay and args.command != "annotate":
        parser.error("--pay belongs to annotate")
    if "DATABASE_URL" not in env:
        print("failed: DATABASE_URL is not set")
        return 1
    if args.command == "annotate":
        from src.adapters import openrouter

        try:  # before any connection: a missing setting is told at once
            if args.pay:
                llm = openrouter.load_settings(env)
                settings, client = llm.annotation, openrouter.openrouter_client(llm, **({"transport": transport} if transport else {}))
            else:
                settings, client = openrouter.load_annotation_settings(env), None
        except (openrouter.MissingSettings, ValueError) as error:
            print(f"failed: {error}")
            return 1
    try:
        with psycopg.connect(env["DATABASE_URL"], autocommit=True) as conn:  # no transaction open between two writes
            if args.command == "score":
                from src.section_changes import score

                result = score.run(conn)
            elif args.command == "annotate":
                from src.section_changes import annotate

                try:
                    result = annotate.run(conn, settings, client)
                except annotate.Busy as error:
                    print(f"failed: {error}")
                    return 1
            else:
                from src.adapters import embedder
                from src.section_changes import align

                result = align.run(conn, embedder.embed)
    except LOST_CONNECTION as error:  # at connect time or on the first read: no Section Change was started (a paid `annotate` reports its own lost connection)
        print(f"failed: database connection: {type(error).__name__}: {' '.join(str(error).split())}")
        return 1
    except psycopg.errors.UndefinedTable as error:  # only the first read can raise it: a Section Change failure is caught per row
        print(f"failed: a table or view is missing: run `python -m src.storage` and `dbt build` first ({' '.join(str(error).split())})")
        return 1
    print(result.summary())
    return 1 if result.failed or getattr(result, "stopped", None) else 0


if __name__ == "__main__":
    sys.exit(main())
