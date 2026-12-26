"""采集与看板重建分别记录结果。"""
import sqlalchemy as sa
from alembic import op

revision = "0003_rebuild_status"
down_revision = "0002_notify_subscription"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("run", sa.Column("rebuild_status", sa.Text, nullable=True))


def downgrade() -> None:
    op.drop_column("run", "rebuild_status")
