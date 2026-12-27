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
    return {
        "versions": {"apps": {"App": [
            {"version": version, "state": "READY_FOR_SALE", "platform": "IOS", "id": f"v{index}",
             "created": f"{day(offset)}T10:00:00Z"}
            for index, (offset, version) in enumerate(releases)]}},
        "reviews": {"reviews": {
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
        "analytics_series": {
            "sessions_daily": daily(START, through, lambda o: {
                "sessions": round(units(o) * 11 + 900 + RNG.randint(-120, 120)),
                "duration": round(units(o) * 46000), "max_unique": round(units(o) * 5.2)}),
            "active_aging": daily(START, through, lambda o: {
                "1-3 days": round(units(o) * .5), "4-7 days": round(units(o) * .4),
                "8-14 days": round(units(o) * .9), "15-30 days": round(units(o) * 1.6),
                "31+ days": round(units(o) * 6.5)}),
            "discovery_daily": daily(START, through, lambda o: {
                "impressions": round(units(o) * 7.5), "page_views": round(units(o) * 1.5)}),
            "install_delete_daily": daily(START, through, lambda o: {
                "install": units(o), "delete": round(units(o) * .11), "reinstall": round(units(o) * .02)}),
            "crashes_daily": daily(START, through, lambda o: {"crashes": RNG.randint(3, 9)}),
            "crash_days_by_version": {day(offset): {"latest": RNG.randint(1, 4), "older": RNG.randint(0, 3)}
                                      for offset in range(START, through + 1)},
            "opt_in_daily": daily(START, through, lambda o: {
                "downloading": units(o), "opting_in": round(units(o) * .27)}),
            **commerce(key, downloads),
            "purchases_complete_days": [day(offset) for offset in range(START, through + 1)],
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
    }


def github_account(repos: dict[str, int]) -> dict:
    """Repository snapshots for the last thirty days, growing by a star every few days."""
    now = datetime.now(timezone.utc).replace(microsecond=0).isoformat()
    history = {day(offset): {repo: {"stars": stars + offset // 3} for repo, stars in repos.items()}
               for offset in range(-29, 1)}
    latest = {repo: {"stars": stars, "forks": round(stars * .084), "watchers": round(stars * .03),
                     "open_issues": round(stars * .015), "pushed_at": now, "license": "AGPL-3.0",
                     "release_downloads_total": stars * 7, "collected_at": now}
              for repo, stars in repos.items()}
    return {"latest": latest, "history": history}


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
    from src.models import App, CollectorConfig, Connection, NotifyChannel, Run, Series, Setting, Target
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
        failing = db.query(CollectorConfig).filter_by(connection_id=side.id).one()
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
            (None, "apple:studio:sales_daily", sales("6400987654", inkwell_downloads)),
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
            (None, "github:side:repos", github_account({"hexnotes/hex-notes": 412})),
        ]
        db.add_all([Series(key=key, payload=json.dumps(value), app_id=app_id) for app_id, key, value in states])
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
