# Postgres and dbt foundation

Built in issue #23 under `docs/adr/0002-postgres-dbt-storage.md`. Only the base: the `sec` database, the `raw` tables, one staging model.

- **Start**: `docker compose up -d sec-db` (`pgvector/pgvector:pg16`, own volume `sec-db-volume`, bound to `127.0.0.1:${SEC_DB_PORT:-5433}`). Airflow's `postgres` service and volume are untouched. Credentials: `SEC_DB_*` in `.env.example`.
- **Create `raw`**: `DATABASE_URL=postgresql://sec:sec@localhost:5433/sec uv run python -m src.storage` (runs `src/storage/schema.sql`, rerunnable). `src/storage/raw.py` is the only writer: upserts on the natural keys; `replace_passages` swaps a Section Change's whole passage set in one transaction.
- **dbt**: `uv run --group dbt dbt build --project-dir dbt --profiles-dir dbt` (connection from `SEC_DB_*`). Writes only the schema `staging` (profile schema, no `+schema` prefix). One model, `stg_filings`, with not-null and unique on the accession number.
- **Tests**: `docker compose exec sec-db createdb -U sec test`, then `TEST_DATABASE_URL=postgresql://sec:sec@localhost:5433/test uv run pytest tests`. Without `TEST_DATABASE_URL` the integration tests skip; that is what happens in `build-and-test`, where psycopg is installed. They refuse any database not named `test` because they drop `raw` and `staging`. CI job `integration` sets `REQUIRE_TEST_DATABASE=1`, so there a missing variable or a missing psycopg fails instead of skipping, then runs `dbt build`.
- **Section id**: stored as text joined with `/` (`10-K/1A`, `10-Q/II/1A`) by `src/storage/section_id.py`. A 10-K405 Section is stored as `10-K/...` so Change Scores join back; `raw.filings.form` keeps the form as filed.
- **Dependencies**: `psycopg` is a normal dependency; `dbt-postgres` is in the `dbt` group and pytest + psycopg in the `integration` group (CI syncs just those two). dbt resolves next to Airflow in one `uv.lock` without a declared conflict (it only downgrades protobuf, pathspec and more-itertools).
- No foreign keys between `raw` tables: parallel Airflow workers write them in any order; dbt tests will check the relationships.
