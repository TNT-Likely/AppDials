"""通知渠道与报告订阅的管理接口 + 公网地址设置。

渠道配置与 Provider 凭据同一个套路：声明式字段、加密入库、脱敏回显、
哨兵值更新。订阅变更会热重载调度器（定时发送就是调度器里的 job）。
"""

from __future__ import annotations

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..deps import get_current_admin
from ..models import App, NotifyChannel, Setting, Subscription
from ..schemas import (
    ChannelIn,
    ChannelOut,
    ChannelPatch,
    SubscriptionIn,
    SubscriptionOut,
    SubscriptionPatch,
)
from ..security import (
    decrypt_credentials,
    encrypt_credentials,
    mask_credentials,
    merge_credential_update,
)
from ..services import brief_sender, notify
from ..services.scheduler import SUBSCRIPTION_DEFAULT_CRON

router = APIRouter(prefix="/api/notify", tags=["notify"],
                   dependencies=[Depends(get_current_admin)])


# ── 渠道类型声明（前端据此渲染表单）──


@router.get("/channel-types")
def channel_types():
    return [{"key": key, "name": spec["name"], "fields": spec["fields"]}
            for key, spec in notify.CHANNEL_TYPES.items()]


# ── 渠道 CRUD ──


def _channel_out(db: Session, ch: NotifyChannel) -> ChannelOut:
    config = decrypt_credentials(ch.config_enc)
    count = db.query(Subscription).filter(Subscription.channel_id == ch.id).count()
    return ChannelOut(
        id=ch.id, type=ch.type,
        type_name=(notify.CHANNEL_TYPES.get(ch.type) or {}).get("name", ch.type),
        name=ch.name, enabled=ch.enabled,
        config=mask_credentials(config, notify.secret_keys(ch.type)),
        subscription_count=count,
    )


@router.get("/channels", response_model=list[ChannelOut])
def list_channels(db: Session = Depends(get_db)):
    return [_channel_out(db, c)
            for c in db.query(NotifyChannel).order_by(NotifyChannel.id).all()]


@router.post("/channels", response_model=ChannelOut)
def create_channel(body: ChannelIn, db: Session = Depends(get_db)):
    if body.type not in notify.CHANNEL_TYPES:
        raise HTTPException(400, f"未知渠道类型 {body.type}")
    ch = NotifyChannel(type=body.type, name=body.name,
                       config_enc=encrypt_credentials(
                           {k: v for k, v in body.config.items() if v}))
    db.add(ch)
    db.commit()
    return _channel_out(db, ch)


@router.patch("/channels/{channel_id}", response_model=ChannelOut)
def update_channel(channel_id: int, body: ChannelPatch, db: Session = Depends(get_db)):
    ch = db.get(NotifyChannel, channel_id)
    if ch is None:
        raise HTTPException(404, "渠道不存在")
    if body.name is not None:
        ch.name = body.name
    if body.enabled is not None:
        ch.enabled = body.enabled
    if body.config is not None:
        old = decrypt_credentials(ch.config_enc)
        ch.config_enc = encrypt_credentials(merge_credential_update(old, body.config))
    db.commit()
    return _channel_out(db, ch)


@router.delete("/channels/{channel_id}")
def delete_channel(channel_id: int, db: Session = Depends(get_db)):
    ch = db.get(NotifyChannel, channel_id)
    if ch is None:
        raise HTTPException(404, "渠道不存在")
    from ..services import automation
    policy = automation.policy(db)
    if policy.channel_id == ch.id:
        policy.channel_id = None
        automation.write(db, "automation", policy.model_dump())
        automation.write(db, "alert_status", {})
    if brief_sender.settings(db).channel_id == ch.id:
        brief = brief_sender.settings(db)
        brief.channel_id = None
        automation.write(db, "brief", brief.model_dump())
    db.delete(ch)   # 订阅由外键级联
    db.commit()
    from ..services import scheduler
    scheduler.reload()
    return {"ok": True}


@router.post("/channels/{channel_id}/test")
def test_channel(channel_id: int, db: Session = Depends(get_db)):
    """发一条测试消息。同步等结果——用户就是要立刻知道配置对不对。"""
    ch = db.get(NotifyChannel, channel_id)
    if ch is None:
        raise HTTPException(404, "渠道不存在")
    config = decrypt_credentials(ch.config_enc)
    chinese = get_settings().report_lang.lower().startswith("zh")
    try:
        notify.send(ch.type, config,
                    "AppDials 测试消息" if chinese else "AppDials test notification",
                    "看到这条说明渠道配置成功。" if chinese else "Your notification channel is ready.")
    except (RuntimeError, KeyError) as exc:
        detail = f"缺少配置字段 {exc}" if isinstance(exc, KeyError) else str(exc)
        return {"ok": False, "message": detail[:300]}
    return {"ok": True, "message": "已发送，请到渠道里确认收到"}


# ── 订阅 CRUD ──


def _sub_out(db: Session, sub: Subscription) -> SubscriptionOut:
    ch = db.get(NotifyChannel, sub.channel_id)
    app = db.get(App, sub.app_id)
    return SubscriptionOut(
        id=sub.id, channel_id=sub.channel_id,
        channel_name=ch.name if ch else "?",
        app_id=sub.app_id, app_name=app.name if app else "?",
        cadence=sub.cadence, cron=sub.cron,
        effective_cron=sub.cron or SUBSCRIPTION_DEFAULT_CRON.get(sub.cadence, ""),
        enabled=sub.enabled, last_sent_at=sub.last_sent_at,
        last_status=sub.last_status, last_error=sub.last_error,
    )


@router.get("/subscriptions", response_model=list[SubscriptionOut])
def list_subscriptions(db: Session = Depends(get_db)):
    return [_sub_out(db, s)
            for s in db.query(Subscription).order_by(Subscription.id).all()]


@router.post("/subscriptions", response_model=SubscriptionOut)
def create_subscription(body: SubscriptionIn, db: Session = Depends(get_db)):
    if body.cadence not in ("weekly", "monthly"):
        raise HTTPException(400, "cadence 必须是 weekly 或 monthly")
    if db.get(NotifyChannel, body.channel_id) is None:
        raise HTTPException(400, "渠道不存在")
    if db.get(App, body.app_id) is None:
        raise HTTPException(400, "App 不存在")
    dup = (db.query(Subscription)
           .filter(Subscription.channel_id == body.channel_id,
                   Subscription.app_id == body.app_id,
                   Subscription.cadence == body.cadence)
           .first())
    if dup:
        raise HTTPException(409, "同渠道同 App 的这个周期已订阅")
    sub = Subscription(channel_id=body.channel_id, app_id=body.app_id,
                       cadence=body.cadence, cron=body.cron or None)
    db.add(sub)
    db.commit()
    from ..services import scheduler
    scheduler.reload()
    return _sub_out(db, sub)


@router.patch("/subscriptions/{sub_id}", response_model=SubscriptionOut)
def update_subscription(sub_id: int, body: SubscriptionPatch,
                        db: Session = Depends(get_db)):
    sub = db.get(Subscription, sub_id)
    if sub is None:
        raise HTTPException(404, "订阅不存在")
    if body.cron is not None:
        cron = body.cron.strip()
        if cron and len(cron.split()) != 5:
            raise HTTPException(400, "cron 必须是 5 段（分 时 日 月 周）")
        sub.cron = cron or None   # 空字符串 = 恢复默认节奏
    if body.enabled is not None:
        sub.enabled = body.enabled
    db.commit()
    from ..services import scheduler
    scheduler.reload()
    return _sub_out(db, sub)


@router.delete("/subscriptions/{sub_id}")
def delete_subscription(sub_id: int, db: Session = Depends(get_db)):
    sub = db.get(Subscription, sub_id)
    if sub is None:
        raise HTTPException(404, "订阅不存在")
    db.delete(sub)
    db.commit()
    from ..services import scheduler
    scheduler.reload()
    return {"ok": True}


@router.post("/subscriptions/{sub_id}/send")
def send_now(sub_id: int, background: BackgroundTasks, db: Session = Depends(get_db)):
    """立即发送上一个完结周期的报告。后台跑：聚合 + 网络请求是秒级到十秒级的。"""
    if db.get(Subscription, sub_id) is None:
        raise HTTPException(404, "订阅不存在")
    from ..services import report_sender
    background.add_task(report_sender.send_subscription, sub_id, "manual")
    return {"ok": True, "message": "已开始发送，结果稍后刷新可见"}


# ── 每日简报：跨应用的待办摘要 ──


@router.get("/brief")
def get_brief(db: Session = Depends(get_db)):
    return brief_sender.view(db)


@router.put("/brief")
def put_brief(body: brief_sender.BriefSettings, db: Session = Depends(get_db)):
    from ..services import automation
    if body.channel_id is not None:
        channel = db.get(NotifyChannel, body.channel_id)
        if channel is None or not channel.enabled:
            raise HTTPException(400, "请选择已启用的通知渠道")
    before = brief_sender.settings(db)
    automation.write(db, "brief", body.model_dump())
    if before.time != body.time or before.channel_id != body.channel_id:
        # A new time or channel starts today's delivery over instead of inheriting its outcome.
        automation.write(db, "brief_status", {})
    db.commit()
    from ..services import scheduler
    scheduler.reload()
    return brief_sender.view(db)


@router.post("/brief/send")
def send_brief(background: BackgroundTasks, db: Session = Depends(get_db)):
    """立即推送一份简报。后台跑：检测 + 网络请求是秒级的，结果稍后在状态里刷新。"""
    if brief_sender.settings(db).channel_id is None:
        raise HTTPException(400, "请先选择通知渠道")
    background.add_task(brief_sender.send, "manual")
    return {"ok": True, "message": "已开始发送，结果稍后刷新可见"}


# ── 公网地址设置（订阅消息里链接的前缀）──


class PublicUrlIn(BaseModel):
    public_url: str


@router.get("/settings")
def get_settings_api(db: Session = Depends(get_db)):
    row = db.get(Setting, "public_url")
    return {"public_url": (row.value if row else "") or ""}


@router.put("/settings")
def put_settings(body: PublicUrlIn, db: Session = Depends(get_db)):
    value = body.public_url.strip().rstrip("/")
    if value and not value.startswith(("http://", "https://")):
        raise HTTPException(400, "公网地址必须以 http:// 或 https:// 开头")
    row = db.get(Setting, "public_url")
    if row is None:
        db.add(Setting(key="public_url", value=value))
    else:
        row.value = value
    db.commit()
    return {"ok": True, "public_url": value}
