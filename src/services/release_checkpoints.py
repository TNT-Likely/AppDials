"""Deliver opt-in release checkpoints and one eventual correction per checkpoint."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from sqlalchemy.exc import IntegrityError

from ..config import get_settings
from ..database import SessionLocal
from ..models import App, NotifyChannel, ReleaseDelivery, ReleaseWatch
from ..security import decrypt_credentials
from . import notify
from .releases import CHECKPOINTS, ReleaseObservations
from .report_sender import public_url

logger = logging.getLogger("appdials.releases")


def _message(app, watch, observation, days, correction, waiting):
    zh = get_settings().report_lang.lower().startswith("zh")
    title = (f"{app.name} · {watch.version} · 第 {days} 天" if zh
             else f"{app.name} · {watch.version} · Day {days}")
    if correction:
        title += " · 数据已补齐" if zh else " · Data complete"
    duration = f'{observation["days"][days]["date"]} – {observation["days"][-1]["date"]}'
    window = observation["after"]
    count = window["count"] if window["count"] is not None else window["observed"]["count"]
    labels = {
        "count": ("下载" if watch.source == "ios" else "安装", "Downloads" if watch.source == "ios" else "Installs"),
        "conversion": ("转化率", "Conversion"),
        "crashes": ("崩溃", "Crashes"),
    }

    def label(key):
        return labels[key][0 if zh else 1]

    lines = [duration]
    if count is not None:
        coverage = observation["coverage"]["after"]["count"]
        lines.append(f"{label('count')} {count:,} · {coverage}/{days} {'天' if zh else 'days'}")
    if window["crashes"] is not None:
        lines.append(f"{label('crashes')} {window['crashes']:,}")
    if window["conversion"] is not None:
        lines.append(f"{label('conversion')} {window['conversion']}%")
    low = [r for r in observation["reviews"] if r["date"] >= observation["date"]]
    if low:
        matched = sum(r["attribution"] == "version" for r in low)
        lines.append(f"低分评论 {len(low)} 条，{matched} 条匹配版本" if zh
                     else f"{len(low)} low ratings, {matched} matched to this version")
    if waiting:
        lines.append(("待补齐 " if zh else "Pending ") + ", ".join(label(key) for key in waiting))
    if observation["overlaps"] or observation["events"]:
        lines.append("这段时间还有其他版本或运营活动。" if zh
                     else "Other releases or events overlap this window.")
    return title, "\n".join(lines)


def _deliver(db, app, watch, view, channel, anchor, days):
    key = {"watch_id": watch.id, "anchor_date": anchor, "days": days}
    original = db.query(ReleaseDelivery).filter_by(**key, correction=False).first()
    if original and (original.status != "sent" or not watch.send_correction or not original.waiting_for):
        return
    if original and db.query(ReleaseDelivery).filter_by(**key, correction=True).first():
        return

    observation = view.compare(watch.version, days, include_settings=False)
    coverage = observation["coverage"]["after"]
    waiting = [key for key in ("count", "conversion", "crashes")
               if coverage[key] < days and (key == "count" or coverage[key] > 0
                                            or observation["coverage"]["before"][key] > 0)]
    if original and any(coverage[key] < days for key in json.loads(original.waiting_for)):
        return

    title, body = _message(app, watch, observation, days, bool(original), waiting)
    base = public_url(db)
    params = urlencode({"app": app.key, "source": watch.source, "version": watch.version, "window": days})
    link = f"{base}/#/releases?{params}" if base else None
    # Claim before delivery. None of the existing channel APIs offers a portable
    # idempotency key. A timeout or crash can leave delivery uncertain, so a
    # durable claim prevents a subsequent scheduler tick from sending it again.
    delivery = ReleaseDelivery(**key, correction=bool(original), status="sending",
                               waiting_for=json.dumps(waiting) if waiting else "")
    db.add(delivery)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        return

    try:
        notify.send(channel.type, decrypt_credentials(channel.config_enc), title, body, link)
        delivery.status = "sent"
    except Exception:
        delivery.status = "failed"
        logger.warning("Release checkpoint delivery %s failed", delivery.id)
    db.commit()


def dispatch(*, now: datetime | None = None):
    now = now or datetime.now(timezone.utc)
    with SessionLocal() as db:
        ids = [row[0] for row in db.query(ReleaseWatch.id).filter(
            ReleaseWatch.channel_id.is_not(None), ReleaseWatch.enabled_at.is_not(None))]
    for watch_id in ids:
        try:
            with SessionLocal() as db:
                _dispatch_watch(db, watch_id, now)
        except Exception:
            logger.exception("Could not process release watch %s", watch_id)


def _dispatch_watch(db, watch_id, now):
    watch = db.get(ReleaseWatch, watch_id)
    if watch is None or watch.channel_id is None or watch.enabled_at is None:
        return
    app = db.get(App, watch.app_id)
    channel = db.get(NotifyChannel, watch.channel_id)
    if app is None or not app.enabled or channel is None or not channel.enabled:
        return
    view = ReleaseObservations(db, app, watch.source)
    if view.external_id != watch.external_id or view.observed(watch.version) is None:
        return
    anchor = view.anchor(watch.version)
    zone = ZoneInfo(watch.timezone)
    today = now.astimezone(zone).date()
    enabled = watch.enabled_at.replace(tzinfo=timezone.utc).astimezone(zone).date()
    for days in (day for day in json.loads(watch.checkpoint_days) if day in CHECKPOINTS):
        due = anchor + timedelta(days=days)
        if enabled <= due <= today:
            _deliver(db, app, watch, view, channel, anchor, days)
