"""Add candidate_id and payload->>application_id indexes on jobs table.

Revision: 0012_jobs_application_indexes
Down Revision: 0011_review
"""

import sqlalchemy as sa
from alembic import op

revision = "0012_jobs_application_indexes"
down_revision = "0011_review"
branch_labels = None
depends_on = None


def upgrade():
    op.create_index(
        "ix_jobs_candidate_id",
        "jobs",
        ["candidate_id"],
    )
    op.create_index(
        "ix_jobs_payload_application_id",
        "jobs",
        [sa.text("(payload->>'application_id')")],
    )


def downgrade():
    op.drop_index("ix_jobs_payload_application_id", table_name="jobs")
    op.drop_index("ix_jobs_candidate_id", table_name="jobs")
