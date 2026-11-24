"""Persist automatic ranking runs and vacancy-specific CV links."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB, UUID

revision = "0014_recruiter_ranking"
down_revision = "0013_upload_receipts"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "suggestion_runs",
        sa.Column("review_edited", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column("applications", sa.Column("cv_document_id", UUID()))
    op.add_column("applications", sa.Column("removed_at", sa.DateTime(timezone=True)))
    op.create_foreign_key(
        "fk_applications_cv_document",
        "applications",
        "documents",
        ["cv_document_id", "candidate_id"],
        ["id", "candidate_id"],
        deferrable=True,
        initially="DEFERRED",
    )
    op.execute("""
        UPDATE applications a SET cv_document_id = COALESCE(
            (SELECT d.id FROM cv_upload_receipts r JOIN documents d ON d.id::text = r.payload->>'document_id'
             WHERE a.id::text = r.payload->>'application_id' AND d.candidate_id = a.candidate_id LIMIT 1),
            (SELECT d.id FROM documents d WHERE d.candidate_id = a.candidate_id
             ORDER BY d.created_at DESC, d.id DESC LIMIT 1)
        ) WHERE EXISTS (SELECT FROM documents d WHERE d.candidate_id = a.candidate_id)
    """)
    op.create_index(
        "ix_jobs_extract_document",
        "jobs",
        [sa.text("(payload->>'document_id')"), "created_at", "id"],
        postgresql_where=sa.text("kind = 'document.extract'"),
    )
    op.create_table(
        "ranking_runs",
        sa.Column("id", UUID(), primary_key=True),
        sa.Column(
            "vacancy_id", UUID(), sa.ForeignKey("vacancies.id", ondelete="CASCADE"), nullable=False
        ),
        sa.Column(
            "criteria_version_id",
            UUID(),
            sa.ForeignKey("criteria_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("scoring_version", sa.String(), nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("published_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("criteria_version_id", "scoring_version"),
    )
    op.create_index("ix_ranking_runs_vacancy_id", "ranking_runs", ["vacancy_id"])
    op.create_table(
        "ranking_results",
        sa.Column(
            "run_id", UUID(), sa.ForeignKey("ranking_runs.id", ondelete="CASCADE"), primary_key=True
        ),
        sa.Column(
            "application_id",
            UUID(),
            sa.ForeignKey("applications.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "profile_id",
            UUID(),
            sa.ForeignKey("profile_versions.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("profile_ordinal", sa.Integer(), nullable=False),
        sa.Column("score", sa.Numeric(5, 2)),
        sa.Column("required_gaps", JSONB(), nullable=False),
        sa.Column("breakdown", JSONB(), nullable=False),
        sa.Column("provenance", JSONB(), nullable=False),
    )
    op.create_index("ix_ranking_results_application_id", "ranking_results", ["application_id"])


def downgrade():
    op.drop_table("ranking_results")
    op.drop_table("ranking_runs")
    op.drop_index("ix_jobs_extract_document", table_name="jobs")
    op.drop_constraint("fk_applications_cv_document", "applications", type_="foreignkey")
    op.drop_column("applications", "removed_at")
    op.drop_column("applications", "cv_document_id")
    op.drop_column("suggestion_runs", "review_edited")
