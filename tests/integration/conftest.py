import os

import pytest

REQUIRED = os.environ.get("REQUIRE_TEST_DATABASE") == "1"  # set in CI: a skip there is a failure

if REQUIRED:
    import edgar  # noqa: F401  (a missing edgartools must fail the run, not skip the end-to-end tests)
    import psycopg  # noqa: F401  (a missing psycopg must fail the run, not skip it)


@pytest.fixture(scope="session")
def database_url():
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        message = "TEST_DATABASE_URL is not set: integration tests need a Postgres database named 'test'"
        if REQUIRED:
            pytest.fail(message)
        pytest.skip(message)
    return url


@pytest.fixture
def conn(database_url):
    """A connection to the empty, freshly migrated `test` database."""
    from tests.integration.database import connect_test_database

    with connect_test_database(database_url) as connection:
        yield connection
