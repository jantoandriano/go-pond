import re
from pathlib import Path

import pytest

from app.rules import LIMITS, find_problems

OXYGEN, AMMONIA = "dissolved_oxygen_mg_l", "ammonia_mg_l"


@pytest.mark.parametrize(
    ("species", "metric", "value", "expected"),
    [
        ("tilapia", OXYGEN, 2.5, None),
        ("tilapia", OXYGEN, 2.49, "warning"),
        ("tilapia", OXYGEN, 0.99, "critical"),
        ("tilapia", OXYGEN, 0.0, "critical"),  # a real zero is a reading
        ("tilapia", "ph", 6.0, None),
        ("tilapia", "ph", 5.9, "warning"),
        ("tilapia", "ph", 9.1, "warning"),
        ("tilapia", "ph", 10.1, "critical"),
        ("tilapia", AMMONIA, 0.079, None),
        ("tilapia", AMMONIA, 0.08, "warning"),
        ("tilapia", AMMONIA, 0.2, "critical"),
        ("tilapia", "temperature_c", 36.1, "warning"),
        ("tilapia", "temperature_c", 16.9, "critical"),
        ("catfish", OXYGEN, 2.9, "warning"),
        ("catfish", OXYGEN, 2.0, "critical"),
        ("catfish", "temperature_c", 23.9, "warning"),
        ("catfish", AMMONIA, 5.0, None),  # no cited limit, so no alert
    ],
)
def test_limits(species, metric, value, expected):
    problems = list(find_problems(species, {metric: value}).values())
    assert [p.level for p in problems] == ([expected] if expected else [])


def test_missing_values_and_unknown_species_are_not_problems():
    assert find_problems("tilapia", {OXYGEN: None}) == {}
    assert find_problems("shrimp", {OXYGEN: 0.1}) == {}


def test_every_limit_is_documented():
    text = (Path(__file__).parents[2] / "docs" / "THRESHOLDS.md").read_text(encoding="utf-8")
    sections = dict(re.findall(r"^## (.+?)\n(.*?)(?=^## )", text, re.M | re.S))
    for species, heading in (("tilapia", "Tilapia"), ("catfish", "African catfish")):
        for limit in LIMITS[species]:
            rows = [r for r in sections[heading].splitlines() if f"| {limit.level.title()} |" in r]
            cells = " ".join(r.split("|")[3] for r in rows)
            assert re.search(rf"(?<![\d.]){limit.value:g}(?![\d.]\d)", cells), (species, limit)
