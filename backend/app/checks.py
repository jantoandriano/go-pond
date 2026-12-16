"""Rejects an explanation that breaks our safety rules. Then the alert has no explanation.

This can't tell whether Claude is right. It only stops invented numbers, treatments and steps
that don't fit the problem.
"""

import json
import re

from app.claude import Explanation
from app.models import Alert

ALWAYS_ALLOWED = ["check_fish", "check_sensor", "measure_again", "ask_expert"]

# Amounts and treatments need a checked source, and we don't have one yet.
FORBIDDEN = re.compile(
    r"%|\b("
    r"percent|ppm|ppt|kg|kilos?|kilograms?|g|grams?|ml|lit(?:er|re)s?|dos(?:e|es|age|ing)|"
    r"salt|lime|liming|chemicals?|medic\w+|antibiotics?|formalin|permanganate|copper|peroxide|"
    r"zeolite|probiotics?|fertili[sz]\w+|"
    r"(?:chang|exchang|replac)\w+ (?:some |part |half )?(?:of )?(?:the |your )?(?:pond )?water"
    r"(?! (?:colou?r|quality|temperature|level))|"
    r"water (?:change|exchange)s?|flush\w*"
    r")(?!\w)",
    re.IGNORECASE,
)
NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


class Rejected(Exception):
    """The message says which rule was broken."""


def allowed_steps(alert: Alert) -> list[str]:
    if alert.kind in ("missing", "silent"):
        return ALWAYS_ALLOWED
    if alert.metric == "dissolved_oxygen_mg_l":
        return [*ALWAYS_ALLOWED, "run_aerator", "pause_feeding"]
    return [*ALWAYS_ALLOWED, "pause_feeding"]


def in_facts(number: str, facts: set[float]) -> bool:
    """True if a fact rounds to this number, so "about 3" is fine for 2.96."""
    number = number.replace(",", ".")
    decimals = len(number.partition(".")[2])
    return any(round(fact, decimals) == float(number) for fact in facts)


def check(explanation: Explanation, facts: dict) -> None:
    causes, steps, questions = explanation.causes, explanation.steps, explanation.questions
    if not (1 <= len(causes) <= 3 and 1 <= len(steps) <= 4 and len(questions) <= 2):
        raise Rejected("wrong number of causes, steps or questions")

    for step in steps:
        if step.action not in facts["allowed_steps"]:
            raise Rejected(f"step not allowed for this alert: {step.action}")
    for cause in causes:
        for evidence in cause.evidence:
            measured = facts["measurements"].get(evidence.measurement)
            if evidence.measurement != "Other" and not isinstance(measured, dict):
                raise Rejected(f"evidence from something not measured: {evidence.measurement}")

    texts = [
        explanation.summary,
        *questions,
        *(s.reason for s in steps),
        *(c.name for c in causes),
        *(e.observation for c in causes for e in c.evidence),
    ]
    known = {float(n) for n in NUMBER.findall(json.dumps(facts))}
    for text in texts:
        if not text.strip() or len(text) > 400:
            raise Rejected("a text is empty or too long")
        if found := FORBIDDEN.search(text):
            raise Rejected(f"mentions an amount or treatment: {found[0]}")
        for number in NUMBER.findall(text):
            if not in_facts(number, known):
                raise Rejected(f"number not in the facts: {number}")
