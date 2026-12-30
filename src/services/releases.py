"""Compare rollout periods using the same source data as the dashboards."""

from __future__ import annotations

import json
import math
from collections import Counter
from datetime import date, timedelta

from .. import _paths  # noqa: F401
from appdials_providers.play.parse import parse_vitals

from ..config import get_settings
from ..models import NotifyChannel, ReleaseDelivery, ReleaseEvent
from .dashboard.build import _daily_downloads, _releases
from .dashboard.insights import ReleaseSeries, _period, release_catalog, review_items
from .dashboard.reader import StateReader

CHECKPOINTS = (1, 3, 7, 14)
_PLAY_TRACK_PRIORITY = ("production", "beta", "alpha", "internal")


def _numeric_value(raw: object) -> int | float | None:
    if raw is None or isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    try:
        val = float(raw)
    except (TypeError, ValueError):
        return None
    return val if math.isfinite(val) else None


def _play_rollout_for_version(tracks_state: dict, version: str) -> dict | None:
    """Match a Google Play release across tracks (production -> beta -> alpha -> internal)."""
    target = str(version or "").strip()
    if not target or not isinstance(tracks_state, dict):
        return None
    raw_tracks = tracks_state.get("tracks")
    if not isinstance(raw_tracks, list):
        return None

    priority = {name: idx for idx, name in enumerate(_PLAY_TRACK_PRIORITY)}
    ordered_tracks = sorted(
        (t for t in raw_tracks if isinstance(t, dict) and str(t.get("track") or "").strip()),
        key=lambda t: priority.get(str(t.get("track") or "").strip().lower(), len(priority)),
    )
    for track_entry in ordered_tracks:
        track_name = str(track_entry.get("track") or "").strip()
        releases = track_entry.get("releases")
        if not isinstance(releases, list):
            continue
        for rel in releases:
            if not isinstance(rel, dict):
                continue
            raw_codes = (
                rel.get("version_codes")
                if rel.get("version_codes") is not None
                else rel.get("versionCodes")
            )
            codes = [
                str(c).strip()
                for c in (raw_codes or [])
                if c is not None and str(c).strip() != ""
            ]
            name = str(rel.get("name") or "").strip()
            if target in codes or (name and name == target):
                frac_raw = (
                    rel.get("user_fraction")
                    if "user_fraction" in rel
                    else rel.get("userFraction")
                )
                frac_val = _numeric_value(frac_raw)
                return {
                    "track": track_name,
                    "name": str(rel.get("name") or ""),
                    "version_codes": codes,
                    "status": str(rel.get("status") or ""),
                    "user_fraction": float(frac_val) if frac_val is not None else None,
                }
    return None


def _ios_app_event_markers(sf_state: dict, first: str, last: str) -> list[dict]:
    """Build synthetic read-only event markers for Apple In-App Events inside [first, last]."""
    raw_events = sf_state.get("app_events") if isinstance(sf_state, dict) else None
    if not isinstance(raw_events, list):
        return []
    markers: list[dict] = []
    for item in raw_events:
        if not isinstance(item, dict):
            continue
        start_day = _valid_iso_date(item.get("start_date"))
        if start_day is None:
            continue
        day_str = start_day.isoformat()
        if not (first <= day_str <= last):
            continue
        ref_name = str(item.get("reference_name") or item.get("name") or "").strip() or "In-App Event"
        badge_or_state = str(item.get("badge") or item.get("state") or "").strip()
        markers.append({
            "id": None,
            "source": "ios",
            "date": day_str,
            "kind": "app_event",
            "title": ref_name,
            "note": badge_or_state,
            "readonly": True,
        })
    markers.sort(key=lambda m: (m["date"], m["title"]))
    return markers


def _valid_iso_date(raw: object) -> date | None:
    if not isinstance(raw, str) or len(raw) < 10:
        return None
    try:
        parsed = date.fromisoformat(raw[:10])
    except ValueError:
        return None
    return parsed if 1900 <= parsed.year < 9999 else None


def _phased_releases(versions_state: dict) -> dict[str, dict]:
    """Map Apple version strings to their phased_release metadata."""
    apps = (versions_state or {}).get("apps") or {}
    rows = [row for items in apps.values() if isinstance(items, list)
            for row in items if isinstance(row, dict)]
    has_ios = any(row.get("platform") == "IOS" for row in rows)
    out: dict[str, dict] = {}
    for row in rows:
        if has_ios and row.get("platform") not in ("IOS", None):
            continue
        version = row.get("version")
        pr = row.get("phased_release")
        if not version or not isinstance(pr, dict):
            continue
        existing = out.get(version)
        if existing is None or (not existing.get("id") and pr.get("id")):
            out[version] = {
                "id": pr.get("id"),
                "state": pr.get("state"),
                "start_date": pr.get("start_date"),
                "current_day": pr.get("current_day"),
                "pause_duration": pr.get("pause_duration"),
            }
    return out


def _apple_diagnostics_for_version(diag_state: dict, version: str) -> dict:
    """Return version-matched Apple diagnostic signatures and metrics (with top-5 fallback)."""
    raw_sigs = [s for s in ((diag_state or {}).get("signatures") or []) if isinstance(s, dict)]
    raw_sigs.sort(key=lambda s: (-(float(s.get("weight") or 0)), str(s.get("id") or "")))
    target = str(version).strip()
    matched_sigs = [s for s in raw_sigs if str(s.get("version") or "").strip() == target]
    if matched_sigs:
        signatures = matched_sigs
        version_matched = True
    else:
        signatures = raw_sigs[:5]
        version_matched = False

    raw_metrics = [m for m in ((diag_state or {}).get("metrics") or []) if isinstance(m, dict)]
    matched_metrics = [m for m in raw_metrics if str(m.get("version") or "").strip() == target]
    if matched_metrics:
        metrics = matched_metrics
        metrics_version_matched = True
    else:
        metrics = raw_metrics[:5]
        metrics_version_matched = False

    return {
        "signatures": signatures,
        "metrics": metrics,
        "version_matched": version_matched,
        "metrics_version_matched": metrics_version_matched,
        "permission_denied": bool((diag_state or {}).get("permission_denied")),
    }


def _play_issue_matches_version(issue: dict, version: str) -> bool:
    target = str(version).strip()
    if not target:
        return False
    first_v = str(issue.get("first_version") or "").strip()
    last_v = str(issue.get("last_version") or "").strip()
    if target in (first_v, last_v):
        return True
    if target.isdigit() and first_v.isdigit() and last_v.isdigit():
        return int(first_v) <= int(target) <= int(last_v)
    return False


def _play_error_issues_for_version(vitals_state: dict, version: str) -> tuple[list[dict], bool]:
    """Return version-matched Play error_issues, falling back to top 5 by affected users/reports."""
    state = vitals_state if isinstance(vitals_state, dict) else {}
    raw_issues = state.get("error_issues")
    if not isinstance(raw_issues, list) and state.get("errorIssues"):
        raw_issues = parse_vitals(state).get("error_issues")
    issues = [item for item in (raw_issues or []) if isinstance(item, dict)]
    issues.sort(
        key=lambda item: (
            -(int(item.get("distinct_users") or 0)),
            -(int(item.get("error_reports") or 0)),
            str(item.get("id") or ""),
        )
    )
    matched = [item for item in issues if _play_issue_matches_version(item, version)]
    if matched:
        return matched, True
    return issues[:5], False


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
        self._vitals = state.target("play", "vitals", {}) if source == "play" else {}
        self._play_tracks = state.target("play", "tracks", {}) if source == "play" else {}
        self._diagnostics = state.target("apple", "diagnostics", {}) if source == "ios" else {}
        self._storefront_experiments = (
            state.target("apple", "storefront_experiments", {}) if source == "ios" else {}
        )
        self.phased_releases = (
            _phased_releases(state.target("apple", "versions", {}))
            if source == "ios"
            else {}
        )
        crash_rates = _vitals_crash_rates(self._vitals) if source == "play" else {}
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

    def phased_release(self, version: str) -> dict | None:
        if self.source != "ios":
            return None
        return self.phased_releases.get(version)

    def play_rollout(self, version: str) -> dict | None:
        if self.source != "play":
            return None
        return _play_rollout_for_version(self._play_tracks, version)

    def _phased_start_date(self, version: str) -> date | None:
        pr = self.phased_release(version)
        return _valid_iso_date(pr.get("start_date")) if pr else None

    def anchor(self, version):
        watch = self.watch(version)
        if watch and watch.rollout_date:
            return watch.rollout_date
        pr_date = self._phased_start_date(version)
        if pr_date is not None:
            return pr_date
        return date.fromisoformat(self.entries[version]["date"])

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
        pr_info = self.phased_release(version)
        pr_date = self._phased_start_date(version)
        if watch and watch.rollout_date:
            date_source = "manual"
        elif pr_date is not None:
            date_source = "phased_release"
        elif self.source == "ios":
            date_source = "version_created"
        else:
            date_source = "first_seen"

        play_rollout = self.play_rollout(version)
        diagnostics = (
            _apple_diagnostics_for_version(self._diagnostics, version)
            if self.source == "ios"
            else None
        )
        if self.source == "play":
            error_issues, error_issues_matched = _play_error_issues_for_version(self._vitals, version)
        else:
            error_issues, error_issues_matched = [], False

        events = self.db.query(ReleaseEvent).filter(
            ReleaseEvent.app_id == self.app.id,
            ReleaseEvent.source.in_([self.source, "all"]),
            ReleaseEvent.event_date.between(date.fromisoformat(first), date.fromisoformat(last)),
        ).order_by(ReleaseEvent.event_date, ReleaseEvent.id)
        events_out = [event_out(event) for event in events]
        if self.source == "ios":
            events_out.extend(_ios_app_event_markers(self._storefront_experiments, first, last))
        result = {
            "source": self.source, "version": version, "state": row.get("state"),
            "date": start.isoformat(), "observed_date": row["date"], "date_source": date_source,
            "observed_timestamp": row.get("observed_timestamp"),
            "phased_release": pr_info,
            "play_rollout": play_rollout,
            "diagnostics": diagnostics,
            "error_issues": error_issues,
            "error_issues_version_matched": error_issues_matched,
            "timezone": self.timezone(version), "note": watch.note if watch else "",
            "days": before_days + after_days, "before": before, "after": after, "previous": previous_period,
            "overlaps": overlaps, "weekday_mismatch": bool(previous and previous[0].weekday() != start.weekday()),
            "reviews": self.series.feedback(first, last, version),
            "breakdown": self.series.breakdown(after_days),
            "coverage": {"before": before["metric_coverage"], "after": after["metric_coverage"],
                         **({"previous": previous_period["after"]["metric_coverage"]} if previous_period else {})},
            "events": events_out,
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
    return {
        "id": event.id,
        "source": event.source,
        "date": event.event_date.isoformat(),
        "kind": event.kind,
        "title": event.title,
        "note": event.note,
    }


def _event_metric_series(db, app) -> dict[str, dict[str, int | float]]:
    """Load per-day attribution series across iOS, Play, and GitHub for an app."""
    state = StateReader(db, app)

    ios_downloads: dict[str, int | float] = {}
    for row in _daily_downloads(state, state.apple_id):
        if not isinstance(row, dict):
            continue
        day = row.get("date")
        val = _numeric_value(row.get("value"))
        if isinstance(day, str) and val is not None:
            ios_downloads[day] = val

    play_installs: dict[str, int | float] = {}
    play_series = state.target("play", "series", {}) or {}
    if isinstance(play_series, dict):
        for row in play_series.get("installs_daily") or []:
            if not isinstance(row, dict):
                continue
            day = row.get("date")
            val = _numeric_value(row.get("installs"))
            if isinstance(day, str) and val is not None:
                play_installs[day] = val

    ios_proceeds_usd: dict[str, int | float] = {}
    analytics = state.target("apple", "analytics_series", {}) or {}
    if isinstance(analytics, dict):
        for row in analytics.get("purchases_daily") or []:
            if not isinstance(row, dict):
                continue
            day = row.get("date")
            val = _numeric_value(row.get("proceeds_usd"))
            if isinstance(day, str) and val is not None:
                ios_proceeds_usd[day] = val

    github_views: dict[str, int | float] = {}
    gh_traffic = state.conn("github", "traffic", {}) or {}
    if state.main_repo and isinstance(gh_traffic, dict):
        repo_traffic = gh_traffic.get(state.main_repo)
        daily_traffic = repo_traffic.get("daily") if isinstance(repo_traffic, dict) else None
        if isinstance(daily_traffic, dict):
            for day, entry in daily_traffic.items():
                if not isinstance(day, str) or not isinstance(entry, dict):
                    continue
                val = _numeric_value(entry.get("views"))
                if val is not None:
                    github_views[day] = val

    return {
        "ios_downloads": ios_downloads,
        "play_installs": play_installs,
        "ios_proceeds_usd": ios_proceeds_usd,
        "github_views": github_views,
    }


def _window_attribution(
    series_by_metric: dict[str, dict[str, int | float]],
    event_date: date,
    k: int,
) -> dict[str, dict]:
    before_days = [(event_date - timedelta(days=offset)).isoformat() for offset in range(k, 0, -1)]
    after_days = [(event_date + timedelta(days=offset)).isoformat() for offset in range(k)]
    out: dict[str, dict] = {}
    for metric, values in series_by_metric.items():
        if not values:
            continue
        before_vals = [values[d] for d in before_days if d in values]
        after_vals = [values[d] for d in after_days if d in values]
        before_cov = len(before_vals)
        after_cov = len(after_vals)
        if before_cov == 0 and after_cov == 0:
            continue
        complete = before_cov == k and after_cov == k
        before_sum = round(sum(before_vals), 2) if before_cov > 0 else None
        after_sum = round(sum(after_vals), 2) if after_cov > 0 else None
        delta_pct = (
            round((after_sum / before_sum - 1) * 100, 1)
            if complete and before_sum is not None and before_sum > 0 and after_sum is not None
            else None
        )
        out[metric] = {
            "before": before_sum,
            "after": after_sum,
            "before_cov": before_cov,
            "after_cov": after_cov,
            "complete": complete,
            "delta_pct": delta_pct,
        }
    return out


def app_events_with_attribution(db, app) -> list[dict]:
    """Return all ReleaseEvents for an app (newest first) with honest +3d/+7d lift attribution."""
    rows = (
        db.query(ReleaseEvent)
        .filter(ReleaseEvent.app_id == app.id)
        .order_by(ReleaseEvent.event_date.desc(), ReleaseEvent.id.desc())
        .all()
    )
    if not rows:
        return []
    series_by_metric = _event_metric_series(db, app)
    return [
        {
            **event_out(ev),
            "attribution": {
                "d3": _window_attribution(series_by_metric, ev.event_date, 3),
                "d7": _window_attribution(series_by_metric, ev.event_date, 7),
            },
        }
        for ev in rows
    ]
