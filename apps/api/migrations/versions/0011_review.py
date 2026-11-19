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

    # Immutability trigger: review actions are append-only; UPDATE is prohibited, DELETE only permitted during candidate cleanup cascade.
    op.execute(
        """
        CREATE FUNCTION reject_review_action_mutation() RETURNS trigger AS $$
        DECLARE
            verified_candidate_id text;
            app_candidate_id uuid;
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                RAISE EXCEPTION 'Review actions are append-only';
            ELSIF TG_OP = 'DELETE' THEN
                verified_candidate_id := NULLIF(current_setting('app.deleting_candidate_verified', true), '');
                IF verified_candidate_id IS NOT NULL THEN
                    SELECT candidate_id INTO app_candidate_id FROM applications WHERE id = OLD.application_id;
                    IF app_candidate_id IS NULL OR verified_candidate_id = app_candidate_id::text THEN
                        RETURN OLD;
                    END IF;
                END IF;
                RAISE EXCEPTION 'Review actions are append-only';
            END IF;
            RETURN OLD;
        END;
        $$ LANGUAGE plpgsql;

        CREATE TRIGGER tr_reject_review_action_mutation
        BEFORE UPDATE OR DELETE ON review_actions
        FOR EACH ROW EXECUTE FUNCTION reject_review_action_mutation();
        """
    )


def downgrade():
    op.execute("DROP TRIGGER IF EXISTS tr_reject_review_action_mutation ON review_actions;")
    op.execute("DROP FUNCTION IF EXISTS reject_review_action_mutation();")
    op.drop_index("ix_review_actions_app_created_id", table_name="review_actions")
    op.drop_table("review_actions")
