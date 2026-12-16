"""Checks every pond against the fixed rules and keeps one alert per incident.

Runs as its own process, so alerts keep working when Telegram or Claude is not available:

  python -m app.alerts
"""

import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import wording
from app.db import engine
from app.models import METRICS, Alert, Pond, Reading, TelegramChat, TelegramMessage
from app.rules import Problem, find_problems

# Why 10 minutes: see "Timing" in docs/THRESHOLDS.md.
WINDOW = timedelta(minutes=10)  # a rule uses the median of this period
RECOVERY = timedelta(minutes=10)  # how long a value must be fine before the alert closes
CHECK_EVERY_SECONDS = 30

SILENT = ("all", "silent")


def queue_message(db: Session, alert: Alert, text: str, buttons: bool, now: datetime) -> None:
    """Queues one message per linked person. Snoozed warnings are skipped."""
    snoozed = db.scalar(
        select(Alert.id)
        .where(
            Alert.pond_id == alert.pond_id,
            Alert.metric == alert.metric,
            Alert.snoozed_until > now,
        )
        .limit(1)
    )
    if snoozed and alert.level != "critical":
        return
    for chat_id in db.scalars(select(TelegramChat.id)):
        db.add(
            TelegramMessage(
                chat_id=chat_id,
                alert_id=alert.id,
                text=text,
                buttons=buttons,
                created_at=now,
            )
        )


def notify(db: Session, alert: Alert, event: str, now: datetime) -> None:
    """Queues a message, saved together with the alert itself."""
    db.flush()  # gives a new alert its id
    queue_message(db, alert, wording.message(alert, event), event != "over", now)


def check_pond(db: Session, pond: Pond, now: datetime, can_be_silent: bool = True) -> None:
    """Opens, worsens or closes this pond's alerts. The caller commits."""
    in_past = (Reading.pond_id == pond.id, Reading.recorded_at <= now)
    latest = db.execute(
        select(Reading.recorded_at, Reading.source)
        .where(*in_past)
        .order_by(Reading.recorded_at.desc(), Reading.id.desc())
        .limit(1)
    ).first()
    if latest is None:
        return  # never had any data

    still_open = select(Alert).where(Alert.pond_id == pond.id, Alert.resolved_at.is_(None))
    alerts = {(a.metric, a.kind): a for a in db.scalars(still_open)}
    problems: dict[tuple[str, str], Problem] = {}
    fine: set[tuple[str, str]] = set()  # checked, and no problem. Anything else is unknown.

    if latest.recorded_at <= now - WINDOW:
        if can_be_silent:
            problems[SILENT] = Problem("warning", None, None)
    else:
        fine.add(SILENT)
        # Only the newest source, so real and simulated readings are never mixed.
        same_source = (*in_past, Reading.source == latest.source)
        columns = [getattr(Reading, name) for name in METRICS]
        first, *medians = db.execute(
            select(
                func.min(Reading.recorded_at),
                *(func.percentile_cont(0.5).within_group(c) for c in columns),
            ).where(*same_source, Reading.recorded_at > now - WINDOW)
        ).one()
        # After a restart, wait until the readings cover at least half the period.
        if first <= now - WINDOW / 2:
            values = dict(zip(METRICS, medians, strict=True))
            problems.update(find_problems(pond.species, values))
            for name, column in zip(METRICS, columns, strict=True):
                if values[name] is not None:
                    fine |= {(name, "low"), (name, "high"), (name, "missing")}
                # Worked in the last day, so it has stopped. One that never worked is not a fault.
                elif (name, "missing") in alerts or db.scalar(
                    select(Reading.id)
                    .where(
                        *same_source,
                        Reading.recorded_at > now - timedelta(days=1),
                        column.is_not(None),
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
            source=latest.source,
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
