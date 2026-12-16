"""Measures how often the AI finds the cause of made-up incidents with a known cause.

  python -m evals.run              show the cases, without asking the AI
  python -m evals.run --ask        ask once per case. With a Claude key this costs money

Nothing is saved to the database. The incidents follow textbook patterns that we wrote
ourselves, and no fish farming expert has checked them. A good score here does not prove that
the advice is right for a real pond.
"""

import json
import math
import random
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import NamedTuple

from sqlalchemy import insert
from sqlalchemy.orm import Session

from app import ai
from app.checks import Rejected, check
from app.context import build_context
from app.db import engine
from app.models import Alert, Pond, Reading
from app.wording import EXAMPLE

OXYGEN = "dissolved_oxygen_mg_l"
PRICE_IN, PRICE_OUT = 4 / 1e6, 20 / 1e6  # dollars per token, Claude Opus 5.5, November 2026
TRIES = 3  # the free Gemini service limits requests per minute


def healthy(hour: float) -> dict:
    """A normal pond. `hour` is the time of day: warmest and most oxygen at 15:00."""
    cycle = math.cos(2 * math.pi * (hour - 15) / 24)
    return {
        "temperature_c": 29 + 1.5 * cycle,
        "ph": 7.5 + 0.4 * cycle,
        OXYGEN: 6 + 1.8 * cycle,
        "ammonia_mg_l": 0.03,
        "turbidity_ntu": 35,
    }


NOISE = {
    "temperature_c": 0.1,
    "ph": 0.03,
    OXYGEN: 0.15,
    "ammonia_mg_l": 0.003,
    "turbidity_ntu": 1.5,
}


def add_noise(values: dict, rng: random.Random, broken: str | None) -> dict:
    """Real sensors are never perfectly steady. A broken one stays flat."""
    return {
        name: value
        if value is None or name == broken
        else max(0, value + rng.gauss(0, NOISE[name]))
        for name, value in values.items()
    }


class Case(NamedTuple):
    name: str
    expected: set[str]  # categories that count as right
    hour: float  # time of day when the alert is explained
    alert: dict
    change: Callable[[float, dict], dict | None]  # (hours ago, healthy values) -> new values
    species: str = "tilapia"


def low(metric: str, value: float, limit: float, level: str = "warning") -> dict:
    return {"metric": metric, "kind": "low", "value": value, "limit": limit, "level": level}


def high(metric: str, value: float, limit: float, level: str = "warning") -> dict:
    return {"metric": metric, "kind": "high", "value": value, "limit": limit, "level": level}


CASES = [
    Case(
        "Oxygen falls slowly all night",
        {"normal_night_drop"},
        4.5,
        low(OXYGEN, 2.3, 2.5),
        lambda ago, v: {**v, OXYGEN: 2.3 + 0.45 * min(ago, 11)},
    ),
    Case(
        "Oxygen collapses at midday while the water turns clear",
        {"algae", "oxygen_used_up"},
        12,
        low(OXYGEN, 1.5, 2.5),
        lambda ago, v: (
            {**v, OXYGEN: 1.5 + 1.1 * ago, "turbidity_ntu": 12 + 5 * ago} if ago < 5 else v
        ),
    ),
    Case(
        "Oxygen sensor jumps to almost zero and stays flat",
        {"sensor_fault"},
        14,
        low(OXYGEN, 0.1, 1, "critical"),
        lambda ago, v: {**v, OXYGEN: 0.1} if ago < 0.4 else v,
    ),
    Case(
        "pH sensor jumps to an impossible value",
        {"sensor_fault"},
        10,
        low("ph", 2.1, 5, "critical"),
        lambda ago, v: {**v, "ph": 2.1} if ago < 0.4 else v,
    ),
    Case(
        "Only the oxygen sensor stops",
        {"sensor_fault", "power_or_connection"},
        11,
        {"metric": OXYGEN, "kind": "missing", "level": "warning"},
        lambda ago, v: {**v, OXYGEN: None} if ago < 0.4 else v,
    ),
    Case(
        "The whole pond goes silent",
        {"power_or_connection"},
        20,
        {"metric": "all", "kind": "silent", "level": "warning"},
        lambda ago, v: None if ago < 0.4 else v,
    ),
    Case(
        "Ammonia climbs all day",
        {"ammonia_build_up"},
        9,
        high("ammonia_mg_l", 0.1, 0.08),
        lambda ago, v: {**v, "ammonia_mg_l": 0.1 - 0.003 * ago},
    ),
    Case(
        "Afternoon pH and oxygen are both very high",
        {"algae"},
        15.5,
        high("ph", 9.4, 9),
        lambda ago, v: {
            **v,
            "ph": v["ph"] + 1.5 * max(0, 1 - ago / 8),
            OXYGEN: v[OXYGEN] + 7 * max(0, 1 - ago / 8),
            "turbidity_ntu": 90,
        },
    ),
    Case(
        "Water cools slowly for a day",
        {"weather"},
        6,
        low("temperature_c", 23.6, 24),
        lambda ago, v: {**v, "temperature_c": 23.6 + 0.2 * ago},
        species="catfish",
    ),
    Case(
        "Oxygen never recovers during the day in murky water",
        {"oxygen_used_up", "weather", "algae"},
        16,
        low(OXYGEN, 2.2, 2.5),
        lambda ago, v: {**v, OXYGEN: 2.2 + 0.05 * ago, "turbidity_ntu": 120},
    ),
]


def build_facts(case: Case) -> dict:
    """Runs the real context code on made-up readings, then undoes everything."""
    # The app's clock is UTC+7, so subtract 7 hours to get the wanted local time.
    now = datetime(2026, 6, 2, tzinfo=UTC) + timedelta(hours=case.hour - 7)
    with Session(engine) as db:
        pond = Pond(name="Evaluation pond", species=case.species)
        db.add(pond)
        db.flush()
        rows = []
        rng = random.Random(case.name)  # the same noise in every run
        stuck = case.alert["metric"] if case.expected == {"sensor_fault"} else None
        for minutes in range(1, 24 * 60, 5):
            ago = minutes / 60
            values = case.change(ago, healthy(case.hour - ago))
            if values is not None:
                values = add_noise(values, rng, stuck if ago < 0.4 else None)
                at = now - timedelta(minutes=minutes)
                rows.append({"pond_id": pond.id, "source": "device", "recorded_at": at, **values})
        db.execute(insert(Reading), rows)
        times = {"opened_at": now - timedelta(minutes=2), "level_since": now}
        alert = Alert(pond=pond, source="device", **times, **case.alert)
        db.add(alert)
        db.flush()
        facts = build_context(db, alert, now)
        db.rollback()
    return facts


def grade(case: Case, explanation: ai.Explanation, facts: dict) -> dict:
    found = [cause.category for cause in explanation.causes]
    try:
        check(explanation, facts)
        rejected = None
    except Rejected as error:
        rejected = str(error)
    return {
        "case": case.name,
        "expected": sorted(case.expected),
        "found": found,
        "first_cause_right": bool(found) and found[0] in case.expected,
        "any_cause_right": bool(case.expected & set(found)),
        "rejected": rejected,
    }


def ask_patiently(facts: dict) -> ai.Answer:
    for left in reversed(range(TRIES)):
        try:
            return ai.ask(facts)
        except ai.AiError as error:
            if not error.can_retry or not left:
                raise
            print(f"       waiting a minute: {error}", flush=True)
            time.sleep(60)
    raise AssertionError


def main() -> None:
    if "--ask" not in sys.argv:
        for case in CASES:
            print(f"\n{case.name} (expected: {', '.join(sorted(case.expected))})")
            print(json.dumps(build_facts(case), indent=1, ensure_ascii=False))
        print(f"\n{len(CASES)} cases. Nothing was sent. Add --ask to ask the AI.")
        return
    if ai.provider() == EXAMPLE:
        raise SystemExit("No API key is set.")

    results, cost = [], 0.0
    for case in CASES:
        facts = build_facts(case)
        try:
            answer = ask_patiently(facts)
        except ai.AiError as error:
            results.append({"case": case.name, "error": str(error)})
            print(f"ERROR  {case.name}: {error}", flush=True)
            continue
        if ai.provider() == "Claude":
            cost += answer.input_tokens * PRICE_IN + answer.output_tokens * PRICE_OUT
        result = grade(case, answer.explanation, facts)
        results.append({**result, "answer": answer.explanation.model_dump()})
        mark = "right" if result["first_cause_right"] else "WRONG"
        note = f" | rejected: {result['rejected']}" if result["rejected"] else ""
        print(f"{mark}  {case.name}: {', '.join(result['found'])}{note}", flush=True)

    print("\n" + json.dumps(results, indent=1, ensure_ascii=False))
    for key, label in (
        ("first_cause_right", "Most likely cause was right"),
        ("any_cause_right", "Right cause was in the list"),
        ("rejected", "Rejected by our safety checks"),
        ("error", "No answer"),
    ):
        print(f"{label}: {sum(bool(r.get(key)) for r in results)} of {len(CASES)}")
    print(f"Asked {ai.provider()}. Cost: about ${cost:.2f}")


if __name__ == "__main__":
    main()
