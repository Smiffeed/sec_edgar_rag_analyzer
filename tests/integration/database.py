import psycopg

from src.storage.raw import apply_schema


def connect_test_database(url):
    """Connect, refuse any database not named `test`, then reset the schemas this suite uses."""
    connection = psycopg.connect(url)
    if connection.info.dbname != "test":
        name = connection.info.dbname
        connection.close()
        raise RuntimeError(f"Refusing to reset schemas in database {name!r}: it must be named 'test'")
    connection.execute("DROP SCHEMA IF EXISTS raw, staging CASCADE")
    apply_schema(connection)
    return connection
