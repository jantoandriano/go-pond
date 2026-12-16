"""Checks every pond against the fixed rules and keeps one alert per incident.

Runs as its own process, so alerts keep working when Telegram or the AI is not available:

  python -m app.alerts
"""

import time
from datetime import UTC, datetime, timedelta
from typing import NamedTuple

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import wording
from app.db import engine
from app.models import METRICS, Alert, Pond, Reading
from app.outbox import queue
from app.rules import Problem, find_problems

# Why 10 minutes: see "Timing" in docs/THRESHOLDS.md.
WINDOW = timedelta(minutes=10)  # a rule uses the median of this period
RECOVERY = timedelta(minutes=10)  # how long a value must be fine before the alert closes
CHECK_EVERY_SECONDS = 30

SILENT = ("all", "silent")


class Recent(NamedTuple):
    """The last 10 minutes of a pond. Only its newest source, so kinds of data never mix."""

    source: str
    silent: bool
    complete: bool  # False just after a restart, when there is too little to judge
    medians: dict[str, float | None]


def recent_values(db: Session, pond_id: int, now: datetime) -> Recent | None:
    """None when the pond never had any data."""
    in_past = (Reading.pond_id == pond_id, Reading.recorded_at <= now)
    latest = db.execute(
        select(Reading.recorded_at, Reading.source)
        .where(*in_past)
        .order_by(Reading.recorded_at.desc(), Reading.id.desc())
        .limit(1)
    ).first()
    if latest is None:
        return None
    if latest.recorded_at <= now - WINDOW:
        return Recent(latest.source, True, False, dict.fromkeys(METRICS))
    columns = [getattr(Reading, name) for name in METRICS]
    first, *medians = db.execute(
        select(
            func.min(Reading.recorded_at),
            *(func.percentile_cont(0.5).within_group(c) for c in columns),
        ).where(*in_past, Reading.source == latest.source, Reading.recorded_at > now - WINDOW)
    ).one()
    # After a restart, wait until the readings cover at least half the period.
    complete = first <= now - WINDOW / 2
    return Recent(latest.source, False, complete, dict(zip(METRICS, medians, strict=True)))


def queue_message(db: Session, alert: Alert, text: str, buttons: bool, now: datetime) -> None:
    """Queues a message about an alert. Snoozed warnings are skipped."""
    snoozed = db.scalar(
        select(Alert.id)
        .where(
            Alert.pond_id == alert.pond_id,
            Alert.metric == alert.metric,
            Alert.snoozed_until > now,
        )
        .limit(1)
    )
    if not snoozed or alert.level == "critical":
        queue(db, text, now, buttons, alert_id=alert.id)


def notify(db: Session, alert: Alert, event: str, now: datetime) -> None:
    """Queues a message, saved together with the alert itself."""
    db.flush()  # gives a new alert its id
    queue_message(db, alert, wording.message(alert, event), event != "over", now)


def check_pond(db: Session, pond: Pond, now: datetime, can_be_silent: bool = True) -> None:
    """Opens, worsens or closes this pond's alerts. The caller commits."""
    recent = recent_values(db, pond.id, now)
    if recent is None:
        return

    still_open = select(Alert).where(Alert.pond_id == pond.id, Alert.resolved_at.is_(None))
    alerts = {(a.metric, a.kind): a for a in db.scalars(still_open)}
    problems: dict[tuple[str, str], Problem] = {}
    fine: set[tuple[str, str]] = set()  # checked, and no problem. Anything else is unknown.

    if recent.silent:
        if can_be_silent:
            problems[SILENT] = Problem("warning", None, None)
    else:
        fine.add(SILENT)
    if recent.complete:
        problems.update(find_problems(pond.species, recent.medians))
        for name, value in recent.medians.items():
            if value is not None:
                fine |= {(name, "low"), (name, "high"), (name, "missing")}
            # Worked in the last day, so it has stopped. One that never worked is not a fault.
            elif (name, "missing") in alerts or db.scalar(
                select(Reading.id)
                .where(
                    Reading.pond_id == pond.id,
                    Reading.source == recent.source,
                    Reading.recorded_at <= now,
                    Reading.recorded_at > now - timedelta(days=1),
                    getattr(Reading, name).is_not(None),
                )
                .limit(1)
            ):
                problems[name, "missing"] = Problem("warning", None, None)

    for key, alert in alerts.items():
        problem = problems.pop(key, None)
        if problem:
            alert.ok_since = None
            if (alert.level, problem.level) == ("warning", "critical"):
                alert.level, alert.value, alert.limit = problem
                alert.level_since = now
                notify(db, alert, "worse", now)
        elif key not in fine:
            alert.ok_since = None
        else:
            alert.ok_since = alert.ok_since or now
            if now - alert.ok_since >= RECOVERY:
                alert.resolved_at = now
                notify(db, alert, "over", now)
    for (metric, kind), problem in problems.items():
        alert = Alert(
            pond=pond,
            metric=metric,
            kind=kind,
            level=problem.level,
            level_since=now,
            source=recent.source,
            value=problem.value,
            limit=problem.limit,
            opened_at=now,
        )
        db.add(alert)
        notify(db, alert, "opened", now)


def check_all(now: datetime, can_be_silent: bool = True) -> None:
    with Session(engine) as db:
        pond_ids = db.scalars(select(Pond.id)).all()
    for pond_id in pond_ids:
        # One pond at a time, so a failure in one does not stop the others.
        try:
            with Session(engine) as db, db.begin():
                check_pond(db, db.get_one(Pond, pond_id), now, can_be_silent)
        except SQLAlchemyError as error:
            print(f"Could not check pond {pond_id}: {type(error).__name__}", flush=True)


def main() -> None:
    print(f"Checking alert rules every {CHECK_EVERY_SECONDS}s", flush=True)
    started = last = datetime.now(UTC)
    while True:
        now = datetime.now(UTC)
        if now - last > timedelta(minutes=2):
            started = now  # the computer was asleep, so give the ponds time to report again
        last = now
        try:
            check_all(now, can_be_silent=now - started >= WINDOW)
        except SQLAlchemyError as error:
            print(f"Database not available, retrying: {type(error).__name__}", flush=True)
        time.sleep(CHECK_EVERY_SECONDS)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
