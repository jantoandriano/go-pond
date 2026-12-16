import json
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import insert, update
from sqlalchemy.orm import Session

from app.context import build_context
from app.db import engine
from app.models import Alert, Device, Reading

NOW = datetime(2026, 12, 15, 21, 30, tzinfo=UTC)  # 04:30 in Jakarta
OXYGEN = "dissolved_oxygen_mg_l"

pytestmark = pytest.mark.usefixtures("clean")


def context(source="device", hours=3, readings=None, **alert):
    """One reading per minute. `readings(minutes_ago)` returns the values."""
    readings = readings or (lambda ago: {"temperature_c": 29, OXYGEN: 2})
    rows = [
        {"pond_id": 1, "source": source, "recorded_at": NOW - timedelta(minutes=ago)}
        | dict.fromkeys(("temperature_c", "ph", OXYGEN))
        | readings(ago)
        for ago in range(1, hours * 60)
    ]
    values = {"metric": OXYGEN, "kind": "low", "level": "warning", "value": 2.0, "limit": 2.5}
    opened = NOW - timedelta(minutes=5)
    with Session(engine) as db, db.begin():
        db.execute(insert(Reading), rows)
        times = {"opened_at": opened, "level_since": opened}
        row = Alert(**{"pond_id": 1, "source": source, **times, **values, **alert})
        db.add(row)
        db.flush()
        return build_context(db, row, NOW)


def test_trend_is_oldest_first_and_says_what_is_missing():
    result = context(readings=lambda ago: {OXYGEN: 6 if ago > 30 else 2, "temperature_c": 29})
    trend = result["measurements"]["Oxygen"]["last_hour_10_minute_medians_oldest_first"]
    assert trend == [6, 6, 6, 2, 2, 2]
    assert result["measurements"]["pH"] == "not measured in this pond"
    assert "the weather" in result["not_known"]
    assert result["alert"]["minutes_since_it_started"] == 5


def test_stopped_sensor_is_none_not_zero():
    result = context(
        readings=lambda ago: {OXYGEN: 6 if ago > 20 else None},
        kind="missing",
        value=None,
        limit=None,
    )
    trend = result["measurements"]["Oxygen"]["last_hour_10_minute_medians_oldest_first"]
    assert trend == [6, 6, 6, 6, None, None]


def test_local_time_is_given_for_real_readings():
    assert context()["local_time"] == "04:30"


def test_simulated_data_has_no_time_of_day_or_hourly_values():
    result = context(source="synthetic")
    assert result["local_time"] is None
    assert "last_24_hourly_medians_oldest_first" not in result["measurements"]["Oxygen"]


def test_other_sources_are_not_mixed_in():
    with Session(engine) as db, db.begin():
        db.execute(
            insert(Reading),
            [
                {
                    "pond_id": 1,
                    "source": "synthetic",
                    "recorded_at": NOW - timedelta(minutes=m),
                    OXYGEN: 99,
                }
                for m in range(1, 60)
            ],
        )
    assert "99" not in json.dumps(context())


def test_counts_earlier_alerts_and_lists_other_open_ones():
    common = {"pond_id": 1, "source": "device", "level": "warning", "level_since": NOW}
    with Session(engine) as db, db.begin():
        for days in (2, 4, 9):
            at = NOW - timedelta(days=days)
            low = {"metric": OXYGEN, "kind": "low", "value": 2, "limit": 2.5}
            db.add(Alert(**common, **low, opened_at=at, resolved_at=at + timedelta(hours=1)))
        db.add(Alert(**common, metric="ph", kind="missing", opened_at=NOW))
    result = context()
    assert result["times_this_happened_in_the_last_7_days"] == 2
    assert result["other_open_alerts_in_this_pond"] == ["pH sensor sends no values"]


def seen(minutes_ago=0):
    at = NOW - timedelta(minutes=minutes_ago)
    with Session(engine) as db, db.begin():
        db.execute(update(Device).where(Device.pond_id == 1).values(last_seen_at=at))


def test_aerator_is_unknown_when_it_is_offline():
    result = context()
    assert result["aerator"] is None
    assert "whether an aerator is running" in result["not_known"]
    assert "run_aerator" in result["allowed_steps"]


def test_aerator_that_is_off_may_be_suggested():
    seen()
    result = context()
    assert result["aerator"] == "off"
    assert "whether an aerator is running" not in result["not_known"]
    assert "run_aerator" in result["allowed_steps"]


def test_aerator_that_is_on_is_not_suggested_again():
    seen()
    result = context(level="critical")
    assert result["aerator"] == "the emergency rule is starting it now"
    assert "run_aerator" not in result["allowed_steps"]
    assert "check_aerator" in result["allowed_steps"]
