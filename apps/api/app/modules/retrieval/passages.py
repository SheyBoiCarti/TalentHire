"""Deterministic CV passage chunking for passage-level embeddings and retrieval."""

from __future__ import annotations

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass

from app.modules.documents.extraction import is_contact_only_block

PASSAGE_SIZE = 1_400
PASSAGE_OVERLAP = 200


@dataclass(frozen=True)
class DocumentPassage:
    """A contiguous, source-anchored passage slice within a CV source block."""

    block_id: str
    start: int
    end: int
    text: str
    text_sha256: str


def split_document_passages(blocks: Mapping[str, str]) -> list[DocumentPassage]:
    """Split source blocks into overlapping passages while skipping contact-only lines."""
    passages: list[DocumentPassage] = []
    for anchor, text in blocks.items():
        if is_contact_only_block(text):
            continue
        # Keep contiguous offsets while skipping standalone contact lines.
        boundaries = [
            (line.start(), line.end())
            for line in re.finditer(r"[^\r\n]+", text)
            if is_contact_only_block(line.group())
        ]
        start = 0
        for end, resume in [*boundaries, (len(text), len(text))]:
            for offset in range(start, end, PASSAGE_SIZE - PASSAGE_OVERLAP):
                chunk_end = min(end, offset + PASSAGE_SIZE)
                excerpt = text[offset:chunk_end]
                if excerpt.strip():
                    digest = hashlib.sha256(excerpt.encode("utf-8")).hexdigest()
                    passages.append(
                        DocumentPassage(
                            block_id=anchor,
                            start=offset,
                            end=chunk_end,
                            text=excerpt,
                            text_sha256=digest,
                        )
                    )
                if offset + PASSAGE_SIZE >= end:
                    break
            start = resume
    return passages
