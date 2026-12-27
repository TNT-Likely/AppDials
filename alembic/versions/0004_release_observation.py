"""Release rollout metadata, timeline events and durable checkpoint claims."""

import sqlalchemy as sa
from alembic import op

revision = "0004_release_observation"
down_revision = "0003_rebuild_status"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "release_watch",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("app_id", sa.Integer(), sa.ForeignKey("app.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("external_id", sa.Text(), nullable=False),
        sa.Column("version", sa.Text(), nullable=False),
        sa.Column("rollout_date", sa.Date()),
        sa.Column("timezone", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("channel_id", sa.Integer(), sa.ForeignKey("notify_channel.id", ondelete="SET NULL")),
        sa.Column("checkpoint_days", sa.Text(), nullable=False),
        sa.Column("send_correction", sa.Boolean(), nullable=False),
        sa.Column("enabled_at", sa.DateTime()),
        sa.UniqueConstraint("app_id", "source", "external_id", "version"),
    )
    op.create_table(
        "release_event",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("app_id", sa.Integer(), sa.ForeignKey("app.id", ondelete="CASCADE"), nullable=False),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("event_date", sa.Date(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("note", sa.Text(), nullable=False),
    )
    op.create_index("ix_release_event_window", "release_event", ["app_id", "source", "event_date"])
    op.create_table(
        "release_delivery",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("watch_id", sa.Integer(), sa.ForeignKey("release_watch.id", ondelete="CASCADE"),
                  nullable=False),
        sa.Column("anchor_date", sa.Date(), nullable=False),
        sa.Column("days", sa.Integer(), nullable=False),
        sa.Column("correction", sa.Boolean(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("waiting_for", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("watch_id", "anchor_date", "days", "correction"),
    )


def downgrade() -> None:
    op.drop_table("release_delivery")
    op.drop_index("ix_release_event_window", table_name="release_event")
    op.drop_table("release_event")
    op.drop_table("release_watch")
