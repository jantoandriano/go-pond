"""Sends made-up pond readings to the API the way a real device would.

The numbers are SYNTHETIC: plausible shapes for a demo, not measurements, and not
a basis for alert thresholds. Every reading is stored with source="synthetic".

Each pond also has a pretend aerator and feeder. They ask the API for work, as real devices
would, and change the pond's numbers. How strongly they do so is a guess.

  python simulator.py --incident oxygen_low --pond 2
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

INCIDENTS = ("oxygen_low", "oxygen_crash", "ammonia_spike", "sensor_failure")
# Share of the oxygen that is lost. oxygen_low stays a warning, so there is time to approve
# the aerator. oxygen_crash becomes critical within minutes.
OXYGEN_LOSS = {"oxygen_low": 0.68, "oxygen_crash": 0.9}
PONDS = (1, 2, 3)


class Devices:
    """The aerator and feeder of one pond, and their effect on the water."""

    def __init__(self):
        self.aerator_until = None
        self.aeration = 0.0  # 0 is no effect, 1 is full effect
        self.digestion = 0.0  # 1 is just after a full meal

    def pass_time(self, now, minutes):
        # Stops by itself at the end time, also when the API can't be reached.
        running = self.aerator_until is not None and now < self.aerator_until
        change = minutes / 10 if running else -minutes / 10
        self.aeration = min(max(self.aeration + change, 0), 1)
        self.digestion = max(self.digestion - minutes / 20, 0)

    def feed(self, grams):
        self.digestion = min(self.digestion + grams / 1500, 1)


def make_reading(pond_id, day, rng, incident=None, incident_minutes=0.0, devices=None):
    """day is simulated time in days: 0.0 is midnight, 0.5 is noon."""
    aeration, digestion = (devices.aeration, devices.digestion) if devices else (0, 0)
    # Warmest and most oxygen mid-afternoon (15:00), lowest 12 hours later.
    cycle = math.cos(2 * math.pi * (day - 15 / 24))
    temperature = 29 + 0.3 * pond_id + 1.5 * cycle + rng.gauss(0, 0.1)
    ph = 7.5 + 0.4 * cycle + rng.gauss(0, 0.03)
    oxygen = 6 + 1.8 * cycle + rng.gauss(0, 0.15)
    ammonia = 0.03 + abs(rng.gauss(0, 0.005))
    turbidity = 35 + 2 * pond_id + rng.gauss(0, 1.5)

    severity = min(incident_minutes / 5, 1)  # builds up over 5 minutes
    if incident in OXYGEN_LOSS:
        oxygen *= 1 - OXYGEN_LOSS[incident] * severity * (1 - 0.75 * aeration)
    elif incident == "ammonia_spike":
        ammonia += 0.5 * severity

    oxygen -= 0.5 * digestion
    ammonia += 0.02 * digestion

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


def post(api_url, device_key, path, body=None):
    request = urllib.request.Request(
        f"{api_url}{path}",
        data=json.dumps(body or {}).encode(),
        headers={"Content-Type": "application/json", "X-Device-Key": device_key},
    )
    with urllib.request.urlopen(request, timeout=10) as response:
        return json.load(response)


def send(api_url, device_key, reading):
    post(api_url, device_key, "/readings", reading)


def do_work(api_url, device_key, pond_id, devices):
    """Asks what the pond's devices should do now, and does it."""
    work = post(api_url, device_key, f"/ponds/{pond_id}/device-work")
    until = work["aerator_until"]
    devices.aerator_until = datetime.fromisoformat(until) if until else None
    if work["feed"]:
        devices.feed(work["feed"]["grams"])
        post(api_url, device_key, f"/device-actions/{work['feed']['action_id']}/done")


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
    devices = {pond_id: Devices() for pond_id in PONDS}
    started = time.monotonic()
    print(f"Sending synthetic readings to {api_url} every {args.interval}s", flush=True)

    while True:
        minutes = (time.monotonic() - started) / 60
        for pond_id in PONDS:
            incident = args.incident if pond_id == args.pond else None
            devices[pond_id].pass_time(datetime.now(UTC), args.interval / 60)
            day = minutes / args.day_minutes
            reading = make_reading(pond_id, day, rng, incident, minutes, devices[pond_id])
            try:
                send(api_url, device_key, reading)
                do_work(api_url, device_key, pond_id, devices[pond_id])
            except OSError as error:  # includes HTTPError
                if isinstance(error, urllib.error.HTTPError) and error.code < 500:
                    detail = error.read().decode()
                    raise SystemExit(f"API rejected the request: {error.code} {detail}") from error
                print(f"API not available, continuing: {error}", flush=True)
        time.sleep(args.interval)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
