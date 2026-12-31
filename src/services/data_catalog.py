"""Per-app coverage of official reports and locally archived detail."""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import date, datetime, timezone
from math import isfinite
from typing import Iterable

from sqlalchemy import func, or_

from appdials_providers import COLLECTORS

from ..models import App, BoardPayload, CollectorConfig, Connection, PlatformEvent, Run, Target
from .data_import import imported_datasets
from .dashboard.build import _daily_downloads
from .dashboard.reader import StateReader


FRESHNESS_COLLECTORS = ("apple.sales", "apple.analytics", "play.gcs_reports", "play.reviews", "github.repos")
EXTENDED_STORES = {
    "apple.extended": ("extended",),
    "apple.win_back": ("win_back",),
    "play.gcs_reports": ("gcs_extended",),
    "play.vitals": ("vitals_extended",),
    "play.publisher": ("extended",),
    "play.rtdn": ("rtdn_extended",),
    "github.extended": ("extended",),
}


def app_collectors(db, app: App) -> list[CollectorConfig]:
    targets = (db.query(Target).join(Connection)
               .filter(Target.app_id == app.id, Target.enabled.is_(True), Connection.enabled.is_(True))
               .order_by(Target.id).all())
    # Match StateReader's first active store binding and all linked GitHub repos.
    primary: dict[str, Target] = {}
    connections: set[int] = set()
    for target in targets:
        if target.connection.provider == "github":
            connections.add(target.connection_id)
        else:
            primary.setdefault(target.connection.provider, target)
    if apple := primary.get("apple"):
        connections.add(apple.connection_id)
    return (db.query(CollectorConfig)
            .filter(CollectorConfig.collector_key.in_(COLLECTORS),
                    or_(CollectorConfig.connection_id.in_(connections),
                        CollectorConfig.target_id.in_([target.id for target in primary.values()])))
            .order_by(CollectorConfig.target_id.is_not(None), CollectorConfig.collector_key, CollectorConfig.id)
            .all())


def _run_maps(db, configs: list[CollectorConfig]) -> tuple[dict, dict]:
    target_ids = [c.target_id for c in configs if c.target_id is not None]
    conn_ids = [c.connection_id for c in configs if c.connection_id is not None]
    scoped = db.query(func.max(Run.id)).filter(
        or_(Run.target_id.in_(target_ids), Run.target_id.is_(None) & Run.connection_id.in_(conn_ids)),
    ).group_by(Run.collector_key, Run.target_id, Run.connection_id)

    def get_map(query):
        return {(run.collector_key, run.target_id, run.connection_id if run.target_id is None else None): run
                for run in db.query(Run).filter(Run.id.in_(query.scalar_subquery()))}

    return get_map(scoped), get_map(scoped.filter(Run.status == "ok"))


def _json(payload: str | None) -> dict:
    try:
        value = json.loads(payload) if payload else {}
    except ValueError:
        return {}
    return value if isinstance(value, dict) else {}


def _business_date(value) -> str | None:
    if not isinstance(value, str):
        return None
    candidate = value[:10]
    try:
        date.fromisoformat(candidate if len(candidate) == 10 else f"{candidate}-01")
    except ValueError:
        return None
    return candidate


def _latest(values: Iterable) -> str | None:
    return max((day for value in values if (day := _business_date(value))), default=None)


def _baseline_watermarks(db, reader: StateReader) -> dict:
    health = db.query(BoardPayload.payload).filter_by(app_id=reader.app.id, board_key="health").scalar()
    platform = {"iOS": "apple", "Android": "play", "GitHub": "github"}
    latest = {(platform.get(row.get("platform")), row.get("key")): _business_date(row.get("latest"))
              for row in _json(health).get("freshness", [])}
    subscriptions = reader.conn("apple", "subscriptions", {}) or {}
    finance = reader.conn("apple", "finance_monthly", {}) or {}
    commerce = reader.target("play", "commerce", {}) or {}
    vitals = reader.target("play", "vitals", {}) or {}
    traffic = reader.conn("github", "traffic", {}) or {}
    latest.update({
        ("apple", "subscriptions"): _latest(day for day, value in (subscriptions.get("days") or {}).items()
                                             if isinstance(value, dict) and value.get(reader.apple_id)),
        ("apple", "finance_monthly"): _latest(day for day, value in (finance.get("months") or {}).items()
                                              if isinstance(value, dict) and value.get(reader.apple_id)),
        ("play", "commerce"): _latest(row.get("date") for row in commerce.get("daily") or []),
        ("play", "subscriptions_daily"): _latest(row.get("date") for row in commerce.get("subscriptions_daily") or []),
        ("play", "vitals"): _latest(row.get("date") for row in vitals.get("vitals_daily") or []),
        ("github", "traffic"): _latest(day for repo in traffic.values() for day in (repo.get("daily") or {})),
    })
    return latest


def _extended(reader: StateReader, collector: str) -> dict[str, list[tuple[str | None, dict]]]:
    provider = COLLECTORS[collector].provider
    datasets = defaultdict(list)
    for state_key in EXTENDED_STORES.get(collector, ()):
        if collector == "apple.win_back":
            state = reader.conn("apple", state_key, {}) or {}
            if state and reader.apple_id:
                records = (state.get("apps") or {}).get(reader.apple_id) or []
                status = state.get("state") or "waiting"
                datasets["apple_win_back_eligibility"].append((None, {
                    "state": "waiting" if status == "ok" and not records else status,
                    "latest": _latest(row.get("date") for row in records),
                    "records": records,
                    "observed_at": state.get("checked_at"),
                    "last_success": state.get("last_success"),
                    "detail": state.get("detail") or (None if records else "No Win-back report rows for this app"),
                }))
            continue
        if provider == "github":
            states = reader.conn("github", state_key, {}) or {}
        else:
            state = reader.target(provider, state_key, {}) or {}
            states = {None: state}
        for target, state in states.items():
            for key, item in (state.get("datasets") or {}).items():
                if isinstance(item, dict):
                    datasets[key].append((target, item))
    return datasets


def _run_time(run: Run | None) -> str | None:
    if run is None:
        return None
    value = run.finished_at or run.started_at
    return value.replace(tzinfo=timezone.utc).isoformat()


def _dataset_status(parts: list[tuple[str | None, dict]]) -> str:
    states = {item.get("state") for _, item in parts}
    for status in ("partial", "error", "denied", "rate_limited"):
        if status in states:
            return "partial" if "ok" in states else status
    for status in ("ok", "waiting", "unsupported"):
        if status in states:
            return status
    return "waiting"


def _normalized_series(reader: StateReader) -> dict[str, dict[str, list]]:
    """Already projected board series that can be shown as dated detail rows."""
    apple = reader.target("apple", "analytics_series", {}) or {}
    play = reader.target("play", "series", {}) or {}
    commerce = reader.target("play", "commerce", {}) or {}
    vitals = reader.target("play", "vitals", {}) or {}
    archives = {
        "apple.sales": {"downloads_daily": _daily_downloads(reader, reader.apple_id)},
        "apple.analytics": {key: apple.get(key) or [] for key in (
            "sessions_daily", "install_delete_daily", "discovery_daily", "opt_in_daily",
        )},
        "play.gcs_reports": {key: play.get(key) or [] for key in (
            "installs_daily", "store_traffic_daily", "ratings_daily", "crashes_daily",
        )} | {"commerce": commerce.get("daily") or [],
              "subscriptions_daily": commerce.get("subscriptions_daily") or []},
        "play.vitals": {"vitals": vitals.get("vitals_daily") or []},
    }
    traffic = reader.conn("github", "traffic", {}) or {}
    archives["github.repos"] = {"traffic": [
        {"repository": repo, "date": day, **values}
        for repo, state in traffic.items() for day, values in sorted((state.get("daily") or {}).items(), reverse=True)
        if isinstance(values, dict)
    ]}
    return archives


def load_catalog(db, app: App, configs: list[CollectorConfig] | None = None):
    reader = StateReader(db, app)
    configs = app_collectors(db, app) if configs is None else configs
    attempted, succeeded = _run_maps(db, configs)
    baseline = _baseline_watermarks(db, reader)
    normalized = _normalized_series(reader)
    by_collector: dict[str, list[CollectorConfig]] = defaultdict(list)
    for config in configs:
        by_collector[config.collector_key].append(config)

    entries = []
    for key, group in by_collector.items():
        spec = COLLECTORS[key]
        scope = [(key, c.target_id, c.connection_id) for c in group]
        last = max((attempted[k] for k in scope if k in attempted), key=lambda run: run.id, default=None)
        success = max((succeeded[k] for k in scope if k in succeeded), key=lambda run: run.id, default=None)
        parts_by_key = _extended(reader, key)
        can_refresh = any(c.enabled for c in group)
        lines = {line.key: (line.name, line.expected_lag_days) for line in spec.produces}
        for data_key in parts_by_key:
            lines.setdefault(data_key, (data_key, None))
        for data_key, (label, expected) in lines.items():
            parts = parts_by_key.get(data_key, [])
            latest = (_latest(item.get("latest") for _, item in parts) if parts
                      else baseline.get((spec.provider, data_key)))
            status = _dataset_status(parts)
            if not can_refresh:
                status = "disabled"
            elif not parts:
                if last and last.status in ("failed", "running", "partial"):
                    status = last.status
                elif last and _json(last.stats).get("permission_denied"):
                    status = "denied"
                elif latest:
                    status = "ok"
            if status == "ok" and latest and len(latest) == 10 and expected is not None:
                if (datetime.now(timezone.utc).date() - date.fromisoformat(latest)).days > expected:
                    status = "late"
            details = [item["detail"] for _, item in parts if isinstance(item.get("detail"), str)]
            info = {
                "id": f"{key}:{data_key}", "key": data_key, "provider": spec.provider, "collector": key,
                "name": label, "status": status, "through": latest, "expected_lag_days": expected,
                "last_checked": max((stamp for _, item in parts
                                     if (stamp := item.get("observed_at") or item.get("checked_at"))),
                                    default=_run_time(last)),
                "last_success": max((item["last_success"] for _, item in parts if item.get("last_success")),
                                    default=None) if parts else _run_time(success),
                "run_id": last.id if last else None, "rebuild_status": last.rebuild_status if last else None,
                "can_refresh": can_refresh, "mode": "api",
                "record_count": sum(len(item.get("records") or []) for _, item in parts),
                "detail": " · ".join(dict.fromkeys(details))[:500] or (last.error if last else None),
            }
            cached = normalized.get(key, {}).get(data_key) or []
            if not parts and cached:
                info["record_count"] = len(cached)
                parts = [(None, {"records": cached})]
            entries.append((info, parts))
    entries.extend(imported_datasets(db, app, reader))
    entries.extend(_event_datasets(db, app))
    return entries


def _event_datasets(db, app: App):
    definitions = (
        ("apple", "app_store_connect", "apple_connect_events", "App Store Connect 状态事件"),
        ("apple", "app_store_server", "apple_server_events", "App Store 购买与订阅事件"),
        ("github", "github", "github_events", "GitHub 仓库事件"),
    )
    for provider, source, key, name in definitions:
        targets = (db.query(Target).join(Connection)
                   .filter(Target.app_id == app.id, Target.enabled.is_(True),
                           Connection.enabled.is_(True), Connection.provider == provider)
                   .all())
        if not targets:
            continue
        label_by_id = {target.id: target.external_id for target in targets}
        query = (db.query(PlatformEvent)
                 .filter(PlatformEvent.source == source, PlatformEvent.target_id.in_(label_by_id))
                 .order_by(PlatformEvent.occurred_at.desc(), PlatformEvent.id.desc()))
        events = query.limit(1000).all()
        rows = [
            {
                "date": event.occurred_at.date().isoformat(), "event": event.kind,
                "target": label_by_id[event.target_id],
                **{key: value for key, value in _json(event.payload).items() if key != "delivery_fingerprint"},
            }
            for event in events
        ]
        through = events[0].occurred_at.date().isoformat() if events else None
        success = (max(event.received_at for event in events).replace(tzinfo=timezone.utc).isoformat()
                   if events else None)
        info = {
            "id": f"event:{key}", "key": key, "provider": provider, "collector": None, "mode": "event",
            "name": name, "status": "ok" if events else "waiting", "through": through,
            "last_checked": success, "last_success": success, "run_id": None, "rebuild_status": None,
            "expected_lag_days": None, "can_refresh": False, "record_count": len(rows),
            "detail": "Showing the latest 1,000 events." if len(rows) == 1000 else None,
        }
        yield info, [(None, {"records": rows})]


def dataset_rows(parts: list[tuple[str | None, dict]]) -> list[dict]:
    """The common archive exposes normalized scalar values and source labels."""
    rows = []
    for target, item in parts:
        for source in item.get("records") or []:
            if not isinstance(source, dict):
                continue
            values = {key: value for key, value in source.items()
                      if isinstance(key, str) and len(key) <= 100 and key[:1].isalnum()
                      and (value is None or isinstance(value, (str, int))
                           or isinstance(value, float) and isfinite(value))}
            if target:
                values["repository"] = target
            if values:
                rows.append(values)
    return rows
