"""Collects the facts AI may use to explain an alert.

Everything here comes from the database. What we don't know is listed too, so the AI does
not have to guess. Simulated days last 10 minutes, so for them the time of day means nothing.
"""

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app import wording
from app.checks import allowed_steps
from app.config import settings
from app.devices import aerator_state
from app.models import METRICS, Alert, Reading
from app.rules import LIMITS

SOURCE_NOTES = {
    "synthetic": "Simulated. The time of day has no meaning, as a simulated day is very short.",
    "replay": "Real readings from 2021, replayed at their original time of day. Oxygen is noisy.",
    "device": "Live sensor.",
}
AERATOR_UNKNOWN = "whether an aerator is running"
NOT_KNOWN = [
    "when and how much the fish were last fed",
    "how the fish are behaving",
    AERATOR_UNKNOWN,
    "the weather",
    "the number and size of the fish",
]


def rounded(value: float | None) -> float | None:
    return None if value is None else round(value, 2)


def slots(db: Session, alert: Alert, now: datetime, size: timedelta, count: int) -> list[dict]:
    """Median of each measurement per time slot, oldest first. A slot without data is None."""
    start = now - size * count
    slot = func.date_bin(size, Reading.recorded_at, start)
    medians = [func.percentile_cont(0.5).within_group(getattr(Reading, m)) for m in METRICS]
    rows = db.execute(
        select(slot, *medians)
        .where(
            Reading.pond_id == alert.pond_id,
            Reading.source == alert.source,
            Reading.recorded_at >= start,
            Reading.recorded_at < now,
        )
        .group_by(slot)
    )
    found = {at: dict(zip(METRICS, map(rounded, values), strict=True)) for at, *values in rows}
    return [found.get(start + size * i, dict.fromkeys(METRICS)) for i in range(count)]


def build_context(db: Session, alert: Alert, now: datetime) -> dict:
    last_hour = slots(db, alert, now, timedelta(minutes=10), 6)
    last_day = slots(db, alert, now, timedelta(hours=1), 24)

    measurements = {}
    for name in METRICS:
        label, unit = wording.METRIC_NAMES[name]
        hourly = [s[name] for s in last_day if s[name] is not None]
        recent = [s[name] for s in last_hour]
        if not hourly and all(value is None for value in recent):
            measurements[label] = "not measured in this pond"
            continue
        measurements[label] = {
            "unit": unit,
            "last_hour_10_minute_medians_oldest_first": recent,
            "lowest_hourly_median_in_24_hours": min(hourly, default=None),
            "highest_hourly_median_in_24_hours": max(hourly, default=None),
        }
        if name == alert.metric and alert.source != "synthetic":
            measurements[label]["last_24_hourly_medians_oldest_first"] = [s[name] for s in last_day]

    others = select(Alert).where(Alert.pond_id == alert.pond_id, Alert.id != alert.id)
    same_before = others.where(
        Alert.metric == alert.metric,
        Alert.kind == alert.kind,
        Alert.opened_at > now - timedelta(days=7),
        Alert.opened_at < alert.opened_at,
    )
    aerator = aerator_state(db, alert.pond_id, now)
    steps, not_known = allowed_steps(alert), NOT_KNOWN
    if aerator:
        not_known = [fact for fact in NOT_KNOWN if fact != AERATOR_UNKNOWN]
        if aerator.on and "run_aerator" in steps:
            # Already done, so the useful question is whether it really works.
            steps = [s for s in steps if s != "run_aerator"] + ["check_aerator"]
    local_time = now.astimezone(ZoneInfo(settings.time_zone)).strftime("%H:%M")
    return {
        "alert": {
            "problem": wording.title(alert),
            "details": wording.detail(alert),
            "level": alert.level,
            "minutes_since_it_started": round((now - alert.opened_at).total_seconds() / 60),
        },
        "species": alert.pond.species,
        "data_source": SOURCE_NOTES[alert.source],
        "local_time": None if alert.source == "synthetic" else local_time,
        "measurements": measurements,
        "limits": [
            f"{wording.METRIC_NAMES[limit.metric][0]} {limit.kind} {limit.level}: "
            f"{wording.amount(limit.metric, limit.value)}"
            for limit in LIMITS.get(alert.pond.species, [])
        ],
        "other_open_alerts_in_this_pond": [
            wording.title(a) for a in db.scalars(others.where(Alert.resolved_at.is_(None)))
        ],
        "times_this_happened_in_the_last_7_days": len(db.scalars(same_before).all()),
        "aerator": aerator.words if aerator else None,
        "not_known": not_known,
        "allowed_steps": steps,
    }
