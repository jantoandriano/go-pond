"""Asks Claude or Gemini to explain an alert. AI never decides whether there is a problem.

Both get the same instructions and facts, and must answer in the same format. Without an API key
the app returns an example, clearly marked.
"""

import json
from typing import Literal

import anthropic
import httpx2
from google import genai
from google.genai import errors, types
from pydantic import BaseModel, ValidationError

from app.config import settings
from app.wording import EXAMPLE

CLAUDE_MODEL = "claude-opus-5-5"
# Free of charge in December 2026. The second is used when the first is overloaded.
GEMINI_MODELS = ("gemini-4-hydrogen", "gemini-3.8-flash")
TIMEOUT_SECONDS = 120  # the free Gemini service has taken over a minute
MAX_TOKENS = 16000

Action = Literal[
    "check_fish",
    "check_sensor",
    "measure_again",
    "run_aerator",
    "check_aerator",
    "pause_feeding",
    "ask_expert",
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


class AiError(Exception):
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
facts. Evidence is something in the facts that points to this cause. Something that is not \
known, or looks normal, is only evidence if you can say why it points there. Leave out a cause \
if you have no real evidence for it; one good cause is better than three weak ones. Use "high" \
confidence only when the facts clearly point to one cause. Many problems look alike in these \
numbers, so "low" is often the honest answer. Consider a faulty sensor when a value jumps \
suddenly or other measurements do not fit.
- steps: one to four steps, most urgent first, chosen only from allowed_steps. Only give steps \
that help with this alert. Say why in one short sentence.
- questions: one or two things the farmer can look at that would tell the causes apart.

Every number you write must appear in the facts. Do not calculate new ones, and do not give \
amounts, doses, rates or target values, because a wrong one can kill fish. For the same reason, \
never suggest chemicals, medicine or other treatments. Never assume something in not_known. If \
it matters, ask about it in questions. If the aerator is already on or starting, do not tell the \
farmer to start it. If oxygen stays low while it has been on for some time, say so.

Explain simulated data the way you would for a real pond."""


def mask(words: object, key: str) -> str:
    """The service's own words, for example that there is no credit left, without the key."""
    return str(words or "").replace(key, "***")[:150]


def provider() -> str:
    """Which service is used: the one whose key is set. Claude goes first if both are."""
    if settings.anthropic_api_key:
        return "Claude"
    return "Gemini" if settings.gemini_api_key else EXAMPLE


def ask(facts: dict) -> Answer:
    ask_provider = {"Claude": ask_claude, "Gemini": ask_gemini, EXAMPLE: example}[provider()]
    return ask_provider(facts)


def ask_claude(facts: dict) -> Answer:
    key = settings.anthropic_api_key
    client = anthropic.Anthropic(api_key=key, timeout=TIMEOUT_SECONDS)
    try:
        response = client.beta.messages.parse(
            model=CLAUDE_MODEL,
            max_tokens=MAX_TOKENS,
            system=SYSTEM,
            messages=[{"role": "user", "content": json.dumps(facts, ensure_ascii=False)}],
            output_config={"effort": "medium"},
            output_format=Explanation,
            # If a safety filter wrongly declines, the API tries another model by itself.
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except ValidationError:
        raise AiError("The answer did not have the expected format", False) from None
    except (anthropic.RateLimitError, anthropic.APIConnectionError) as error:
        raise AiError(type(error).__name__, True) from None
    except anthropic.APIStatusError as error:
        body = error.body if isinstance(error.body, dict) else {}
        words = mask((body.get("error") or {}).get("message"), key)
        raise AiError(f"Error {error.status_code}: {words}", error.status_code >= 500) from None
    if response.stop_reason != "end_turn" or response.parsed_output is None:
        raise AiError(f"No usable answer ({response.stop_reason})", False)
    return Answer(
        model=response.model,
        explanation=response.parsed_output,
        input_tokens=response.usage.input_tokens,
        output_tokens=response.usage.output_tokens,
    )


def ask_gemini(facts: dict) -> Answer:
    for model in GEMINI_MODELS[:-1]:
        try:
            return ask_gemini_model(facts, model)
        except AiError as error:
            if not error.can_retry:
                raise
            print(f"{model} is not available: {error}", flush=True)
    return ask_gemini_model(facts, GEMINI_MODELS[-1])


def ask_gemini_model(facts: dict, model: str) -> Answer:
    key = settings.gemini_api_key
    options = types.HttpOptions(timeout=TIMEOUT_SECONDS * 1000)
    config = types.GenerateContentConfig(
        system_instruction=SYSTEM,
        response_mime_type="application/json",
        response_json_schema=Explanation.model_json_schema(),
        max_output_tokens=MAX_TOKENS,
    )
    # Keep the client in a variable: it closes the connection when Python cleans it up.
    client = genai.Client(api_key=key, http_options=options)
    try:
        response = client.models.generate_content(
            model=model, contents=json.dumps(facts, ensure_ascii=False), config=config
        )
    except errors.APIError as error:
        can_retry = error.code == 429 or error.code >= 500
        raise AiError(f"Error {error.code}: {mask(error.message, key)}", can_retry) from None
    except (OSError, httpx2.HTTPError) as error:
        raise AiError(type(error).__name__, True) from None

    finish = response.candidates[0].finish_reason if response.candidates else None
    if finish != types.FinishReason.STOP:
        raise AiError(f"No usable answer ({finish.value if finish else 'blocked'})", False)
    try:
        explanation = Explanation.model_validate_json(response.text or "")
    except ValidationError:
        raise AiError("The answer did not have the expected format", False) from None
    usage = response.usage_metadata
    return Answer(
        model=response.model_version or model,
        explanation=explanation,
        input_tokens=usage.prompt_token_count or 0,
        output_tokens=(usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0),
    )


def example(facts: dict) -> Answer:
    return Answer(
        model=EXAMPLE,
        explanation=Explanation(
            summary=f"Example text. {facts['alert']['problem']}. The explanation goes here.",
            causes=[
                Cause(
                    category="other",
                    name="Example cause",
                    confidence="low",
                    evidence=[Evidence(measurement="Other", observation="The evidence goes here.")],
                )
            ],
            steps=[Step(action="check_fish", reason="The reason goes here.")],
            questions=["A question for the farmer goes here."],
        ),
    )
