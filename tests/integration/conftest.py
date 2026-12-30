import os

import pytest

REQUIRED = os.environ.get("REQUIRE_TEST_DATABASE") == "1"  # set in CI: a skip there is a failure

if REQUIRED:
    import psycopg  # noqa: F401  (a missing psycopg must fail the run, not skip it)


@pytest.fixture
def conn():
    """A connection to the empty, freshly migrated `test` database."""
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        message = "TEST_DATABASE_URL is not set: integration tests need a Postgres database named 'test'"
        if REQUIRED:
            pytest.fail(message)
        pytest.skip(message)
    from tests.integration.database import connect_test_database

    with connect_test_database(url) as connection:
        yield connection
