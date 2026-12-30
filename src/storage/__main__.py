"""`python -m src.storage`: create the `raw` schema in the database named by DATABASE_URL."""

import os

import psycopg

from src.storage.raw import apply_schema

with psycopg.connect(os.environ["DATABASE_URL"]) as conn:
    apply_schema(conn)
