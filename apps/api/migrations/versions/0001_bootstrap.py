"""Bootstrap pgvector and worker liveness only."""

import sqlalchemy as sa
from alembic import op

revision = "0001_bootstrap"
down_revision = None
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.create_table(
        "worker_heartbeat",
        sa.Column("singleton", sa.Boolean(), primary_key=True),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("singleton", name="ck_worker_heartbeat_singleton"),
    )


def downgrade():
    op.drop_table("worker_heartbeat")
    # The extension may be shared with other schema objects; do not destroy it.
