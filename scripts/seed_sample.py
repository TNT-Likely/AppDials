#!/usr/bin/env python3
"""Fill an empty data directory with fictional apps and synthetic history.

A developer helper: open AppDials with several apps, a late report, a release
followed by low ratings and a failing collector, without connecting any account.
Nothing here contacts a platform. All apps and numbers are made up.

    .venv/bin/python scripts/seed_sample.py --data-dir .cache/sample --serve 8091

The script requires a new or empty directory.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import random
import sys
import uuid
from calendar import monthrange
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HISTORY = 220          # days of reports before today
START = 1 - HISTORY    # offset of the first day
SHARES = {"US": .31, "CN": .22, "JP": .12, "GB": .08, "DE": .06, "KR": .05}
TODAY = datetime.now(timezone.utc).date()
RNG = random.Random(20261227)


def parse_args():
    parser = argparse.ArgumentParser(prog="seed_sample", description=__doc__)
    parser.add_argument("--data-dir", required=True, help="New or empty data directory")
    parser.add_argument("--password", default="sample-only", help="Admin password of the sample instance")
    parser.add_argument("--webhook", help="Also add a webhook notification channel with this URL")
    parser.add_argument("--serve", type=int, help="Start the server on 127.0.0.1 at this port")
    return parser.parse_args()


def day(offset: int) -> str:
    return (TODAY + timedelta(days=offset)).isoformat()


def daily(first: int, last: int, value) -> list[dict]:
    """One row per day from `first` to `last`; value(offset) returns the other fields."""
    return [{"date": day(offset), **value(offset)} for offset in range(first, last + 1)]


def curve(first: int, last: int, base: float, slope: float = 0, bumps=(), slump=None) -> dict[str, int]:
    """Daily totals: a trend, a weekend lift, noise, launch bumps and an optional slump."""
    out = {}
    for offset in range(first, last + 1):
        trend = base + slope * (offset - first)
        value = trend + 14 * (offset % 7 in (5, 6)) + RNG.randint(-9, 9)
        value += sum(38 * math.exp(-(offset - at) / 5) for at in bumps if offset >= at)
        if slump is not None and offset >= slump:
            value -= trend * .52
        out[day(offset)] = max(1, round(value))
    return out


def by_country(units: int) -> dict[str, int]:
    countries = {code: round(units * share) for code, share in SHARES.items()}
    countries["US"] += units - sum(countries.values())
    return countries


def sales(app_id: str, downloads: dict[str, int]) -> dict:
    return {"days": {name: {app_id: {"units": units, "updates": round(units * 1.7),
                                     "redownloads": round(units * .18),
                                     "by_country": by_country(units)}}
                     for name, units in downloads.items()}}


def commerce(key: str, downloads: dict[str, int]) -> dict:
    """Use the actual Apple parser so the sample products and refunds reconcile."""
    from appdials_providers.apple.parse import parse_analytics_raw

    rng = random.Random(key)
    sources = ["App Store search", "App Store browse", "Web referrer", "App referrer"]
    purchases, traffic = [], []
    for index, (date_key, count) in enumerate(sorted(downloads.items())):
        for kind, total in (("First-time download", count), ("Redownload", round(count * .18)),
                            ("Auto-update", round(count * 1.7))):
            for n, (country, value) in enumerate(by_country(total).items()):
                source = sources[(index + n) % len(sources)] if n > 1 else sources[n]
                traffic.append({"Date": date_key, "Download Type": kind, "Territory": country,
                                "Source Type": source, "Counts": str(value)})

        def purchase(sku, name, units, amount):
            purchases.append({"Date": date_key, "Content Apple Identifier": sku, "Content Name": name,
                              "Purchases": str(units), "Sales in USD": f"{amount:.2f}",
                              "Proceeds in USD": f"{amount * .85:.2f}", "Payment Method": "Apple Pay"})

        quantity = max(1, round(count / 15) + rng.randint(-2, 3))
        purchase("701", "Plus monthly", quantity, quantity * 2.99)
        if index % 3:
            purchase("702", "Plus yearly", 1, 24.99)
        if index % 4 == 0:
            purchase("703", "Theme collection", 2, 3.98)
        if index % 11 == 0:
            purchase("701", "Plus monthly", -1, -2.99)
        if index % 17 == 0:
            purchase("702", "Plus yearly", 0, -5.00)

    reports = {"App_Store_Purchases_Standard": purchases, "App_Downloads_Standard": traffic}
    parsed = parse_analytics_raw(lambda name: reports.get(name, []))
    return {key: parsed[key] for key in ("purchases_daily", "purchase_products_daily", "purchase_items",
                                         "purchase_methods", "acquisition_daily", "download_dimensions",
                                         "download_type_daily")}


def ios_app(key: str, downloads: dict[str, int], through: int, releases: list[tuple[int, str]],
            reviews: list[tuple[int, int, str, str, str | None]], average: float, ratings: int) -> dict[str, dict]:
    """App Store states for one app. Reports end `through` days before today."""
    def units(offset):
        return downloads.get(day(offset), 40)

    last = sorted(downloads)[-1]
    latest_version = releases[-1][1] if releases else "1.0.0"
    dau_est = round(sum(units(o) * 9.9 for o in range(max(START, through - 89), through + 1)) / max(1, min(90, through - START + 1)), 1)
    # Monthly & weekly sessions periods (complete past calendar months so same-month stickiness resolves)
    monthly_periods = []
    cur_first = TODAY.replace(day=1)
    for m_idx in range(5, 0, -1):
        # Step back m_idx months safely
        y, m = cur_first.year, cur_first.month - m_idx
        while m <= 0:
            m += 12
            y -= 1
        p_start = date(y, m, 1).isoformat()
        factor = 0.84 + 0.04 * (5 - m_idx)
        monthly_periods.append({
            "period_start": p_start,
            "unique_devices": max(50, round(dau_est * 3.8 * factor)),
            "sessions": max(200, round(dau_est * 24 * factor)),
        })
    weekly_periods = []
    last_monday = TODAY - timedelta(days=TODAY.weekday() + 7)
    for w_idx in range(11, -1, -1):
        w_start = (last_monday - timedelta(days=7 * w_idx)).isoformat()
        factor = 0.88 + 0.012 * (11 - w_idx)
        weekly_periods.append({
            "period_start": w_start,
            "unique_devices": max(30, round(dau_est * 2.1 * factor)),
            "sessions": max(100, round(dau_est * 6.4 * factor)),
        })
    # Live cohorts over the last 30 days so D1..D28 retention curve populates organically
    cohorts = []
    for c_off in range(max(START, through - 29), through - 1):
        d0_dev = max(12, round(units(c_off) * 0.65))
        c_days = []
        for k in range(0, min(29, through - c_off + 1)):
            if k == 0:
                kept = d0_dev
            else:
                rate = 0.14 + 0.34 * math.exp(-k / 4.2)
                kept = max(1, round(d0_dev * rate))
            c_days.append({
                "date": day(c_off + k),
                "devices_sum": kept,
                "devices_max": max(1, round(kept * 0.88)),
                "sessions": max(kept, round(kept * 1.9)),
            })
        cohorts.append({"download_date": day(c_off), "days": c_days})
    total_units_90d = sum(units(o) for o in range(max(START, through - 89), through + 1))

    return {
        "versions": {"apps": {"App": [
            {
                "version": version, "state": "READY_FOR_SALE", "platform": "IOS", "id": f"v{index}",
                "created": f"{day(offset)}T10:00:00Z",
                **(
                    {"phased_release": {
                        "id": f"pr-{key}-{index}",
                        "state": "ACTIVE",
                        "start_date": f"{day(offset)}T10:00:00Z",
                        "current_day": max(1, min(7, -offset + 1)),
                        "pause_duration": 0,
                    }}
                    if index == len(releases) - 1 and offset >= -7 else {}
                ),
            }
            for index, (offset, version) in enumerate(releases)]}},
        "reviews": {"_updated_at": f"{last}T12:00:00Z", "reviews": {
            f"review-{index}": {"rating": rating, "title": title, "body": body, "territory": "USA",
                                "nickname": "Reader", "responded": False,
                                "created": f"{day(offset)}T{8 + index % 9:02d}:00:00Z",
                                **({"app_version": version} if version else {})}
            for index, (offset, rating, title, body, version) in enumerate(reviews)}},
        # Ratings are keyed by the app's key, as the collectors store them.
        "ratings_summary": (lambda stores: {"latest": {key: stores},
                                            "history": {day(offset): {key: stores}
                                                        for offset in range(-28, 1, 7)}})(
            {code: {"avg": round(average + RNG.uniform(-.3, .2), 2), "count": round(ratings * share)}
             for code, share in SHARES.items()}),
        "sessions_period": {
            "weekly": weekly_periods,
            "monthly": monthly_periods,
            "_updated_at": f"{last}T12:00:00Z",
        },
        "diagnostics": {
            "permission_denied": False,
            "metrics": [
                {"category": "LAUNCH", "platform": "IOS", "metric": "Time to First Draw", "version": latest_version, "value": 412, "unit": "ms", "percentile": "p50", "device": "iPhone16,1"},
                {"category": "HANG", "platform": "IOS", "metric": "Hang Rate", "version": latest_version, "value": 1.2, "unit": "ms/hr", "percentile": "p90", "device": "iPhone15,2"},
                {"category": "MEMORY", "platform": "IOS", "metric": "Peak Memory", "version": latest_version, "value": 138, "unit": "MB", "percentile": "p90", "device": "iPhone16,1"},
                {"category": "DISK", "platform": "IOS", "metric": "Disk Writes", "version": latest_version, "value": 19.4, "unit": "MB/day", "percentile": "p50", "device": "iPhone16,1"},
            ],
            "signatures": [
                {"id": f"sig-{key}-1", "version": latest_version, "type": "HANGS", "signature": "MainThread :: SyncEngine.flushPendingBatch()", "weight": 0.44, "insight": "Regression"},
                {"id": f"sig-{key}-2", "version": latest_version, "type": "CRASHES", "signature": "WidgetTimelineProvider.loadSnapshot() EXC_BAD_ACCESS", "weight": 0.31, "insight": "New"},
                {"id": f"sig-{key}-3", "version": releases[-2][1] if len(releases) > 1 else latest_version, "type": "DISK_WRITES", "signature": "SQLiteCache.compactIndex()", "weight": 0.16, "insight": None},
            ],
            "_updated_at": f"{last}T12:00:00Z",
        },
        "analytics_series": {
            "sessions_daily": daily(START, through, lambda o: {
                "sessions": round(units(o) * 11 + 900 + RNG.randint(-120, 120)),
                "duration": round(units(o) * 46000), "max_unique": round(units(o) * 5.2)}),
            "active_aging": daily(START, through, lambda o: {
                "1-3 days": round(units(o) * .5), "4-7 days": round(units(o) * .4),
                "8-14 days": round(units(o) * .9), "15-30 days": round(units(o) * 1.6),
                "31+ days": round(units(o) * 6.5)}),
            "active_by_territory_90d": [
                {"name": code, "value": round(dau_est * share, 1)}
                for code, share in SHARES.items()
            ],
            "cohorts": cohorts,
            "discovery_daily": daily(START, through, lambda o: {
                "impressions": round(units(o) * 7.5), "page_views": round(units(o) * 1.5)}),
            "discovery_campaigns": [
                {"name": "Default Product Page", "page_type": "DEFAULT", "impressions": round(total_units_90d * 4.8), "page_views": round(total_units_90d * 1.05), "taps": round(total_units_90d * 0.62)},
                {"name": "Offline Sync Spotlight (CPP)", "page_type": "CUSTOM_PRODUCT_PAGE", "impressions": round(total_units_90d * 1.4), "page_views": round(total_units_90d * 0.42), "taps": round(total_units_90d * 0.28)},
                {"name": "Winter Workflow Challenge", "page_type": "IN_APP_EVENT", "impressions": round(total_units_90d * 0.9), "page_views": round(total_units_90d * 0.24), "taps": round(total_units_90d * 0.14)},
            ],
            "preorder_daily": daily(max(START, through - 20), max(START, through - 7), lambda o: {
                "ordered": max(2, round(units(o) * 0.18)),
                "canceled": 1 if o % 4 == 0 else 0,
                "fulfilled": max(0, round(units(o) * 0.15)) if o >= through - 10 else 0,
            }),
            "install_delete_daily": daily(START, through, lambda o: {
                "install": units(o), "delete": round(units(o) * .11), "reinstall": round(units(o) * .02)}),
            "install_perf_daily": daily(max(START, through - 89), through, lambda o: {
                "success": max(1, round(units(o) * 1.15)),
                "failure": max(0, round(units(o) * .018) + RNG.randint(0, 1))}),
            "web_preview_daily": daily(max(START, through - 89), through, lambda o: {
                "page_views": max(1, round(units(o) * .85)),
                "taps": max(0, round(units(o) * .22))}),
            "web_preview_dims": {
                "device": [{"name": "iPhone", "value": round(total_units_90d * .74)}, {"name": "iPad", "value": round(total_units_90d * .11)}],
                "browser": [{"name": "Safari", "value": round(total_units_90d * .52)}, {"name": "Chrome", "value": round(total_units_90d * .21)}, {"name": "WeChat", "value": round(total_units_90d * .12)}],
            },
            "install_channels": [
                {"name": "App Store", "value": total_units_90d},
                {"name": "TestFlight", "value": max(12, round(total_units_90d * .045))},
            ],
            "crashes_daily": daily(START, through, lambda o: {"crashes": RNG.randint(3, 9)}),
            "crash_days_by_version": {day(offset): {latest_version: RNG.randint(1, 4), (releases[-2][1] if len(releases) > 1 else "1.0.0"): RNG.randint(0, 3)}
                                      for offset in range(START, through + 1)},
            "opt_in_daily": daily(START, through, lambda o: {
                "downloading": units(o), "opting_in": round(units(o) * .27)}),
            **commerce(key, downloads),
            "purchases_complete_days": [day(offset) for offset in range(START, through + 1)],
            "_updated_at": f"{last}T12:00:00Z",
        },
        "storefront_experiments": {
            "permission_denied": False,
            "custom_pages": [
                {"id": f"cpp-{key}-1", "name": "Offline Sync Spotlight", "url": f"https://apps.apple.com/app/id6400123456?ppid=cpp-{key}-1", "visible": True},
                {"id": f"cpp-{key}-2", "name": "Markdown & iPad Workflow", "url": f"https://apps.apple.com/app/id6400123456?ppid=cpp-{key}-2", "visible": True},
            ],
            "experiments": [
                {"id": f"ppo-{key}-1", "name": "Dark Mode Hero Screenshots", "state": "RUNNING", "traffic_proportion": 50, "start_date": f"{day(-14)}T00:00:00Z", "end_date": None},
            ],
            "app_events": [
                {"id": f"evt-{key}-1", "reference_name": "Winter Workflow Challenge", "badge": "CHALLENGE", "state": "PUBLISHED", "start_date": f"{day(-5)}T00:00:00Z", "end_date": f"{day(10)}T23:59:59Z"},
            ],
            "_updated_at": f"{last}T12:00:00Z",
        },
        "aso_ranks": {
            "countries": ["cn", "us"],
            "keywords_config": ["offline notes", "markdown", "笔记"],
            "keywords": {
                "cn": {
                    "笔记": [{"date": day(o), "rank": max(1, 14 - (o + 14) // 3 + (o % 2))} for o in range(-14, 1)],
                    "markdown": [{"date": day(o), "rank": max(1, 7 - (o + 14) // 5)} for o in range(-14, 1)],
                    "offline notes": [{"date": day(o), "rank": 22 + (o % 3)} for o in range(-14, 1)],
                },
                "us": {
                    "offline notes": [{"date": day(o), "rank": max(1, 18 - (o + 14) // 4)} for o in range(-14, 1)],
                    "markdown": [{"date": day(o), "rank": max(1, 11 - (o + 14) // 6)} for o in range(-14, 1)],
                    "笔记": [{"date": day(o), "rank": None} for o in range(-14, 1)],
                },
            },
            "charts": {
                "cn": [{"date": day(o), "free_rank": max(1, 48 - (o + 14) // 3), "paid_rank": None} for o in range(-14, 1)],
                "us": [{"date": day(o), "free_rank": max(1, 74 - (o + 14) // 4), "paid_rank": None} for o in range(-14, 1)],
            },
            "_updated_at": f"{last}T12:00:00Z",
        },
    }


def play_app(package: str, installs: dict[str, int], through: int, rating: float, count: int,
             installs_text: str) -> dict[str, dict]:
    """Google Play states for one package. Bulk reports end `through` days before today."""
    tide = package == "com.tidetide.tracker"

    def units(offset):
        return installs.get(day(offset), 40)

    active = 5100
    devices = {}
    for offset in range(START, through + 1):
        active = round(active * 1.0009 + units(offset) * .02)
        devices[day(offset)] = active
    return {
        "series": {
            "installs_daily": daily(START, through, lambda o: {
                "installs": units(o), "uninstalls": round(units(o) * .13),
                "upgrades": round(units(o) * 1.3 + RNG.randint(-10, 10)),
                "active_devices": devices[day(o)], "total_users": devices[day(o)] * 3}),
            "store_traffic_daily": daily(START, through, lambda o: {
                "visitors": round(units(o) * 19), "acquisitions": units(o)}),
            "store_traffic_by_country": [
                {"name": "US", "visitors": 14820, "acquisitions": 948, "conversion_pct": 6.40},
                {"name": "JP", "visitors": 9640, "acquisitions": 328, "conversion_pct": 3.40},
                {"name": "DE", "visitors": 6120, "acquisitions": 441, "conversion_pct": 7.21},
                {"name": "GB", "visitors": 4850, "acquisitions": 330, "conversion_pct": 6.80},
                {"name": "KR", "visitors": 4210, "acquisitions": 135, "conversion_pct": 3.21},
                {"name": "IN", "visitors": 3980, "acquisitions": 112, "conversion_pct": 2.81},
            ],
            "ratings_daily": daily(START, through, lambda o: {
                "daily_avg": round(RNG.uniform(3.9, 4.9), 2), "total_avg": round(RNG.uniform(4.3, 4.6), 2)}),
            "crashes_daily": daily(START, through, lambda o: {
                "crashes": max(0, RNG.randint(-2, 4)), "anrs": RNG.randint(0, 1),
                "rate_pct": round(RNG.uniform(.1, .4), 2)}),
            # The current build has been rolling out for three days; the table only keeps whole days.
            "version_adoption_daily": daily(START, through, lambda o: {
                "series": {"520": round(devices[day(o)] * min(.8, max(0, o + 9) / 10)),
                           "518": round(devices[day(o)] * (1 - min(.8, max(0, o + 9) / 10)))},
                "other": 0}),
            "_updated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        },
        "public_listing": {"latest": {"en-US": {
            "rating": rating, "ratings_total": count, "installs_text": installs_text,
            "url": f"https://play.google.com/store/apps/details?id={package}"}}},
        "reviews": {"_updated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(), "reviews": {
            "review-1": {
                "rating": 4, "title": "Great for early sails" if tide else "Works well offline",
                "text": "I check the harbor forecast before breakfast." if tide else "Could we have a smaller widget too?",
                "submitted": day(-3), "version_code": "520", "app_version": "5.2.0",
                "reviewer_language": "en", "responded": False,
            },
            "review-2": {
                "rating": 3, "title": "潮位提醒" if tide else "通知时间",
                "text": "能按收藏的港口设置涨潮提醒吗？" if tide else "希望可以单独调整周末的通知时间。",
                "submitted": day(-10), "version_code": "518", "app_version": "5.1.8",
                "reviewer_language": "zh-CN", "responded": True, "reply_text": "谢谢反馈，已记录这个需求。",
            },
        }},
        "vitals": {
            "_updated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "vitals_daily": daily(max(START, through - 59), through, lambda o: {
                "crash_rate_pct": round(0.32 + RNG.uniform(-0.08, 0.14), 2),
                "anr_rate_pct": round(0.11 + RNG.uniform(-0.04, 0.06), 2),
                "user_perceived_crash_rate_pct": round(0.28 + RNG.uniform(-0.06, 0.1), 2),
                "user_perceived_anr_rate_pct": round(0.09 + RNG.uniform(-0.03, 0.04), 2),
                "slow_start_cold_pct": round(3.2 + RNG.uniform(-0.5, 0.6), 2),
                "slow_rendering_30fps_pct": round(4.8 + RNG.uniform(-0.7, 0.8), 2),
                "excessive_wakeup_pct": round(2.1 + RNG.uniform(-0.4, 0.6), 2),
                "stuck_wakelock_pct": round(0.04 + RNG.uniform(-0.01, 0.02), 3),
                "lmk_rate_pct": round(0.85 + RNG.uniform(-0.2, 0.3), 2),
                "distinct_users": round(devices[day(o)] * 0.62),
            }),
            "vitals_anomalies": [
                {
                    "name": f"apps/{package}/anomalies/a1",
                    "metric_set": "crashRateMetricSet",
                    "metric": "userPerceivedCrashRate",
                    "start_date": day(through - 4),
                    "end_date": day(through - 2),
                    "dimensions": {"versionCode": "520", "apiLevel": "34"},
                }
            ] if not tide else [],
            "error_issues": [
                {
                    "id": f"err-{package}-1", "type": "CRASH",
                    "cause": "java.lang.IllegalStateException: Fragment not attached to a context",
                    "location": "SyncWorker.kt:142", "distinct_users": 34, "error_reports": 61,
                    "first_version": "520", "last_version": "520",
                },
                {
                    "id": f"err-{package}-2", "type": "ANR",
                    "cause": "Input dispatching timed out (MainActivity)",
                    "location": "NoteEditorView.kt:88", "distinct_users": 14, "error_reports": 19,
                    "first_version": "518", "last_version": "520",
                },
            ],
        },
        "commerce": {
            "_updated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
            "permission_denied": False,
            "daily": daily(max(START, through - 89), through, lambda o: (
                lambda orders, refunds: {
                    "orders": orders,
                    "refunds": refunds,
                    "sales_by_currency": {"USD": round(orders * 2.99, 2), "EUR": round(max(1, orders // 3) * 2.49, 2)},
                    "proceeds_by_currency": {"USD": round(orders * 2.54, 2), "EUR": round(max(1, orders // 3) * 2.12, 2)},
                    "sales_usd": round(orders * 2.99, 2),
                    "proceeds_usd": round(orders * 2.54, 2),
                }
            )(max(1, round(units(o) / 14) + RNG.randint(0, 2)), 1 if o % 13 == 0 else 0)),
            "products": [
                {"product_id": "plus_monthly", "name": "Plus monthly", "orders": 248, "refunds": 5, "proceeds_by_currency": {"USD": 629.92, "EUR": 172.80}, "proceeds_usd": 629.92},
                {"product_id": "plus_yearly", "name": "Plus yearly", "orders": 64, "refunds": 1, "proceeds_by_currency": {"USD": 1359.36, "EUR": 284.50}, "proceeds_usd": 1359.36},
                {"product_id": "theme_pack", "name": "Theme pack", "orders": 92, "refunds": 2, "proceeds_by_currency": {"USD": 156.40}, "proceeds_usd": 156.40},
            ],
            "earnings_monthly": [
                {"month": date(TODAY.year - (1 if TODAY.month - m <= 0 else 0), ((TODAY.month - m - 1) % 12) + 1, 1).isoformat()[:7],
                 "currency": cur, "amount": round((620 + m * 24) if cur == "USD" else (145 + m * 8), 2)}
                for m in range(6, 0, -1) for cur in ("USD", "EUR")
            ],
            "subscriptions_daily": daily(max(START, through - 89), through, lambda o: {
                "active": 210 + (o - (through - 89)) * 2 + RNG.randint(-3, 4),
                "new": max(1, round(units(o) / 18)),
                "cancelled": max(0, round(units(o) / 38)),
            }),
            "buyers_daily": daily(max(START, through - 59), through, lambda o: (
                lambda ft, rp: {"buyers": ft + rp, "first_time": ft, "repeat": rp}
            )(max(2, round(units(o) / 11)), max(1, round(units(o) / 16)))),
            "subscriptions_by_country": [
                {"country": "US", "active": 168, "new": 34, "cancelled": 11},
                {"country": "DE", "active": 64, "new": 12, "cancelled": 4},
                {"country": "JP", "active": 58, "new": 15, "cancelled": 5},
                {"country": "GB", "active": 44, "new": 9, "cancelled": 3},
                {"country": "KR", "active": 31, "new": 7, "cancelled": 2},
            ],
        },
        "tracks": {
            "permission_denied": False,
            "tracks": [
                {
                    "track": "production",
                    "releases": [
                        {"name": "5.2.0", "version_codes": ["520"], "status": "inProgress", "user_fraction": 0.25},
                        {"name": "5.1.8", "version_codes": ["518"], "status": "completed", "user_fraction": None},
                    ],
                },
                {
                    "track": "beta",
                    "releases": [
                        {"name": "5.2.1-beta1", "version_codes": ["521"], "status": "completed", "user_fraction": None},
                    ],
                },
            ],
            "_updated_at": datetime.now(timezone.utc).replace(microsecond=0).isoformat(),
        },
    }


def github_account(repos: dict[str, int]) -> dict:
    """Repository snapshots for the last thirty days, growing by a star every few days."""
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    history = {day(offset): {repo: {"stars": stars + offset // 3} for repo, stars in repos.items()}
               for offset in range(-29, 1)}
    latest = {repo: {"stars": stars, "forks": round(stars * .084), "watchers": round(stars * .03),
                     "open_issues": round(stars * .015), "pushed_at": now, "license": "AGPL-3.0",
                     "release_downloads_total": stars * 7,
                     "release_downloads_by_platform": {
                         "Android APK": round(stars * 3.1),
                         "macOS": round(stars * 1.9),
                         "Windows": round(stars * 1.3),
                         "Linux": round(stars * 0.7),
                     },
                     "release_platform_by_tag": {
                         "v2.4.0": {"Android APK": round(stars * 0.8), "macOS": round(stars * 0.55), "Windows": round(stars * 0.35), "Linux": round(stars * 0.18)},
                         "v2.3.0": {"Android APK": round(stars * 1.1), "macOS": round(stars * 0.72), "Windows": round(stars * 0.48), "Linux": round(stars * 0.25)},
                         "v2.2.0": {"Android APK": round(stars * 1.2), "macOS": round(stars * 0.63), "Windows": round(stars * 0.47), "Linux": round(stars * 0.27)},
                     },
                     "community_pulse": {
                         "open_bugs": max(2, round(stars * 0.004)),
                         "open_features": max(4, round(stars * 0.008)),
                         "closed_30d": max(6, round(stars * 0.011)),
                         "opened_30d": max(5, round(stars * 0.009)),
                         "median_close_hours": 18.4,
                     },
                     "collected_at": now}
              for repo, stars in repos.items()}
    return {"latest": latest, "history": history}


def github_traffic(repos: dict[str, int]) -> dict:
    """Archived 45-day GitHub traffic history showing persistence beyond GitHub's 14-day window."""
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    out = {}
    for repo, stars in repos.items():
        scale = max(0.3, stars / 2000)
        days = {}
        for offset in range(-44, 1):
            views = max(12, round((145 + (offset + 44) * 1.4 + (48 if offset in (-12, -3, -2) else 0)) * scale) + RNG.randint(-12, 14))
            clones = max(4, round(views * 0.24) + RNG.randint(-3, 5))
            days[day(offset)] = {
                "views": views,
                "views_uniques": max(6, round(views * 0.42)),
                "clones": clones,
                "clones_uniques": max(2, round(clones * 0.55)),
            }
        recent14 = [days[day(o)] for o in range(-13, 1)]
        out[repo] = {
            "status": "ok",
            "updated_at": now,
            "daily": days,
            "views_14d": sum(r["views"] for r in recent14),
            "views_14d_uniques": sum(r["views_uniques"] for r in recent14),
            "clones_14d": sum(r["clones"] for r in recent14),
            "clones_14d_uniques": sum(r["clones_uniques"] for r in recent14),
            "referrers": [
                {"referrer": "github.com", "count": round(820 * scale), "uniques": round(310 * scale)},
                {"referrer": "news.ycombinator.com", "count": round(540 * scale), "uniques": round(380 * scale)},
                {"referrer": "v2ex.com", "count": round(410 * scale), "uniques": round(290 * scale)},
                {"referrer": "t.co", "count": round(295 * scale), "uniques": round(210 * scale)},
                {"referrer": "Google", "count": round(220 * scale), "uniques": round(165 * scale)},
            ],
            "paths": [
                {"path": f"/{repo}", "title": f"{repo}: README", "count": round(1240 * scale), "uniques": round(680 * scale)},
                {"path": f"/{repo}/releases", "title": "Releases", "count": round(410 * scale), "uniques": round(250 * scale)},
                {"path": f"/{repo}/issues", "title": "Issues", "count": round(185 * scale), "uniques": round(112 * scale)},
            ],
        }
    return out


def apple_subscriptions_state(app_id: str, through: int) -> dict:
    """Synthetic Apple SUBSCRIPTION + SUBSCRIPTION_EVENT connection state."""
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    days = {}
    events = {}
    active = 260
    for offset in range(max(START, through - 89), through + 1):
        active += RNG.randint(0, 3)
        trial = 24 + RNG.randint(-4, 6)
        days[day(offset)] = {
            app_id: {
                "active_paid": active,
                "free_trial": trial,
                "grace_period": RNG.randint(1, 4),
                "billing_retry": RNG.randint(2, 6),
                "products": [
                    {"name": "Plus monthly", "active_paid": round(active * 0.62), "free_trial": round(trial * 0.7)},
                    {"name": "Plus yearly", "active_paid": active - round(active * 0.62), "free_trial": trial - round(trial * 0.7)},
                ],
            }
        }
        events[day(offset)] = {
            app_id: {
                "subscribe": RNG.randint(2, 6),
                "trial_start": RNG.randint(3, 8),
                "trial_convert": RNG.randint(1, 5),
                "renew": RNG.randint(6, 14),
                "cancel": RNG.randint(0, 3),
                "refund": 1 if offset % 11 == 0 else 0,
            }
        }
    return {"permission_denied": False, "days": days, "events": events, "_updated_at": now}


def apple_finance_state(app_id: str) -> dict:
    """Synthetic Apple monthly finance settlements state."""
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    months = {}
    for m_idx in range(6, 0, -1):
        y, m = TODAY.year, TODAY.month - m_idx
        while m <= 0:
            m += 12
            y -= 1
        ym = f"{y:04d}-{m:02d}"
        period = {
            "period_start": date(y, m, 1).isoformat(),
            "period_end": date(y, m, monthrange(y, m)[1]).isoformat(),
        }
        months[ym] = {
            app_id: [
                {**period, "currency": "USD", "units": 180 + (6 - m_idx) * 14, "proceeds": round(790.0 + (6 - m_idx) * 62.5, 2)},
                {**period, "currency": "CNY", "units": 95 + (6 - m_idx) * 8, "proceeds": round(2180.0 + (6 - m_idx) * 190.0, 2)},
                {**period, "currency": "EUR", "units": 42 + (6 - m_idx) * 3, "proceeds": round(168.5 + (6 - m_idx) * 14.0, 2)},
            ]
        }
    return {"permission_denied": False, "months": months, "_updated_at": now}


def apple_subscriber_cohorts_state(app_id: str) -> dict:
    """Synthetic privacy-preserving Apple subscriber cohort retention & offer codes."""
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    cohorts = []
    for m_idx in range(6, 0, -1):
        y, m = TODAY.year, TODAY.month - m_idx
        while m <= 0:
            m += 12
            y -= 1
        ym = f"{y:04d}-{m:02d}"
        subs = 48 + (6 - m_idx) * 7
        paid = round(subs * 0.68)
        trials = round(subs * 0.82)
        conv = round(trials * 0.64)
        # Matured months count = m_idx (offset 0 .. m_idx - 1)
        curve_vals = [100.0, 81.2, 72.4, 66.8, 62.5, 59.1][:m_idx]
        cohorts.append({
            "cohort_month": ym,
            "subscribers": subs,
            "paid_subscribers": paid,
            "trial_starts": trials,
            "trial_converted": conv,
            "conversion_pct": round(conv / trials * 100, 1),
            "retention": curve_vals,
        })
    return {
        "permission_denied": False,
        "apps": {
            app_id: {
                "cohorts": cohorts,
                "offer_codes": [
                    {"code": "ORBIT50", "offer_name": "Launch 50% Off", "subscription": "Plus yearly", "redemptions": 46, "top_country": "US"},
                    {"code": "V2EXFREE", "offer_name": "Community 1-Month Trial", "subscription": "Plus monthly", "redemptions": 31, "top_country": "CN"},
                ],
                "total_subscribers": sum(c["subscribers"] for c in cohorts),
                "paid_subscribers": sum(c["paid_subscribers"] for c in cohorts),
            }
        },
        "_updated_at": now,
    }


def seed(args) -> None:
    data_dir = Path(args.data_dir).resolve()
    if data_dir.exists() and (not data_dir.is_dir() or any(data_dir.iterdir())):
        raise SystemExit("Point --data-dir at a new or empty directory.")
    os.environ["APPDIALS_DATA_DIR"] = str(data_dir)
    # Ignore database and key overrides from a real installation, including .env files.
    os.environ["APPDIALS_DATABASE_URL"] = ""
    os.environ["APPDIALS_SECRET_KEY"] = ""
    os.environ["APPDIALS_ADMIN_PASSWORD"] = args.password
    for name in list(os.environ):
        if name.startswith(("ASC_", "PLAY_", "GITHUB_", "BEEMETRICS_")):
            os.environ.pop(name)
    sys.path.insert(0, str(ROOT))
    sys.path.insert(0, str(ROOT / "packages" / "appdials_providers" / "src"))

    from src import bootstrap
    from src.database import SessionLocal
    from src.models import App, CollectorConfig, Connection, NotifyChannel, ReleaseEvent, Run, Series, Setting, Target
    from src.security import encrypt_credentials
    from src.services.dashboard.rebuild import rebuild_app

    for step in (bootstrap.ensure_master_key, bootstrap.ensure_db, bootstrap.ensure_admin):
        step()
    with SessionLocal() as db:
        db.add(Setting(key="sample_instance", value="true"))
        store = Connection(provider="apple", key="orbit", name="App Store Connect", credentials_enc="")
        studio = Connection(provider="apple", key="studio", name="Studio Account", credentials_enc="")
        google = Connection(provider="play", key="orbit", name="Google Play", credentials_enc="")
        github = Connection(provider="github", key="orbit", name="GitHub", credentials_enc="")
        side = Connection(provider="github", key="side", name="Side projects", credentials_enc="")
        apps = [App(key=key, name=name, sort=sort) for sort, (key, name) in enumerate((
            ("orbit-notes", "Orbit Notes"), ("inkwell", "Inkwell"),
            ("tide-tracker", "Tide Tracker"), ("hex-notes", "Hex Notes")))]
        db.add_all([store, studio, google, github, side, *apps])
        db.flush()
        orbit, inkwell, tide, hexnotes = apps
        bindings = [
            (orbit, store, "6400123456", None), (orbit, google, "com.orbitnotes.app", None),
            (orbit, github, "orbit-tools/orbit-notes", '{"main": true}'),
            (inkwell, studio, "6400987654", None), (tide, google, "com.tidetide.tracker", None),
            (hexnotes, side, "hexnotes/hex-notes", '{"main": true}'),
        ]
        db.add_all([Target(app_id=app.id, connection_id=conn.id, external_id=external, config=config)
                    for app, conn, external, config in bindings])
        if args.webhook:
            db.add(NotifyChannel(type="webhook", name="Local receiver",
                                 config_enc=encrypt_credentials({"url": args.webhook})))
        db.commit()
        # The sample marker blocks live collection across restarts. Keep the simulated
        # failure enabled so it appears in the same detector as a real incident.
        bootstrap.reconcile_collectors()
        db.query(CollectorConfig).update({CollectorConfig.enabled: False})
        failing = db.query(CollectorConfig).filter_by(connection_id=side.id, collector_key="github.repos").one()
        failing.enabled = True
        db.commit()
        failed = db.query(Target).filter_by(app_id=hexnotes.id).one().connection_id
        now = datetime.now(timezone.utc)
        db.add_all([Run(collector_key="github.repos", connection_id=failed, trace_id=uuid.uuid4().hex,
                        trigger="schedule", status="failed", started_at=now - timedelta(hours=6 * (1 - index)),
                        error="HTTP 403 API rate limit exceeded") for index in (0, 1)])

        orbit_downloads = {name: units + (41 if name >= day(-17) else 0)
                           for name, units in curve(START, -1, 58, .11, bumps=(-3, -64, -150)).items()}
        # Inkwell has sold fewer copies each day since a rival shipped a similar feature.
        inkwell_downloads = curve(START, -1, 128, .02, bumps=(-150,), slump=-10)
        orbit_installs = {name: units + (16 if name >= day(-3) else 0)
                          for name, units in curve(START, -5, 44, .03).items()}
        tide_installs = curve(START, -20, 132, .05)       # bulk reports arrive twenty days late

        states = [
            (None, "apple:orbit:sales_daily", sales("6400123456", orbit_downloads)),
            (None, "apple:orbit:subscriptions", apple_subscriptions_state("6400123456", -1)),
            (None, "apple:orbit:subscriber_cohorts", apple_subscriber_cohorts_state("6400123456")),
            (None, "apple:orbit:finance_monthly", apple_finance_state("6400123456")),
            (None, "apple:studio:sales_daily", sales("6400987654", inkwell_downloads)),
            (None, "apple:studio:subscriptions", apple_subscriptions_state("6400987654", -1)),
            (None, "apple:studio:subscriber_cohorts", apple_subscriber_cohorts_state("6400987654")),
            (None, "apple:studio:finance_monthly", apple_finance_state("6400987654")),
            *[(orbit.id, f"apple:orbit:6400123456:{name}", value) for name, value in ios_app(
                "orbit-notes", orbit_downloads, -1, [(-210, "2.1.0"), (-150, "2.2.0"), (-64, "2.3.0"), (-3, "2.4.0")], [
                    (-30, 5, "Exactly what I needed", "Folders, offline search and quick sync.", None),
                    (-21, 4, "Great, one wish", "Please add shared notebooks.", None),
                    # A release three days ago, followed by three low ratings, two on that version.
                    (-2, 2, "Notebook will not open", "One notebook keeps loading since updating.", "2.4.0"),
                    (-1, 1, "Sync hangs after the update", "Lists stay on Syncing after the 2.4.0 update.", "2.4.0"),
                    (-1, 2, "Widget disappeared", "The home screen widget is gone after the update.", None),
                ], 4.6, 920).items()],
            *[(inkwell.id, f"apple:studio:6400987654:{name}", value) for name, value in ios_app(
                "inkwell", inkwell_downloads, -1, [(-150, "3.1.2")], [
                    (-48, 5, "Lovely", "Calm writing with just enough structure.", None),
                    (-40, 4, "Good", "Export could be faster.", None),
                ], 4.8, 2310).items()],
            *[(orbit.id, f"play:orbit:com.orbitnotes.app:{name}", value) for name, value in play_app(
                "com.orbitnotes.app", orbit_installs, -5, 4.5, 1284, "50K+").items()],
            *[(tide.id, f"play:orbit:com.tidetide.tracker:{name}", value) for name, value in play_app(
                "com.tidetide.tracker", tide_installs, -20, 4.3, 964, "10K+").items()],
            (None, "github:orbit:repos", github_account({"orbit-tools/orbit-notes": 2480})),
            (None, "github:orbit:traffic", github_traffic({"orbit-tools/orbit-notes": 2480})),
            (None, "github:side:repos", github_account({"hexnotes/hex-notes": 412})),
        ]
        observed = now.isoformat()

        def dataset(records, through=None):
            return {"records": records, "latest": through, "state": "ok",
                    "observed_at": observed, "last_success": observed}

        apple_rows = [
            {"date": day(-3), "period": "daily", "variant": "detailed", "source": source,
             "campaign": campaign, "subscription": "Orbit Notes Pro", "territory": "US",
             "event_type": event, "count": events}
            for source, campaign, event, events in [
                ("App Store Search", "", "Trial Started", 24),
                ("Web Referrer", "ORBIT50", "Subscribed", 9),
                ("App Store Browse", "", "Renewal", 16),
            ]
        ]
        wf = {
            "workflow": "iOS & Android", "status": "completed", "conclusion": "success",
            "commit": "d0c7a4c43fd69ac8905256f960a9e6358c91a759", "head_branch": "main",
            "created_at": day(-3) + "T09:00:00Z",
        }
        states.extend([
            (orbit.id, "apple:orbit:6400123456:extended", {"_updated_at": observed, "datasets": {
                "apple_subscription_event": dataset(apple_rows, day(-3)),
                "apple_subscription_state": dataset([
                    {**row, "subscription_state": "Paid", "count": row["count"] * 12}
                    for row in apple_rows
                ], day(-3)),
                "apple_purchases_detail": dataset([
                    {**row, "product": "Orbit Notes Pro", "purchases": row["count"], "paying_users_in_row": row["count"],
                     "proceeds_usd": round(row["count"] * 4.25, 2)}
                    for row in apple_rows
                ], day(-3)),
                "apple_testflight": dataset([
                    {"version": "2.4.0", "build": "2401", "processing_state": "VALID", "uploaded_at": day(-7) + "T03:00:00Z"}
                ]),
                "apple_review_submissions": dataset([
                    {"version": "2.4.0", "status": "COMPLETE", "platform": "IOS", "submitted_at": day(-5) + "T10:00:00Z"}
                ]),
            }}),
            (orbit.id, "play:orbit:com.orbitnotes.app:extended", {"_updated_at": observed, "datasets": {
                "play_release_lifecycle": dataset([
                    {"track": "production", "release_name": "5.2.0", "version_codes": "520",
                     "lifecycle_state": "AVAILABLE", "observed_at": day(-4) + "T11:41:00Z"}
                ]),
                "play_subscription_catalog": dataset([
                    {"product_id": "orbit_pro", "base_plan_id": "monthly", "state": "ACTIVE", "currency": "USD"}
                ]),
            }}),
            (orbit.id, "play:orbit:com.orbitnotes.app:vitals_extended", {"_updated_at": observed, "datasets": {
                "play_vitals_crashRateMetricSet_versionCode": dataset([
                    {"date": day(-5), "versionCode": "520", "userPerceivedCrashRate": 0.004, "distinctUsers": 1270},
                    {"date": day(-5), "versionCode": "518", "userPerceivedCrashRate": 0.002, "distinctUsers": 2500},
                ], day(-5)),
            }}),
            (None, "github:orbit:extended", {"orbit-tools/orbit-notes": {"_updated_at": observed, "datasets": {
                "github_actions": dataset([wf], day(-3)),
                "github_release_assets": dataset([
                    {"tag": "v2.4.0", "platform": "Android APK", "asset": "orbit-2.4.0.apk", "downloads": 2048},
                    {"tag": "v2.4.0", "platform": "macOS", "asset": "orbit-2.4.0.dmg", "downloads": 742},
                ]),
            }}}),
        ])
        db.add_all([Series(key=key, payload=json.dumps(value), app_id=app_id) for app_id, key, value in states])
        db.add_all([
            ReleaseEvent(app_id=orbit.id, source="all", event_date=TODAY - timedelta(days=17),
                         kind="launch", title="Show HN & V2EX Launch",
                         note="Shared v2.3 offline sync demo on HN and V2EX"),
            ReleaseEvent(app_id=orbit.id, source="all", event_date=TODAY - timedelta(days=5),
                         kind="campaign", title="Winter 50% Promo (ORBIT50)",
                         note="Annual plan launch promotion"),
        ])
        db.commit()
        for app in apps:
            rebuild_app(db, app)
    print(f"Seeded {len(apps)} fictional apps into {data_dir}")
    print("Live collection and connection tests are disabled in this sample.")
    if args.serve:
        import uvicorn
        print(f"Sample instance: http://127.0.0.1:{args.serve}")
        uvicorn.run("server:app", host="127.0.0.1", port=args.serve)


if __name__ == "__main__":
    seed(parse_args())
