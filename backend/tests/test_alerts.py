from datetime import UTC, datetime, timedelta

import pytest
import replay
from sqlalchemy import insert, select
from sqlalchemy.orm import Session

from app.alerts import check_all, check_pond
from app.db import engine
from app.models import Alert, Pond, Reading, TelegramChat, TelegramMessage

NOW = datetime(2026, 12, 15, 8, 0, tzinfo=UTC)
OXYGEN = "dissolved_oxygen_mg_l"

pytestmark = pytest.mark.usefixtures("clean")


def minutes(count):
    return timedelta(minutes=count)


def save(start, stop, pond="Pond 1", source="synthetic", **values):
    """One reading per minute from `start` up to `stop`, in minutes after NOW."""
    row = {"temperature_c": 29.0, "ph": 7.5, OXYGEN: 6.0, "ammonia_mg_l": 0.03, **values}
    with Session(engine) as db, db.begin():
        pond_id = db.scalar(select(Pond.id).where(Pond.name == pond))
        db.execute(
            insert(Reading),
            [
                {"pond_id": pond_id, "recorded_at": NOW + minutes(m), "source": source, **row}
                for m in range(start, stop)
            ],
        )


def alerts():
    with Session(engine) as db:
        rows = db.scalars(select(Alert).order_by(Alert.id)).all()
        return [(a.metric, a.kind, a.level, a.resolved_at is None) for a in rows]


def check(start, stop, **options):
    for minute in range(start, stop):
        check_all(NOW + minutes(minute), **options)


def test_healthy_pond_has_no_alerts():
    save(-60, 1)
    check(0, 1)
    assert alerts() == []


def test_low_oxygen_opens_one_alert_however_often_it_is_checked():
    save(-60, 1, **{OXYGEN: 2.0})
    check(0, 1)
    check(0, 1)
    assert alerts() == [(OXYGEN, "low", "warning", True)]


def test_one_bad_reading_does_not_alert():
    save(-60, -1)
    save(-1, 1, **{OXYGEN: 0.1})
    check(0, 1)
    assert alerts() == []


def test_alert_worsens_once_and_keeps_its_worst_level():
    save(-20, 0, **{OXYGEN: 2.0})
    save(0, 20, **{OXYGEN: 0.5})
    save(20, 40, **{OXYGEN: 2.0})
    check(0, 40)
    assert alerts() == [(OXYGEN, "low", "critical", True)]


def test_alert_closes_only_after_ten_good_minutes_and_can_open_again():
    save(-20, 1, **{OXYGEN: 2.0})
    save(1, 60)
    save(60, 90, **{OXYGEN: 2.0})
    check(0, 1)
    check(1, 15)
    assert alerts() == [(OXYGEN, "low", "warning", True)]
    check(15, 30)
    assert alerts() == [(OXYGEN, "low", "warning", False)]
    check(60, 80)
    assert alerts() == [(OXYGEN, "low", "warning", False), (OXYGEN, "low", "warning", True)]


def test_sensor_that_stops_is_missing_but_one_that_never_worked_is_not():
    save(-60, -15, ph=None)
    save(-15, 20, ph=None, **{OXYGEN: None})
    check(0, 1)
    assert alerts() == [(OXYGEN, "missing", "warning", True)]


def test_missing_sensor_does_not_close_a_low_oxygen_alert():
    save(-30, 0, **{OXYGEN: 2.0})
    check(-1, 0)
    save(0, 60, **{OXYGEN: None})
    check(0, 60)
    assert alerts() == [(OXYGEN, "low", "warning", True), (OXYGEN, "missing", "warning", True)]


def test_silent_pond_alerts_after_ten_minutes_and_recovers():
    save(-60, 0)
    check(5, 6)
    assert alerts() == []
    check(10, 12)
    assert alerts() == [("all", "silent", "warning", True)]
    save(12, 40)
    check(12, 30)
    assert alerts() == [("all", "silent", "warning", False)]


def test_no_silent_alert_while_starting_up():
    save(-60, 0)
    check(20, 21, can_be_silent=False)
    assert alerts() == []


def test_new_readings_must_cover_half_the_period():
    save(-4, 1, **{OXYGEN: 0.5})
    check(0, 1)
    assert alerts() == []


def test_future_readings_and_other_sources_are_ignored():
    save(-60, 1)
    save(5, 60, **{OXYGEN: 0.5})
    save(-60, 0, source="device", **{OXYGEN: 0.5})
    check(0, 1)
    assert alerts() == []


def link_chat():
    with Session(engine) as db, db.begin():
        db.add(TelegramChat(id=1001, name="Budi"))


def messages():
    with Session(engine) as db:
        return db.scalars(select(TelegramMessage.text).order_by(TelegramMessage.id)).all()


def test_one_message_when_it_starts_worsens_and_ends():
    link_chat()
    save(-20, 0, **{OXYGEN: 2.0})
    save(0, 20, **{OXYGEN: 0.5})
    save(20, 60)
    check(0, 60)
    first, worse, over = messages()
    assert first == (
        "🟠 Warning: Pond 1, Oxygen is too low\n"
        "2.00 mg/L when detected (10-minute median). Limit: 2.50 mg/L.\nSimulated data"
    )
    assert worse.startswith("🔴 Critical: Pond 1, Oxygen is too low\nGot worse. 0.50 mg/L")
    assert over.startswith("🟢 Over: Pond 1, Oxygen is too low\nNormal for the last 10 minutes.")


def test_no_messages_when_nobody_is_linked():
    save(-20, 1, **{OXYGEN: 2.0})
    check(0, 1)
    assert len(alerts()) == 1
    assert messages() == []


def test_snooze_mutes_a_warning_but_not_a_critical_alert():
    link_chat()
    save(-20, 1, **{OXYGEN: 2.0})
    check(0, 1)
    with Session(engine) as db, db.begin():
        db.scalars(select(Alert)).one().snoozed_until = NOW + minutes(60)
    save(1, 30)
    check(1, 30)
    assert len(messages()) == 1  # the end of the warning is muted
    save(30, 60, **{OXYGEN: 0.5})
    check(30, 59)
    assert alerts()[-1] == (OXYGEN, "low", "critical", True)
    assert messages()[-1].startswith("🔴 Critical")


def test_replayed_catfish_data_opens_few_alerts_despite_the_noise():
    """Covers the hours around every low value in the ten recorded days."""
    timezone = replay.ZoneInfo("Asia/Jakarta")
    recorded = replay.load()
    first_day = datetime(2026, 12, 10, tzinfo=timezone)  # shows 21 July 2021
    periods = [(0, 2, 9), (5, 18, 24), (6, 5, 11)]  # day, from hour, to hour
    moments = [
        (first_day + timedelta(days=day, minutes=m)).astimezone(UTC)
        for day, start, stop in periods
        for m in range(start * 60, stop * 60)
    ]
    with Session(engine) as db, db.begin():
        pond = db.scalars(select(Pond).where(Pond.name == "Pond 4")).one()
        readings = [replay.make_reading(pond.id, at, recorded, timezone) for at in moments]
        times = ("recorded_at", "original_recorded_at")
        db.execute(
            insert(Reading),
            [{**r, **{t: datetime.fromisoformat(r[t]) for t in times}} for r in readings if r],
        )
        for at in moments:
            check_pond(db, pond, at, can_be_silent=False)
            db.flush()
    assert alerts() == [
        (OXYGEN, "low", "critical", False),
        (OXYGEN, "low", "warning", False),
        (OXYGEN, "low", "warning", False),
        ("temperature_c", "low", "warning", False),
    ]
