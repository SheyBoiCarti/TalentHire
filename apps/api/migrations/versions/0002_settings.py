"""T005 settings singleton: independent capability metadata and revisions."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0002_settings"
down_revision = "0001_bootstrap"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "ai_settings",
        sa.Column("id", sa.SmallInteger(), primary_key=True),
        sa.Column("llm", postgresql.JSONB(), nullable=True),
        sa.Column("llm_revision", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("embedding", postgresql.JSONB(), nullable=True),
        sa.Column("embedding_revision", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("active_generation_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.CheckConstraint("id = 1", name="ck_ai_settings_singleton"),
    )
    op.execute("INSERT INTO ai_settings (id) VALUES (1) ON CONFLICT DO NOTHING")


def downgrade():
    op.drop_table("ai_settings")
