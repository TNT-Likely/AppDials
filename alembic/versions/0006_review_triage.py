"""Separate local review triage from replaceable provider data."""

from alembic import op
import sqlalchemy as sa

revision = "0006_review_triage"
down_revision = "0005_report_shares"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "review_triage",
        sa.Column("app_id", sa.Integer(), sa.ForeignKey("app.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("source", sa.Text(), primary_key=True),
        sa.Column("external_id", sa.Text(), primary_key=True),
        sa.Column("review_id", sa.Text(), primary_key=True),
        sa.Column("done", sa.Boolean(), nullable=False),
        sa.Column("snoozed_until", sa.Date()),
        sa.Column("tags", sa.Text(), nullable=False),
        sa.Column("fixed_in", sa.Text(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("review_triage")
