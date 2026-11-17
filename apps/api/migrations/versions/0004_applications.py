"""T007 candidates and explicit applications."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004_applications"
down_revision = "0003_vacancies"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "candidates",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("display_name", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="active"),
        sa.Column("revision", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("approved_profile_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("status IN ('active','deleting')", name="ck_candidates_status"),
    )
    op.create_table(
        "applications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "vacancy_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("vacancies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "candidate_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("candidates.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("revision", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("current_evaluation_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("desired_input_revision", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.UniqueConstraint(
            "vacancy_id", "candidate_id", name="uq_applications_vacancy_candidate"
        ),
    )
    op.create_index("ix_applications_vacancy_created", "applications", ["vacancy_id", "created_at"])
    op.create_index("ix_applications_candidate_id", "applications", ["candidate_id"])


def downgrade():
    op.drop_index("ix_applications_candidate_id", table_name="applications")
    op.drop_index("ix_applications_vacancy_created", table_name="applications")
    op.drop_table("applications")
    op.drop_table("candidates")
