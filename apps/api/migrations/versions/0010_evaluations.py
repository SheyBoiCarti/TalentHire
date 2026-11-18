"""T017 evaluations: immutable snapshots, cyclic deferred FK, and mutation triggers."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0010_evaluations"
down_revision = "0009_vectors"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "evaluations",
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
        ),
        sa.Column(
            "profile_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("profile_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "criteria_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("criteria_versions.id"),
            nullable=False,
        ),
        sa.Column(
            "embedding_generation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("embedding_generations.id"),
            nullable=False,
        ),
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.Column("compatibility_key", postgresql.JSONB(), nullable=False),
        sa.Column("as_of_date", sa.Date(), nullable=False),
        sa.Column("inputs", postgresql.JSONB(), nullable=False),
        sa.Column("results", postgresql.JSONB(), nullable=False),
        sa.Column("metrics", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("clock_timestamp()"),
        ),
        sa.UniqueConstraint("fingerprint", name="uq_evaluations_fingerprint"),
        sa.UniqueConstraint("id", "application_id", name="uq_evaluations_id_application_id"),
    )
    op.create_index(
        "ix_evaluations_application_created",
        "evaluations",
        ["application_id", "created_at"],
    )

    # Composite deferred FK from applications to evaluations
    op.create_foreign_key(
        "fk_applications_current_evaluation",
        "applications",
        "evaluations",
        ["current_evaluation_id", "id"],
        ["id", "application_id"],
        deferrable=True,
        initially="DEFERRED",
    )

    # Immutability trigger: UPDATE prohibited; DELETE only permitted during deleting candidate cleanup
    op.execute(
        """
        CREATE FUNCTION reject_evaluation_mutation() RETURNS trigger AS $$
        DECLARE
            verified_candidate_id text;
            app_candidate_id uuid;
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                RAISE EXCEPTION 'Evaluations are immutable';
            ELSIF TG_OP = 'DELETE' THEN
                verified_candidate_id := NULLIF(current_setting('app.deleting_candidate_verified', true), '');
                IF verified_candidate_id IS NOT NULL THEN
                    SELECT candidate_id INTO app_candidate_id FROM profile_versions WHERE id = OLD.profile_version_id;
                    IF app_candidate_id IS NULL THEN
                        SELECT candidate_id INTO app_candidate_id FROM applications WHERE id = OLD.application_id;
                    END IF;
                    IF app_candidate_id IS NULL OR verified_candidate_id = app_candidate_id::text THEN
                        RETURN OLD;
                    END IF;
                END IF;
                RAISE EXCEPTION 'Evaluations are immutable';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER evaluations_immutable
        BEFORE UPDATE OR DELETE ON evaluations
        FOR EACH ROW EXECUTE FUNCTION reject_evaluation_mutation();
        """
    )


def downgrade():
    op.execute("DROP TRIGGER IF EXISTS evaluations_immutable ON evaluations")
    op.execute("DROP FUNCTION IF EXISTS reject_evaluation_mutation()")
    op.drop_constraint("fk_applications_current_evaluation", "applications", type_="foreignkey")
    op.drop_index("ix_evaluations_application_created", table_name="evaluations")
    op.drop_table("evaluations")
