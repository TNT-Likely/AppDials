"""Compare rollout periods using the same source data as the dashboards."""

from __future__ import annotations

import json
import math
from collections import Counter
from datetime import date, timedelta

from ..config import get_settings
from ..models import NotifyChannel, ReleaseDelivery, ReleaseEvent
from .dashboard.build import _daily_downloads, _releases
from .dashboard.insights import ReleaseSeries, _period, release_catalog, review_items
from .dashboard.reader import StateReader

CHECKPOINTS = (1, 3, 7, 14)


def _vitals_crash_rates(vitals):
    """Read Play's daily users and crash rates as a separate source from CSV counts."""
    rates = {}
    for row in (vitals.get("crashRateMetricSet") or {}).get("rows") or []:
        if row.get("dimensions") or row.get("aggregationPeriod", "DAILY") != "DAILY":
            continue
        start = row.get("startTime") or {}
        metrics = {m.get("metric"): (m.get("decimalValue") or {}).get("value")
                   for m in row.get("metrics") or []}
        try:
            day = date(start["year"], start["month"], start["day"]).isoformat()
            rate = float(metrics.get("crashRate"))
            users = float(metrics.get("distinctUsers"))
        except (KeyError, TypeError, ValueError):
            continue
        if 0 <= rate <= 1 and math.isfinite(users) and users > 0:
            rates[day] = (100 * rate, users)
    return rates


class ReleaseObservations:
    def __init__(self, db, app, source):
        self.db = db
        self.app = app
        self.source = source
        state = StateReader(db, app)
        self.external_id = state.apple_id if source == "ios" else state.play_package
        self.watches = state.release_watches()
        play = state.target("play", "series", {}) if source == "play" else {}
        analytics = state.target("apple", "analytics_series", {}) if source == "ios" else {}
        daily = _daily_downloads(state, state.apple_id) if source == "ios" else []
        catalog, devices = release_catalog(_releases(state) if source == "ios" else [], play)
        feedback = review_items(
            state.target("apple", "reviews", {}) if source == "ios" else {},
            state.target("play", "reviews", {}) if source == "play" else {},
        )
        crash_rates = _vitals_crash_rates(state.target("play", "vitals", {})) if source == "play" else {}
        self.series = ReleaseSeries(source, daily, analytics, play, devices, feedback, crash_rates)
        self.countries = ({r["date"]: r.get("by_country") for r in daily}
                          if source == "ios" else play.get("install_country_daily") or {})
        self.entries = {}
        for row in catalog[source]:
            self.entries[row["version"]] = row

    def observed(self, version):
        return self.entries.get(version)

    def watch(self, version):
        return self.watches.get((self.source, version))

    def anchor(self, version):
        watch = self.watch(version)
        return watch.rollout_date if watch and watch.rollout_date else date.fromisoformat(self.entries[version]["date"])

    def timezone(self, version):
        watch = self.watch(version)
        return watch.timezone if watch else get_settings().timezone

    def compare(self, version, days, *, include_settings=True):
        row = self.entries[version]
        start = self.anchor(version)
        before_days = self.series.points(start - timedelta(days=days), days, version)
        after_days = self.series.points(start, days, version)
        first, last = before_days[0]["date"], after_days[-1]["date"]
        before = _period(before_days, detailed=True)
        after = _period(after_days, detailed=True)
        dates = sorted((self.anchor(v), v) for v in self.entries if v != version)
        overlaps = [v for day, v in dates if first <= day.isoformat() <= last]
        previous = next(((day, v) for day, v in reversed(dates) if day < start), None)
        previous_period = None
        if previous:
            prior_date, prior_version = previous
            prior_days = self.series.points(prior_date, days, prior_version)
            previous_period = {
                "version": prior_version, "date": prior_date.isoformat(),
                "after": _period(prior_days, detailed=True),
                "overlaps": [v for day, v in [*dates, (start, version)]
                             if v != prior_version and prior_days[0]["date"] <= day.isoformat() <= prior_days[-1]["date"]],
            }
        watch = self.watch(version)
        date_source = ("manual" if watch and watch.rollout_date
                       else "version_created" if self.source == "ios" else "first_seen")
        events = self.db.query(ReleaseEvent).filter(
            ReleaseEvent.app_id == self.app.id, ReleaseEvent.source == self.source,
            ReleaseEvent.event_date.between(date.fromisoformat(first), date.fromisoformat(last)),
        ).order_by(ReleaseEvent.event_date, ReleaseEvent.id)
        result = {
            "source": self.source, "version": version, "state": row.get("state"),
            "date": start.isoformat(), "observed_date": row["date"], "date_source": date_source,
            "observed_timestamp": row.get("observed_timestamp"),
            "timezone": self.timezone(version), "note": watch.note if watch else "",
            "days": before_days + after_days, "before": before, "after": after, "previous": previous_period,
            "overlaps": overlaps, "weekday_mismatch": bool(previous and previous[0].weekday() != start.weekday()),
            "reviews": self.series.feedback(first, last, version),
            "breakdown": self.series.breakdown(after_days),
            "coverage": {"before": before["metric_coverage"], "after": after["metric_coverage"],
                         **({"previous": previous_period["after"]["metric_coverage"]} if previous_period else {})},
            "events": [event_out(event) for event in events],
            "attribution": self._attribution(before_days, after_days, before, after),
        }
        if include_settings:
            channels = self.db.query(NotifyChannel).filter_by(enabled=True).order_by(NotifyChannel.id)
            result["channels"] = [{"id": channel.id, "name": channel.name} for channel in channels]
            result["notification"] = {
                "channel_id": watch.channel_id if watch else None,
                "checkpoints": json.loads(watch.checkpoint_days) if watch else [],
                "send_correction": watch.send_correction if watch else False,
            }
            deliveries = (self.db.query(ReleaseDelivery).filter_by(watch_id=watch.id, anchor_date=start)
                          .order_by(ReleaseDelivery.created_at, ReleaseDelivery.id) if watch else [])
            result["deliveries"] = [
                {"days": d.days, "correction": d.correction, "status": d.status,
                 "created_at": d.created_at.isoformat() + "Z"}
                for d in deliveries
            ]
        return result

    def _attribution(self, before_days, after_days, before, after):
        previous_count, current_count = before["count"], after["count"]
        delta = current_count - previous_count if current_count is not None and previous_count is not None else None
        previous_visits, visits = before["impressions"], after["impressions"]
        previous_acquired, acquired = before["acquisitions"], after["acquisitions"]
        traffic, conversion = None, None
        # Play visitors and acquisitions share a listing report and population.
        # Apple downloads and impressions describe different report populations.
        if self.source == "play" and previous_visits and visits and previous_acquired is not None and acquired is not None:
            previous_rate = previous_acquired / previous_visits
            traffic = round((visits - previous_visits) * previous_rate, 2)
            conversion = round(acquired - previous_acquired - traffic, 2)

        previous_regions = self._regions(before_days)
        regions = self._regions(after_days)
        rows = []
        if delta is not None and previous_regions is not None and regions is not None:
            rows = [{"name": name, "before": previous_regions[name], "after": regions[name],
                     "delta": regions[name] - previous_regions[name]}
                    for name in sorted(previous_regions.keys() | regions.keys())]
            rows.sort(key=lambda row: -abs(row["delta"]))
        return {
            "traffic": traffic, "conversion": conversion, "unclassified": delta if self.source == "ios" else None,
            "traffic_delta": visits - previous_visits if visits is not None and previous_visits is not None else None,
            "conversion_delta_pp": (round(after["conversion"] - before["conversion"], 2)
                                    if after["conversion"] is not None and before["conversion"] is not None else None),
            "territories": rows[:20],
            "territory_unclassified": delta - sum(r["delta"] for r in rows[:20]) if delta is not None else None,
        }

    def _regions(self, points):
        total = Counter()
        for point in points:
            values = self.countries.get(point["date"])
            if not isinstance(values, dict) and point["count"] != 0:
                return None
            total.update(values or {})
        return total


def event_out(event):
    return {"id": event.id, "date": event.event_date.isoformat(), "kind": event.kind,
            "title": event.title, "note": event.note}
