import csv
from pathlib import Path

from src.engine.filing_comparison import SCORED_SECTIONS
from src.storage.section_id import section_id_text

SEED = Path(__file__).parents[2] / "dbt" / "seeds" / "scored_sections.csv"


def test_seed_matches_scored_sections():
    """SQL reads the scored set from the dbt seed, so the seed and SCORED_SECTIONS must not drift."""
    with SEED.open() as f:
        seeded = {(row["form"], row["section_id"]) for row in csv.DictReader(f)}
    expected = {
        (form, section_id_text(section_id))
        for form, section_ids in SCORED_SECTIONS.items()
        for section_id in section_ids
    }
    assert seeded == expected


def test_every_section_id_has_a_score_threshold_from_0_to_1():
    with SEED.open() as f:
        thresholds = {row["section_id"]: float(row["score_threshold"]) for row in csv.DictReader(f)}
    assert len(thresholds) == 10
    assert all(0 <= value <= 1 for value in thresholds.values())
