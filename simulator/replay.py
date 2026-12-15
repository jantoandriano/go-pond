"""Replays real catfish pond readings from July 2021 as if they were arriving now.

Each reading keeps its clock time but gets a new date, and is stored with source="replay"
and its original time. The ten recorded days repeat. See data/README.md for the dataset.

On start it fills in the last 7 days, then sends one reading per minute. After a restart it
continues from the last saved reading. Run only one copy, or readings will be duplicated.
"""

import csv
import json
import os
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo

from prepare_replay import END, OUTPUT, START
from simulator import send

POND_NAME = "Pond 4"
HISTORY = timedelta(days=7)
MINUTE = timedelta(minutes=1)


def load():
    """Returns {original time: values}. A blank value is None, never 0."""
    recorded = {}
    with open(OUTPUT, encoding="utf-8", newline="") as file:
        for row in csv.DictReader(file):
            at = datetime.fromisoformat(row.pop("original_recorded_at"))
            recorded[at] = {name: float(v) if v else None for name, v in row.items()}
    return recorded


def original_time(at, timezone):
    """Which recorded minute to show at this moment: same clock time, repeating days."""
    local = at.astimezone(timezone)
    day = local.toordinal() % (END - START).days
    return datetime.combine(START + timedelta(days=day), local.time())


def make_reading(pond_id, at, recorded, timezone):
    """Returns None when the sensors recorded nothing in that minute."""
    original = original_time(at, timezone)
    if original not in recorded:
        return None
    return {
        "pond_id": pond_id,
        "recorded_at": at.isoformat(),
        "source": "replay",
        "original_recorded_at": original.isoformat(),
        **recorded[original],
    }


def first_minute(now, latest):
    """Continue after the latest saved reading, but never go back more than 7 days."""
    start = now.replace(second=0, microsecond=0) - HISTORY
    if latest is None:
        return start
    return max(start, datetime.fromisoformat(latest["recorded_at"]) + MINUTE)


def find_pond(api_url):
    with urllib.request.urlopen(f"{api_url}/ponds", timeout=10) as response:
        ponds = json.load(response)
    for pond in ponds:
        if pond["name"] == POND_NAME:
            return pond
    raise SystemExit(f"{POND_NAME} not found. Is the database migrated?")


def keep_trying(action, *args):
    """Waits while the API is down. Stops if the API says the request is wrong."""
    while True:
        try:
            return action(*args)
        except OSError as error:  # includes HTTPError
            if isinstance(error, urllib.error.HTTPError) and error.code < 500:
                detail = error.read().decode()
                raise SystemExit(f"API rejected the request: {error.code} {detail}") from error
            print(f"API not available, retrying in 5s: {error}", flush=True)
            time.sleep(5)


def main():
    api_url = os.environ.get("API_URL", "http://localhost:8000")
    device_key = os.environ["DEVICE_KEY"]
    timezone = ZoneInfo(os.environ.get("REPLAY_TZ", "Asia/Jakarta"))
    recorded = load()
    pond = keep_trying(find_pond, api_url)
    at = first_minute(datetime.now(UTC), pond["latest"])
    print(f"Replaying catfish readings from July 2021 to {api_url}, from {at}", flush=True)

    while True:
        wait = (at - datetime.now(UTC)).total_seconds()
        if wait > 0:
            time.sleep(wait)
        reading = make_reading(pond["id"], at, recorded, timezone)
        if reading:
            keep_trying(send, api_url, device_key, reading)
        at += MINUTE


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
