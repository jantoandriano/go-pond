"""Adds an AI explanation to open alerts. Alerts never wait for this process.

python -m app.explain
"""

import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app import ai, wording
from app.alerts import queue_message
from app.checks import Rejected, check
from app.context import build_context
from app.db import engine
from app.models import Alert, AlertExplanation

CHECK_EVERY_SECONDS = 10
# Waiting time before each new try. Free AI services can be overloaded for a while, and an
# explanation is still useful as long as the problem lasts.
RETRY_AFTER = [timedelta(minutes=m) for m in (1, 3, 10, 30)]
TOO_OLD = timedelta(hours=1)  # after a long stop, do not pay to explain old news
MAX_PER_DAY = 50  # keeps a fault from running up a bill


def next_alert(db: Session, now: datetime) -> Alert | None:
    """An open alert that has no explanation yet at its current level."""
    done = AlertExplanation
    return db.scalar(
        select(Alert)
        .outerjoin(done, (done.alert_id == Alert.id) & (done.level == Alert.level))
        .where(
            Alert.resolved_at.is_(None),
            or_(
                done.id.is_(None) & (Alert.level_since > now - TOO_OLD),
                *(
                    (done.status == "retry")
                    & (done.attempts == tries)
                    & (done.updated_at <= now - wait)
                    for tries, wait in enumerate(RETRY_AFTER, 1)
                ),
            ),
        )
        .order_by(Alert.level != "critical", Alert.id)
        .limit(1)
    )


def explain_next(now: datetime) -> bool:
    """Handles one alert. Returns False when there is nothing to do."""
    with Session(engine) as db:
        used = db.scalar(
            select(func.coalesce(func.sum(AlertExplanation.attempts), 0)).where(
                AlertExplanation.updated_at > now - timedelta(days=1)
            )
        )
        alert = next_alert(db, now)
        if alert is None or used >= MAX_PER_DAY:
            return False
        alert_id, level = alert.id, alert.level
        facts = build_context(db, alert, now)

    # The database is free while the AI is thinking.
    status, reason, answer = "ok", None, None
    try:
        answer = ai.ask(facts)
        check(answer.explanation, facts)
    except Rejected as error:
        status, reason = "rejected", str(error)
    except ai.AiError as error:
        status, reason = ("retry" if error.can_retry else "failed"), str(error)
    except Exception as error:
        # A bug here must not stop the service, or no later alert would be explained.
        status, reason = "failed", f"Unexpected error: {type(error).__name__}"
        answer = None

    with Session(engine) as db, db.begin():
        alert = db.get_one(Alert, alert_id)
        row = db.scalar(
            select(AlertExplanation).where(
                AlertExplanation.alert_id == alert_id, AlertExplanation.level == level
            )
        )
        if row is None:
            row = AlertExplanation(
                alert_id=alert_id, level=level, attempts=0, input_tokens=0, output_tokens=0
            )
            db.add(row)
        row.attempts += 1
        if status == "retry" and row.attempts > len(RETRY_AFTER):
            status = "failed"
        row.status, row.reason, row.updated_at = status, reason and reason[:200], now
        if answer:
            row.model = answer.model
            row.content = answer.explanation.model_dump()
            row.input_tokens += answer.input_tokens
            row.output_tokens += answer.output_tokens
        # The alert may have ended or got worse in the meantime. Then this is old news.
        if status == "ok" and alert.resolved_at is None and alert.level == level:
            text = wording.explanation_message(alert, answer.explanation, answer.model)
            queue_message(db, alert, text, False, now)
    print(f"Alert {alert_id} ({level}): {status}{f', {reason}' if reason else ''}", flush=True)
    return True


def main() -> None:
    name = ai.provider()
    mode = "example text (no API key)" if name == wording.EXAMPLE else name
    print(f"Explaining alerts with {mode}", flush=True)
    while True:
        try:
            while explain_next(datetime.now(UTC)):
                pass
        except SQLAlchemyError as error:
            print(f"Database not available, retrying: {type(error).__name__}", flush=True)
        time.sleep(CHECK_EVERY_SECONDS)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
