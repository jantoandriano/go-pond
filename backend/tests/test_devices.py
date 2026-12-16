from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app import devices
from app.db import engine
from app.main import app
from app.models import (
    Alert,
    Device,
    DeviceAction,
    Reading,
    TelegramChat,
    TelegramMessage,
)

NOW = datetime(2026, 12, 16, 3, 0, tzinfo=UTC)
OXYGEN = "dissolved_oxygen_mg_l"

pytestmark = pytest.mark.usefixtures("clean")


def minutes(count):
    return timedelta(minutes=count)


@pytest.fixture(autouse=True)
def linked(clean):
    with Session(engine) as db, db.begin():
        db.add(TelegramChat(id=1001, name="Budi"))


def open_alert(level="warning", pond_id=2, metric=OXYGEN, kind="low"):
    with Session(engine) as db, db.begin():
        values = {"value": 2.0, "limit": 2.5, "opened_at": NOW, "level_since": NOW}
        alert = Alert(
            pond_id=pond_id, metric=metric, kind=kind, level=level, source="synthetic", **values
        )
        db.add(alert)
        db.flush()
        return alert.id


def update(model, row_id, **values):
    with Session(engine) as db, db.begin():
        for name, value in values.items():
            setattr(db.get_one(model, row_id), name, value)


def approve(at=NOW):
    update(DeviceAction, log()[-1].id, status="approved", decided_at=at, decided_by="Budi")


def work(at=NOW, pond_id=2):
    with Session(engine) as db, db.begin():
        return devices.take_work(db, pond_id, at)


def log():
    with Session(engine) as db:
        return db.scalars(select(DeviceAction).order_by(DeviceAction.id)).all()


def statuses():
    return [(a.trigger, a.status) for a in log()]


def messages():
    with Session(engine) as db:
        return db.scalars(select(TelegramMessage).order_by(TelegramMessage.id)).all()


def test_nothing_happens_without_an_oxygen_alert():
    open_alert(metric="ph")
    devices.manage_all(NOW)
    assert log() == []
    assert work() == {"aerator_until": None, "feed": None}


def test_warning_asks_once_and_the_aerator_stays_off_until_approved():
    open_alert()
    devices.manage_all(NOW)
    devices.manage_all(NOW + minutes(1))
    assert statuses() == [("alert", "asked")]
    assert work()["aerator_until"] is None
    [message] = messages()
    assert (message.buttons, message.action_id) == (True, log()[0].id)

    approve()
    assert work(NOW)["aerator_until"] == NOW + minutes(60)
    assert work(NOW + minutes(5))["aerator_until"] == NOW + minutes(60)  # not extended
    assert work(NOW + minutes(60))["aerator_until"] is None


def test_critical_starts_at_once_and_says_so():
    open_alert("critical")
    devices.manage_all(NOW)
    assert statuses() == [("emergency", "approved")]
    assert log()[0].decided_by == "Emergency rule"
    assert work()["aerator_until"] is not None
    devices.manage_all(NOW + minutes(1))
    assert [m.buttons for m in messages()] == [False]
    assert "without asking" in messages()[0].text


def test_waiting_request_becomes_an_emergency_when_oxygen_gets_critical():
    alert_id = open_alert()
    devices.manage_all(NOW)
    update(Alert, alert_id, level="critical")
    devices.manage_all(NOW + minutes(1))
    assert statuses() == [("alert", "expired"), ("emergency", "approved")]


def test_unanswered_request_expires_and_is_asked_again_after_an_hour():
    open_alert()
    for minute in range(0, 76):
        devices.manage_all(NOW + minutes(minute))
    assert statuses() == [("alert", "expired"), ("alert", "asked")]
    assert log()[0].reason == "Nobody answered in time."
    assert log()[1].created_at == NOW + minutes(75)


def test_aerator_finishes_its_hour_when_oxygen_recovers_sooner():
    alert_id = open_alert("critical")
    devices.manage_all(NOW)
    work()
    update(Alert, alert_id, resolved_at=NOW + minutes(20))
    devices.manage_all(NOW + minutes(20))
    assert work(NOW + minutes(59))["aerator_until"] == NOW + minutes(60)
    devices.manage_all(NOW + minutes(60))
    assert statuses() == [("emergency", "done")]
    assert work(NOW + minutes(60))["aerator_until"] is None


def test_emergency_continues_when_an_hour_was_not_enough():
    open_alert("critical")
    devices.manage_all(NOW)
    work()
    devices.manage_all(NOW + minutes(60))
    assert statuses() == [("emergency", "done"), ("emergency", "approved")]


def test_aerator_that_does_not_respond_is_reported_and_tried_again_later():
    open_alert("critical")
    for minute in range(0, 13):
        devices.manage_all(NOW + minutes(minute))
    assert statuses() == [("emergency", "failed"), ("emergency", "approved")]
    assert log()[1].created_at == NOW + minutes(12)
    assert "did not respond. Go and check it now." in messages()[1].text


def test_pond_without_devices_is_left_alone():
    with Session(engine) as db:
        with_devices = set(db.scalars(select(Device.pond_id)))
    other = next(p["id"] for p in TestClient(app).get("/ponds").json() if p["name"] == "Pond 4")
    assert other not in with_devices
    open_alert("critical", pond_id=other)
    devices.manage_all(NOW)
    assert log() == []


def test_work_needs_the_device_key(client):
    assert client.post("/ponds/2/device-work").json() == {"aerator_until": None, "feed": None}
    assert client.post("/ponds/999/device-work").status_code == 404
    wrong = client.post("/ponds/2/device-work", headers={"X-Device-Key": "wrong"})
    assert wrong.status_code == 401


MORNING = datetime(2026, 12, 16, 1, 0, tzinfo=UTC)  # 08:00 in Jakarta
HOUR = timedelta(hours=1)


def readings(until=MORNING, oxygen=6.0, pond_id=2):
    rows = [
        {
            "pond_id": pond_id,
            "source": "synthetic",
            "recorded_at": until - minutes(m),
            OXYGEN: oxygen,
        }
        for m in range(0, 15)
    ]
    with Session(engine) as db, db.begin():
        db.execute(insert(Reading), rows)


def feeder_log(pond_id=2):
    with Session(engine) as db:
        rows = db.scalars(
            select(DeviceAction)
            .join(Device)
            .where(Device.pond_id == pond_id, Device.kind == "feeder")
            .order_by(DeviceAction.id)
        ).all()
        return [(a.status, a.grams) for a in rows]


def answer(approved, at):
    with Session(engine) as db, db.begin():
        action_id = db.scalars(
            select(DeviceAction.id)
            .join(Device)
            .where(Device.pond_id == 2, Device.kind == "feeder")
            .order_by(DeviceAction.id.desc())
        ).first()
        return devices.decide(db, action_id, "approve" if approved else "refuse", "Budi", at)


def eat(at):
    """Asks, approves, hands out and confirms one meal."""
    devices.manage_all(at)
    answer(True, at)
    action_id = work(at)["feed"]["action_id"]
    with Session(engine) as db, db.begin():
        devices.report_done(db, db.get_one(DeviceAction, action_id), at)


def test_meal_is_asked_for_once_per_mealtime():
    readings()
    devices.manage_all(MORNING - minutes(1))
    assert feeder_log() == []
    for minute in range(0, 30, 5):
        devices.manage_all(MORNING + minutes(minute))
    assert feeder_log() == [("expired", 1500)]
    devices.manage_all(MORNING + minutes(31))
    assert len(feeder_log()) == 1


def test_meal_is_given_once_even_if_the_device_asks_again():
    readings()
    devices.manage_all(MORNING)
    assert work(MORNING)["feed"] is None  # not approved yet
    answer(True, MORNING)
    assert work(MORNING)["feed"]["grams"] == 1500
    assert work(MORNING)["feed"] is None
    assert feeder_log() == [("running", 1500)]


def test_low_oxygen_halves_or_blocks_the_meal():
    readings(oxygen=4.0)
    readings(oxygen=2.9, pond_id=1)
    devices.manage_all(MORNING)
    assert feeder_log() == [("asked", 750)]
    assert feeder_log(pond_id=1) == [("blocked", 750)]
    texts = [m.text for m in messages()]
    assert any("Pond 2: give 750 g of feed? This is half a meal" in t for t in texts)
    assert any("Pond 1: no meal. Oxygen is 2.90 mg/L." in t for t in texts)


def test_no_meal_when_oxygen_is_unknown_or_ammonia_is_high():
    devices.manage_all(MORNING)  # no readings at all
    assert feeder_log()[0][0] == "blocked"
    readings(pond_id=1)
    open_alert(pond_id=1, metric="ammonia_mg_l", kind="high")
    with Session(engine) as db, db.begin():
        feeder = db.scalar(select(Device).where(Device.pond_id == 1, Device.kind == "feeder"))
        assert devices.ask_for_meal(db, feeder, MORNING).reason == "Ammonia is too high."


def test_approval_does_not_override_the_limits():
    readings()
    devices.manage_all(MORNING)
    readings(until=MORNING + minutes(10), oxygen=1.0)
    reply = answer(True, MORNING + minutes(10))
    assert reply.startswith("Not allowed now, so nothing was started. Oxygen is 1.00 mg/L.")
    assert feeder_log() == [("blocked", 1500)]


def test_limits_are_checked_again_after_the_approval():
    readings()
    devices.manage_all(MORNING)
    answer(True, MORNING)
    readings(until=MORNING + minutes(10), oxygen=1.0)
    assert work(MORNING + minutes(10))["feed"] is None
    assert feeder_log() == [("blocked", 1500)]


def test_two_meals_a_day_and_never_a_third():
    readings()
    eat(MORNING)
    readings(until=MORNING + 8 * HOUR)
    eat(MORNING + 8 * HOUR)
    assert feeder_log() == [("done", 1500), ("done", 1500)]

    evening = MORNING + 13 * HOUR
    readings(until=evening)
    with Session(engine) as db, db.begin():
        feeder = db.scalar(select(Device).where(Device.pond_id == 2, Device.kind == "feeder"))
        assert "in one day" in devices.ask_for_meal(db, feeder, evening).reason

    next_day = MORNING + 24 * HOUR
    readings(until=next_day)
    devices.manage_all(next_day)
    assert feeder_log()[-1] == ("asked", 1500)


def test_unconfirmed_meal_counts_as_given():
    readings()
    devices.manage_all(MORNING)
    answer(True, MORNING)
    work(MORNING)
    devices.manage_all(MORNING + minutes(2))
    assert feeder_log() == [("failed", 1500)]
    assert "counts as given" in messages()[-1].text
    later = MORNING + HOUR
    readings(until=later)
    with Session(engine) as db, db.begin():
        feeder = db.scalar(select(Device).where(Device.pond_id == 2, Device.kind == "feeder"))
        assert "less than 4 hours ago" in devices.ask_for_meal(db, feeder, later).reason


def test_confirming_twice_or_something_unknown_is_harmless(client):
    readings()
    eat(MORNING)
    done = [a.id for a in log() if a.status == "done"]
    assert client.post(f"/device-actions/{done[0]}/done").json() == {"status": "done"}
    assert client.post("/device-actions/999999/done").status_code == 404


def test_dashboard_gets_the_device_status_and_the_log(client):
    open_alert("critical")
    devices.manage_all(NOW)
    client.post("/ponds/2/device-work")
    aerator = next(
        d for d in client.get("/devices").json() if (d["pond_id"], d["kind"]) == (2, "aerator")
    )
    assert aerator["active"]["status"] == "running"
    assert aerator["last_seen_at"] is not None
    [entry] = client.get("/device-actions").json()
    assert (entry["pond_name"], entry["device"], entry["decided_by"]) == (
        "Pond 2",
        "aerator",
        "Emergency rule",
    )


def decide(answer, at=NOW, person="Budi"):
    with Session(engine) as db, db.begin():
        return devices.decide(db, log()[-1].id, answer, person, at)


def state(at=NOW):
    with Session(engine) as db:
        return devices.aerator_state(db, 2, at)


def test_switched_on_by_hand_is_noted_and_not_asked_again_for_an_hour():
    open_alert()
    devices.manage_all(NOW)
    assert decide("by_hand").startswith("Noted: you switched the aerator on by hand.")
    assert work()["aerator_until"] is None  # the app itself starts nothing
    devices.manage_all(NOW + minutes(59))
    assert statuses() == [("alert", "by_hand")]
    assert log()[0].decided_by == "Budi"
    devices.manage_all(NOW + minutes(60))
    assert statuses() == [("alert", "by_hand"), ("alert", "asked")]


def test_by_hand_can_still_be_noted_after_the_request_has_ended():
    open_alert()
    devices.manage_all(NOW)
    devices.manage_all(NOW + minutes(15))
    assert statuses() == [("alert", "expired")]
    assert decide("by_hand", NOW + minutes(20)).startswith("Noted")
    assert decide("by_hand", NOW + minutes(21)).startswith("Nothing to note")


def test_emergency_still_starts_the_aerator_when_someone_said_it_is_on():
    alert_id = open_alert()
    devices.manage_all(NOW)
    decide("by_hand")
    update(Alert, alert_id, level="critical")
    devices.manage_all(NOW + minutes(1))
    assert statuses() == [("alert", "by_hand"), ("emergency", "approved")]


def test_aerator_state_follows_what_really_happened():
    assert state() is None  # never seen, so nothing is known
    work()
    assert state() == (False, "off")
    alert_id = open_alert()
    devices.manage_all(NOW)
    assert state() == (False, "off, the app has asked a person to approve starting it")
    decide("by_hand")
    work(NOW + minutes(5))
    assert state(NOW + minutes(5)) == (
        True,
        "on, a person said 5 minutes ago that they switched it on by hand",
    )
    update(Alert, alert_id, level="critical")
    devices.manage_all(NOW + minutes(6))
    assert state(NOW + minutes(6)) == (True, "starting now")
    work(NOW + minutes(6))
    work(NOW + minutes(18))
    assert state(NOW + minutes(18)) == (True, "on, started 12 minutes ago by the emergency rule")
    assert state(NOW + minutes(30)) is None  # offline


def test_aerator_state_never_contains_a_name():
    open_alert()
    work()
    devices.manage_all(NOW)
    decide("approve", person="Budi Santoso")
    work()
    assert state() == (True, "on, started 0 minutes ago after a person approved")


def test_critical_alert_counts_as_starting_before_the_rule_has_run():
    work()
    open_alert("critical")
    assert state() == (True, "the emergency rule is starting it now")


def test_dashboard_shows_that_it_was_switched_on_by_hand(client):
    open_alert()
    devices.manage_all(datetime.now(UTC))
    decide("by_hand", datetime.now(UTC))
    by_hand = {(d["pond_id"], d["kind"]): d["by_hand_at"] for d in client.get("/devices").json()}
    assert by_hand.pop((2, "aerator")) is not None
    assert set(by_hand.values()) == {None}
