"""Revocable report snapshots and a migration window for older signed links."""

from datetime import datetime, timedelta, timezone

import sqlalchemy as sa
from alembic import op

revision = "0005_report_shares"
down_revision = "0004_release_observation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "report_share",
        sa.Column("id", sa.Text(), primary_key=True),
        sa.Column("app_id", sa.Integer(), sa.ForeignKey("app.id", ondelete="CASCADE"), nullable=False),
        sa.Column("subscription_id", sa.Integer(), sa.ForeignKey("subscription.id", ondelete="CASCADE")),
        sa.Column("cadence", sa.Text(), nullable=False),
        sa.Column("period", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.Column("snapshot", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_report_share_expiry", "report_share", ["expires_at"])
    now = datetime.now(timezone.utc)
    settings = sa.table("setting", sa.column("key", sa.Text()), sa.column("value", sa.Text()),
                        sa.column("updated_at", sa.DateTime()))
    op.bulk_insert(settings, [{"key": "report_legacy_until", "updated_at": now,
                               "value": (now + timedelta(days=30)).isoformat()}])


def downgrade() -> None:
    op.execute("DELETE FROM setting WHERE key = 'report_legacy_until'")
    op.drop_table("report_share")
