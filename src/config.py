"""AppDials configuration, including aliases for existing installations."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import AliasChoices, Field
from pydantic_settings import BaseSettings, SettingsConfigDict

from ._paths import ROOT


def env_names(key: str) -> AliasChoices:
    return AliasChoices(f"APPDIALS_{key}", f"BEEMETRICS_{key}")


class Settings(BaseSettings):
    # data/ 是唯一的持久化目录：raw + SQLite + 主密钥。容器里挂一个卷到这里就是全量备份。
    data_dir: Path = Field(default=ROOT / "data", validation_alias=env_names("DATA_DIR"))

    # 不直接配 URL 而配目录，是为了让「挂一个卷」这个约定不可能被配歪；
    # 真需要（比如内存库跑测试）时用 APPDIALS_DATABASE_URL 整体覆盖。
    database_url_override: str = Field(default="", validation_alias=env_names("DATABASE_URL"))

    # 凭据加密主密钥（hex）。不配则首启自动生成写进 data/.master_key（600）。
    # 换机器迁移时要么带上那个文件，要么用这个变量注入同一把钥匙。
    secret_key: str = Field(default="", validation_alias=env_names("SECRET_KEY"))

    # 初始管理员密码。只在库里还没有管理员时生效；不配则随机生成并打印横幅。
    admin_password: str = Field(default="", validation_alias=env_names("ADMIN_PASSWORD"))

    # 调度器解释 cron 用的时区。默认跟商店后台的习惯（北京时间 11 点拉苹果 T+1 报告）。
    timezone: str = Field(default="Asia/Shanghai", alias="TZ")

    # 执行记录保留天数。run 行很小（4000 行/年），日志才是大头。
    run_retention_days: int = Field(default=180, validation_alias=env_names("RUN_RETENTION_DAYS"))
    log_retention_days: int = Field(default=30, validation_alias=env_names("LOG_RETENTION_DAYS"))

    # JWT session 有效期
    session_days: int = Field(default=7, validation_alias=env_names("SESSION_DAYS"))

    report_lang: str = Field(default="en", validation_alias=env_names("REPORT_LANG"))

    apple_root_cert_dir: Path | None = Field(default=None, validation_alias=env_names("APPLE_ROOT_CERT_DIR"))

    app_env: str = Field(default="production", validation_alias=env_names("ENV"))

    model_config = SettingsConfigDict(
        env_file=(ROOT / ".env", ROOT / ".env.local"),
        extra="ignore",
        populate_by_name=True,
    )

    @property
    def database_url(self) -> str:
        if self.database_url_override:
            return self.database_url_override
        database = self.data_dir / "appdials.db"
        legacy = self.data_dir / "beemetrics.db"
        if not database.exists() and legacy.is_file():
            database = legacy
        return f"sqlite:///{database}"

    @property
    def raw_dir(self) -> Path:
        return self.data_dir / "raw"

    @property
    def master_key_path(self) -> Path:
        return self.data_dir / ".master_key"


@lru_cache
def get_settings() -> Settings:
    return Settings()
