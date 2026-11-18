"""T013 vectors: generations, profile indexes, and attribute embeddings."""

import hashlib
import json
import uuid

import sqlalchemy as sa
from alembic import op
from pgvector.sqlalchemy import Vector
from sqlalchemy.dialects import postgresql

revision = "0009_vectors"
down_revision = "0008_suggestions"
branch_labels = None
depends_on = None


def _compute_identity(embedding_config: dict) -> tuple[dict, str]:
    cfg = embedding_config.get("config", embedding_config)
    provider = cfg.get("provider", "")
    base_url = cfg.get("base_url")
    if provider == "mock":
        endpoint_identity = "synthetic://bundled"
    elif base_url:
        endpoint_identity = base_url
    else:
        fixed_urls = {
            "openai": "https://api.openai.com",
            "gemini": "https://generativelanguage.googleapis.com",
            "nvidia": "https://integrate.api.nvidia.com",
            "ollama": "http://127.0.0.1:11434",
        }
        endpoint_identity = fixed_urls.get(provider, "")

    identity = {
        "adapter_revision": str(cfg.get("adapter_revision", "1")),
        "dimension": int(cfg["dimension"]),
        "document_mode": cfg.get("document_mode"),
        "endpoint_identity": endpoint_identity,
        "model": str(cfg.get("model", "")),
        "provider": str(provider),
        "query_mode": cfg.get("query_mode"),
        "render_revision": "v1",
    }
    canonical_bytes = json.dumps(identity, sort_keys=True, separators=(",", ":")).encode("utf-8")
    identity_hash = hashlib.sha256(canonical_bytes).hexdigest()
    return identity, identity_hash


def upgrade():
    # 1. Add UNIQUE(id, profile_version_id) on attributes table
    op.create_unique_constraint(
        "uq_attributes_id_profile_version_id",
        "attributes",
        ["id", "profile_version_id"],
    )

    # 2. Create embedding_generations table
    op.create_table(
        "embedding_generations",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("identity_hash", sa.Text(), nullable=False),
        sa.Column("regeneration_nonce", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("identity", postgresql.JSONB(), nullable=False),
        sa.Column("dimension", sa.Integer(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("clock_timestamp()"),
        ),
        sa.CheckConstraint("dimension > 0", name="ck_embedding_generations_dimension"),
        sa.UniqueConstraint(
            "identity_hash",
            "regeneration_nonce",
            name="uq_embedding_generations_identity_hash_nonce",
        ),
    )

    # 3. Create profile_indexes table
    op.create_table(
        "profile_indexes",
        sa.Column(
            "profile_version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("profile_versions.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "generation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("embedding_generations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("expected_count", sa.Integer(), nullable=False, server_default="0"),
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
        sa.PrimaryKeyConstraint("profile_version_id", "generation_id", name="pk_profile_indexes"),
        sa.CheckConstraint(
            "state IN ('pending', 'running', 'ready', 'failed')",
            name="ck_profile_indexes_state",
        ),
    )

    # 4. Create attribute_embeddings table
    op.create_table(
        "attribute_embeddings",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("attribute_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("profile_version_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "embedding_generation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("embedding_generations.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("embedding", Vector(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("clock_timestamp()"),
        ),
        sa.UniqueConstraint(
            "attribute_id",
            "embedding_generation_id",
            name="uq_attribute_embeddings_attribute_generation",
        ),
        sa.ForeignKeyConstraint(
            ["attribute_id", "profile_version_id"],
            ["attributes.id", "attributes.profile_version_id"],
            name="fk_attribute_embeddings_attribute_profile",
            ondelete="CASCADE",
        ),
    )
    op.create_index(
        "ix_attribute_embeddings_profile_generation",
        "attribute_embeddings",
        ["profile_version_id", "embedding_generation_id"],
    )

    # 5. Add FK fk_ai_settings_active_generation_id on ai_settings(active_generation_id) -> embedding_generations(id)
    op.create_foreign_key(
        "fk_ai_settings_active_generation_id",
        "ai_settings",
        "embedding_generations",
        ["active_generation_id"],
        ["id"],
    )

    # 6. Create PostgreSQL dimension check trigger
    op.execute("""
CREATE FUNCTION check_embedding_dimension() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE expected integer;
BEGIN
  SELECT dimension INTO expected FROM embedding_generations
  WHERE id=NEW.embedding_generation_id;
  IF expected IS NULL OR vector_dims(NEW.embedding) <> expected THEN
    RAISE EXCEPTION 'embedding dimension mismatch' USING ERRCODE='23514';
  END IF;
  RETURN NEW;
END $$;
CREATE TRIGGER attribute_embedding_dimension
BEFORE INSERT OR UPDATE ON attribute_embeddings
FOR EACH ROW EXECUTE FUNCTION check_embedding_dimension();
""")

    # 7. Data migration: if ai_settings has configured embedding with dimension > 0
    bind = op.get_bind()
    row = bind.execute(sa.text("SELECT embedding FROM ai_settings WHERE id = 1")).fetchone()
    if row and row[0]:
        emb_data = row[0]
        cfg = emb_data.get("config", emb_data) if isinstance(emb_data, dict) else {}
        dim = cfg.get("dimension")
        if dim and int(dim) > 0:
            ident, ident_hash = _compute_identity(emb_data)
            gen_id = uuid.uuid4()
            bind.execute(
                sa.text(
                    "INSERT INTO embedding_generations (id, identity_hash, regeneration_nonce, identity, dimension) "
                    "VALUES (:id, :hash, 0, :identity, :dim)"
                ),
                {
                    "id": gen_id,
                    "hash": ident_hash,
                    "identity": json.dumps(ident),
                    "dim": int(dim),
                },
            )
            bind.execute(
                sa.text("UPDATE ai_settings SET active_generation_id = :gen_id WHERE id = 1"),
                {"gen_id": gen_id},
            )


def downgrade():
    op.drop_constraint("fk_ai_settings_active_generation_id", "ai_settings", type_="foreignkey")
    op.execute("DROP TRIGGER IF EXISTS attribute_embedding_dimension ON attribute_embeddings")
    op.execute("DROP FUNCTION IF EXISTS check_embedding_dimension()")
    op.drop_index("ix_attribute_embeddings_profile_generation", table_name="attribute_embeddings")
    op.drop_table("attribute_embeddings")
    op.drop_table("profile_indexes")
    op.drop_table("embedding_generations")
    op.drop_constraint("uq_attributes_id_profile_version_id", "attributes", type_="unique")
