import random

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
