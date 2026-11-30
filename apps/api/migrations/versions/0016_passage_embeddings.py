"""Persist CV passage chunks and embeddings per (document_id, embedding_generation_id)."""

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision = "0016_passage_embeddings"
down_revision = "0015_vacancy_deletion"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "document_passage_embeddings",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column(
            "document_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("documents.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "embedding_generation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("embedding_generations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("block_id", sa.Text(), nullable=False),
        sa.Column("ordinal", sa.Integer(), nullable=False),
        sa.Column("start_offset", sa.Integer(), nullable=False),
        sa.Column("end_offset", sa.Integer(), nullable=False),
        sa.Column("passage_text", sa.Text(), nullable=False),
        sa.Column("text_sha256", sa.Text(), nullable=False),
        sa.Column("embedding", Vector(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("clock_timestamp()"),
        ),
        sa.UniqueConstraint(
            "document_id",
            "embedding_generation_id",
            "ordinal",
            name="uq_doc_passage_embeddings_doc_gen_ordinal",
        ),
    )
    op.create_index(
        "ix_doc_passage_embeddings_doc_gen",
        "document_passage_embeddings",
        ["document_id", "embedding_generation_id"],
    )
    op.create_table(
        "requirement_query_embeddings",
        sa.Column(
            "vacancy_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("vacancies.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column(
            "embedding_generation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("embedding_generations.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("requirement_sha256", sa.Text(), primary_key=True),
        sa.Column("embedding", Vector(), nullable=False),
    )
    op.execute("""
        CREATE TRIGGER requirement_query_embedding_dimension
        BEFORE INSERT OR UPDATE ON requirement_query_embeddings
        FOR EACH ROW EXECUTE FUNCTION check_embedding_dimension();
    """)
    op.alter_column("evaluations", "embedding_generation_id", nullable=True)
    op.execute(
        """
        CREATE TRIGGER document_passage_embedding_dimension
        BEFORE INSERT OR UPDATE ON document_passage_embeddings
        FOR EACH ROW EXECUTE FUNCTION check_embedding_dimension();
        """
    )


def downgrade():
    # Manual evaluations have no generation to restore. Preserve their snapshots.
    op.execute("""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM evaluations WHERE embedding_generation_id IS NULL) THEN
                RAISE EXCEPTION 'Cannot downgrade while manual evaluations exist';
            END IF;
        END $$;
    """)
    op.alter_column("evaluations", "embedding_generation_id", nullable=False)
    op.drop_table("requirement_query_embeddings")
    op.execute(
        "DROP TRIGGER IF EXISTS document_passage_embedding_dimension ON document_passage_embeddings"
    )
    op.drop_index("ix_doc_passage_embeddings_doc_gen", table_name="document_passage_embeddings")
    op.drop_table("document_passage_embeddings")
