"""Sends made-up pond readings to the API the way a real device would.

The numbers are SYNTHETIC: plausible shapes for a demo, not measurements, and not
a basis for alert thresholds. Every reading is stored with source="synthetic".

  python simulator.py --incident oxygen_crash --pond 2
"""

import argparse
import json
import math
import os
import random
import time
import urllib.error
import urllib.request
from datetime import UTC, datetime

INCIDENTS = ("oxygen_crash", "ammonia_spike", "sensor_failure")
PONDS = (1, 2, 3)


def make_reading(pond_id, day, rng, incident=None, incident_minutes=0.0):
    """day is simulated time in days: 0.0 is midnight, 0.5 is noon."""
    # Warmest and most oxygen mid-afternoon (15:00), lowest 12 hours later.
    cycle = math.cos(2 * math.pi * (day - 15 / 24))
    temperature = 29 + 0.3 * pond_id + 1.5 * cycle + rng.gauss(0, 0.1)
    ph = 7.5 + 0.4 * cycle + rng.gauss(0, 0.03)
    oxygen = 6 + 1.8 * cycle + rng.gauss(0, 0.15)
    ammonia = 0.03 + abs(rng.gauss(0, 0.005))
    turbidity = 35 + 2 * pond_id + rng.gauss(0, 1.5)

    severity = min(incident_minutes / 5, 1)  # builds up over 5 minutes
    if incident == "oxygen_crash":
        oxygen *= 1 - 0.8 * severity
    elif incident == "ammonia_spike":
        ammonia += 0.5 * severity

    reading = {
        "pond_id": pond_id,
        "recorded_at": datetime.now(UTC).isoformat(),
        "source": "synthetic",
        "temperature_c": round(temperature, 2),
        "ph": round(ph, 2),
        "dissolved_oxygen_mg_l": round(max(oxygen, 0), 2),
        "ammonia_mg_l": round(ammonia, 3),
        "turbidity_ntu": round(max(turbidity, 0), 1),
    }
    if incident == "sensor_failure":
        reading["dissolved_oxygen_mg_l"] = None
    return reading


def send(api_url, device_key, reading):
    request = urllib.request.Request(
        f"{api_url}/readings",
        data=json.dumps(reading).encode(),
        headers={"Content-Type": "application/json", "X-Device-Key": device_key},
    )
    with urllib.request.urlopen(request, timeout=10):
        pass


def main():
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--interval", type=float, default=5, help="seconds between readings")
    parser.add_argument("--day-minutes", type=float, default=10, help="length of a simulated day")
    parser.add_argument("--incident", choices=INCIDENTS)
    parser.add_argument("--pond", type=int, choices=PONDS, default=1, help="pond with the incident")
    args = parser.parse_args()

    api_url = os.environ.get("API_URL", "http://localhost:8000")
    device_key = os.environ["DEVICE_KEY"]
    rng = random.Random()
    started = time.monotonic()
    print(f"Sending synthetic readings to {api_url} every {args.interval}s", flush=True)

    while True:
        minutes = (time.monotonic() - started) / 60
        for pond_id in PONDS:
            incident = args.incident if pond_id == args.pond else None
            reading = make_reading(pond_id, minutes / args.day_minutes, rng, incident, minutes)
            try:
                send(api_url, device_key, reading)
            except OSError as error:  # includes HTTPError
                if isinstance(error, urllib.error.HTTPError) and error.code < 500:
                    detail = error.read().decode()
                    raise SystemExit(f"API rejected the reading: {error.code} {detail}") from error
                print(f"Reading not saved, continuing: {error}", flush=True)
        time.sleep(args.interval)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
