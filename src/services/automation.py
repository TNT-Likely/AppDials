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
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

from pydantic import BaseModel, Field, model_validator

from ..config import get_settings
from ..database import SessionLocal
from ..models import App, BoardPayload, CollectorConfig, Connection, NotifyChannel, Run, Setting, Target
from ..security import decrypt_credentials
from . import notify
from .archive import digest, export_archive
from .dashboard.insights import LAGS, review_items
from .dashboard.reader import StateReader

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


def read(db, key, default):
    row = db.get(Setting, key)
    return json.loads(row.value) if row and row.value else default


def write(db, key, value):
    db.merge(Setting(key=key, value=json.dumps(value, ensure_ascii=False)))


def policy(db) -> Policy:
    return Policy.model_validate(read(db, "automation", {}))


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
        scope = f"{target.app.name} · {target.external_id}" if target else conn.name
        yield config.id, f"{scope} · {config.collector_key}", runs


def late_lines(db, today):
    for app, board in (db.query(App, BoardPayload).join(BoardPayload, BoardPayload.app_id == App.id)
                       .filter(App.enabled.is_(True), BoardPayload.board_key == "health")):
        for row in json.loads(board.payload).get("freshness", []):
            if row.get("latest") and "expected" in row:
                lag = (today - date.fromisoformat(row["latest"])).days
                if lag > row["expected"]:
                    yield f"{app.id}:{row['key']}", f"{app.name} · {row['metric']} 滞后 {lag} 天（预期 {row['expected']} 天）"


def _incidents(db, today):
    active = {}
    for key, label, runs in collector_states(db):
        if len(runs) == 2 and all(r.status in ("failed", "partial") for r in runs):
            active[f"collector:{key}"] = f"{label} 连续失败"
        if runs and runs[0].rebuild_status == "failed":
            active[f"build:{key}"] = f"{label} 看板重建失败"
    for key, text in late_lines(db, today):
        active[f"late:{key}"] = text
    history = read(db, "backup_history", [])
    if history and not history[0]["ok"]:
        active["backup"] = history[0]["error"]
    for app, meta in (db.query(App, BoardPayload).join(BoardPayload, BoardPayload.app_id == App.id)
                      .filter(App.enabled.is_(True), BoardPayload.board_key == "meta")):
        summary = json.loads(meta.payload).get("summary") or {}
        for metric, label, lag in (
            ("downloads", "iOS 下载", LAGS["apple", "downloads_daily"]),
            ("installs", "Play 安装", LAGS["play", "installs_daily"]),
            ("crashes", "Play 崩溃", LAGS["play", "crashes_daily"]),
        ):
            week = summary.get(metric)
            if not week or week["current"] is None or week["previous"] is None:
                continue
            if (today - date.fromisoformat(week["end"])).days > lag:
                continue
            now, prev = week["current"], week["previous"]
            if metric == "crashes":
                unusual = now >= max(3, prev * 2)
            else:
                unusual = prev >= 10 and abs(week["delta"] or 0) >= 30
            if unusual:
                active[f"{app.id}:{metric}"] = (f"{app.name} · {label} {prev} → {now}"
                                                f"（7 天对比，截至 {week['end']}）")
    start = (today - timedelta(days=6)).isoformat()
    end = today.isoformat()
    for app in db.query(App).filter_by(enabled=True):
        reader = StateReader(db, app)
        reviews = review_items(reader.target("apple", "reviews", {}),
                               reader.target("play", "reviews", {}))
        for review in reviews:
            if start <= review["date"] <= end:
                key = f"review:{app.id}:{review['source']}:{review['id']}"
                active[key] = app.name
    return active


_METRIC_LABELS = {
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
    "iOS 下载": "iOS downloads",
    "Play 安装": "Play installs",
    "Play 崩溃": "Play crashes",
}

_BACKUP_ERRORS = {
    "导出归档失败": "Archive export failed",
    "上传及回读校验失败": "Upload and verification failed",
    "清理旧备份失败": "Could not remove old backups",
    "备份目录不存在，请检查挂载": "Backup directory missing. Check the volume mount.",
    "备份副本校验失败": "Backup verification failed.",
    "远端副本回读校验失败": "Remote backup verification failed.",
    "轮转清单异常": "Invalid backup inventory.",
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
        return f"{app} · {_METRIC_LABELS[metric]} {values} (7 days ending {end})"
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


def monitor():
    """合并本次变更。推送成功才推进游标，持续异常和进程重启不会重复推送。"""
    if not _monitor_lock.acquire(blocking=False):
        return
    try:
        with SessionLocal() as db:
            channel_id = policy(db).channel_id
            if channel_id is None:
                return
            channel = db.get(NotifyChannel, channel_id)
            state = read(db, "alert_status", {})
            old = state.get("active", {}) if state.get("channel_id") == channel_id else {}
            now = datetime.now(timezone.utc)
            active = _incidents(db, now.date())
            result = {"time": now.isoformat(), "channel_id": channel_id, "active": old}
            try:
                if not channel or not channel.enabled:
                    raise RuntimeError("渠道已停用")
                # Keep the saved incident history independent of the delivery language.
                chinese = get_settings().report_lang.lower().startswith("zh")
                title = "AppDials · 运营提醒" if chinese else "AppDials · Alerts"
                recovered = "恢复" if chinese else "Resolved"
                lines = []
                groups = Counter()
                for key, text in active.items():
                    if key in old:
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
                for key, text in old.items():
                    if key not in active and not key.startswith("review:"):
                        lines.append(f"{recovered} · {text if chinese else _english_alert(text)}")
                if lines:
                    from .report_sender import public_url
                    base = public_url(db)
                    creds = decrypt_credentials(channel.config_enc)
                    db.commit()
                    notify.send(channel.type, creds, title, "\n".join(lines),
                                f"{base}/#/overview" if base else None)
                result["active"] = active
            except Exception:
                result["error"] = "通知失败，请检查推送渠道，下次检查会重试"
            write(db, "alert_status", result)
            db.commit()
    finally:
        _monitor_lock.release()
