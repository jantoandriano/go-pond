"""Checks the test set itself. It never calls Claude."""

from typing import get_args

import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.claude import Category, example
from app.db import engine
from app.models import Alert, Pond, Reading
from app.rules import find_problems
from evals.run import CASES, build_facts, grade

pytestmark = pytest.mark.usefixtures("clean")


@pytest.mark.parametrize("case", CASES, ids=lambda c: c.name)
def test_each_case_is_realistic_for_our_rules(case):
    assert case.expected <= set(get_args(Category))
    metric, kind = case.alert["metric"], case.alert["kind"]
    if kind in ("low", "high"):
        problem = find_problems(case.species, {metric: case.alert["value"]})[metric, kind]
        assert (problem.level, problem.limit) == (case.alert["level"], case.alert["limit"])


def test_facts_show_the_incident_and_nothing_is_saved():
    facts = build_facts(CASES[0])
    assert facts["local_time"] == "04:30"
    trend = facts["measurements"]["Oxygen"]["last_hour_10_minute_medians_oldest_first"]
    assert trend == sorted(trend, reverse=True)
    with Session(engine) as db:
        assert db.scalar(select(func.count()).select_from(Reading)) == 0
        assert db.scalar(select(func.count()).select_from(Alert)) == 0
        assert db.scalar(select(func.count()).where(Pond.name == "Evaluation pond")) == 0


def test_facts_do_not_give_away_the_answer():
    # Two categories are everyday words that the facts also use for other things.
    categories = set(get_args(Category)) - {"weather", "other"}
    for case in CASES:
        text = str(build_facts(case))
        assert case.name not in text
        assert not any(category in text for category in categories)


def test_grading():
    case = CASES[0]
    facts = build_facts(case)
    answer = example(facts).explanation
    assert grade(case, answer, facts)["first_cause_right"] is False
    second = answer.causes[0].model_copy(update={"category": "normal_night_drop"})
    answer.causes.append(second)
    result = grade(case, answer, facts)
    assert (result["first_cause_right"], result["any_cause_right"]) == (False, True)
    assert result["rejected"] is None
