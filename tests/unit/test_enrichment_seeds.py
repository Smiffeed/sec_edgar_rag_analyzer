"""The two committed lists dbt reads as seeds (issue #42): the Enrichment Scope and the categories."""

import csv
from pathlib import Path

from src.engine.alert_annotation import CATEGORIES

SEEDS = Path(__file__).parents[2] / "dbt" / "seeds"


def rows(name):
    with (SEEDS / f"{name}.csv").open() as f:
        return list(csv.DictReader(f))


def test_the_alert_categories_seed_matches_the_categories_the_engine_accepts():
    """SQL reads the closed list from the seed `alert_categories`, so the seed and CATEGORIES must not drift."""
    assert [row["category"] for row in rows("alert_categories")] == list(CATEGORIES)


def test_the_enrichment_scope_is_the_ten_development_companies_with_their_start_years():
    scope = {int(row["cik"]): (row["company"], int(row["start_year"])) for row in rows("enrichment_scope")}
    assert len(scope) == len(rows("enrichment_scope")) == 10  # one row per CIK
    assert scope == {
        12927: ("Boeing", 2022), 21344: ("Coca-Cola", 2022), 34088: ("Exxon Mobil", 2022), 78003: ("Pfizer", 2022),
        104169: ("Walmart", 2022), 320187: ("Nike", 2022), 789019: ("Microsoft", 2022), 1000228: ("Henry Schein", 2022),
        51143: ("IBM", 2011), 91440: ("Snap-on", 2001),
    }
