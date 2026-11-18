"""Retrieval module: aliases, rendering, vector models, search, and service."""

from app.modules.retrieval.aliases import canonical_skill
from app.modules.retrieval.models import AttributeEmbedding, EmbeddingGeneration, ProfileIndex
from app.modules.retrieval.render import render_attribute
from app.modules.retrieval.search import SearchHit, require_ready, search
from app.modules.retrieval.service import RetrievalResult, RetrievalService

__all__ = [
    "AttributeEmbedding",
    "EmbeddingGeneration",
    "ProfileIndex",
    "RetrievalResult",
    "RetrievalService",
    "SearchHit",
    "canonical_skill",
    "render_attribute",
    "require_ready",
    "search",
]
