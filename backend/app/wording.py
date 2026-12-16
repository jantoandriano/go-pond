"""Plain words for alerts, shared by the dashboard and Telegram."""

from typing import TYPE_CHECKING, Literal

from app.models import Alert

if TYPE_CHECKING:
    # The alert rules use this module and must not need the AI packages.
    from app.ai import Explanation

EXAMPLE = "example"  # the model name of example text, used when there is no API key

METRIC_NAMES = {
    "dissolved_oxygen_mg_l": ("Oxygen", "mg/L"),
    "temperature_c": ("Temperature", "°C"),
    "ph": ("pH", ""),
    "ammonia_mg_l": ("Ammonia", "mg/L"),
    "turbidity_ntu": ("Turbidity", "NTU"),
}
SOURCE_NAMES = {
    "synthetic": "Simulated data",
    "replay": "Replayed data from 2021",
    "device": "Live sensor",
}


def amount(metric: str, value: float) -> str:
    return f"{value:.2f} {METRIC_NAMES[metric][1]}".strip()


def title(alert: Alert) -> str:
    if alert.kind == "silent":
        return "No data from this pond"
    name = METRIC_NAMES[alert.metric][0]
    if alert.kind == "missing":
        return f"{name} sensor sends no values"
    return f"{name} is too {alert.kind}"


def detail(alert: Alert) -> str:
    if alert.kind == "silent":
        return "Nothing received for 10 minutes."
    if alert.kind == "missing":
        return "Other readings still arrive."
    value, limit = amount(alert.metric, alert.value), amount(alert.metric, alert.limit)
    return f"{value} when detected (10-minute median). Limit: {limit}."


def message(alert: Alert, event: Literal["opened", "worse", "over"]) -> str:
    source = SOURCE_NAMES[alert.source]
    if event == "over":
        minutes = round((alert.resolved_at - alert.opened_at).total_seconds() / 60)
        return (
            f"🟢 Over: {alert.pond.name}, {title(alert)}\n"
            f"Normal for the last 10 minutes. It lasted {minutes} minutes.\n{source}"
        )
    level = "🔴 Critical" if alert.level == "critical" else "🟠 Warning"
    prefix = "Got worse. " if event == "worse" else ""
    return f"{level}: {alert.pond.name}, {title(alert)}\n{prefix}{detail(alert)}\n{source}"


STEP_NAMES = {
    "check_fish": "Check the fish",
    "check_sensor": "Check the sensor",
    "measure_again": "Measure again",
    "run_aerator": "Run an aerator",
    "check_aerator": "Check that the aerator works",
    "pause_feeding": "Pause feeding",
    "ask_expert": "Ask a fisheries expert",
}


def ai_label(model: str) -> str:
    if model == EXAMPLE:
        return "Example text, not from AI. No API key is set."
    name = "Gemini" if model.startswith("gemini") else "Claude"
    return f"AI suggestion ({name}), not from a checked source."


def explanation_message(alert: Alert, explanation: "Explanation", model: str) -> str:
    causes = [f"- {c.name} ({c.confidence} confidence)" for c in explanation.causes]
    steps = [f"{i}. {STEP_NAMES[s.action]}. {s.reason}" for i, s in enumerate(explanation.steps, 1)]
    parts = [
        f"💡 {alert.pond.name}, {title(alert)}\n{explanation.summary}",
        "Possible causes:\n" + "\n".join(causes),
        "What you can do:\n" + "\n".join(steps),
    ]
    if explanation.questions:
        parts.append("To find out more:\n" + "\n".join(f"- {q}" for q in explanation.questions))
    parts.append(f"{ai_label(model)}\n{SOURCE_NAMES[alert.source]}")
    return "\n\n".join(parts)
