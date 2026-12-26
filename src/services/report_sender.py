"""订阅发送：取上一个完结周期的报告 → 组文本 → 发渠道 → 记结果。

消息里的链接带签名 token（只解锁那一期报告，不解锁系统），
手机上点开免登录直达。公网地址来自 public_url 设置，没配就不带链接。
"""

from __future__ import annotations

import logging
import urllib.parse
from datetime import datetime, timezone

from ..config import get_settings
from ..database import SessionLocal
from ..models import App, NotifyChannel, Setting, Subscription
from ..security import decrypt_credentials, report_token
from . import notify, report

logger = logging.getLogger("appdials.report")


def public_url(db) -> str:
    row = db.get(Setting, "public_url")
    return (row.value or "").rstrip("/") if row and row.value else ""


def report_link(base: str, app_key: str, cadence: str, period: str) -> str:
    token = report_token(app_key, cadence, period)
    query = urllib.parse.urlencode(
        {"cadence": cadence, "period": period, "app": app_key, "rt": token})
    return f"{base}/#/reports?{query}"


def send_subscription(sub_id: int, trigger: str = "schedule") -> None:
    """失败不抛（结果记在订阅行上）——一条订阅发挂了不能连累调度器和其他订阅。"""
    with SessionLocal() as db:
        sub = db.get(Subscription, sub_id)
        if sub is None or not sub.enabled:
            return
        channel = db.get(NotifyChannel, sub.channel_id)
        app = db.get(App, sub.app_id)
        # A scheduled delivery has no browser from which to read a display language.
        lang = "zh" if get_settings().report_lang.lower().startswith("zh") else "en"
        if channel is None or app is None or not app.enabled or not channel.enabled:
            sub.last_status = "failed"
            sub.last_error = ("Channel or app is missing or disabled."
                              if lang == "en" else "渠道或 App 不存在 / 已停用")
            db.commit()
            return

        try:
            period = report.last_completed_period(sub.cadence)
            payload = report.build_report(db, app, sub.cadence, period, lang=lang)
            title, body = report.summary_text(payload)
            base = public_url(db)
            link = report_link(base, app.key, sub.cadence, period) if base else None
            config = decrypt_credentials(channel.config_enc)
            notify.send(channel.type, config, title, body, link)
            sub.last_status = "ok"
            sub.last_error = None
            logger.info("订阅 #%d 已发送：%s %s → %s（%s 触发）",
                        sub.id, app.key, period, channel.name, trigger)
        except Exception as exc:  # noqa: BLE001
            sub.last_status = "failed"
            sub.last_error = str(exc)[:500]
            logger.error("订阅 #%d 发送失败：%s", sub.id, exc)
        sub.last_sent_at = datetime.now(timezone.utc)
        db.commit()
