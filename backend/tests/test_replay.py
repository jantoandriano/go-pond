from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

import replay

from app.schemas import ReadingIn

JAKARTA = ZoneInfo("Asia/Jakarta")
RECORDED = replay.load()


def at(day, hour=0, minute=0):
    return datetime(2026, 12, day, hour, minute, tzinfo=JAKARTA).astimezone(UTC)


def make(moment, recorded=RECORDED):
    return replay.make_reading(4, moment, recorded, JAKARTA)


def test_every_minute_of_a_full_loop_is_valid_for_the_api():
    readings = [make(at(1) + timedelta(minutes=m)) for m in range(10 * 24 * 60)]
    sent = [ReadingIn(**r) for r in readings if r]
    assert len(sent) == len(RECORDED)  # every recorded minute is used exactly once
    assert {r.source for r in sent} == {"replay"}
    assert all(r.ph is None and r.ammonia_mg_l is None for r in sent)


def test_clock_time_is_kept_and_the_original_time_is_stored():
    reading = make(at(15, hour=14, minute=3))
    original = datetime.fromisoformat(reading["original_recorded_at"])
    assert (original.hour, original.minute) == (14, 3)
    assert original.year == 2021
    assert datetime.fromisoformat(reading["recorded_at"]) == at(15, hour=14, minute=3)
    assert reading["temperature_c"] == RECORDED[original]["temperature_c"]


def test_days_follow_each_other_and_repeat_after_ten():
    days = [
        datetime.fromisoformat(make(at(day, hour=12))["original_recorded_at"]).day
        for day in range(1, 22)
    ]
    assert days[:10] == days[10:20]
    assert sorted(days[:10]) == list(range(21, 31))
    assert all(b - a in (1, -9) for a, b in zip(days, days[1:], strict=False))


def test_missing_stays_missing():
    moment = at(15, hour=14)
    original = datetime.fromisoformat(make(moment)["original_recorded_at"])
    values = {"temperature_c": None, "dissolved_oxygen_mg_l": 0.0, "turbidity_ntu": 30.0}
    changed = make(moment, {**RECORDED, original: values})
    assert changed["temperature_c"] is None
    assert changed["dissolved_oxygen_mg_l"] == 0

    without = {k: v for k, v in RECORDED.items() if k != original}
    assert make(moment, without) is None


def test_blank_in_the_file_is_none_not_zero():
    blanks = [v for v in RECORDED.values() if v["dissolved_oxygen_mg_l"] is None]
    assert len(blanks) == 4


def test_restart_continues_after_the_last_saved_reading():
    now = datetime(2026, 12, 15, 7, 30, 20, tzinfo=UTC)
    week_ago = datetime(2026, 12, 8, 7, 30, tzinfo=UTC)
    assert replay.first_minute(now, None) == week_ago
    saved = {"recorded_at": "2026-12-15T07:10:00Z"}
    assert replay.first_minute(now, saved) == datetime(2026, 12, 15, 7, 11, tzinfo=UTC)
    old = {"recorded_at": "2026-11-01T00:00:00Z"}
    assert replay.first_minute(now, old) == week_ago
