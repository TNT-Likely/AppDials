"""建全部 10 张表。

首发压平成一个迁移：没有外部用户需要向前兼容，不背开发期历史。
表结构设计：
  · collector_config 用两个可空外键 + CHECK 而非多态外键（SQLite 强制不了多态）
  · run 的外键 SET NULL 而非 CASCADE（删 App 保留其历史执行记录）
  · series.key 含作用域前缀，app_id 只是删除级联用的冗余
"""

import sqlalchemy as sa
from alembic import op

revision = "0001_init"
down_revision = None
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "admin",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("password_hash", sa.Text, nullable=False),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )
    op.create_table(
        "setting",
        sa.Column("key", sa.Text, primary_key=True),
        sa.Column("value", sa.Text),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )
    op.create_table(
        "app",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("key", sa.Text, nullable=False, unique=True),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("icon", sa.Text),
        sa.Column("sort", sa.Integer, nullable=False, server_default="0"),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_table(
        "connection",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("provider", sa.Text, nullable=False),
        sa.Column("key", sa.Text, nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("credentials_enc", sa.Text),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default="1"),
        sa.Column("last_test_at", sa.DateTime),
        sa.Column("last_test_ok", sa.Boolean),
        sa.Column("last_test_error", sa.Text),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("provider", "key"),
    )
    op.create_table(
        "target",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("app_id", sa.Integer,
                  sa.ForeignKey("app.id", ondelete="CASCADE"), nullable=False),
        sa.Column("connection_id", sa.Integer,
                  sa.ForeignKey("connection.id", ondelete="CASCADE"), nullable=False),
        sa.Column("external_id", sa.Text, nullable=False),
        sa.Column("config", sa.Text),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("connection_id", "external_id"),
    )
    op.create_table(
        "collector_config",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("collector_key", sa.Text, nullable=False),
        sa.Column("connection_id", sa.Integer,
                  sa.ForeignKey("connection.id", ondelete="CASCADE")),
        sa.Column("target_id", sa.Integer,
                  sa.ForeignKey("target.id", ondelete="CASCADE")),
        sa.Column("cron", sa.Text),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default="1"),
        sa.Column("jitter_seconds", sa.Integer, nullable=False, server_default="300"),
        sa.Column("options", sa.Text),
        sa.Column("created_at", sa.DateTime, nullable=False),
        sa.Column("updated_at", sa.DateTime, nullable=False),
        sa.CheckConstraint("(connection_id IS NULL) != (target_id IS NULL)",
                           name="ck_exactly_one_scope"),
    )
    # UNIQUE 约束里的 NULL 在 SQLite 中彼此不相等，唯一性用部分唯一索引兜底
    op.create_index("ux_cc_conn", "collector_config", ["collector_key", "connection_id"],
                    unique=True, sqlite_where=sa.text("target_id IS NULL"))
    op.create_index("ux_cc_target", "collector_config", ["collector_key", "target_id"],
                    unique=True, sqlite_where=sa.text("connection_id IS NULL"))

    op.create_table(
        "run",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("collector_key", sa.Text, nullable=False),
        sa.Column("connection_id", sa.Integer,
                  sa.ForeignKey("connection.id", ondelete="SET NULL")),
        sa.Column("target_id", sa.Integer,
                  sa.ForeignKey("target.id", ondelete="SET NULL")),
        sa.Column("trace_id", sa.Text, nullable=False, unique=True),
        sa.Column("trigger", sa.Text, nullable=False),
        sa.Column("status", sa.Text, nullable=False),
        sa.Column("started_at", sa.DateTime, nullable=False),
        sa.Column("finished_at", sa.DateTime),
        sa.Column("duration_ms", sa.Integer),
        sa.Column("fetched", sa.Integer, nullable=False, server_default="0"),
        sa.Column("skipped", sa.Integer, nullable=False, server_default="0"),
        sa.Column("error", sa.Text),
        sa.Column("stats", sa.Text),
    )
    op.create_index("ix_run_collector_time", "run", ["collector_key", "started_at"])
    op.create_index("ix_run_status", "run", ["status"])

    op.create_table(
        "run_log",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("run_id", sa.Integer,
                  sa.ForeignKey("run.id", ondelete="CASCADE"), nullable=False),
        sa.Column("ts", sa.DateTime, nullable=False),
        sa.Column("level", sa.Text, nullable=False),
        sa.Column("message", sa.Text, nullable=False),
    )
    op.create_index("ix_run_log_run", "run_log", ["run_id", "id"])

    op.create_table(
        "series",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("app_id", sa.Integer, sa.ForeignKey("app.id", ondelete="CASCADE")),
        sa.Column("key", sa.Text, nullable=False, unique=True),
        sa.Column("payload", sa.Text, nullable=False),
        sa.Column("latest_date", sa.Text),
        sa.Column("updated_at", sa.DateTime, nullable=False),
    )
    op.create_table(
        "board_payload",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("app_id", sa.Integer,
                  sa.ForeignKey("app.id", ondelete="CASCADE"), nullable=False),
        sa.Column("board_key", sa.Text, nullable=False),
        sa.Column("payload", sa.Text, nullable=False),
        sa.Column("built_at", sa.DateTime, nullable=False),
        sa.UniqueConstraint("app_id", "board_key"),
    )


def downgrade() -> None:
    for table in ("board_payload", "series", "run_log", "run",
                  "collector_config", "target", "connection", "app", "setting", "admin"):
        op.drop_table(table)
