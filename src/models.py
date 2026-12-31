"""全部 SQLAlchemy 模型（单文件）。

表按生命周期分三组，这个分组直接决定备份策略：
  配置组   admin / setting / app / connection / target / collector_config —— 不可重建，必须备份
  执行记录 run / run_log —— 不可重建但可丢，按保留期裁剪
  指标组   series / board_payload —— 可从 data/raw/ 完全重建，不必备份
"""

from __future__ import annotations

from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Date,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Text,
    UniqueConstraint,
    text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from .database import Base


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# ── 配置组 ──────────────────────────────────────────────────────────────


class Admin(Base):
    """单管理员，约定只有 id=1 一行。独立成表是为了将来加多用户不搬数据。"""

    __tablename__ = "admin"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    password_hash: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow,
                                                 onupdate=utcnow, nullable=False)


class Setting(Base):
    """全局开关。配置项清单在代码常量里，这里只存被改过的值——
    升级镜像后新增配置项自动出现在设置页，不需要迁移脚本插默认行。"""

    __tablename__ = "setting"

    key: Mapped[str] = mapped_column(Text, primary_key=True)
    value: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow,
                                                 onupdate=utcnow, nullable=False)

    @classmethod
    def is_sample(cls, db) -> bool:
        marker = db.get(cls, "sample_instance")
        return marker is not None and marker.value == "true"


class App(Base):
    __tablename__ = "app"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    # 稳定标识，进 URL 和状态键；迁移时必须等于旧 ASC_APPS 里的名字（"Orbit"），
    # 否则 ratings/reviews 等按名字键控的状态就对不上了
    key: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    icon: Mapped[str | None] = mapped_column(Text)
    sort: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    targets: Mapped[list["Target"]] = relationship(back_populates="app",
                                                   cascade="all, delete-orphan")


class Connection(Base):
    """一套凭据 = 一个平台账号。Vendor Number、GCS 桶名这类账号级配置放这里，
    App ID / 包名放 Target——一套 ASC 账号下挂着三个 App，绑在 App 上要录三遍。"""

    __tablename__ = "connection"
    __table_args__ = (UniqueConstraint("provider", "key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    provider: Mapped[str] = mapped_column(Text, nullable=False)
    # 参与 data/raw/<provider>/<key>/ 路径，创建后不允许改——改了历史原始件就失联了
    key: Mapped[str] = mapped_column(Text, nullable=False, default="default")
    name: Mapped[str] = mapped_column(Text, nullable=False)
    # 整个凭据 JSON 加密后存一列。字段集合由 Provider 声明、随版本变化，
    # 一字段一行的话每次加字段都要迁移；整体加密则 schema 稳定
    credentials_enc: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_test_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_test_ok: Mapped[bool | None] = mapped_column(Boolean)
    last_test_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow,
                                                 onupdate=utcnow, nullable=False)

    targets: Mapped[list["Target"]] = relationship(back_populates="connection",
                                                   cascade="all, delete-orphan")


class Target(Base):
    """App 在某个平台上的标识：Apple App ID / Play 包名 / GitHub 仓库。"""

    __tablename__ = "target"
    __table_args__ = (UniqueConstraint("connection_id", "external_id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    app_id: Mapped[int] = mapped_column(ForeignKey("app.id", ondelete="CASCADE"),
                                        nullable=False)
    connection_id: Mapped[int] = mapped_column(ForeignKey("connection.id", ondelete="CASCADE"),
                                               nullable=False)
    external_id: Mapped[str] = mapped_column(Text, nullable=False)
    # App 级额外配置 JSON。github 用 {"main": true} 标主仓
    config: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    app: Mapped[App] = relationship(back_populates="targets")
    connection: Mapped[Connection] = relationship(back_populates="targets")


class CollectorConfig(Base):
    """调度配置。

    两个可空外键 + CHECK，而不是 (scope_type, scope_id) 多态外键：
    多态外键 SQLite 强制不了，删除连接时也不会级联清理，会留悬空引用。
    UNIQUE 里的 NULL 在 SQLite 中彼此不相等，所以唯一性由下面两个部分索引兜底。
    """

    __tablename__ = "collector_config"
    __table_args__ = (
        CheckConstraint("(connection_id IS NULL) != (target_id IS NULL)",
                        name="ck_exactly_one_scope"),
        # UNIQUE 约束里的 NULL 在 SQLite 中彼此不相等，同一 (collector, 目标) 能插重复行，
        # 所以唯一性用两个部分唯一索引兜底（各覆盖一种作用域）
        Index("ux_cc_conn", "collector_key", "connection_id", unique=True,
              sqlite_where=text("target_id IS NULL")),
        Index("ux_cc_target", "collector_key", "target_id", unique=True,
              sqlite_where=text("connection_id IS NULL")),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    collector_key: Mapped[str] = mapped_column(Text, nullable=False)
    connection_id: Mapped[int | None] = mapped_column(
        ForeignKey("connection.id", ondelete="CASCADE"))
    target_id: Mapped[int | None] = mapped_column(
        ForeignKey("target.id", ondelete="CASCADE"))
    # NULL = 跟随代码里的默认值。这样调整默认节奏时，没自定义过的用户自动跟上；
    # 抄默认值进来的话就永远停在建行那天的旧值
    cron: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    jitter_seconds: Mapped[int] = mapped_column(Integer, default=300, nullable=False)
    options: Mapped[str | None] = mapped_column(Text)  # JSON，如 {"backfill_days": 365}
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow,
                                                 onupdate=utcnow, nullable=False)


# ── 执行记录 ────────────────────────────────────────────────────────────


class Run(Base):
    """一次采集执行。

    外键 SET NULL 而非 CASCADE：删掉一个 App 不该抹掉它的历史执行记录——
    那正是排查「这个 App 当时为什么没数据」要看的东西。

    fetched/skipped 是这张表的核心价值：有了它们才可能自动发现
    「某采集器连续 15 天 fetched=0」（这次卡了半个月才被人工发现的那个 bug）。
    """

    __tablename__ = "run"
    __table_args__ = (
        Index("ix_run_collector_time", "collector_key", "started_at"),
        Index("ix_run_status", "status"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    collector_key: Mapped[str] = mapped_column(Text, nullable=False)
    connection_id: Mapped[int | None] = mapped_column(
        ForeignKey("connection.id", ondelete="SET NULL"))
    target_id: Mapped[int | None] = mapped_column(
        ForeignKey("target.id", ondelete="SET NULL"))
    trace_id: Mapped[str] = mapped_column(Text, unique=True, nullable=False)
    trigger: Mapped[str] = mapped_column(Text, nullable=False)   # schedule|manual|startup|cli
    status: Mapped[str] = mapped_column(Text, nullable=False)    # running|ok|partial|failed|skipped
    started_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    fetched: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    skipped: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    error: Mapped[str | None] = mapped_column(Text)
    stats: Mapped[str | None] = mapped_column(Text)  # JSON
    rebuild_status: Mapped[str | None] = mapped_column(Text)


class RunLog(Base):
    __tablename__ = "run_log"
    __table_args__ = (Index("ix_run_log_run", "run_id", "id"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    run_id: Mapped[int] = mapped_column(ForeignKey("run.id", ondelete="CASCADE"),
                                        nullable=False)
    ts: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    level: Mapped[str] = mapped_column(Text, nullable=False)
    message: Mapped[str] = mapped_column(Text, nullable=False)


class NotifyChannel(Base):
    """通知渠道：一条 webhook / 一个 bot。config 加密存储（含 token / webhook 地址），
    字段结构由 services/notify.py 的 CHANNEL_TYPES 声明——同 Provider 凭据表单一个套路。"""

    __tablename__ = "notify_channel"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    type: Mapped[str] = mapped_column(Text, nullable=False)   # telegram|bark|feishu|...
    name: Mapped[str] = mapped_column(Text, nullable=False)
    config_enc: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class Subscription(Base):
    """报告订阅：渠道 × App × 周期。发送结果记在行上（订阅量级小，不值得单独开表）。"""

    __tablename__ = "subscription"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    channel_id: Mapped[int] = mapped_column(
        ForeignKey("notify_channel.id", ondelete="CASCADE"), nullable=False)
    app_id: Mapped[int] = mapped_column(ForeignKey("app.id", ondelete="CASCADE"),
                                        nullable=False)
    cadence: Mapped[str] = mapped_column(Text, nullable=False)   # weekly|monthly
    # NULL = 跟随默认发送节奏（周报周一 13:00 / 月报每月 2 日 13:00，等采集先跑完）
    cron: Mapped[str | None] = mapped_column(Text)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_sent_at: Mapped[datetime | None] = mapped_column(DateTime)
    last_status: Mapped[str | None] = mapped_column(Text)    # ok|failed
    last_error: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


# ── 指标组（可从 raw/ 完全重建）─────────────────────────────────────────


class ReleaseWatch(Base):
    """Manual rollout metadata and opt-in checkpoint preferences."""

    __tablename__ = "release_watch"
    __table_args__ = (UniqueConstraint("app_id", "source", "external_id", "version"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    app_id: Mapped[int] = mapped_column(ForeignKey("app.id", ondelete="CASCADE"), nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    external_id: Mapped[str] = mapped_column(Text, nullable=False)
    version: Mapped[str] = mapped_column(Text, nullable=False)
    rollout_date: Mapped[date | None] = mapped_column(Date)
    timezone: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False)
    channel_id: Mapped[int | None] = mapped_column(ForeignKey("notify_channel.id", ondelete="SET NULL"))
    checkpoint_days: Mapped[str] = mapped_column(Text, nullable=False)
    send_correction: Mapped[bool] = mapped_column(Boolean, nullable=False)
    enabled_at: Mapped[datetime | None] = mapped_column(DateTime)


class ReleaseEvent(Base):
    """A local timeline annotation, separate from collected reports."""

    __tablename__ = "release_event"
    __table_args__ = (Index("ix_release_event_window", "app_id", "source", "event_date"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    app_id: Mapped[int] = mapped_column(ForeignKey("app.id", ondelete="CASCADE"), nullable=False)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    event_date: Mapped[date] = mapped_column(Date, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    title: Mapped[str] = mapped_column(Text, nullable=False)
    note: Mapped[str] = mapped_column(Text, nullable=False)


class ReleaseDelivery(Base):
    """A durable claim keyed by watch, rollout anchor, and checkpoint."""

    __tablename__ = "release_delivery"
    __table_args__ = (UniqueConstraint("watch_id", "anchor_date", "days", "correction"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    watch_id: Mapped[int] = mapped_column(ForeignKey("release_watch.id", ondelete="CASCADE"),
                                         nullable=False)
    anchor_date: Mapped[date] = mapped_column(Date, nullable=False)
    days: Mapped[int] = mapped_column(Integer, nullable=False)
    correction: Mapped[bool] = mapped_column(Boolean, nullable=False)
    status: Mapped[str] = mapped_column(Text, nullable=False)
    waiting_for: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class PlatformEvent(Base):
    """A verified, app-scoped delivery. Keep a small allowlisted summary."""

    __tablename__ = "platform_event"
    __table_args__ = (
        UniqueConstraint("source", "target_id", "event_id"),
        Index("ix_platform_event_target_time", "target_id", "occurred_at"),
    )

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    source: Mapped[str] = mapped_column(Text, nullable=False)
    target_id: Mapped[int] = mapped_column(ForeignKey("target.id", ondelete="CASCADE"), nullable=False)
    event_id: Mapped[str] = mapped_column(Text, nullable=False)
    kind: Mapped[str] = mapped_column(Text, nullable=False)
    occurred_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)
    payload: Mapped[str] = mapped_column(Text, nullable=False)
    received_at: Mapped[datetime] = mapped_column(DateTime, nullable=False, default=utcnow)


class Series(Base):
    """解析产物（状态）。key 含作用域前缀：
      连接级  "<provider>:<conn_key>:<state>"          如 "apple:default:sales_daily"
      目标级  "<provider>:<conn_key>:<ext_id>:<state>"  如 "apple:default:1234567890:reviews"

    app_id 冗余存 target 所属 App，删 App 级联清掉它的派生数据；
    连接级状态（含多 App 数据）为 NULL，不随单个 App 删除。
    """

    __tablename__ = "series"
    __table_args__ = (UniqueConstraint("key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    app_id: Mapped[int | None] = mapped_column(ForeignKey("app.id", ondelete="CASCADE"))
    key: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[str] = mapped_column(Text, nullable=False)  # JSON
    # 刻意冗余：新鲜度检查不该为拿一个日期去解析 450KB 的 payload。
    # 写入方尽力而为地填（ISO 字符串）；填不出就 NULL，doctor 退回读健康看板载荷
    latest_date: Mapped[str | None] = mapped_column(Text)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow,
                                                 onupdate=utcnow, nullable=False)


class BoardPayload(Base):
    """预计算的看板载荷。等价于旧的 data.json，拆成按板、按 App 的分片。"""

    __tablename__ = "board_payload"
    __table_args__ = (UniqueConstraint("app_id", "board_key"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    app_id: Mapped[int] = mapped_column(ForeignKey("app.id", ondelete="CASCADE"),
                                        nullable=False)
    board_key: Mapped[str] = mapped_column(Text, nullable=False)
    payload: Mapped[str] = mapped_column(Text, nullable=False)  # JSON
    built_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)


class ReportShare(Base):
    """A single revocable, time-limited snapshot with both display languages."""

    __tablename__ = "report_share"
    __table_args__ = (Index("ix_report_share_expiry", "expires_at"),)

    id: Mapped[str] = mapped_column(Text, primary_key=True)
    app_id: Mapped[int] = mapped_column(ForeignKey("app.id", ondelete="CASCADE"), nullable=False)
    subscription_id: Mapped[int | None] = mapped_column(ForeignKey("subscription.id", ondelete="CASCADE"))
    cadence: Mapped[str] = mapped_column(Text, nullable=False)
    period: Mapped[str] = mapped_column(Text, nullable=False)
    name: Mapped[str] = mapped_column(Text, nullable=False)
    snapshot: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime, nullable=False)


class ReviewTriage(Base):
    """Local decisions survive report replacement and dashboard rebuilds."""

    __tablename__ = "review_triage"
    app_id: Mapped[int] = mapped_column(ForeignKey("app.id", ondelete="CASCADE"), primary_key=True)
    source: Mapped[str] = mapped_column(Text, primary_key=True)
    external_id: Mapped[str] = mapped_column(Text, primary_key=True)
    review_id: Mapped[str] = mapped_column(Text, primary_key=True)
    done: Mapped[bool] = mapped_column(Boolean, default=False)
    snoozed_until: Mapped[date | None] = mapped_column(Date)
    tags: Mapped[str] = mapped_column(Text, default="[]")
    fixed_in: Mapped[str] = mapped_column(Text, default="")
    revision: Mapped[int] = mapped_column(Integer, default=0)
