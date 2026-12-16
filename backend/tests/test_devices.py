from datetime import UTC, datetime, timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from app import devices
from app.db import engine
from app.main import app
from app.models import Alert, Device, DeviceAction, TelegramChat, TelegramMessage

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


def test_aerator_stops_when_the_alert_is_over():
    alert_id = open_alert("critical")
    devices.manage_all(NOW)
    work()
    update(Alert, alert_id, resolved_at=NOW + minutes(20))
    devices.manage_all(NOW + minutes(20))
    assert statuses() == [("emergency", "done")]
    assert work(NOW + minutes(20))["aerator_until"] is None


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
