"""Persist CV upload batches and per-file receipts."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0013_upload_receipts"
down_revision = "0012_jobs_application_indexes"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "cv_upload_batches",
        sa.Column("id", UUID(as_uuid=True), primary_key=True),
        sa.Column("vacancy_id", UUID(as_uuid=True), sa.ForeignKey("vacancies.id", ondelete="CASCADE"), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_cv_upload_batches_vacancy_created", "cv_upload_batches", ["vacancy_id", "created_at", "id"])
    op.create_table(
        "cv_upload_receipts",
        sa.Column("batch_id", UUID(as_uuid=True), sa.ForeignKey("cv_upload_batches.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("ordinal", sa.Integer(), primary_key=True),
        sa.Column("candidate_id", UUID(as_uuid=True), sa.ForeignKey("candidates.id", ondelete="CASCADE"), nullable=True),
        sa.Column("payload", JSONB(), nullable=False),
    )
    op.create_index("ix_cv_upload_receipts_candidate", "cv_upload_receipts", ["candidate_id"])


def downgrade():
    op.drop_table("cv_upload_receipts")
    op.drop_table("cv_upload_batches")
