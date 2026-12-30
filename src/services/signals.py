"""Signals that need attention across every app.

One detector feeds three readers: the instant alerts in automation.monitor (what
changed since the last check), the All apps page and the daily brief (what is
worth reading now). Detection rules live here only, so all three describe the
same data the same way.

A signal is a plain dict:
  key        stable identifier. Alert state is diffed on it, so it must not
             change while the problem stays the same.
  category   crash | review | collection | delay | growth | backup
  level      alert (act on it) or notice (worth knowing)
  apps       keys of the apps it belongs to; empty for instance-wide problems
  href       evidence page inside the dashboard, without the leading "#"
  text_zh / text_en   one sentence, rendered here rather than by the channel

Dates are ISO strings. Reports lag by different amounts per platform, so every
window ends on a reported day instead of on today.
"""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlencode

from ..models import App, BoardPayload, CollectorConfig, Connection, Run, Setting, Target
from .dashboard.insights import LAGS, review_items
from .dashboard.reader import StateReader

CRASH, REVIEW, COLLECTION, DELAY, GROWTH, BACKUP = (
    "crash", "review", "collection", "delay", "growth", "backup")

# Reading order: what blocks the data or hurts users comes before what is merely notable.
BRIEF_ORDER = (COLLECTION, BACKUP, CRASH, REVIEW, DELAY, GROWTH)
LABELS = {
    COLLECTION: ("Collection", "采集问题"),
    BACKUP: ("Backups", "备份"),
    CRASH: ("Crashes", "崩溃异常"),
    REVIEW: ("Low ratings", "低分评论"),
    DELAY: ("Delayed data", "数据延迟"),
    GROWTH: ("Changes", "增长变化"),
}

# Freshness rows and stored alert texts are Chinese; this is their English.
METRIC_LABELS = {
    "每日下载（销售报告）": "Daily downloads",
    "会话 / DAU": "Sessions / DAU",
    "安装与删除": "Installs and deletions",
    "展示与产品页浏览": "Impressions and page views",
    "分享数据同意率": "Analytics opt-in rate",
    "装机 / 活跃设备": "Installs / active devices",
    "获客漏斗": "Acquisition funnel",
    "评分": "Ratings",
    "评论同步": "Reviews",
    "崩溃": "Crashes",
    "仓库快照": "Repository snapshot",
}

# Weekly changes worth a line: metric, store, longest useful delay, labels, evidence board.
WEEKS = (
    ("downloads", "ios", LAGS["apple", "downloads_daily"], "iOS downloads", "iOS 下载", "/trends"),
    ("installs", "play", LAGS["play", "installs_daily"], "Play installs", "Play 安装", "/play-installs"),
    ("crashes", "play", LAGS["play", "crashes_daily"], "Play crashes", "Play 崩溃", "/play-stability"),
)
REVIEW_BOARDS = {"ios": "/reputation", "play": "/play-ratings"}
RATING_WEEKS = (
    ("ios_rating_week", "ios", LAGS["apple", "ratings"], "/reputation"),
    ("play_rating_week", "play", LAGS["play", "ratings_daily"], "/play-ratings"),
)
GLOBAL_APP_KEY = "_global"
# A release is recent while a 14-day observation window can still include today.
RELEASE_DAYS = 14
# One push stays readable on a phone lock screen; the page lists everything.
MAX_LINES = 8


def _store(source: str) -> str:
    return "App Store" if source == "ios" else "Google Play"


def is_ack_active(entry, now: datetime | None = None) -> bool:
    """True when an acknowledgment entry is permanent or has not yet expired."""
    if not entry:
        return False
    if isinstance(entry, str):
        return True
    if not isinstance(entry, dict):
        return False
    until = entry.get("mute_until")
    if not until:
        return True
    try:
        expires = datetime.fromisoformat(until)
    except (TypeError, ValueError):
        return False
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=timezone.utc)
    current = now or datetime.now(timezone.utc)
    if current.tzinfo is None:
        current = current.replace(tzinfo=timezone.utc)
    return current < expires


def _load_setting_json(db, key: str, default):
    row = db.get(Setting, key)
    if not row or not row.value:
        return default
    try:
        return json.loads(row.value)
    except ValueError:
        return default


_RULE_FIELDS = {
    "enabled", "channel_id", "low_rating_max", "instant_low_rating",
    "crash_rate_pct", "crash_min_count", "crash_multiplier",
    "download_drop_pct", "growth_min_base", "review_rating_drop",
    "late_report_alert",
}


def _to_rule_dict(value) -> dict:
    if value is None:
        return {}
    if hasattr(value, "model_dump"):
        return value.model_dump()
    return dict(value) if isinstance(value, dict) else {}


def _extract_app_rules(raw) -> tuple[dict, dict[str, dict]]:
    """Normalize AlertRules, {apps: ...}, {app_key: rule}, or flat threshold dict."""
    if raw is None:
        return {}, {}
    data = _to_rule_dict(raw)
    if "apps" in data and isinstance(data["apps"], dict):
        default_rule = _to_rule_dict(data.get("defaults"))
        per_app = {k: _to_rule_dict(v) for k, v in data["apps"].items()}
        return default_rule, per_app
    if any(k in _RULE_FIELDS for k in data):
        return {k: v for k, v in data.items() if k in _RULE_FIELDS}, {}
    return {}, {k: _to_rule_dict(v) for k, v in data.items() if isinstance(v, dict) or hasattr(v, "model_dump")}


def _rule_for_app(app_key: str, default_rule: dict, per_app: dict[str, dict],
                  extra_default: dict, extra_per_app: dict[str, dict]) -> dict:
    merged = dict(default_rule)
    if app_key in per_app:
        merged.update(per_app[app_key])
    if extra_default:
        merged.update(extra_default)
    if app_key in extra_per_app:
        merged.update(extra_per_app[app_key])
    return merged


def _signal_acked(signal: dict, acks: dict[str, dict]) -> bool:
    if not acks:
        return False
    candidates = {signal["alert_key"]}
    if signal.get("category") == DELAY and signal.get("apps"):
        candidates.add(f"delays:{signal['apps'][0]}")
    elif signal.get("category") == COLLECTION and signal.get("connection") is not None:
        candidates.add(f"collectors:{signal['connection']}:{signal.get('kind', 'failed')}")
    if any(f"{GLOBAL_APP_KEY}:{ck}" in acks for ck in candidates):
        return True
    apps = signal.get("apps") or []
    if not apps:
        return False
    return all(any(f"{app_key}:{ck}" in acks for ck in candidates) for app_key in apps)


def utc_today() -> date:
    """The clock every "how late is this report" check uses.

    Report dates and the dashboards' own lag figures are counted in UTC days. On a
    server east of UTC the local date is already tomorrow for a few hours after
    local midnight, which would call every report a day late: before 08:00 in
    Asia/Shanghai the GitHub snapshot's UTC day key still says yesterday.
    """
    return datetime.now(timezone.utc).date()


def _signal(key, category, text_zh, text_en, href, *, apps=(), order=-1, source=None,
            level="alert", size=1.0, **details) -> dict:
    return {"key": key, "alert_key": key, "category": category, "level": level, "apps": list(apps),
            "order": order, "source": source, "href": href, "text_zh": text_zh, "text_en": text_en,
            "size": size, **details}


# ── detection ───────────────────────────────────────────────────────────


def collector_runs(db):
    """Yield (config, connection, target, last two runs) for every scheduled collector."""
    for config in db.query(CollectorConfig).filter_by(enabled=True):
        target = db.get(Target, config.target_id) if config.target_id else None
        conn = target.connection if target else db.get(Connection, config.connection_id)
        if not conn or not conn.enabled or (target and not (target.enabled and target.app.enabled)):
            continue
        runs = (db.query(Run).filter(Run.collector_key == config.collector_key,
                                    Run.connection_id == conn.id, Run.target_id == config.target_id,
                                    Run.trigger != "replay",
                                    Run.status.in_(("ok", "failed", "partial")))
                .order_by(Run.id.desc()).limit(2).all())
        yield config, conn, target, runs


def connection_apps(db, conn) -> list[App]:
    """Enabled apps that read from an account-level collector, in display order."""
    return (db.query(App).join(Target, Target.app_id == App.id)
            .filter(Target.connection_id == conn.id, Target.enabled.is_(True),
                    App.enabled.is_(True))
            .distinct().order_by(App.sort, App.id).all())


def _collector_signals(db, order: dict[int, int]) -> list[dict]:
    out = []
    for config, conn, target, runs in collector_runs(db):
        scope = f"{target.app.name} · {target.external_id}" if target else conn.name
        label = f"{scope} · {config.collector_key}"
        apps = [target.app] if target else connection_apps(db, conn)
        href = "/admin/runs?" + urlencode({"collector": config.collector_key})
        shared = {"apps": [app.key for app in apps], "order": order.get(apps[0].id, -1) if apps else -1,
                  "collector": config.collector_key, "connection": conn.id, "connection_name": conn.name}
        if len(runs) == 2 and all(run.status in ("failed", "partial") for run in runs):
            out.append(_signal(f"collector:{config.id}", COLLECTION, f"{label} 连续失败",
                               f"{label} failed repeatedly", href, kind="failed", **shared))
        if runs and runs[0].rebuild_status == "failed":
            out.append(_signal(f"build:{config.id}", COLLECTION, f"{label} 看板重建失败",
                               f"{label} dashboard rebuild failed", href, kind="rebuild", **shared))
    return out


def load_slices(db, keys=("meta", "health", "overview")) -> dict[int, dict[str, dict]]:
    """Board slices of every enabled app, keyed by app id then board."""
    out: dict[int, dict[str, dict]] = {}
    rows = (db.query(BoardPayload).join(App, App.id == BoardPayload.app_id)
            .filter(App.enabled.is_(True), BoardPayload.board_key.in_(keys)))
    for row in rows:
        try:
            out.setdefault(row.app_id, {})[row.board_key] = json.loads(row.payload)
        except ValueError:
            continue
    return out


def _delay_signals(app, health, today, order, rule: dict | None = None) -> list[dict]:
    """Reports later than their platform usually needs to publish them."""
    if rule and not rule.get("late_report_alert", True):
        return []
    out = []
    for row in (health or {}).get("freshness") or []:
        if not row.get("latest") or "expected" not in row:
            continue
        lag = (today - date.fromisoformat(row["latest"])).days
        if lag <= row["expected"]:
            continue
        expected, metric = row["expected"], row["metric"]
        out.append(_signal(
            f"late:{app.id}:{row['key']}", DELAY,
            f"{app.name} · {metric} 滞后 {lag} 天（预期 {expected} 天）",
            f"{app.name} · {METRIC_LABELS.get(metric, metric)} · Delay {lag} days (expected {expected})",
            f"/health?{urlencode({'app': app.key})}", apps=[app.key], order=order, level="notice",
            app_name=app.name, size=lag - expected, lag_days=lag, expected=expected,
            metric_name=metric, latest=row["latest"]))
    return out


def _growth_signals(app, meta, today, order, rule: dict | None = None) -> list[dict]:
    out = []
    summary = (meta or {}).get("summary") or {}
    rule = rule or {}
    crash_min = int(rule.get("crash_min_count", 3))
    crash_mult = float(rule.get("crash_multiplier", 2.0))
    min_base = int(rule.get("growth_min_base", 10))
    drop_pct = rule.get("download_drop_pct")
    for metric, source, lag, label_en, label_zh, board in WEEKS:
        week = summary.get(metric)
        if not week or week["current"] is None or week["previous"] is None:
            continue
        if (today - date.fromisoformat(week["end"])).days > lag:
            continue  # the change belongs to a week nobody can act on any more
        now, prev = week["current"], week["previous"]
        delta = week.get("delta")
        if metric == "crashes":
            unusual = now >= max(crash_min, prev * crash_mult)
        elif drop_pct is not None:
            unusual = prev >= min_base and delta is not None and delta <= -float(drop_pct)
        else:
            unusual = prev >= min_base and abs(delta or 0) >= 30
        if not unusual:
            continue
        out.append(_signal(
            f"{app.id}:{metric}", CRASH if metric == "crashes" else GROWTH,
            f"{app.name} · {label_zh} {prev} → {now}（7 天对比，截至 {week['end']}）",
            f"{app.name} · {label_en} {prev} → {now} (7 days ending {week['end']})",
            f"{board}?{urlencode({'app': app.key})}", apps=[app.key], order=order, source=source,
            level="alert" if metric == "crashes" else "notice",
            size=now / prev if metric == "crashes" and prev else abs(delta or 0),
            metric=metric, current=now, previous=prev, delta=delta, end=week["end"]))
    return out


def _crash_rate_signal(app, reader: StateReader, meta, today, order,
                       rule: dict | None = None) -> dict | None:
    threshold = (rule or {}).get("crash_rate_pct")
    if threshold is None:
        return None
    threshold = float(threshold)
    lag = LAGS["play", "crashes_daily"]
    play_series = reader.target("play", "series", {})
    rows = [r for r in (play_series.get("crashes_daily") or [])
            if r.get("date") and r.get("rate_pct") is not None]
    rate = None
    end = None
    if rows:
        end = max(r["date"] for r in rows)
        try:
            end_date = date.fromisoformat(end)
        except ValueError:
            return None
        if (today - end_date).days > lag:
            return None
        start = (end_date - timedelta(days=6)).isoformat()
        recent = [float(r["rate_pct"]) for r in rows if start <= r["date"] <= end]
        if recent:
            rate = max(recent)
    else:
        summary = (meta or {}).get("summary") or {}
        crashes = summary.get("crashes") or {}
        active = summary.get("play_active") or {}
        if (crashes.get("current") is not None and crashes.get("end")
                and active.get("current")):
            try:
                end_date = date.fromisoformat(crashes["end"])
            except ValueError:
                return None
            if (today - end_date).days <= lag:
                rate = round((crashes["current"] / 7.0) / active["current"] * 100, 3)
                end = crashes["end"]
    if rate is None or rate < threshold:
        return None
    return _signal(
        f"{app.id}:crash_rate", CRASH,
        f"{app.name} · Play 崩溃率 {rate:.2f}%（阈值 {threshold:g}%，截至 {end}）",
        f"{app.name} · Play crash rate {rate:.2f}% (threshold {threshold:g}%, ending {end})",
        f"/play-stability?{urlencode({'app': app.key})}", apps=[app.key], order=order,
        source="play", level="alert", size=rate / threshold if threshold > 0 else rate or 1.0,
        metric="crash_rate", rate_pct=round(rate, 3), threshold=threshold, end=end)


def _rating_drop_signals(app, meta, today, order, rule: dict | None = None) -> list[dict]:
    threshold = (rule or {}).get("review_rating_drop")
    if threshold is None:
        return []
    threshold = float(threshold)
    summary = (meta or {}).get("summary") or {}
    out = []
    for field, source, lag, board in RATING_WEEKS:
        week = summary.get(field)
        if (not week or week.get("current") is None or week.get("previous") is None
                or not week.get("end")):
            continue
        try:
            if (today - date.fromisoformat(week["end"])).days > lag:
                continue
        except ValueError:
            continue
        now_val, prev_val = float(week["current"]), float(week["previous"])
        drop = round(prev_val - now_val, 4)
        if drop < threshold:
            continue
        out.append(_signal(
            f"{app.id}:rating_drop:{source}", REVIEW,
            f"{app.name} · {_store(source)} 评分下降 {prev_val:.2f} → {now_val:.2f}（7 天对比，截至 {week['end']}）",
            f"{app.name} · {_store(source)} rating dropped {prev_val:.2f} → {now_val:.2f} (7 days ending {week['end']})",
            f"{board}?{urlencode({'app': app.key})}", apps=[app.key], order=order,
            source=source, level="alert", size=drop,
            metric=field, current=now_val, previous=prev_val, drop=round(drop, 2),
            threshold=threshold, end=week["end"]))
    return out


def _recent_release(releases, source, today):
    """The newest release whose observation window can still include today."""
    for row in releases or []:
        if row.get("source") != source:
            continue
        try:
            age = (today - date.fromisoformat(row["date"])).days
        except (KeyError, ValueError):
            continue
        if 0 <= age < RELEASE_DAYS:
            return row, age
    return None, None


def review_group(app, source, items, releases, today, order) -> dict | None:
    """One line per app and store; each review stays reachable in `items`."""
    if not items:
        return None
    count = len(items)
    release, age = _recent_release(releases, source, today)
    matched = []
    href = f"{REVIEW_BOARDS[source]}?{urlencode({'app': app.key})}"
    if release:
        # App Store reviews carry a marketing version, Play reviews a version code.
        field = "version" if source == "ios" else "code"
        matched = [item for item in items
                   if item["date"] >= release["date"] and item.get(field) == release["version"]]
        if matched:
            # The observation lists the window before and after the rollout. Pick the
            # shortest one that still reaches today so no new review falls outside it.
            href = "/releases?" + urlencode({
                "app": app.key, "source": source, "version": release["version"],
                "window": 7 if age <= 6 else 14, "evidence": "reviews"})
    line_zh = f"近 7 天新增 {count} 条低分评论"
    line_en = f"{count} new low rating{'' if count == 1 else 's'} in the last 7 days"
    if matched:
        line_zh += f"，其中 {len(matched)} 条来自 {release['version']}（{release['date']} 发版）"
        line_en += f", {len(matched)} of them on {release['version']} (released {release['date']})"
    return _signal(
        f"reviews:{app.id}:{source}", REVIEW,
        f"{app.name} · {_store(source)} · {line_zh}", f"{app.name} · {_store(source)} · {line_en}",
        href, apps=[app.key], order=order, source=source, size=count,
        app_id=app.id, app_name=app.name, count=count,
        items=[{**item, "source": source} for item in items],
        release=({"version": release["version"], "date": release["date"],
                  "matched": len(matched)} if release else None))


def _app_review_items(apple: dict, play: dict, max_rating: int = 2) -> list[dict]:
    if max_rating == 2:
        return review_items(apple, play)
    out = []
    for source, data in (("ios", apple), ("play", play)):
        for key, r in (data.get("reviews") or {}).items():
            day = (r.get("created") or r.get("submitted") or "")[:10]
            if day and 0 < (r.get("rating") or 0) <= max_rating:
                out.append({"source": source, "id": key, "date": day, "rating": r["rating"],
                            "title": r.get("title"), "text": r.get("body") or r.get("text"),
                            "version": r.get("app_version"), "code": r.get("version_code"),
                            "device": r.get("device")})
    return sorted(out, key=lambda r: r["date"], reverse=True)


def _review_groups(db, app, overview, today, order, rule: dict | None = None,
                   *, reader: StateReader | None = None) -> list[dict]:
    max_rating = max(1, min(5, int((rule or {}).get("low_rating_max", 2))))
    reader = reader or StateReader(db, app)
    reviews = _app_review_items(reader.target("apple", "reviews", {}),
                                reader.target("play", "reviews", {}),
                                max_rating=max_rating)
    start, end = (today - timedelta(days=6)).isoformat(), today.isoformat()
    recent: dict[str, list[dict]] = {"ios": [], "play": []}
    for review in reviews:
        if start <= review["date"] <= end:
            recent[review["source"]].append(review)
    releases = (overview or {}).get("recent_releases") or []
    return [group for source in ("ios", "play")
            if (group := review_group(app, source, recent[source], releases, today, order))]


def _backup_signal(db) -> dict | None:
    row = db.get(Setting, "backup_history")
    try:
        history = json.loads(row.value) if row and row.value else []
    except ValueError:
        history = []
    if not history or history[0].get("ok"):
        return None
    from .automation import _english_alert  # automation owns the wording and imports this module

    error = history[0].get("error") or ""
    return _signal("backup", BACKUP, error, _english_alert(error), "/admin/system")


def ordered_apps(db) -> list[App]:
    return db.query(App).filter(App.enabled.is_(True)).order_by(App.sort, App.id).all()


def delay_signals(db, today: date | None = None, *, rules=None) -> list[dict]:
    """Only the delayed reports; the doctor and the monitor ask for these alone."""
    today = today or utc_today()
    slices = load_slices(db, ("health",))
    default_rule, per_app = _extract_app_rules(rules) if rules is not None else ({}, {})
    return [signal for index, app in enumerate(ordered_apps(db))
            for signal in _delay_signals(
                app, slices.get(app.id, {}).get("health"), today, index,
                _rule_for_app(app.key, default_rule, per_app, {}, {}))]


def collect(db, today: date | None = None, *, apps=None, slices=None,
            rules=None, thresholds=None, now: datetime | None = None) -> list[dict]:
    """Every signal that is true right now, in brief reading order."""
    today = today or utc_today()
    apps = apps if apps is not None else ordered_apps(db)
    order = {app.id: index for index, app in enumerate(apps)}
    slices = slices if slices is not None else load_slices(db)
    raw_rules = rules if rules is not None else _load_setting_json(db, "alert_rules", {})
    default_rule, per_app = _extract_app_rules(raw_rules)
    extra_default, extra_per_app = _extract_app_rules(thresholds)
    raw_acks = _load_setting_json(db, "alert_acks", {})
    check_now = now or datetime.now(timezone.utc)
    active_acks = {k: v for k, v in raw_acks.items() if is_ack_active(v, check_now)} if isinstance(raw_acks, dict) else {}

    signals = _collector_signals(db, order)
    for index, app in enumerate(apps):
        app_rule = _rule_for_app(app.key, default_rule, per_app, extra_default, extra_per_app)
        boards = slices.get(app.id, {})
        reader = StateReader(db, app)
        signals += _delay_signals(app, boards.get("health"), today, index, app_rule)
        signals += _growth_signals(app, boards.get("meta"), today, index, app_rule)
        crash_rate = _crash_rate_signal(app, reader, boards.get("meta"), today, index, app_rule)
        if crash_rate:
            signals.append(crash_rate)
        signals += _rating_drop_signals(app, boards.get("meta"), today, index, app_rule)
        signals += _review_groups(db, app, boards.get("overview"), today, index, app_rule, reader=reader)
    backup = _backup_signal(db)
    if backup:
        signals.append(backup)
    for signal in signals:
        signal["acked"] = _signal_acked(signal, active_acks)
    return sorted(signals, key=reading_order)


def reading_order(signal: dict) -> tuple:
    return (BRIEF_ORDER.index(signal["category"]), -signal["size"],
            signal["order"], signal["key"])


def to_incidents(signals: list[dict]) -> dict[str, str]:
    """The alert monitor's view: one stable key and Chinese sentence per incident.

    Review groups become one incident per review so that each stays visible in
    the saved alert state and resolves on its own.
    """
    out = {}
    for signal in signals:
        if signal["category"] == REVIEW and "items" in signal:
            for item in signal["items"]:
                # The monitor groups new alerts by app and store using this sentence.
                out[f"review:{signal['app_id']}:{signal['source']}:{item['id']}"] = signal["app_name"]
        else:
            out[signal["key"]] = signal["text_zh"]
    return out


# ── digest ──────────────────────────────────────────────────────────────


def _merge(signals: list[dict]) -> list[dict]:
    """Collapse signals with one cause into a single line.

    One expired App Store key fails five collectors per app and one late bulk
    report delays four feeds. Each stays a separate incident for the alert
    monitor, but the brief reports the cause once and keeps the parts as children.
    """
    out, buckets = [], {}
    for signal in signals:
        if signal["category"] == COLLECTION:
            cause = ("collectors", signal["connection"], signal["kind"])
        elif signal["category"] == DELAY:
            cause = ("delays", signal["apps"][0])
        else:
            out.append(signal)
            continue
        buckets.setdefault(cause, []).append(signal)
    for (name, owner, *_), group in buckets.items():
        # One name per cause whether it has one part or several today, so a line that
        # grows from one late feed to three is still recognised as the same line tomorrow.
        first = group[0]
        key = (f"collectors:{owner}:{first['kind']}" if name == "collectors"
               else f"delays:{owner}")
        if len(group) == 1:
            out.append({**first, "key": key, "alert_key": key})
        elif name == "collectors":
            keys = "、".join(signal["collector"] for signal in group)
            names = ", ".join(signal["collector"] for signal in group)
            count = len(group)
            if first["kind"] == "failed":
                text_zh = f"{first['connection_name']} · {count} 个采集器连续失败：{keys}"
                text_en = f"{first['connection_name']} · {count} collectors failing: {names}"
            else:
                text_zh = f"{first['connection_name']} · {count} 个采集器的看板重建失败：{keys}"
                text_en = (f"{first['connection_name']} · {count} collectors with a failed "
                           f"dashboard rebuild: {names}")
            out.append({**first, "key": key, "alert_key": key, "children": group,
                        "acked": all(child.get("acked", False) for child in group),
                        "size": sum(signal["size"] for signal in group),
                        "text_zh": text_zh, "text_en": text_en})
        else:
            # Name the feed that is the most overdue beyond what its platform promises.
            worst = max(group, key=lambda signal: (signal["size"], signal["lag_days"]))
            out.append({**worst, "key": key, "alert_key": key, "children": group,
                        "acked": all(child.get("acked", False) for child in group),
                        "size": sum(signal["size"] for signal in group),
                        "text_zh": (f"{first['app_name']} · {len(group)} 项数据延迟 · {worst['metric_name']} "
                                    f"滞后 {worst['lag_days']} 天（预期 {worst['expected']} 天）"),
                        "text_en": (f"{first['app_name']} · {len(group)} delayed reports · "
                                    f"{METRIC_LABELS.get(worst['metric_name'], worst['metric_name'])} "
                                    f"{worst['lag_days']} days behind (expected {worst['expected']})")})
    return sorted(out, key=reading_order)


def digest(signals: list[dict], *, limit: int | None = None) -> dict:
    """What the page shows and the push renders: merged, grouped and ordered.

    With a limit, `hidden` counts the lines that did not fit into the message.
    """
    items = _merge(signals)
    shown, hidden = items[:limit] if limit else items, items[limit:] if limit else []
    groups = []
    for category in BRIEF_ORDER:
        members = [signal for signal in shown if signal["category"] == category]
        if members:
            groups.append({"category": category, "label_zh": LABELS[category][1],
                           "label_en": LABELS[category][0], "items": members})
    return {"total": len(items), "hidden": len(hidden), "groups": groups,
            "alert_count": sum(signal["level"] == "alert" for signal in items),
            "notice_count": sum(signal["level"] == "notice" for signal in items)}


def render(summary: dict, lang: str, today: date) -> tuple[str, str]:
    """Title and body for a push channel. One sentence per line, no review text."""
    zh = lang.lower().startswith("zh")
    title = (f"AppDials · 每日简报 · {today:%m}月{today:%d}日" if zh
             else f"AppDials · Daily brief · {today:%b} {today.day}")
    lines = []
    for group in summary["groups"]:
        lines.append(f"{group['label_zh' if zh else 'label_en']} · {len(group['items'])}")
        for signal in group["items"]:
            days = signal.get("days", 1)        # set by the sender from earlier briefs
            suffix = (f"（第 {days} 天）" if zh else f" (day {days})") if days > 1 else ""
            lines.append(f"· {signal['text_zh' if zh else 'text_en']}{suffix}")
    if summary["hidden"]:
        lines.append(f"另有 {summary['hidden']} 项，详见 AppDials" if zh
                     else f"And {summary['hidden']} more in AppDials")
    return title, "\n".join(lines) or ("今天没有需要处理的提醒。" if zh else "Nothing needs attention today.")
