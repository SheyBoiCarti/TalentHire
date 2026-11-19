"""T019 review actions: manual review decisions and notes.

Revision: 0011_review
Down Revision: 0010_evaluations
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0011_review"
down_revision = "0010_evaluations"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "review_actions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "application_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("applications.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("shortlisted", sa.Boolean(), nullable=True),
        sa.Column("note", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column("reason", sa.Text(), nullable=False, server_default=sa.text("''")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("clock_timestamp()"),
        ),
    )
    op.create_index(
        "ix_review_actions_app_created_id",
        "review_actions",
        ["application_id", "created_at", "id"],
    )

    # Immutability trigger: review actions are append-only; UPDATE is prohibited.
    op.execute(
        """
        CREATE FUNCTION reject_review_action_mutation() RETURNS trigger AS $$
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                RAISE EXCEPTION 'Review actions are append-only';
            END IF;
            RETURN OLD;
        END;
        $$ LANGUAGE plpgsql;

        CREATE TRIGGER tr_reject_review_action_mutation
        BEFORE UPDATE ON review_actions
        FOR EACH ROW EXECUTE FUNCTION reject_review_action_mutation();
        """
    )


def downgrade():
    op.execute("DROP TRIGGER IF EXISTS tr_reject_review_action_mutation ON review_actions;")
    op.execute("DROP FUNCTION IF EXISTS reject_review_action_mutation();")
    op.drop_index("ix_review_actions_app_created_id", table_name="review_actions")
    op.drop_table("review_actions")
