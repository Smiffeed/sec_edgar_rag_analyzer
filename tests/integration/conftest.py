import os

import pytest


@pytest.fixture
def conn():
    """A connection to the empty, freshly migrated `test` database; the schemas are reset first."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL is not set: integration tests need a Postgres database named 'test'")
    import psycopg

    from src.storage.raw import apply_schema

    with psycopg.connect(url) as connection:
        if connection.info.dbname != "test":
            pytest.fail(f"Refusing to reset schemas in database {connection.info.dbname!r}: it must be named 'test'")
        connection.execute("DROP SCHEMA IF EXISTS raw, staging CASCADE")
        apply_schema(connection)
        yield connection
