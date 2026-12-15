"""Alert limits. Each one is cited in docs/THRESHOLDS.md. Never add a limit without a source.

Claude never decides whether there is a problem. Only these rules do.
"""

from typing import Literal, NamedTuple

Kind = Literal["low", "high"]
Level = Literal["warning", "critical"]


class Limit(NamedTuple):
    metric: str
    kind: Kind
    level: Level
    value: float
    inclusive: bool = False  # True when reaching the limit is already a problem


class Problem(NamedTuple):
    level: Level
    value: float
    limit: float


# Critical comes before warning, so the first limit that is broken is the worst one.
LIMITS: dict[str, list[Limit]] = {
    "tilapia": [
        Limit("dissolved_oxygen_mg_l", "low", "critical", 1),
        Limit("dissolved_oxygen_mg_l", "low", "warning", 2.5),
        Limit("ph", "low", "critical", 5),
        Limit("ph", "low", "warning", 6),
        Limit("ph", "high", "critical", 10),
        Limit("ph", "high", "warning", 9),
        Limit("ammonia_mg_l", "high", "critical", 0.2, inclusive=True),
        Limit("ammonia_mg_l", "high", "warning", 0.08, inclusive=True),
        Limit("temperature_c", "low", "critical", 17),
        Limit("temperature_c", "low", "warning", 20),
        Limit("temperature_c", "high", "warning", 36),
    ],
    "catfish": [
        Limit("dissolved_oxygen_mg_l", "low", "critical", 2, inclusive=True),
        Limit("dissolved_oxygen_mg_l", "low", "warning", 3),
        Limit("temperature_c", "low", "warning", 24),
    ],
}


def broken(limit: Limit, value: float) -> bool:
    if limit.inclusive and value == limit.value:
        return True
    return value < limit.value if limit.kind == "low" else value > limit.value


def find_problems(species: str, values: dict[str, float | None]) -> dict[tuple[str, Kind], Problem]:
    """The worst broken limit for each measurement. A missing value is never a problem here."""
    problems: dict[tuple[str, Kind], Problem] = {}
    for limit in LIMITS.get(species, []):
        value = values.get(limit.metric)
        if value is not None and broken(limit, value):
            problems.setdefault(
                (limit.metric, limit.kind), Problem(limit.level, value, limit.value)
            )
    return problems
