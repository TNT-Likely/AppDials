"""Archive normalized, verified platform events for each app target."""

from alembic import op
import sqlalchemy as sa

revision = "0007_platform_event"
down_revision = "0006_review_triage"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "platform_event",
        sa.Column("id", sa.Integer(), primary_key=True),
        sa.Column("source", sa.Text(), nullable=False),
        sa.Column("target_id", sa.Integer(), sa.ForeignKey("target.id", ondelete="CASCADE"), nullable=False),
        sa.Column("event_id", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(), nullable=False),
        sa.Column("payload", sa.Text(), nullable=False),
        sa.Column("received_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint("source", "target_id", "event_id"),
    )
    op.create_index("ix_platform_event_target_time", "platform_event", ["target_id", "occurred_at"])


def downgrade() -> None:
    op.drop_index("ix_platform_event_target_time", table_name="platform_event")
    op.drop_table("platform_event")
