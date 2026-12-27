"""App-scoped, allowlisted exports from the same series used by the dashboards."""

from __future__ import annotations

import csv
import io
import json
from datetime import date, timedelta

from .dashboard.build import _daily_downloads, _purchases, _stars_history
from .dashboard.reader import StateReader

MONEY_FIELDS = (
    "purchases", "refunds", "sales_usd", "proceeds_usd",
    "adjustment_sales_usd", "adjustment_proceeds_usd", "partial_refund_usd", "complete",
)


def export_rows(reader: StateReader, start: date, end: date, dataset: str):
    """Read the selected series together. The row iterator only touches in-memory data."""
    first, last = start.isoformat(), end.isoformat()
    key = reader.app.key
    analytics = reader.target("apple", "analytics_series", {})
    purchases = _purchases(analytics)
    if dataset == "products":
        fields = ("product_id", "name", *MONEY_FIELDS)
        complete = {row["date"]: row["complete"] for row in purchases["daily"]}

        def products():
            for row in purchases["products"]:
                day = row["date"]
                if first <= day <= last:
                    values = {field: row.get(field) for field in fields}
                    values["complete"] = complete.get(day, False)
                    yield {"app": key, "date": day, **values}

        return ("app", "date", *fields), products()

    play = reader.target("play", "series", {})
    stars = _stars_history(reader, reader.conn("github", "repos", {}))
    columns = []
    values = {}

    def add(rows, prefix: str, *fields: str):
        names = [prefix + field for field in fields]
        columns.extend(names)
        for row in rows or []:
            day = row["date"]
            if first <= day <= last:
                target = values.setdefault(day, {})
                for name, field in zip(names, fields):
                    target[name] = row.get(field)

    add(_daily_downloads(reader, reader.apple_id), "ios_", "value", "redownloads", "updates")
    add(analytics.get("discovery_daily"), "ios_", "impressions", "page_views")
    add(analytics.get("sessions_daily"), "ios_", "sessions", "max_unique")
    add(analytics.get("install_delete_daily"), "ios_", "install", "delete", "reinstall")
    add(analytics.get("crashes_daily"), "ios_", "crashes")
    add(purchases["daily"], "ios_", *MONEY_FIELDS)
    add(play.get("installs_daily"), "play_", "installs", "uninstalls", "upgrades", "active_devices")
    add(play.get("store_traffic_daily"), "play_", "visitors", "acquisitions", "conversion_pct")
    add(play.get("ratings_daily"), "play_", "daily_avg", "total_avg")
    add(play.get("crashes_daily"), "play_", "crashes", "anrs", "rate_pct")
    add(stars, "github_", "value")
    labels = {"ios_value": "ios_downloads", "ios_max_unique": "ios_active_devices_lower_bound",
              "ios_complete": "ios_purchases_complete", "play_daily_avg": "play_rating_daily",
              "play_total_avg": "play_rating_total", "play_rate_pct": "play_crash_rate_pct",
              "github_value": "github_stars"}
    names = [labels.get(column, column) for column in columns]

    def daily():
        for offset in range((end - start).days + 1):
            day = (start + timedelta(days=offset)).isoformat()
            row = values.get(day, {})
            yield {"app": key, "date": day, **{name: row.get(column) for name, column in zip(names, columns)}}

    return ("app", "date", *names), daily()


def _cell(value):
    # App keys and store-supplied product names are text, even in a spreadsheet.
    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@")):
        return "'" + value
    return value


def encode_rows(columns, rows, fmt: str):
    """Bound the encoded buffer even for a multi-year export."""
    out = io.StringIO()
    if fmt == "csv":
        writer = csv.writer(out)
        writer.writerow(columns)
    else:
        out.write("[")
    for index, row in enumerate(rows):
        if fmt == "csv":
            writer.writerow(_cell(row[column]) for column in columns)
        else:
            if index:
                out.write(",")
            out.write(json.dumps(row, ensure_ascii=False))
        if out.tell() >= 65536:
            yield out.getvalue()
            out.seek(0)
            out.truncate()
    if fmt == "json":
        out.write("]\n")
    yield out.getvalue()
