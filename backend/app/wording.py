"""Plain words for alerts, shared by the dashboard and Telegram."""

from app.models import Alert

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
    return f"{value} (10-minute median). Limit: {limit}."
