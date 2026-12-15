from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import insert

from app.db import engine
from app.models import Reading


def slot_start(minutes_ago):
    """The start of the 5-minute slot that many minutes ago."""
    at = datetime.now(UTC) - timedelta(minutes=minutes_ago)
    return at.replace(minute=at.minute - at.minute % 5, second=0, microsecond=0)


def save(*readings):
    rows = [{"pond_id": 1, "source": "synthetic", **r} for r in readings]
    with engine.begin() as conn:
        conn.execute(insert(Reading), rows)


def history(client, hours=24):
    res = client.get(f"/ponds/1/history?hours={hours}")
    assert res.status_code == 200
    return res.json()


def test_slot_has_average_min_and_max(client):
    at = slot_start(30)
    save(
        {"recorded_at": at, "temperature_c": 28},
        {"recorded_at": at + timedelta(minutes=1), "temperature_c": 29},
        {"recorded_at": at + timedelta(minutes=4, seconds=59), "temperature_c": 33},
    )
    (series,) = history(client)["series"]
    (point,) = series["points"]
    assert datetime.fromisoformat(point["at"]) == at
    assert point["temperature_c"] == {"avg": 30, "min": 28, "max": 33}


def test_missing_values_are_null_and_do_not_change_the_average(client):
    at = slot_start(30)
    save(
        {"recorded_at": at, "ph": 0.0, "dissolved_oxygen_mg_l": 6},
        {"recorded_at": at + timedelta(minutes=1), "ph": 8, "dissolved_oxygen_mg_l": None},
    )
    (point,) = history(client)["series"][0]["points"]
    assert point["dissolved_oxygen_mg_l"]["avg"] == 6
    assert point["ph"] == {"avg": 4, "min": 0, "max": 8}  # a real zero counts
    assert point["ammonia_mg_l"] is None


def test_gap_is_returned_as_empty_slots(client):
    save(
        {"recorded_at": slot_start(60), "temperature_c": 28},
        {"recorded_at": slot_start(45), "temperature_c": 29},
    )
    points = history(client)["series"][0]["points"]
    temperatures = [p["temperature_c"] for p in points]
    assert [t and t["avg"] for t in temperatures] == [28, None, None, 29]


def test_sources_are_never_averaged_together(client):
    at = slot_start(30)
    save(
        {"recorded_at": at, "temperature_c": 20},
        {"recorded_at": at, "temperature_c": 30, "source": "replay"},
    )
    series = history(client)["series"]
    assert {s["source"]: s["points"][0]["temperature_c"]["avg"] for s in series} == {
        "replay": 30,
        "synthetic": 20,
    }


def test_full_simulated_day_is_covered(client):
    """/readings stops at 5000 rows, which is only 7 of these 24 hours."""
    now = datetime.now(UTC)
    count = 24 * 60 * 60 // 5
    save(
        *(
            {"recorded_at": now - timedelta(seconds=5 * i), "temperature_c": 29}
            for i in range(count)
        )
    )
    body = history(client)
    points = body["series"][0]["points"]
    first = datetime.fromisoformat(points[0]["at"])
    assert first - datetime.fromisoformat(body["start"]) <= timedelta(minutes=5)
    assert len(points) in (288, 289)


def test_week_uses_hourly_slots_and_old_readings_are_left_out(client):
    now = datetime.now(UTC)
    save(
        {"recorded_at": now - timedelta(days=8), "temperature_c": 10},
        {"recorded_at": now - timedelta(days=6), "temperature_c": 20},
        {"recorded_at": now + timedelta(days=1), "temperature_c": 40},
    )
    body = history(client, hours=168)
    assert body["slot_seconds"] == 3600
    assert [p["temperature_c"]["avg"] for p in body["series"][0]["points"]] == [20]


def test_empty_pond_and_bad_requests(client):
    assert history(client)["series"] == []
    assert client.get("/ponds/999/history").status_code == 404


@pytest.mark.parametrize("hours", [0, 169])
def test_window_is_limited(client, hours):
    assert client.get(f"/ponds/1/history?hours={hours}").status_code == 422
