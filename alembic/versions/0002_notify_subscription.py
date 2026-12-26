"""通知渠道与报告订阅。

周报/月报订阅功能（0.1.3）：notify_channel 存加密的渠道配置（bot token /
webhook 地址），subscription 把渠道 × App × 周期绑起来，发送结果记在行上。
这是 0001 压平之后第一条真正的增量迁移——NAS 升级镜像时由启动自举自动应用。
"""

import sqlalchemy as sa
from alembic import op

revision = "0002_notify_subscription"
down_revision = "0001_init"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "notify_channel",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("type", sa.Text, nullable=False),
        sa.Column("name", sa.Text, nullable=False),
        sa.Column("config_enc", sa.Text),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default="1"),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )
    op.create_table(
        "subscription",
        sa.Column("id", sa.Integer, primary_key=True),
        sa.Column("channel_id", sa.Integer,
                  sa.ForeignKey("notify_channel.id", ondelete="CASCADE"), nullable=False),
        sa.Column("app_id", sa.Integer,
                  sa.ForeignKey("app.id", ondelete="CASCADE"), nullable=False),
        sa.Column("cadence", sa.Text, nullable=False),
        sa.Column("cron", sa.Text),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default="1"),
        sa.Column("last_sent_at", sa.DateTime),
        sa.Column("last_status", sa.Text),
        sa.Column("last_error", sa.Text),
        sa.Column("created_at", sa.DateTime, nullable=False),
    )


def downgrade() -> None:
    op.drop_table("subscription")
    op.drop_table("notify_channel")
