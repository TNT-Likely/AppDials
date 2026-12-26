"""SQLite 连接与会话。

PRAGMA 那几条是生产必需不是调优：
  · WAL —— 调度器线程写、Web 线程读，不能互相阻塞
  · foreign_keys=ON —— SQLite 默认**关闭**外键，不开的话所有 ON DELETE CASCADE
    静默失效：删了 App，target / board_payload 留一堆悬空行且没有任何报错
  · busy_timeout —— 撞锁时等待而不是立刻抛 database is locked

连接池用 NullPool：调度器是线程池模型，每线程各自建连接最简单，
也避开 SQLAlchemy 连接池与 SQLite 线程亲和性的坑。
"""

from __future__ import annotations

from contextlib import contextmanager

from sqlalchemy import create_engine, event
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker
from sqlalchemy.pool import NullPool

from .config import get_settings


class Base(DeclarativeBase):
    pass


def _make_engine():
    settings = get_settings()
    url = settings.database_url
    kwargs: dict = {"poolclass": NullPool}
    if url.startswith("sqlite"):
        kwargs["connect_args"] = {"timeout": 30, "check_same_thread": False}
    engine = create_engine(url, **kwargs)

    if url.startswith("sqlite"):
        @event.listens_for(engine, "connect")
        def _pragmas(dbapi_conn, _record):  # noqa: ANN001
            cur = dbapi_conn.cursor()
            cur.execute("PRAGMA journal_mode=WAL")
            cur.execute("PRAGMA busy_timeout=5000")
            cur.execute("PRAGMA synchronous=NORMAL")
            cur.execute("PRAGMA foreign_keys=ON")
            cur.close()

    return engine


engine = _make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db():
    """FastAPI 依赖。"""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Session:
    """services / CLI / 调度线程用的事务块。"""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
