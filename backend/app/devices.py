"""Decides what the aerators and feeders may do, and keeps the log.

A person approves every action, except when oxygen is critical: then a fixed rule starts the
aerator at once. AI has no part in this. Runs as its own process:

  python -m app.devices
"""

import time
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.db import engine
from app.device_rules import AERATOR_RUN
from app.models import Alert, Device, DeviceAction
from app.outbox import queue

CHECK_EVERY_SECONDS = 10
REQUEST_EXPIRES = timedelta(minutes=15)
NO_RESPONSE = timedelta(minutes=2)  # devices ask for work every few seconds
ASK_AGAIN = timedelta(minutes=60)  # after a refused or unanswered request
TRY_AGAIN = timedelta(minutes=10)  # after a device did not respond
EMERGENCY_RULE = "Emergency rule"


def active_action(db: Session, device: Device) -> DeviceAction | None:
    """Locked, so a person, a device and the rules can't change it at the same time."""
    return db.scalar(
        select(DeviceAction)
        .where(DeviceAction.device_id == device.id, DeviceAction.finished_at.is_(None))
        .with_for_update()
    )


def finish(action: DeviceAction, status: str, now: datetime, reason: str | None = None) -> None:
    action.status, action.reason, action.finished_at = status, reason, now


def take_work(db: Session, pond_id: int, now: datetime) -> dict:
    """What this pond's devices should do now. Called by the devices themselves.

    The aerator gets an end time, so asking again is harmless and it stops without us. A meal is
    handed out only once, so a lost answer can mean a missed meal but never a double one.
    """
    work = {"aerator_until": None, "feed": None}
    for device in db.scalars(select(Device).where(Device.pond_id == pond_id)):
        device.last_seen_at = now
        action = active_action(db, device)
        if action is None:
            continue
        if device.kind == "aerator":
            if action.status == "approved":
                action.status, action.started_at = "running", now
                action.ends_at = now + AERATOR_RUN
            if action.status == "running" and action.ends_at > now:
                work["aerator_until"] = action.ends_at
    return work


def decide(db: Session, action_id: int, approved: bool, person: str, now: datetime) -> str:
    """A linked person answers a request. Returns what to tell them."""
    action = db.scalar(select(DeviceAction).where(DeviceAction.id == action_id).with_for_update())
    if action is None:
        return "This request does not exist."
    if action.status != "asked":
        by = f" by {action.decided_by}" if action.decided_by else ""
        return f"Too late: this request is already {action.status}{by}."
    if now - action.created_at >= REQUEST_EXPIRES:
        finish(action, "expired", now, "Nobody answered in time.")
        return "Too late: this request has expired."
    action.decided_at, action.decided_by = now, person
    if not approved:
        finish(action, "refused", now)
        return "Refused. Nothing will be started."
    action.status = "approved"
    return f"Approved. The {action.device.kind} starts within a few seconds."


def low_oxygen_alert(db: Session, pond_id: int) -> Alert | None:
    return db.scalar(
        select(Alert).where(
            Alert.pond_id == pond_id,
            Alert.metric == "dissolved_oxygen_mg_l",
            Alert.kind == "low",
            Alert.resolved_at.is_(None),
        )
    )


def manage_aerator(db: Session, device: Device, now: datetime) -> None:
    alert = low_oxygen_alert(db, device.pond_id)
    action = active_action(db, device)
    pond = device.pond.name

    if action and action.status == "running":
        if alert is None or action.ends_at <= now:
            finish(action, "done", now, "Oxygen is back to normal." if alert is None else None)
            action = None
    elif action and action.status == "approved" and now - action.decided_at >= NO_RESPONSE:
        finish(action, "failed", now, "The aerator did not respond.")
        queue(db, f"🔴 {pond}: the aerator did not respond. Go and check it now.", now)
        return
    elif action and action.status == "asked":
        if alert is None:
            finish(action, "expired", now, "Oxygen is back to normal.")
        elif alert.level == "critical":
            finish(action, "expired", now, "Oxygen became critical, so nobody was asked.")
            action = None
        elif now - action.created_at >= REQUEST_EXPIRES:
            finish(action, "expired", now, "Nobody answered in time.")

    if alert is None or (action and action.finished_at is None):
        return
    db.flush()
    last = db.scalar(
        select(DeviceAction)
        .where(DeviceAction.device_id == device.id)
        .order_by(DeviceAction.id.desc())
        .limit(1)
    )
    if last and last.status == "failed" and now - last.finished_at < TRY_AGAIN:
        return

    if alert.level == "critical":
        db.add(
            DeviceAction(
                device=device,
                alert_id=alert.id,
                trigger="emergency",
                status="approved",
                created_at=now,
                decided_at=now,
                decided_by=EMERGENCY_RULE,
            )
        )
        queue(
            db,
            f"🔴 {pond}: starting the aerator without asking, because oxygen is critical. "
            "It runs for up to 60 minutes.\nSimulated device",
            now,
        )
        return

    unanswered = last and last.status in ("refused", "expired") and last.alert_id == alert.id
    if unanswered and now - last.finished_at < ASK_AGAIN:
        return
    request = DeviceAction(
        device=device, alert_id=alert.id, trigger="alert", status="asked", created_at=now
    )
    db.add(request)
    db.flush()
    queue(
        db,
        f"❓ {pond}: run the aerator for up to 60 minutes? Oxygen is too low.\n"
        "This request ends in 15 minutes.\nSimulated device",
        now,
        buttons=True,
        action_id=request.id,
    )


def manage_all(now: datetime) -> None:
    with Session(engine) as db:
        devices = db.execute(select(Device.id, Device.kind).order_by(Device.id)).all()
    for device_id, kind in devices:
        # One device at a time, so a failure in one does not stop the others.
        try:
            with Session(engine) as db, db.begin():
                if kind == "aerator":
                    manage_aerator(db, db.get_one(Device, device_id), now)
        except SQLAlchemyError as error:
            print(f"Could not manage device {device_id}: {type(error).__name__}", flush=True)


def main() -> None:
    print(f"Managing devices every {CHECK_EVERY_SECONDS}s", flush=True)
    while True:
        try:
            manage_all(datetime.now(UTC))
        except SQLAlchemyError as error:
            print(f"Database not available, retrying: {type(error).__name__}", flush=True)
        time.sleep(CHECK_EVERY_SECONDS)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
