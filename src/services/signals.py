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
# A release is recent while a 14-day observation window can still include today.
RELEASE_DAYS = 14
# One push stays readable on a phone lock screen; the page lists everything.
MAX_LINES = 8


def _store(source: str) -> str:
    return "App Store" if source == "ios" else "Google Play"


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
    return {"key": key, "category": category, "level": level, "apps": list(apps), "order": order,
            "source": source, "href": href, "text_zh": text_zh, "text_en": text_en,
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


def _delay_signals(app, health, today, order) -> list[dict]:
    """Reports later than their platform usually needs to publish them."""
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


def _growth_signals(app, meta, today, order) -> list[dict]:
    out = []
    summary = (meta or {}).get("summary") or {}
    for metric, source, lag, label_en, label_zh, board in WEEKS:
        week = summary.get(metric)
        if not week or week["current"] is None or week["previous"] is None:
            continue
        if (today - date.fromisoformat(week["end"])).days > lag:
            continue  # the change belongs to a week nobody can act on any more
        now, prev = week["current"], week["previous"]
        if metric == "crashes":
            unusual = now >= max(3, prev * 2)
        else:
            unusual = prev >= 10 and abs(week["delta"] or 0) >= 30
        if not unusual:
            continue
        out.append(_signal(
            f"{app.id}:{metric}", CRASH if metric == "crashes" else GROWTH,
            f"{app.name} · {label_zh} {prev} → {now}（7 天对比，截至 {week['end']}）",
            f"{app.name} · {label_en} {prev} → {now} (7 days ending {week['end']})",
            f"{board}?{urlencode({'app': app.key})}", apps=[app.key], order=order, source=source,
            level="alert" if metric == "crashes" else "notice",
            size=now / prev if metric == "crashes" and prev else abs(week["delta"] or 0),
            metric=metric, current=now, previous=prev, delta=week["delta"], end=week["end"]))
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


def _review_groups(db, app, overview, today, order) -> list[dict]:
    reader = StateReader(db, app)
    reviews = review_items(reader.target("apple", "reviews", {}), reader.target("play", "reviews", {}))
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


def delay_signals(db, today: date | None = None) -> list[dict]:
    """Only the delayed reports; the doctor and the monitor ask for these alone."""
    today = today or utc_today()
    slices = load_slices(db, ("health",))
    return [signal for index, app in enumerate(ordered_apps(db))
            for signal in _delay_signals(app, slices.get(app.id, {}).get("health"), today, index)]


def collect(db, today: date | None = None, *, apps=None, slices=None) -> list[dict]:
    """Every signal that is true right now, in brief reading order."""
    today = today or utc_today()
    apps = apps if apps is not None else ordered_apps(db)
    order = {app.id: index for index, app in enumerate(apps)}
    slices = slices if slices is not None else load_slices(db)
    signals = _collector_signals(db, order)
    signals += [signal for index, app in enumerate(apps)
                for signal in _delay_signals(app, (slices.get(app.id, {}).get("health")), today, index)]
    for index, app in enumerate(apps):
        boards = slices.get(app.id, {})
        signals += _growth_signals(app, boards.get("meta"), today, index)
        signals += _review_groups(db, app, boards.get("overview"), today, index)
    backup = _backup_signal(db)
    if backup:
        signals.append(backup)
    return sorted(signals, key=reading_order)


def reading_order(signal: dict) -> tuple:
    return (BRIEF_ORDER.index(signal["category"]), -signal["size"],
            signal["order"], signal["key"])


def to_incidents(signals: list[dict]) -> dict[str, str]:
    """The alert monitor's view: one stable key and Chinese sentence per incident.

    Review groups become one incident per review so that each stays visible in
    the saved alert state and resolves on its own.
    """
    out = {signal["key"]: signal["text_zh"] for signal in signals if signal["category"] != REVIEW}
    for group in (signal for signal in signals if signal["category"] == REVIEW):
        for item in group["items"]:
            # The monitor groups new alerts by app and store using this sentence.
            out[f"review:{group['app_id']}:{group['source']}:{item['id']}"] = group["app_name"]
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
            out.append({**first, "key": key})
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
            out.append({**first, "key": key, "children": group,
                        "size": sum(signal["size"] for signal in group),
                        "text_zh": text_zh, "text_en": text_en})
        else:
            # Name the feed that is the most overdue beyond what its platform promises.
            worst = max(group, key=lambda signal: (signal["size"], signal["lag_days"]))
            out.append({**worst, "key": key, "children": group,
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
