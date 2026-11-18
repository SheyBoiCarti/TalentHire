"""T005 settings schema: the singleton AI configuration row."""

import uuid
from typing import Any

from sqlalchemy import BigInteger, CheckConstraint, ForeignKey, SmallInteger
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


class AISetting(Base):
    __tablename__ = "ai_settings"
    __table_args__ = (CheckConstraint("id = 1", name="ck_ai_settings_singleton"),)

    id: Mapped[int] = mapped_column(SmallInteger, primary_key=True)
    llm: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    llm_revision: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    embedding: Mapped[dict[str, Any] | None] = mapped_column(JSONB, nullable=True)
    embedding_revision: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    active_generation_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("embedding_generations.id", name="fk_ai_settings_active_generation_id"),
        nullable=True,
    )
