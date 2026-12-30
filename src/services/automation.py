"""自动备份与告警。复用单实例调度器、通知渠道和 setting 持久化状态。"""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import tempfile
import threading
import uuid
from collections import Counter
from datetime import datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

from pydantic import BaseModel, Field, model_validator

from ..config import get_settings
from ..database import SessionLocal
from ..models import App, NotifyChannel, Setting
from ..security import decrypt_credentials
from . import notify
from .archive import digest, export_archive
from .signals import (
    COLLECTION,
    DELAY,
    GLOBAL_APP_KEY,
    METRIC_LABELS as _METRIC_LABELS,
    REVIEW,
    collect,
    collector_runs,
    delay_signals,
    is_ack_active,
    to_incidents,
)

logger = logging.getLogger("appdials.automation")
_backup_lock = threading.Lock()
_monitor_lock = threading.Lock()


class Policy(BaseModel):
    enabled: bool = False
    time: str = Field(default="03:00", pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    destination: str = Field(default="", max_length=512)
    retain: int = Field(default=7, ge=1, le=90)
    channel_id: int | None = None

    @model_validator(mode="after")
    def check_destination(self):
        target = self.destination.strip().rstrip("/")
        if not target:
            if self.enabled or self.destination.strip():
                raise ValueError("请选择单独的备份目录")
        elif target.startswith("/"):
            path = Path(target).resolve()
            if path.is_relative_to(get_settings().data_dir.resolve()) or path == Path("/"):
                raise ValueError("备份目录应放在数据卷外")
            target = str(path)
        elif (not re.fullmatch(r"[\w][\w. -]*:[^:\r\n]+", target)
              or ".." in Path(target.partition(":")[2]).parts):
            raise ValueError("请使用已配置的 rclone 目录或挂载卷的绝对路径")
        self.destination = target
        return self


class QuietHours(BaseModel):
    enabled: bool = False
    start: str = Field(default="23:00", pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    end: str = Field(default="08:00", pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")
    timezone: str = Field(default_factory=lambda: get_settings().timezone, max_length=64)

    @model_validator(mode="after")
    def check_timezone(self):
        tz = self.timezone.strip()
        if tz:
            try:
                ZoneInfo(tz)
            except Exception as exc:
                raise ValueError(f"无效时区：{tz}") from exc
        self.timezone = tz
        return self


class AppAlertRule(BaseModel):
    enabled: bool = True
    channel_id: int | None = None
    low_rating_max: int = Field(default=2, ge=1, le=5)
    instant_low_rating: bool = True
    crash_rate_pct: float | None = Field(default=None, ge=0.0, le=100.0)
    crash_min_count: int = Field(default=3, ge=1, le=1000)
    crash_multiplier: float = Field(default=2.0, ge=1.1, le=20.0)
    download_drop_pct: float | None = Field(default=None, ge=1.0, le=100.0)
    growth_min_base: int = Field(default=10, ge=1, le=100000)
    review_rating_drop: float | None = Field(default=None, ge=0.05, le=5.0)
    late_report_alert: bool = True


class AlertRules(BaseModel):
    quiet_hours: QuietHours = Field(default_factory=QuietHours)
    default_channel_id: int | None = None
    apps: dict[str, AppAlertRule] = Field(default_factory=dict)


def read(db, key, default):
    row = db.get(Setting, key)
    return json.loads(row.value) if row and row.value else default


def write(db, key, value):
    db.merge(Setting(key=key, value=json.dumps(value, ensure_ascii=False)))


def policy(db) -> Policy:
    return Policy.model_validate(read(db, "automation", {}))


def alert_rules(db) -> AlertRules:
    return AlertRules.model_validate(read(db, "alert_rules", {}))


def save_alert_rules(db, rules: AlertRules) -> AlertRules:
    channel_ids: set[int] = set()
    if rules.default_channel_id is not None:
        channel_ids.add(rules.default_channel_id)
    cleaned_apps: dict[str, AppAlertRule] = {}
    for raw_key, rule in rules.apps.items():
        app_key = raw_key.strip()
        if not app_key:
            raise ValueError("应用标识不能为空")
        if rule.channel_id is not None:
            channel_ids.add(rule.channel_id)
        cleaned_apps[app_key] = rule
    for cid in channel_ids:
        channel = db.get(NotifyChannel, cid)
        if channel is None or not channel.enabled:
            raise ValueError("请选择已启用的通知渠道")
    normalized = AlertRules(
        quiet_hours=rules.quiet_hours,
        default_channel_id=rules.default_channel_id,
        apps=cleaned_apps,
    )
    write(db, "alert_rules", normalized.model_dump())
    return normalized


def clear_channel_from_rules(db, channel_id: int) -> bool:
    """Remove references to a deleted channel from alert_rules."""
    raw = read(db, "alert_rules", None)
    if not raw:
        return False
    rules = AlertRules.model_validate(raw)
    changed = False
    if rules.default_channel_id == channel_id:
        rules.default_channel_id = None
        changed = True
    for rule in rules.apps.values():
        if rule.channel_id == channel_id:
            rule.channel_id = None
            changed = True
    if changed:
        write(db, "alert_rules", rules.model_dump())
    return changed


def effective_rule(rules: AlertRules, app_key: str) -> AppAlertRule:
    return rules.apps.get(app_key) or AppAlertRule()


def effective_channel_id(db, rules: AlertRules, app_key: str | None = None, *,
                         fallback_channel_id: int | None = None) -> int | None:
    if app_key and app_key in rules.apps and rules.apps[app_key].channel_id is not None:
        return rules.apps[app_key].channel_id
    if rules.default_channel_id is not None:
        return rules.default_channel_id
    if fallback_channel_id is not None:
        return fallback_channel_id
    return policy(db).channel_id


def in_quiet_hours(qh: QuietHours, now: datetime | None = None) -> bool:
    """True when `now` falls within the configured quiet window (supports overnight)."""
    if not qh.enabled or not qh.start or not qh.end:
        return False
    tz_name = qh.timezone or get_settings().timezone
    tz = ZoneInfo(tz_name)
    current = now or datetime.now(timezone.utc)
    local = current.astimezone(tz) if current.tzinfo is not None else current
    sh, sm = (int(part) for part in qh.start.split(":"))
    eh, em = (int(part) for part in qh.end.split(":"))
    cur_min = local.hour * 60 + local.minute
    start_min = sh * 60 + sm
    end_min = eh * 60 + em
    if start_min == end_min:
        return False
    if start_min < end_min:
        return start_min <= cur_min < end_min
    return cur_min >= start_min or cur_min < end_min


def ack_storage_key(app_key: str | None, alert_key: str) -> str:
    app = (app_key or "").strip() or GLOBAL_APP_KEY
    key = alert_key.strip()
    return f"{app}:{key}"


def alert_acks(db, now: datetime | None = None, *, prune: bool = False) -> dict[str, dict]:
    raw = read(db, "alert_acks", {})
    if not isinstance(raw, dict):
        return {}
    current = now or datetime.now(timezone.utc)
    active: dict[str, dict] = {}
    for storage_key, entry in raw.items():
        if not is_ack_active(entry, current):
            continue
        if isinstance(entry, str):
            active[storage_key] = {"acked_at": entry, "mute_until": None, "note": ""}
        else:
            active[storage_key] = {
                "acked_at": entry.get("acked_at", ""),
                "mute_until": entry.get("mute_until"),
                "note": entry.get("note", ""),
            }
    if prune and len(active) != len(raw):
        write(db, "alert_acks", active)
    return active


def ack_alert(db, app_key: str | None, alert_key: str, *, hours: int | None = None,
              note: str = "", now: datetime | None = None) -> dict[str, dict]:
    cleaned_key = (alert_key or "").strip()
    if not cleaned_key:
        raise ValueError("alert_key 不能为空")
    if hours is not None and hours <= 0:
        raise ValueError("静音时长必须大于 0 小时")
    current = now or datetime.now(timezone.utc)
    acks = alert_acks(db, now=current)
    mute_until = (current + timedelta(hours=hours)).isoformat() if hours is not None else None
    storage_key = ack_storage_key(app_key, cleaned_key)
    acks[storage_key] = {
        "acked_at": current.isoformat(),
        "mute_until": mute_until,
        "note": (note or "").strip(),
    }
    write(db, "alert_acks", acks)
    return acks


def unack_alert(db, app_key: str | None, alert_key: str, *,
                now: datetime | None = None) -> dict[str, dict]:
    cleaned_key = (alert_key or "").strip()
    if not cleaned_key:
        raise ValueError("alert_key 不能为空")
    current = now or datetime.now(timezone.utc)
    acks = alert_acks(db, now=current)
    storage_key = ack_storage_key(app_key, cleaned_key)
    if storage_key in acks:
        acks.pop(storage_key)
    elif not (app_key or "").strip() and cleaned_key in acks:
        acks.pop(cleaned_key)
    write(db, "alert_acks", acks)
    return acks


def status(db):
    return {"policy": policy(db), "history": read(db, "backup_history", []),
            "running": _backup_lock.locked(), "alerts": read(db, "alert_status", {})}


def _rclone(*args):
    # 配置文件由宿主挂载，避免令牌或服务商回显进入日志、数据库。
    subprocess.run(["rclone", *args], timeout=3600, check=True,
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def _upload(path: Path, destination: str, checksum: str):
    if destination.startswith("/"):
        folder = Path(destination)
        if not folder.is_dir():
            raise RuntimeError("备份目录不存在，请检查挂载")
        target = folder / path.name
        with tempfile.TemporaryDirectory(dir=folder) as tmp:
            staged = Path(tmp) / path.name
            shutil.copy2(path, staged)
            if digest(staged) != checksum:
                raise RuntimeError("备份副本校验失败")
            staged.replace(target)
        return

    remote = f"{destination}/{path.name}"
    downloaded = path.parent / "download.tar.gz"
    _rclone("copyto", str(path), remote)
    _rclone("copyto", remote, str(downloaded))
    if digest(downloaded) != checksum:
        raise RuntimeError("远端副本回读校验失败")


def _rotate(db, config, name):
    # 只清理本实例上传且校验成功的归档。失败或切换目的地时不会误删已有文件。
    inventory = read(db, "backup_inventory", {})
    files = inventory.setdefault(config.destination, [])
    files.append(name)
    write(db, "backup_inventory", inventory)
    db.commit()
    while len(files) > config.retain:
        old = files[0]
        if not re.fullmatch(r"(?:appdials|beemetrics)-\d{8}T\d{6}Z-[0-9a-f]{12}\.tar\.gz", old):
            raise RuntimeError("轮转清单异常")
        if config.destination.startswith("/"):
            (Path(config.destination) / old).unlink(missing_ok=True)
        else:
            _rclone("deletefile", f"{config.destination}/{old}")
        files.pop(0)
        write(db, "backup_inventory", inventory)
        db.commit()


def backup(manual=False):
    if not _backup_lock.acquire(blocking=False):
        raise RuntimeError("备份正在进行")
    try:
        with SessionLocal() as db:
            config = policy(db)
            if not manual and not config.enabled:
                return
            if not config.destination:
                raise RuntimeError("请先保存备份目录")
            now = datetime.now(timezone.utc)
            name = f"appdials-{now:%Y%m%dT%H%M%SZ}-{uuid.uuid4().hex[:12]}.tar.gz"
            result = {"time": now.isoformat(), "name": name, "ok": False}
            db.commit()
            phase = "导出归档"
            try:
                with tempfile.TemporaryDirectory() as tmp:
                    path = export_archive(Path(tmp) / name)
                    result["bytes"] = path.stat().st_size
                    result["sha256"] = digest(path)
                    phase = "上传及回读校验"
                    _upload(path, config.destination, result["sha256"])
                    phase = "清理旧备份"
                    _rotate(db, config, name)
                    result["ok"] = True
            except Exception as exc:
                db.rollback()
                detail = str(exc) if isinstance(exc, RuntimeError) else type(exc).__name__
                if isinstance(exc, subprocess.CalledProcessError):
                    detail = f"rclone 退出码 {exc.returncode}，检查远端和挂载的配置"
                result["error"] = f"{phase}失败 · {detail}"
                logger.error("%s", result["error"])
            history = read(db, "backup_history", [])
            write(db, "backup_history", [result, *history[:19]])
            db.commit()
    finally:
        _backup_lock.release()
    monitor()
    return result


def collector_states(db):
    for config, conn, target, runs in collector_runs(db):
        scope = f"{target.app.name} · {target.external_id}" if target else conn.name
        yield config.id, f"{scope} · {config.collector_key}", runs


def late_lines(db, today):
    for signal in delay_signals(db, today):
        yield signal["key"], signal["text_zh"]


def _default_incidents(db, today):
    """Everything that is wrong right now. Detection lives in services/signals.py."""
    return to_incidents(collect(db, today, rules=alert_rules(db)))


_incidents = _default_incidents


_BACKUP_ERRORS = {
    "导出归档失败": "Archive export failed",
    "上传及回读校验失败": "Upload and verification failed",
    "清理旧备份失败": "Could not remove old backups",
    "备份目录不存在，请检查挂载": "Backup directory missing. Check the volume mount.",
    "备份副本校验失败": "Backup verification failed.",
    "远端副本回读校验失败": "Remote backup verification failed.",
    "轮转清单异常": "Invalid backup inventory.",
}

_WEEK_METRIC_LABELS = {
    "iOS 下载": "iOS downloads",
    "Play 安装": "Play installs",
    "Play 崩溃": "Play crashes",
}


def _english_alert(text: str) -> str:
    """Render both new incidents and recoveries from the persisted alert text."""
    for suffix, translated in ((" 连续失败", " failed repeatedly"),
                               (" 看板重建失败", " dashboard rebuild failed")):
        if text.endswith(suffix):
            return text.removesuffix(suffix) + translated
    late = re.fullmatch(r"(.+) · (.+) 滞后 (\d+) 天（预期 (\d+) 天）", text)
    if late:
        app, metric, delay, expected = late.groups()
        return f"{app} · {_METRIC_LABELS.get(metric, metric)} · Delay {delay} days (expected {expected})"
    change = re.fullmatch(r"(.+) · (iOS 下载|Play 安装|Play 崩溃) (.+)（7 天对比，截至 (.+)）", text)
    if change:
        app, metric, values, end = change.groups()
        en_metric = _WEEK_METRIC_LABELS.get(metric, _METRIC_LABELS.get(metric, metric))
        return f"{app} · {en_metric} {values} (7 days ending {end})"
    crash_rate = re.fullmatch(r"(.+) · Play 崩溃率 (.+?)%（阈值 (.+?)%，截至 (.+)）", text)
    if crash_rate:
        app, rate, threshold, end = crash_rate.groups()
        return f"{app} · Play crash rate {rate}% (threshold {threshold}%, ending {end})"
    rating_drop = re.fullmatch(r"(.+) · (App Store|Google Play) 评分下降 (.+)（7 天对比，截至 (.+)）", text)
    if rating_drop:
        app, store, values, end = rating_drop.groups()
        return f"{app} · {store} rating dropped {values} (7 days ending {end})"
    review = re.fullmatch(r"(.+) · (ios|play) 新增 (\d+) 星评论 · (.+)", text)
    if review:
        app, source, rating, day = review.groups()
        store = "iOS" if source == "ios" else "Google Play"
        return f"{app} · {store} · New {rating}-star review · {day}"
    phase, _, detail = text.partition(" · ")
    if phase in _BACKUP_ERRORS:
        rclone = re.fullmatch(r"rclone 退出码 (-?\d+)，检查远端和挂载的配置", detail)
        if rclone:
            detail = f"rclone exited with code {rclone[1]}. Check the remote and mount settings."
        return f"{_BACKUP_ERRORS[phase]} · {_BACKUP_ERRORS.get(detail, detail)}"
    return text


def _build_incident_meta(signals: list[dict]) -> dict[str, dict]:
    meta: dict[str, dict] = {}
    for signal in signals:
        if signal["category"] == REVIEW and "items" in signal:
            for item in signal["items"]:
                inc_key = f"review:{signal['app_id']}:{signal['source']}:{item['id']}"
                meta[inc_key] = {
                    "apps": list(signal["apps"]),
                    "category": signal["category"],
                    "alert_key": signal["alert_key"],
                    "incident_key": inc_key,
                    "extra_keys": [],
                }
        else:
            inc_key = signal["key"]
            extra: list[str] = []
            if signal["category"] == DELAY and signal["apps"]:
                extra.append(f"delays:{signal['apps'][0]}")
            elif signal["category"] == COLLECTION and signal.get("connection") is not None:
                extra.append(f"collectors:{signal['connection']}:{signal.get('kind', 'failed')}")
            meta[inc_key] = {
                "apps": list(signal["apps"]),
                "category": signal["category"],
                "alert_key": signal["alert_key"],
                "incident_key": inc_key,
                "extra_keys": extra,
            }
    return meta


def _fallback_meta(inc_key: str, app_id_to_key: dict[int, str]) -> dict:
    apps: list[str] = []
    match = re.match(r"^(?:late|review|reviews):(\d+):", inc_key) or re.match(r"^(\d+):", inc_key)
    if match:
        app_key = app_id_to_key.get(int(match.group(1)))
        if app_key:
            apps.append(app_key)
    category = REVIEW if inc_key.startswith("review:") else ""
    extra: list[str] = []
    if inc_key.startswith("late:") and apps:
        extra.append(f"delays:{apps[0]}")
    if inc_key.startswith("review:"):
        parts = inc_key.split(":", 3)
        if len(parts) >= 3:
            extra.append(f"reviews:{parts[1]}:{parts[2]}")
    return {
        "apps": apps,
        "category": category,
        "alert_key": inc_key,
        "incident_key": inc_key,
        "extra_keys": extra,
    }


def _is_muted_for(acks: dict[str, dict], app_key: str, meta: dict) -> bool:
    if not acks:
        return False
    candidates = {meta["incident_key"], meta["alert_key"], *meta.get("extra_keys", ())}
    for key in candidates:
        if ack_storage_key(app_key, key) in acks:
            return True
        if ack_storage_key(GLOBAL_APP_KEY, key) in acks:
            return True
    return False


def _route_incident(inc_key: str, meta: dict, rules: AlertRules, acks: dict[str, dict],
                    default_cid: int | None) -> set[int]:
    apps = meta.get("apps") or []
    is_instant_review = inc_key.startswith("review:")
    if not apps:
        if _is_muted_for(acks, GLOBAL_APP_KEY, meta):
            return set()
        return {default_cid} if default_cid is not None else set()
    channels: set[int] = set()
    for app_key in apps:
        rule = effective_rule(rules, app_key)
        if not rule.enabled:
            continue
        if is_instant_review and not rule.instant_low_rating:
            continue
        if _is_muted_for(acks, app_key, meta):
            continue
        cid = rule.channel_id if rule.channel_id is not None else default_cid
        if cid is not None:
            channels.add(cid)
    return channels


def _should_notify_recovery(inc_key: str, meta: dict, rules: AlertRules,
                            acks: dict[str, dict]) -> bool:
    apps = meta.get("apps") or []
    if not apps:
        return not _is_muted_for(acks, GLOBAL_APP_KEY, meta)
    for app_key in apps:
        if effective_rule(rules, app_key).enabled and not _is_muted_for(acks, app_key, meta):
            return True
    return False


def monitor(*, now: datetime | None = None, ignore_quiet_hours: bool = False):
    """合并本次变更。推送成功才推进游标，持续异常和进程重启不会重复推送。"""
    if not _monitor_lock.acquire(blocking=False):
        return None
    try:
        with SessionLocal() as db:
            rules = alert_rules(db)
            policy_cid = policy(db).channel_id
            default_cid = rules.default_channel_id if rules.default_channel_id is not None else policy_cid
            configured_channels = {
                cid for cid in (default_cid, *(r.channel_id for r in rules.apps.values()))
                if cid is not None
            }
            if not configured_channels:
                return {"skipped": "no_channel", "skip_reason": "No notification channel configured"}

            state = read(db, "alert_status", {})
            if "active_by_channel" in state and isinstance(state["active_by_channel"], dict):
                old_by_channel = {
                    str(cid): dict(items)
                    for cid, items in state["active_by_channel"].items()
                    if isinstance(items, dict)
                }
            elif state.get("channel_id") is not None and state.get("active"):
                old_by_channel = {str(state["channel_id"]): dict(state["active"])}
            else:
                old_by_channel = {}

            current = now or datetime.now(timezone.utc)
            if not ignore_quiet_hours and in_quiet_hours(rules.quiet_hours, current):
                tz_name = rules.quiet_hours.timezone or get_settings().timezone
                result = {
                    "time": current.isoformat(),
                    "channel_id": default_cid,
                    "active": state.get("active", {}),
                    "active_by_channel": old_by_channel,
                    "skipped": "quiet_hours",
                    "skip_reason": f"Quiet hours ({rules.quiet_hours.start}-{rules.quiet_hours.end} {tz_name})",
                }
                write(db, "alert_status", result)
                db.commit()
                return result

            acks = alert_acks(db, now=current, prune=True)
            app_id_to_key = {app.id: app.key for app in db.query(App).all()}
            if _incidents is _default_incidents:
                raw_signals = collect(db, current.date(), rules=rules, now=current)
                raw_active = to_incidents(raw_signals)
                meta_by_key = _build_incident_meta(raw_signals)
            else:
                raw_active = _incidents(db, current.date())
                meta_by_key = {k: _fallback_meta(k, app_id_to_key) for k in raw_active}

            routed: dict[int, dict[str, str]] = {cid: {} for cid in configured_channels}
            for inc_key, text in raw_active.items():
                meta = meta_by_key.get(inc_key) or _fallback_meta(inc_key, app_id_to_key)
                for cid in _route_incident(inc_key, meta, rules, acks, default_cid):
                    if cid in routed:
                        routed[cid][inc_key] = text

            chinese = get_settings().report_lang.lower().startswith("zh")
            title = "AppDials · 运营提醒" if chinese else "AppDials · Alerts"
            recovered = "恢复" if chinese else "Resolved"
            from .report_sender import public_url
            base = public_url(db)

            new_by_channel: dict[str, dict[str, str]] = {}
            channels_status: dict[str, dict] = {}
            any_error = False

            for cid in sorted(configured_channels):
                cid_str = str(cid)
                prev = old_by_channel.get(cid_str, {})
                curr = routed.get(cid, {})
                channel = db.get(NotifyChannel, cid)

                lines = []
                groups = Counter()
                for key, text in curr.items():
                    if key in prev:
                        continue
                    if key.startswith("review:"):
                        _, app_id, source, _ = key.split(":", 3)
                        groups[app_id, text, source] += 1
                    else:
                        lines.append(text if chinese else _english_alert(text))
                for (_, app_name, source), count in groups.items():
                    store = "App Store" if source == "ios" else "Google Play"
                    label = f"{count} 条新增低分评论" if chinese else f"{count} new low-rated reviews"
                    lines.append(f"{app_name} · {store} · {label}")
                for key, text in prev.items():
                    if key in raw_active or key.startswith("review:"):
                        continue
                    meta = _fallback_meta(key, app_id_to_key)
                    if not _should_notify_recovery(key, meta, rules, acks):
                        continue
                    lines.append(f"{recovered} · {text if chinese else _english_alert(text)}")

                try:
                    if not channel or not channel.enabled:
                        raise RuntimeError("渠道已停用")
                    if lines:
                        creds = decrypt_credentials(channel.config_enc)
                        db.commit()
                        notify.send(channel.type, creds, title, "\n".join(lines),
                                    f"{base}/#/overview" if base else None)
                    new_by_channel[cid_str] = curr
                    channels_status[cid_str] = {"sent": len(lines), "error": None}
                except Exception:
                    any_error = True
                    new_by_channel[cid_str] = prev
                    channels_status[cid_str] = {
                        "sent": 0,
                        "error": "通知失败，请检查推送渠道，下次检查会重试",
                    }

            merged_active: dict[str, str] = {}
            for ch_items in new_by_channel.values():
                merged_active.update(ch_items)
            result: dict = {
                "time": current.isoformat(),
                "channel_id": default_cid,
                "active": merged_active,
                "active_by_channel": new_by_channel,
                "channels": channels_status,
            }
            if any_error:
                result["error"] = "通知失败，请检查推送渠道，下次检查会重试"
            write(db, "alert_status", result)
            db.commit()
            return result
    finally:
        _monitor_lock.release()
