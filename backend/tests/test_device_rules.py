from datetime import UTC, datetime, timedelta

import pytest

from app.device_rules import daily_feed_grams, meal_grams, why_not_feed

NOW = datetime(2026, 12, 16, 8, 0, tzinfo=UTC)
DAILY = daily_feed_grams(1000, 150)  # 150 kg of fish


def why_not(**changes):
    values = {
        "grams": 1500,
        "daily_grams": DAILY,
        "oxygen": 6.0,
        "ammonia_alert": False,
        "given_today": 0,
        "last_meal": None,
        "now": NOW,
    }
    return why_not_feed(**{**values, **changes})


def test_two_meals_are_the_daily_limit():
    assert DAILY == 3000
    assert meal_grams(DAILY, oxygen=5.0) == 1500
    assert meal_grams(DAILY, oxygen=4.99) == 750
    assert 2 * meal_grams(daily_feed_grams(333, 101), oxygen=8) <= daily_feed_grams(333, 101)


def test_normal_meal_is_allowed():
    assert why_not() is None
    assert why_not(given_today=1500, last_meal=NOW - timedelta(hours=4)) is None
    assert why_not(oxygen=3.0, grams=750) is None


@pytest.mark.parametrize(
    ("change", "reason"),
    [
        ({"oxygen": None}, "not known"),
        ({"oxygen": 2.99}, "below 3 mg/L"),
        ({"oxygen": 0.0}, "below 3 mg/L"),
        ({"ammonia_alert": True}, "Ammonia"),
        ({"last_meal": NOW - timedelta(hours=3, minutes=59)}, "4 hours"),
        ({"given_today": 1501}, "one day"),
        ({"grams": 3001}, "one day"),
        ({"oxygen": 4.0}, "larger than allowed"),
        ({"grams": 1501}, "larger than allowed"),
    ],
)
def test_unsafe_meals_are_refused_with_a_reason(change, reason):
    assert reason in why_not(**change)
