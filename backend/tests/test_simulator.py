import random
from datetime import UTC, datetime, timedelta
from statistics import median

import simulator

from app.schemas import ReadingIn


def sample(incident=None, minute=0, day=0.0):
    return simulator.make_reading(1, day, random.Random(1), incident, minute)


def test_every_reading_is_valid_for_the_api():
    for incident in (None, *simulator.INCIDENTS):
        for step in range(200):
            ReadingIn(**sample(incident, minute=step, day=step / 50))


def test_oxygen_is_lower_before_dawn_than_mid_afternoon():
    dawn, afternoon = sample(day=5 / 24), sample(day=15 / 24)
    assert dawn["dissolved_oxygen_mg_l"] < afternoon["dissolved_oxygen_mg_l"]


def test_incidents_change_the_right_value():
    normal = sample(minute=10)
    crash = sample("oxygen_crash", minute=10)
    assert crash["dissolved_oxygen_mg_l"] < normal["dissolved_oxygen_mg_l"] / 2
    assert sample("ammonia_spike", minute=10)["ammonia_mg_l"] > normal["ammonia_mg_l"] * 5
    assert sample("sensor_failure", minute=10)["dissolved_oxygen_mg_l"] is None


def test_aerator_works_until_its_end_time_and_then_stops_by_itself():
    now = datetime(2026, 12, 16, tzinfo=UTC)
    devices = simulator.Devices()
    devices.aerator_until = now + timedelta(minutes=10)
    for minute in range(10):
        devices.pass_time(now + timedelta(minutes=minute), 1)
    assert round(devices.aeration, 6) == 1
    for minute in range(10, 20):
        devices.pass_time(now + timedelta(minutes=minute), 1)
    assert round(devices.aeration, 6) == 0


def simulated_day(incident, devices=None):
    rng = random.Random(1)
    readings = [simulator.make_reading(1, m / 10, rng, incident, 10, devices) for m in range(10)]
    return median(r["dissolved_oxygen_mg_l"] for r in readings)


def test_oxygen_low_stays_a_warning_and_the_aerator_fixes_it():
    assert 1.2 < simulated_day("oxygen_low") < 2.3  # tilapia: warning below 2.5, critical below 1
    assert simulated_day("oxygen_crash") < 1
    aerated = simulator.Devices()
    aerated.aeration = 1
    for incident in simulator.OXYGEN_LOSS:
        assert simulated_day(incident, aerated) > 3


def test_a_meal_uses_some_oxygen_but_raises_no_ammonia_alert():
    fed = simulator.Devices()
    fed.feed(1500)
    hungry = simulator.make_reading(1, 0.5, random.Random(1))
    after = simulator.make_reading(1, 0.5, random.Random(1), devices=fed)
    assert after["dissolved_oxygen_mg_l"] < hungry["dissolved_oxygen_mg_l"]
    assert hungry["ammonia_mg_l"] < after["ammonia_mg_l"] < 0.08
