"""T006 vacancies and immutable criteria versions."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0003_vacancies"
down_revision = "0002_settings"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "vacancies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False, server_default=""),
        sa.Column("description_revision", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("revision", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("status", sa.Text(), nullable=False, server_default="open"),
        sa.Column("active_criteria_version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("status IN ('open','closed')", name="ck_vacancies_status"),
    )
    op.create_table(
        "criteria_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "vacancy_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("vacancies.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False, server_default="draft"),
        sa.Column("revision", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("criteria", postgresql.JSONB(), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint("status IN ('draft','approved')", name="ck_criteria_versions_status"),
        sa.CheckConstraint("ordinal >= 1", name="ck_criteria_versions_ordinal"),
        sa.UniqueConstraint("vacancy_id", "ordinal", name="uq_criteria_versions_vacancy_ordinal"),
        sa.UniqueConstraint("id", "vacancy_id", name="uq_criteria_versions_id_vacancy"),
    )
    op.create_index(
        "ix_criteria_versions_vacancy_id", "criteria_versions", ["vacancy_id", "ordinal"]
    )
    # Deferred so approval can publish the pointer and status atomically.
    op.create_foreign_key(
        "fk_vacancies_active_criteria",
        "vacancies",
        "criteria_versions",
        ["active_criteria_version_id", "id"],
        ["id", "vacancy_id"],
        deferrable=True,
        initially="DEFERRED",
    )
    # Approved snapshots cannot be updated or deleted, even by direct SQL.
    op.execute(
        """
        CREATE FUNCTION reject_approved_criteria_mutation() RETURNS trigger AS $$
        BEGIN
            IF OLD.status = 'approved' THEN
                RAISE EXCEPTION 'approved criteria are immutable';
            END IF;
            RETURN COALESCE(NEW, OLD);
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER criteria_versions_immutable
        BEFORE UPDATE OR DELETE ON criteria_versions
        FOR EACH ROW EXECUTE FUNCTION reject_approved_criteria_mutation();
        """
    )


def downgrade():
    op.execute("DROP TRIGGER IF EXISTS criteria_versions_immutable ON criteria_versions")
    op.execute("DROP FUNCTION IF EXISTS reject_approved_criteria_mutation()")
    op.drop_constraint("fk_vacancies_active_criteria", "vacancies", type_="foreignkey")
    op.drop_index("ix_criteria_versions_vacancy_id", table_name="criteria_versions")
    op.drop_table("criteria_versions")
    op.drop_table("vacancies")
