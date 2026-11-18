"""T010 profile versions, immutable attributes, and ownership constraints."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0007_profiles"
down_revision = "0006_documents"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "profile_versions",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "candidate_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("candidates.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("document_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("revision", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("base_candidate_revision", sa.BigInteger(), nullable=False),
        sa.Column("base_approved_profile_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("pending_display_name", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False, server_default="draft"),
        sa.Column("provenance", postgresql.JSONB(), nullable=False),
        sa.Column("extraction_job_id", postgresql.UUID(as_uuid=True), nullable=True),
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
        sa.CheckConstraint("status IN ('draft', 'approved')", name="ck_profile_versions_status"),
        sa.UniqueConstraint("extraction_job_id", name="uq_profile_versions_extraction_job_id"),
        sa.UniqueConstraint("id", "candidate_id", name="uq_profile_versions_id_candidate"),
        sa.UniqueConstraint("candidate_id", "ordinal", name="uq_profile_versions_candidate_ordinal"),
        sa.ForeignKeyConstraint(
            ["document_id", "candidate_id"],
            ["documents.id", "documents.candidate_id"],
            name="fk_profile_versions_document_candidate",
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_profile_versions_candidate_ordinal",
        "profile_versions",
        ["candidate_id", "ordinal"],
    )

    op.create_table(
        "attributes",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "profile_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("profile_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("facts", postgresql.JSONB(), nullable=False),
        sa.Column("evidence", postgresql.JSONB(), nullable=False),
        sa.Column("claim_context", postgresql.JSONB(), nullable=False),
        sa.Column("confirmed", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("scoreable", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("clock_timestamp()"),
        ),
        sa.CheckConstraint(
            "kind IN ('skill', 'employment', 'education', 'certification', 'project', 'achievement')",
            name="ck_attributes_kind",
        ),
    )
    op.create_index(
        "ix_attributes_profile_version_id",
        "attributes",
        ["profile_version_id"],
    )

    # Composite FK: candidates(approved_profile_version_id, id) -> profile_versions(id, candidate_id)
    op.create_foreign_key(
        "fk_candidates_approved_profile",
        "candidates",
        "profile_versions",
        ["approved_profile_version_id", "id"],
        ["id", "candidate_id"],
        deferrable=True,
        initially="DEFERRED",
    )

    # Candidate before-delete trigger to capture tombstone check before parent deletion
    op.execute(
        """
        CREATE FUNCTION check_candidate_cleanup() RETURNS trigger AS $$
        DECLARE
            cleanup_id text;
        BEGIN
            cleanup_id := NULLIF(current_setting('app.cleanup_candidate_id', true), '');
            IF OLD.status = 'deleting' AND cleanup_id = OLD.id::text THEN
                PERFORM set_config('app.deleting_candidate_verified', OLD.id::text, true);
            END IF;
            RETURN OLD;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER candidates_capture_deleting
        BEFORE DELETE ON candidates
        FOR EACH ROW EXECUTE FUNCTION check_candidate_cleanup();
        """
    )

    # Immutability triggers
    op.execute(
        """
        CREATE FUNCTION reject_approved_profile_mutation() RETURNS trigger AS $$
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                IF OLD.status = 'approved' THEN
                    RAISE EXCEPTION 'Approved profiles are immutable';
                END IF;
                RETURN NEW;
            ELSIF TG_OP = 'DELETE' THEN
                IF OLD.status = 'approved' THEN
                    IF current_setting('app.deleting_candidate_verified', true) = OLD.candidate_id::text THEN
                        RETURN OLD;
                    END IF;
                    RAISE EXCEPTION 'Approved profiles are immutable';
                END IF;
                RETURN OLD;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER profile_versions_immutable
        BEFORE UPDATE OR DELETE ON profile_versions
        FOR EACH ROW EXECUTE FUNCTION reject_approved_profile_mutation();
        """
    )

    op.execute(
        """
        CREATE FUNCTION reject_approved_attribute_mutation() RETURNS trigger AS $$
        DECLARE
            pv_status text;
            pv_candidate_id uuid;
        BEGIN
            IF TG_OP = 'INSERT' THEN
                SELECT status INTO pv_status FROM profile_versions WHERE id = NEW.profile_version_id;
                IF pv_status = 'approved' THEN
                    RAISE EXCEPTION 'Approved attributes are immutable';
                END IF;
                RETURN NEW;
            ELSIF TG_OP = 'UPDATE' THEN
                SELECT status INTO pv_status FROM profile_versions WHERE id = OLD.profile_version_id;
                IF pv_status = 'approved' THEN
                    RAISE EXCEPTION 'Approved attributes are immutable';
                END IF;
                RETURN NEW;
            ELSIF TG_OP = 'DELETE' THEN
                SELECT status, candidate_id INTO pv_status, pv_candidate_id FROM profile_versions WHERE id = OLD.profile_version_id;
                IF pv_status = 'approved' THEN
                    IF current_setting('app.deleting_candidate_verified', true) = pv_candidate_id::text THEN
                        RETURN OLD;
                    END IF;
                    RAISE EXCEPTION 'Approved attributes are immutable';
                END IF;
                RETURN OLD;
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER attributes_immutable
        BEFORE INSERT OR UPDATE OR DELETE ON attributes
        FOR EACH ROW EXECUTE FUNCTION reject_approved_attribute_mutation();
        """
    )


def downgrade():
    op.execute("DROP TRIGGER IF EXISTS attributes_immutable ON attributes")
    op.execute("DROP FUNCTION IF EXISTS reject_approved_attribute_mutation()")
    op.execute("DROP TRIGGER IF EXISTS profile_versions_immutable ON profile_versions")
    op.execute("DROP FUNCTION IF EXISTS reject_approved_profile_mutation()")
    op.execute("DROP TRIGGER IF EXISTS candidates_capture_deleting ON candidates")
    op.execute("DROP FUNCTION IF EXISTS check_candidate_cleanup()")
    op.drop_constraint("fk_candidates_approved_profile", "candidates", type_="foreignkey")
    op.drop_index("ix_attributes_profile_version_id", table_name="attributes")
    op.drop_table("attributes")
    op.drop_index("ix_profile_versions_candidate_ordinal", table_name="profile_versions")
    op.drop_table("profile_versions")
