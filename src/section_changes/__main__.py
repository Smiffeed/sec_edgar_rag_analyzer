"""`python -m src.section_changes score` and `... align`: the two Python steps between dbt models (issue #41).

Needs DATABASE_URL. `score` writes `raw.change_scores`, `align` writes `raw.passages`; both read the dbt views in `staging`
(views, so they show new rows without another dbt run) and write one Section Change at a time, one commit each. They print a
short summary and exit non-zero when a Section Change failed or the connection was lost. They do not check the stop on failed
Filings: that holds only through `dbt build`. `score` never loads the embedder; `align` uses the real one (group `embeddings`).
"""

import argparse
import os
import sys
from collections.abc import Mapping, Sequence

import psycopg

from src.section_changes.common import LOST_CONNECTION


def main(argv: Sequence[str] | None = None, env: Mapping[str, str] = os.environ) -> int:
    parser = argparse.ArgumentParser(prog="python -m src.section_changes")
    parser.add_argument("command", choices=("score", "align"))
    args = parser.parse_args(argv)
    if "DATABASE_URL" not in env:
        print("failed: DATABASE_URL is not set")
        return 1
    try:
        with psycopg.connect(env["DATABASE_URL"], autocommit=True) as conn:  # no transaction open between two writes
            if args.command == "score":
                from src.section_changes import score

                result = score.run(conn)
            else:
                from src.adapters import embedder
                from src.section_changes import align

                result = align.run(conn, embedder.embed)
    except LOST_CONNECTION as error:  # at connect time or on the first read: no Section Change was started
        print(f"failed: database connection: {type(error).__name__}: {' '.join(str(error).split())}")
        return 1
    except psycopg.errors.UndefinedTable as error:  # only the first read can raise it: a Section Change failure is caught per row
        print(f"failed: a table or view is missing: run `python -m src.storage` and `dbt build` first ({' '.join(str(error).split())})")
        return 1
    print(result.summary())
    return 1 if result.failed else 0


if __name__ == "__main__":
    sys.exit(main())
