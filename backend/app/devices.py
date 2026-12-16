"""Decides what the aerators and feeders may do, and keeps the log.

A person approves every action, except when oxygen is critical: then a fixed rule starts the
aerator at once. AI has no part in this.

  python -m app.devices            run the rules and the feeding schedule
  python -m app.devices feed 2     ask for a meal in Pond 2 now, instead of at the next mealtime
"""

import sys
import time
from datetime import UTC, datetime, timedelta
from datetime import time as clock
from typing import Literal, NamedTuple
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.alerts import recent_values
from app.config import settings
from app.db import engine
from app.device_rules import (
    AERATOR_RUN,
    FULL_MEAL_FROM,
    daily_feed_grams,
    meal_grams,
    why_not_feed,
)
from app.models import Alert, Device, DeviceAction, Pond
from app.outbox import queue

CHECK_EVERY_SECONDS = 10
REQUEST_EXPIRES = timedelta(minutes=15)
NO_RESPONSE = timedelta(minutes=2)  # devices ask for work every few seconds
ASK_AGAIN = timedelta(minutes=60)  # after a refused or unanswered request
TRY_AGAIN = timedelta(minutes=10)  # after a device did not respond
EMERGENCY_RULE = "Emergency rule"
LABELS = {"by_hand": "answered with 'Already on'"}  # where the status is not plain English
MEALTIMES = (clock(8), clock(16))  # local time, one for each of the MEALS_PER_DAY
MEALTIME_LASTS = timedelta(minutes=30)  # if the app was off for longer, the meal is skipped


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
        elif action.status == "approved":
            # Checked again, because the pond may have changed since the approval.
            if reason := why_not_now(db, device, action.grams, now):
                block(db, action, reason, now)
            else:
                action.status, action.started_at = "running", now
                work["feed"] = {"action_id": action.id, "grams": action.grams}
    return work


def report_done(db: Session, action: DeviceAction, now: datetime) -> None:
    if action.device.kind == "feeder" and action.status == "running":
        finish(action, "done", now)


def oxygen_now(db: Session, pond_id: int, now: datetime) -> float | None:
    """The same 10-minute median the alerts use. None when it is not known."""
    recent = recent_values(db, pond_id, now)
    return recent.medians["dissolved_oxygen_mg_l"] if recent and recent.complete else None


def why_not_now(db: Session, device: Device, grams: int, now: datetime) -> str | None:
    """Every feeding limit, checked against the pond as it is now."""
    midnight = datetime.combine(
        now.astimezone(ZoneInfo(settings.time_zone)).date(), clock(), ZoneInfo(settings.time_zone)
    )
    started = select(DeviceAction).where(
        DeviceAction.device_id == device.id, DeviceAction.started_at.is_not(None)
    )
    # A meal that was never confirmed counts too, because the fish may have had it.
    today = db.scalars(started.where(DeviceAction.started_at >= midnight)).all()
    last = db.scalar(started.order_by(DeviceAction.started_at.desc()).limit(1))
    ammonia_alert = db.scalar(
        select(func.count()).where(
            Alert.pond_id == device.pond_id,
            Alert.metric == "ammonia_mg_l",
            Alert.kind == "high",
            Alert.resolved_at.is_(None),
        )
    )
    pond = device.pond
    return why_not_feed(
        grams=grams,
        daily_grams=daily_feed_grams(pond.fish_count, pond.average_weight_g),
        oxygen=oxygen_now(db, pond.id, now),
        ammonia_alert=ammonia_alert > 0,
        given_today=sum(a.grams for a in today),
        last_meal=last.started_at if last else None,
        now=now,
    )


def block(db: Session, action: DeviceAction, reason: str, now: datetime) -> None:
    finish(action, "blocked", now, reason)
    queue(db, f"🍽 {action.device.pond.name}: no meal. {reason}\nSimulated device", now)


def ask_for_meal(db: Session, device: Device, now: datetime) -> DeviceAction | None:
    """None when the feeder is still busy with another request."""
    if active_action(db, device):
        return None
    pond = device.pond
    oxygen = oxygen_now(db, pond.id, now)
    daily = daily_feed_grams(pond.fish_count, pond.average_weight_g)
    grams = meal_grams(daily, FULL_MEAL_FROM if oxygen is None else oxygen)
    action = DeviceAction(
        device=device, trigger="schedule", status="asked", grams=grams, created_at=now
    )
    db.add(action)
    db.flush()
    if reason := why_not_now(db, device, grams, now):
        block(db, action, reason, now)
        return action
    smaller = " This is half a meal, because oxygen is low." if oxygen < FULL_MEAL_FROM else ""
    queue(
        db,
        f"❓ {pond.name}: give {grams:,} g of feed?{smaller}\n"
        "This request ends in 15 minutes.\nSimulated device",
        now,
        buttons=True,
        action_id=action.id,
    )
    return action


def last_action(db: Session, device: Device) -> DeviceAction | None:
    return db.scalar(
        select(DeviceAction)
        .where(DeviceAction.device_id == device.id)
        .order_by(DeviceAction.id.desc())
        .limit(1)
    )


def decide(
    db: Session,
    action_id: int,
    answer: Literal["approve", "refuse", "by_hand"],
    person: str,
    now: datetime,
) -> str:
    """A linked person answers a request. Returns what to tell them."""
    action = db.scalar(select(DeviceAction).where(DeviceAction.id == action_id).with_for_update())
    if action is None:
        return "This request does not exist."
    if answer == "by_hand":
        return note_by_hand(db, action, person, now)
    if action.status != "asked":
        by = f" by {action.decided_by}" if action.decided_by else ""
        return f"Too late: this request is already {LABELS.get(action.status, action.status)}{by}."
    if now - action.created_at >= REQUEST_EXPIRES:
        finish(action, "expired", now, "Nobody answered in time.")
        return "Too late: this request has expired."
    action.decided_at, action.decided_by = now, person
    if answer == "refuse":
        finish(action, "refused", now)
        return "Refused. Nothing will be started."
    if action.device.kind == "feeder":
        if reason := why_not_now(db, action.device, action.grams, now):
            finish(action, "blocked", now, reason)
            return f"Not allowed now, so nothing was started. {reason}"
    action.status = "approved"
    return f"Approved. The {action.device.kind} starts within a few seconds."


def note_by_hand(db: Session, action: DeviceAction, person: str, now: datetime) -> str:
    """Someone switched the aerator on at the pond. Also useful after the request has ended."""
    if action.device.kind != "aerator":
        return "This is only for the aerator."
    newest = last_action(db, action.device)
    if action.id != newest.id or action.status not in ("asked", "refused", "expired"):
        return "Nothing to note: the app has already started the aerator, or you told me before."
    action.decided_at, action.decided_by = now, person
    finish(action, "by_hand", now)
    return (
        "Noted: you switched the aerator on by hand. I won't ask again for an hour. "
        "If oxygen becomes critical, the app still starts it."
    )


def by_hand_at(db: Session, device: Device, now: datetime) -> datetime | None:
    """Believed for an hour, because nobody tells us when it is switched off again."""
    action = last_action(db, device)
    if action and action.status == "by_hand" and now - action.finished_at < ASK_AGAIN:
        return action.finished_at
    return None


class AeratorState(NamedTuple):
    on: bool  # also when it is about to start
    words: str  # for the AI, so without people's names


def aerator_state(db: Session, pond_id: int, now: datetime) -> AeratorState | None:
    """What the app knows about the aerator. None when there is none, or it is offline."""
    device = db.scalar(select(Device).where(Device.pond_id == pond_id, Device.kind == "aerator"))
    if device is None or device.last_seen_at is None or now - device.last_seen_at > NO_RESPONSE:
        return None
    action = last_action(db, device)
    status = action.status if action else None
    if status == "running":
        minutes = round((now - action.started_at).total_seconds() / 60)
        who = (
            "by the emergency rule" if action.trigger == "emergency" else "after a person approved"
        )
        return AeratorState(True, f"on, started {minutes} minutes ago {who}")
    if status == "approved":
        return AeratorState(True, "starting now")
    if said_at := by_hand_at(db, device, now):
        minutes = round((now - said_at).total_seconds() / 60)
        words = f"on, a person said {minutes} minutes ago that they switched it on by hand"
        return AeratorState(True, words)
    if status == "failed" and now - action.finished_at < TRY_AGAIN:
        return AeratorState(False, "off, it did not respond when the app tried to start it")
    alert = low_oxygen_alert(db, pond_id)
    if alert and alert.level == "critical":
        return AeratorState(True, "the emergency rule is starting it now")
    if status == "asked":
        return AeratorState(False, "off, the app has asked a person to approve starting it")
    return AeratorState(False, "off")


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
        # Not stopped early when oxygen recovers: the cause may still be there, and then the
        # aerator would keep switching on and off.
        if action.ends_at <= now:
            finish(action, "done", now)
            action = None
    elif action and action.status == "approved" and now - action.decided_at >= NO_RESPONSE:
        finish(action, "failed", now, "The aerator did not respond.")
        queue(db, f"🔴 {pond}: the aerator did not respond. Go and check it now.", now)
        return
    elif action and action.status == "asked":
        if alert is None:
            finish(action, "expired", now, "Oxygen is back to normal.")
        elif alert.level == "critical":
            finish(
                action, "expired", now, "Oxygen became critical, so the emergency rule took over."
            )
            action = None
        elif now - action.created_at >= REQUEST_EXPIRES:
            finish(action, "expired", now, "Nobody answered in time.")

    if alert is None or (action and action.finished_at is None):
        return
    db.flush()
    last = last_action(db, device)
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
            "It runs for 60 minutes.\nSimulated device",
            now,
        )
        return

    answered = last and last.status in ("refused", "expired", "by_hand")
    if answered and last.alert_id == alert.id and now - last.finished_at < ASK_AGAIN:
        return
    request = DeviceAction(
        device=device, alert_id=alert.id, trigger="alert", status="asked", created_at=now
    )
    db.add(request)
    db.flush()
    queue(
        db,
        f"❓ {pond}: run the aerator for 60 minutes? Oxygen is too low.\n"
        "This request ends in 15 minutes.\nSimulated device",
        now,
        buttons=True,
        action_id=request.id,
    )


def manage_feeder(db: Session, device: Device, now: datetime) -> None:
    action = active_action(db, device)
    pond = device.pond.name
    if action and action.status == "asked" and now - action.created_at >= REQUEST_EXPIRES:
        finish(action, "expired", now, "Nobody answered in time.")
    elif action and action.status == "approved" and now - action.decided_at >= NO_RESPONSE:
        finish(action, "failed", now, "The feeder did not respond. The fish got nothing.")
        queue(db, f"🟠 {pond}: the feeder did not respond. The fish got nothing.", now)
    elif action and action.status == "running" and now - action.started_at >= NO_RESPONSE:
        finish(action, "failed", now, "The feeder did not confirm the meal.")
        queue(
            db,
            f"🟠 {pond}: the feeder did not confirm the meal. Check the feeder. "
            "The meal counts as given.",
            now,
        )
    db.flush()

    zone = ZoneInfo(settings.time_zone)
    for mealtime in MEALTIMES:
        starts = datetime.combine(now.astimezone(zone).date(), mealtime, zone)
        if starts <= now < starts + MEALTIME_LASTS:
            handled = select(func.count()).where(
                DeviceAction.device_id == device.id, DeviceAction.created_at >= starts
            )
            if not db.scalar(handled):
                ask_for_meal(db, device, now)


def manage_all(now: datetime) -> None:
    with Session(engine) as db:
        devices = db.execute(select(Device.id, Device.kind).order_by(Device.id)).all()
    for device_id, kind in devices:
        # One device at a time, so a failure in one does not stop the others.
        try:
            with Session(engine) as db, db.begin():
                manage = manage_aerator if kind == "aerator" else manage_feeder
                manage(db, db.get_one(Device, device_id), now)
        except SQLAlchemyError as error:
            print(f"Could not manage device {device_id}: {type(error).__name__}", flush=True)


def ask_now(pond_number: str) -> None:
    """For trying the feeder without waiting for a mealtime. All limits still apply."""
    with Session(engine) as db, db.begin():
        device = db.scalar(
            select(Device)
            .join(Pond)
            .where(Pond.name == f"Pond {pond_number}", Device.kind == "feeder")
        )
        if device is None:
            raise SystemExit(f"Pond {pond_number} has no feeder.")
        action = ask_for_meal(db, device, datetime.now(UTC))
        if action is None:
            print("The feeder is still busy with another request.")
        elif action.status == "blocked":
            print(f"Not allowed now. {action.reason}")
        else:
            print(f"Asked for {action.grams:,} g. Approve it in Telegram within 15 minutes.")


def main() -> None:
    if len(sys.argv) == 3 and sys.argv[1] == "feed":
        return ask_now(sys.argv[2])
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
