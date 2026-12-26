"""三个端口的宿主实现：文件系统 RawStore、数据库 StateStore、Run 日志器。"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path

from ..database import SessionLocal
from ..models import Series

logger = logging.getLogger("appdials.providers")


class FsRawStore:
    """原始件落 data/raw/<prefix>/。只追加、永不修改删除——这是唯一的真相来源。"""

    def __init__(self, base: Path):
        self.base = base

    def _path(self, key: str) -> Path:
        p = (self.base / key).resolve()
        # 防御 key 里带 ../ 逃出前缀——key 来自采集器代码不来自用户，但白捡的保险不要省
        if not str(p).startswith(str(self.base.resolve())):
            raise ValueError(f"raw key 越界: {key}")
        return p

    def exists(self, key: str) -> bool:
        return self._path(key).exists()

    def read(self, key: str) -> bytes:
        return self._path(key).read_bytes()

    def write(self, key: str, data: bytes | str) -> None:
        p = self._path(key)
        p.parent.mkdir(parents=True, exist_ok=True)
        if isinstance(data, str):
            p.write_text(data, encoding="utf-8")
        else:
            p.write_bytes(data)

    def list(self, prefix: str) -> list[str]:
        root = self._path(prefix) if prefix else self.base
        if not root.exists():
            return []
        return sorted(
            str(p.relative_to(self.base))
            for p in root.rglob("*") if p.is_file()
        )

    def mtime(self, key: str) -> float | None:
        p = self._path(key)
        return p.stat().st_mtime if p.exists() else None


class DbStateStore:
    """解析产物进 series 表。key 由作用域前缀 + 短名拼成（models.Series 的注释）。

    每次 load/save 各自开短 session：调用方是采集线程，长事务会把 SQLite 写锁
    握太久，拖慢 Web 侧读取。
    """

    def __init__(self, prefix: str, app_id: int | None = None):
        self.prefix = prefix
        self.app_id = app_id

    def _key(self, key: str) -> str:
        return f"{self.prefix}:{key}"

    def load(self, key: str, default):
        with SessionLocal() as db:
            row = db.query(Series).filter(Series.key == self._key(key)).first()
            if row is None:
                return default
            try:
                return json.loads(row.payload)
            except ValueError:
                return default

    def save(self, key: str, value) -> None:
        # 不做 sort_keys：保留调用方的键序。下游有按 -value 的稳定排序，
        # 并列项的先后取决于 dict 迭代顺序——重排键序会让迁移校验在
        # 「值相同、顺序不同」上报假差异（engagement.by_territory 实测踩过）
        payload = json.dumps(value, ensure_ascii=False)
        latest = _best_effort_latest_date(value)
        with SessionLocal() as db:
            row = db.query(Series).filter(Series.key == self._key(key)).first()
            if row is None:
                row = Series(key=self._key(key), app_id=self.app_id, payload=payload)
                db.add(row)
            else:
                row.payload = payload
                if self.app_id is not None:
                    row.app_id = self.app_id
            row.latest_date = latest
            row.updated_at = datetime.now(timezone.utc)
            db.commit()


def _best_effort_latest_date(value) -> str | None:
    """从常见形状里尽力抠出「最新一天」：list[{date}] 或 {days: {date: ...}}。
    抠不出就 None——latest_date 本来就是尽力而为的冗余（models.Series 注释）。"""
    try:
        if isinstance(value, dict):
            days = value.get("days")
            if isinstance(days, dict) and days:
                return max(days)
        if isinstance(value, list) and value and isinstance(value[-1], dict):
            d = value[-1].get("date")
            if isinstance(d, str):
                return d
    except Exception:  # noqa: BLE001
        pass
    return None


class ProviderRunLogger:
    """实现 RunLogger 端口：直接转发到包的 logger。

    run_log 表和环形缓冲都是挂在 logging 体系上的 handler（trace.py / logging_ring.py），
    这里不重复写——一条日志三个去处，写一次就够。
    """

    def info(self, msg: str) -> None:
        logger.info(msg)

    def warning(self, msg: str) -> None:
        logger.warning(msg)

    def error(self, msg: str, exc: BaseException | None = None) -> None:
        logger.error(msg, exc_info=exc)
