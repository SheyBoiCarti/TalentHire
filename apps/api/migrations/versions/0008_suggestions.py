"""T012 suggestion runs for description-suggested criteria drafts."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0008_suggestions"
down_revision = "0007_profiles"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "suggestion_runs",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "vacancy_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("vacancies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("description_revision", sa.BigInteger(), nullable=False),
        sa.Column("llm_revision", sa.BigInteger(), nullable=False),
        sa.Column("provenance", postgresql.JSONB(), nullable=False),
        sa.Column("job_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("draft", postgresql.JSONB(), nullable=False),
        sa.Column("stale", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("clock_timestamp()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("clock_timestamp()"),
        ),
        sa.UniqueConstraint("job_id", name="uq_suggestion_runs_job_id"),
    )
    op.create_index(
        "ix_suggestion_runs_vacancy_id",
        "suggestion_runs",
        ["vacancy_id"],
    )


def downgrade():
    op.drop_index("ix_suggestion_runs_vacancy_id", table_name="suggestion_runs")
    op.drop_table("suggestion_runs")
