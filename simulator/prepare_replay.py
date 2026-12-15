"""Builds the small replay file from the full catfish dataset. Run it once, by hand.

Download the dataset first: see data/README.md. Then, from the repository root:

  python simulator/prepare_replay.py data/nigeria-catfish-ponds/IoTPond7.csv

Each output row is the median of the readings in one minute. A bad or missing value stays
blank, and a minute with no readings gets no row. Nothing is filled in.
"""

import csv
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from statistics import median

OUTPUT = Path(__file__).with_name("catfish_pond7_2021-07.csv")

# The longest stretch with few gaps. Later the pH sensor drifts below zero.
START, END = datetime(2021, 7, 21), datetime(2021, 7, 31)

# Our name -> (dataset column, lowest, highest). The limits are the API's physical limits.
# They remove -127, the temperature probe's "disconnected" code.
# The header says g/ml for oxygen, but the dataset paper says mg/L and only that is possible.
# pH and ammonia are left out: the authors found those sensors unreliable.
COLUMNS = {
    "temperature_c": ("temperature(C)", -5, 60),
    "dissolved_oxygen_mg_l": ("Dissolved Oxygen (g/ml)", 0, 40),
    "turbidity_ntu": ("turbidity (NTU)", 0, 5000),
}


def clean(text, lowest, highest):
    try:
        value = float(text)
    except (TypeError, ValueError):
        return None
    return value if lowest <= value <= highest else None


def per_minute(rows):
    """Yields one output row per minute that has readings, oldest first."""
    minutes = defaultdict(list)
    for row in rows:
        try:
            # Drops the "CET" or "+01:00" ending: we keep the pond's own clock time.
            at = datetime.fromisoformat(row["created_at"][:19])
        except ValueError:
            continue  # a few rows have a date but no time
        if START <= at < END:
            minutes[at.replace(second=0)].append(row)
    for at, readings in sorted(minutes.items()):
        result = {"original_recorded_at": at.isoformat()}
        for name, (column, lowest, highest) in COLUMNS.items():
            values = [clean(r[column], lowest, highest) for r in readings]
            values = [v for v in values if v is not None]
            result[name] = round(median(values), 3) if values else None
        yield result


def main():
    if len(sys.argv) != 2:
        raise SystemExit(__doc__)
    with open(sys.argv[1], encoding="utf-8-sig", newline="") as source:
        rows = list(per_minute(csv.DictReader(source)))
    with open(OUTPUT, "w", encoding="utf-8", newline="") as target:
        fields = ["original_recorded_at", *COLUMNS]
        writer = csv.DictWriter(target, fields, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    print(f"Wrote {len(rows)} rows to {OUTPUT}")


if __name__ == "__main__":
    main()
