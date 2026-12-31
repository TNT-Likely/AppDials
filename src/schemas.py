"""全部 Pydantic 模型（单文件）。router 里不放业务判断，序列化形状都在这。"""

from __future__ import annotations

from datetime import datetime, timezone
import re
from typing import Annotated, Literal

from pydantic import BaseModel, Field, PlainSerializer, field_validator


def _utc_iso(v: datetime) -> str:
    """SQLite 存的是 naive UTC（models.utcnow 的墙钟落库后丢 tzinfo）。
    序列化时必须补回时区标记，前端才能按浏览器本地时区显示——
    不补的话 `2026-08-07T14:32:00` 会被直接当本地时间读（实测踩中，差 8 小时）。
    约定：库里的 naive datetime 一律视为 UTC。"""
    if v.tzinfo is None:
        v = v.replace(tzinfo=timezone.utc)
    return v.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


UtcDateTime = Annotated[datetime, PlainSerializer(_utc_iso, return_type=str)]


# ── auth ──
class LoginIn(BaseModel):
    password: str


class PasswordChangeIn(BaseModel):
    current: str
    new: str = Field(min_length=8)


# ── providers（只读声明，前端据此渲染表单）──
class FieldOut(BaseModel):
    key: str
    label: str
    type: str
    required: bool
    help: str
    placeholder: str


class CollectorSpecOut(BaseModel):
    key: str
    name: str
    scope: str
    default_cron: str
    description: str


class ProviderOut(BaseModel):
    key: str
    name: str
    credential_fields: list[FieldOut]
    target_field: FieldOut
    collectors: list[CollectorSpecOut]


# ── connections ──
class ConnectionIn(BaseModel):
    provider: str
    name: str
    key: str = "default"
    credentials: dict[str, str] = {}


class ConnectionPatch(BaseModel):
    name: str | None = None
    enabled: bool | None = None
    # 值为哨兵 "******" 的字段不改；空字符串显式清除
    credentials: dict[str, str] | None = None


class ConnectionOut(BaseModel):
    id: int
    provider: str
    key: str
    name: str
    enabled: bool
    credentials: dict[str, str]   # 已脱敏
    last_test_at: UtcDateTime | None
    last_test_ok: bool | None
    last_test_error: str | None


class TestResultOut(BaseModel):
    ok: bool
    message: str
    duration_ms: int
    detail: dict = {}


# ── apps / targets ──
class TargetIn(BaseModel):
    connection_id: int
    external_id: str
    config: dict = {}


class GitHubPackageBinding(BaseModel):
    name: str = Field(min_length=1, max_length=250)
    type: Literal["container", "npm", "maven", "rubygems", "docker", "nuget"] = "container"
    owner_type: Literal["org", "user", "self"] = "org"

    @field_validator("name", mode="before")
    @classmethod
    def valid_name(cls, value: str) -> str:
        if not isinstance(value, str):
            raise ValueError("Enter a GitHub package name.")
        name = value.strip()
        if not re.fullmatch(r"[-A-Za-z0-9@._+/]+", name) or any(
            part in {"", ".", ".."} for part in name.split("/")
        ):
            raise ValueError("Enter a GitHub package name, such as notes or @owner/notes.")
        return name


GitHubPackageBindings = Annotated[list[GitHubPackageBinding], Field(max_length=5)]


class TargetPatch(BaseModel):
    enabled: bool | None = None
    create_analytics_requests: bool | None = None
    github_packages: GitHubPackageBindings | None = None


class TargetCheckIn(BaseModel):
    external_id: str


class TargetOut(BaseModel):
    id: int
    connection_id: int
    provider: str
    connection_name: str
    external_id: str
    config: dict
    enabled: bool


class AppIn(BaseModel):
    key: str
    name: str
    icon: str | None = None


class AppPatch(BaseModel):
    name: str | None = None
    icon: str | None = None
    sort: int | None = None
    enabled: bool | None = None


class AppOut(BaseModel):
    id: int
    key: str
    name: str
    icon: str | None
    sort: int
    enabled: bool
    targets: list[TargetOut]


class GuidedSetupIn(TargetIn):
    app_id: int | None = None
    app_key: str = Field("", max_length=120)
    app_name: str = Field("", max_length=120)


class GuidedSetupOut(BaseModel):
    app: AppOut
    target: TargetOut


# ── collectors / runs ──
class CollectorConfigOut(BaseModel):
    id: int
    collector_key: str
    provider: str
    name: str
    scope_label: str          # "App Store Connect" / "Orbit · 1234567890"
    cron: str | None
    effective_cron: str
    enabled: bool
    last_run_id: int | None = None
    last_run_at: UtcDateTime | None
    # 调度器给的下次执行时间；采集器停用或调度器未运行（CLI 场景）时为 None
    next_run_at: UtcDateTime | None
    last_status: str | None
    last_fetched: int | None
    last_error: str | None
    last_rebuild_status: str | None = None
    last_stats: dict = {}


class CollectorConfigPatch(BaseModel):
    cron: str | None = None      # 空字符串 = 恢复默认
    enabled: bool | None = None


class RunOut(BaseModel):
    id: int
    collector_key: str
    trigger: str
    status: str
    trace_id: str
    started_at: UtcDateTime
    finished_at: UtcDateTime | None
    duration_ms: int | None
    fetched: int
    skipped: int
    error: str | None
    stats: dict
    rebuild_status: str | None


class RunLogOut(BaseModel):
    ts: UtcDateTime
    level: str
    message: str


# ── 通知渠道 / 订阅 ──
class ChannelIn(BaseModel):
    type: str
    name: str
    config: dict[str, str] = {}


class ChannelPatch(BaseModel):
    name: str | None = None
    enabled: bool | None = None
    config: dict[str, str] | None = None   # 哨兵 "******" = 不改


class ChannelOut(BaseModel):
    id: int
    type: str
    type_name: str
    name: str
    enabled: bool
    config: dict[str, str]   # 已脱敏
    subscription_count: int


class SubscriptionIn(BaseModel):
    channel_id: int
    app_id: int
    cadence: str             # weekly | monthly
    cron: str | None = None  # None = 跟随默认节奏


class SubscriptionPatch(BaseModel):
    cron: str | None = None      # 空字符串 = 恢复默认
    enabled: bool | None = None


class SubscriptionOut(BaseModel):
    id: int
    channel_id: int
    channel_name: str
    app_id: int
    app_name: str
    cadence: str
    cron: str | None
    effective_cron: str
    enabled: bool
    last_sent_at: UtcDateTime | None
    last_status: str | None
    last_error: str | None
