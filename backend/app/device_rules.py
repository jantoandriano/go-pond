"""Limits for the aerator and the feeder. Sources: "Devices" in docs/THRESHOLDS.md.

Every action is checked here, also after a person has approved it. AI can't start anything.
"""

from datetime import datetime, timedelta

# Aerator
AERATOR_RUN = timedelta(minutes=60)  # our own choice: then the oxygen is checked again

# Feeder
NO_FEEDING_BELOW = 3.0  # mg/L oxygen
FULL_MEAL_FROM = 5.0  # mg/L oxygen. Between the two, the meal is halved
DAILY_FEED_SHARE = 0.02  # of the total weight of the fish
MEALS_PER_DAY = 2
MEAL_GAP = timedelta(hours=4)


def daily_feed_grams(fish_count: int, average_weight_g: float) -> float:
    return fish_count * average_weight_g * DAILY_FEED_SHARE


def meal_grams(daily_grams: float, oxygen: float) -> int:
    """Rounded down, so two meals never exceed the daily limit."""
    meal = daily_grams / MEALS_PER_DAY
    return int(meal if oxygen >= FULL_MEAL_FROM else meal / 2)


def why_not_feed(
    grams: float,
    daily_grams: float,
    oxygen: float | None,
    ammonia_alert: bool,
    given_today: float,
    last_meal: datetime | None,
    now: datetime,
) -> str | None:
    """The reason feeding is not allowed now, or None when it is."""
    if oxygen is None:
        return "The oxygen level is not known."
    if oxygen < NO_FEEDING_BELOW:
        return f"Oxygen is {oxygen:.2f} mg/L. Feeding stops below {NO_FEEDING_BELOW:g} mg/L."
    if ammonia_alert:
        return "Ammonia is too high."
    if last_meal and now - last_meal < MEAL_GAP:
        return "The last meal was less than 4 hours ago."
    if given_today + grams > daily_grams:
        return "This would be more than the fish may get in one day."
    if grams > meal_grams(daily_grams, oxygen):
        return f"The meal is larger than allowed at {oxygen:.2f} mg/L oxygen."
    return None
