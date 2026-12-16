"""Asks Claude to explain an alert. Claude never decides whether there is a problem.

Without an API key it returns an example, clearly marked, so the app can be tried for free.
"""

import json
from typing import Literal

import anthropic
from pydantic import BaseModel, ValidationError

from app.config import settings
from app.wording import EXAMPLE

MODEL = "claude-opus-5-5"

Action = Literal[
    "check_fish", "check_sensor", "measure_again", "run_aerator", "pause_feeding", "ask_expert"
]
Category = Literal[
    "normal_night_drop",
    "oxygen_used_up",
    "ammonia_build_up",
    "algae",
    "weather",
    "sensor_fault",
    "power_or_connection",
    "other",
]


class Evidence(BaseModel):
    measurement: Literal["Oxygen", "Temperature", "pH", "Ammonia", "Turbidity", "Other"]
    observation: str


class Cause(BaseModel):
    category: Category
    name: str
    confidence: Literal["low", "medium", "high"]
    evidence: list[Evidence]


class Step(BaseModel):
    action: Action
    reason: str


class Explanation(BaseModel):
    summary: str
    causes: list[Cause]
    steps: list[Step]
    questions: list[str]


class ClaudeError(Exception):
    """The message is safe to store and log."""

    def __init__(self, reason: str, can_retry: bool):
        super().__init__(reason)
        self.can_retry = can_retry


class Answer(BaseModel):
    model: str
    explanation: Explanation
    input_tokens: int = 0
    output_tokens: int = 0


SYSTEM = """\
You explain alerts from a fish pond to the farmer who owns it. Fixed rules have already decided \
that there is a problem, and the farmer has already been told. You add what is probably going on \
and what to do next. The farmer reads this on a phone and may be worried, so use short, plain \
sentences and no jargon.

You get facts as JSON. They are all you know about this pond.

- summary: one or two sentences on what is happening.
- causes: one to three possible causes, most likely first. Back each one with evidence from the \
facts. Use "high" confidence only when the facts clearly point to one cause. Many problems look \
alike in these numbers, so "low" is often the honest answer. Consider a faulty sensor when a \
value jumps suddenly or other measurements do not fit.
- steps: one to four steps, most urgent first, chosen only from allowed_steps. Say why in the \
reason.
- questions: one or two things the farmer can look at that would tell the causes apart.

Every number you write must appear in the facts. Do not calculate new ones, and do not give \
amounts, doses, rates or target values, because a wrong one can kill fish. For the same reason, \
never suggest chemicals, medicine or other treatments. If something in not_known matters, say \
that it is not known instead of assuming it.

Explain simulated data the way you would for a real pond."""


def ask(facts: dict) -> Answer:
    if not settings.anthropic_api_key:
        return example(facts)
    client = anthropic.Anthropic(api_key=settings.anthropic_api_key, timeout=90)
    try:
        response = client.beta.messages.parse(
            model=MODEL,
            max_tokens=16000,
            system=SYSTEM,
            messages=[{"role": "user", "content": json.dumps(facts, ensure_ascii=False)}],
            output_config={"effort": "medium"},
            output_format=Explanation,
            # If a safety filter wrongly declines, the API tries another model by itself.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except ValidationError:
        raise ClaudeError("The answer did not have the expected format", False) from None
    except anthropic.AuthenticationError:
        raise ClaudeError("The API key was not accepted", False) from None
    except (anthropic.RateLimitError, anthropic.APIConnectionError) as error:
        raise ClaudeError(type(error).__name__, True) from None
    except anthropic.APIStatusError as error:
        # The API's own words, for example that the account has no credit left.
        body = error.body if isinstance(error.body, dict) else {}
        words = str((body.get("error") or {}).get("message", ""))
        words = words.replace(settings.anthropic_api_key, "***")[:150]
        raise ClaudeError(
            f"API error {error.status_code}: {words}", error.status_code >= 500
        ) from None
    if response.stop_reason != "end_turn" or response.parsed_output is None:
        raise ClaudeError(f"No usable answer ({response.stop_reason})", False)
    return Answer(
        model=response.model,
        explanation=response.parsed_output,
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens,
    )


def example(facts: dict) -> Answer:
    return Answer(
        model=EXAMPLE,
        explanation=Explanation(
            summary=f"Example text. {facts['alert']['problem']}. Claude's explanation goes here.",
            causes=[
                Cause(
                    category="other",
                    name="Example cause",
                    confidence="low",
                    evidence=[
                        Evidence(measurement="Other", observation="Claude's evidence goes here.")
                    ],
                )
            ],
            steps=[Step(action="check_fish", reason="Claude's reason goes here.")],
            questions=["Claude's question for the farmer goes here."],
        ),
    )
