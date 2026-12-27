"""App Crashes measures opt-in events. Missing dates and versions are unknown."""

from collections import Counter, defaultdict
from datetime import date


def parse_crashes(rows):
    by_day = Counter()
    by_version = defaultdict(Counter)
    for row in rows:
        try:
            day = date.fromisoformat(row.get("Date", "")).isoformat()
            crashes = int(row.get("Crashes", ""))
        except (TypeError, ValueError):
            continue
        if crashes < 0:
            continue
        by_day[day] += crashes
        version = (row.get("App Version") or "").strip()
        if version:
            by_version[day][version] += crashes
    return {
        "crashes_daily": [{"date": day, "crashes": count}
                          for day, count in sorted(by_day.items())],
        "crash_days_by_version": {day: dict(counts) for day, counts in by_version.items()},
    }
