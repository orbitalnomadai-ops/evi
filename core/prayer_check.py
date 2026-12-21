"""Compare EVI's prayer times with Aladhan's for public cities (online; sends no personal data).

    python -m core.prayer_check

Nine cities, three dates (winter, summer, spring), each with its country's method; prints the
difference in minutes for Fajr, sunrise, Dhuhr, Asr, Maghrib and Isha. Measured 2026-12-21: at
most 1 minute (rounding) in all 162 times.
"""
import time
from datetime import date

import httpx

from core.prayer import METHODS, ORDER, times_utc

CITIES = [("Istanbul", 41.0082, 28.9784, "diyanet"), ("Ankara", 39.9334, 32.8597, "diyanet"),
          ("Mecca", 21.4225, 39.8262, "umm_al_qura"), ("Paris", 48.8566, 2.3522, "uoif"),
          ("London", 51.5074, -0.1278, "mwl"), ("Cairo", 30.0444, 31.2357, "egypt"),
          ("New York", 40.7128, -74.006, "isna"), ("Karachi", 24.8607, 67.0011, "karachi"),
          ("Oslo", 59.9139, 10.7522, "mwl")]
DAYS = [date(2026, 12, 21), date(2026, 6, 21), date(2027, 3, 20)]


def main() -> None:
    client = httpx.Client(timeout=20)
    worst = 0
    for name, lat, lng, method in CITIES:
        for day in DAYS:
            theirs = client.get(f"https://api.aladhan.com/v1/timings/{day:%d-%m-%Y}", params={
                "latitude": lat, "longitude": lng, "method": METHODS[method].aladhan,
                "school": 0, "latitudeAdjustmentMethod": 3, "timezonestring": "UTC"}
            ).json()["data"]["timings"]
            mine = times_utc(day, lat, lng, method)
            row = []
            for key in ORDER:
                hh, mm = map(int, theirs[key.capitalize()][:5].split(":"))
                d = (mine[key].hour * 60 + mine[key].minute - hh * 60 - mm + 720) % 1440 - 720
                row.append(d)
            worst = max(worst, *map(abs, row))
            print(f"{name:9} {day} {method:11} minutes off (fajr..isha): {row}")
            time.sleep(0.3)
    print(f"\nlargest difference: {worst} minute(s)")


if __name__ == "__main__":
    main()
