"""T009 parser child process: strictly bounded execution and resource limits."""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import resource
import sys
import time
import zipfile
from pathlib import Path
from typing import Any

from lxml import etree  # type: ignore[import-untyped]
from pypdf import PdfReader

from app.modules.documents.security import validate_zip_safety

EXIT_GENERIC_ERROR = 1
EXIT_ENCRYPTED_PDF = 2
EXIT_PAGE_LIMIT_EXCEEDED = 3
EXIT_EMPTY_DOCUMENT = 4
EXIT_CHARACTER_LIMIT_EXCEEDED = 5
EXIT_CORRUPTED_DOCUMENT = 6


def apply_limits() -> None:
    """Set strict OS resource limits before parsing untrusted documents."""
    resource.setrlimit(resource.RLIMIT_CPU, (10, 10))
    resource.setrlimit(resource.RLIMIT_FSIZE, (2 * 1024 * 1024, 2 * 1024 * 1024))
    if sys.platform.startswith("linux"):
        resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))


def parse_pdf(input_path: Path) -> list[dict[str, Any]]:
    try:
        reader = PdfReader(str(input_path), strict=True)
    except Exception:  # noqa: BLE001
        sys.exit(EXIT_CORRUPTED_DOCUMENT)

    if reader.is_encrypted:
        sys.exit(EXIT_ENCRYPTED_PDF)
    if len(reader.pages) > 20:
        sys.exit(EXIT_PAGE_LIMIT_EXCEEDED)

    blocks: list[dict[str, Any]] = []
    ordinal = 0
    total_chars = 0

    for page_idx, page in enumerate(reader.pages, start=1):
        try:
            text = page.extract_text() or ""
        except Exception:  # noqa: BLE001
            sys.exit(EXIT_CORRUPTED_DOCUMENT)

        page_blocks = [b.strip() for b in re.split(r"\n{2,}", text) if b.strip()]
        if not page_blocks and text.strip():
            page_blocks = [text.strip()]

        for b_idx, b_text in enumerate(page_blocks, start=1):
            anchor = f"pdf:p{page_idx}:b{b_idx}"
            blocks.append({"anchor": anchor, "text": b_text, "ordinal": ordinal})
            ordinal += 1
            total_chars += len(b_text)

    if not blocks:
        sys.exit(EXIT_EMPTY_DOCUMENT)
    if total_chars > 200_000:
        sys.exit(EXIT_CHARACTER_LIMIT_EXCEEDED)
    return blocks


def parse_docx(input_path: Path) -> list[dict[str, Any]]:
    try:
        validate_zip_safety(input_path)
    except Exception:  # noqa: BLE001
        sys.exit(EXIT_CORRUPTED_DOCUMENT)

    try:
        archive = zipfile.ZipFile(str(input_path), "r")
    except Exception:  # noqa: BLE001
        sys.exit(EXIT_CORRUPTED_DOCUMENT)

    with archive:
        try:
            doc_xml = archive.read("word/document.xml")
        except KeyError:
            sys.exit(EXIT_CORRUPTED_DOCUMENT)

        parser = etree.XMLParser(
            resolve_entities=False,
            no_network=True,
            load_dtd=False,
            dtd_validation=False,
            huge_tree=False,
            recover=False,
        )
        try:
            root = etree.fromstring(doc_xml, parser)
        except Exception:  # noqa: BLE001
            sys.exit(EXIT_CORRUPTED_DOCUMENT)

        if root.getroottree().docinfo.doctype:
            sys.exit(EXIT_CORRUPTED_DOCUMENT)

        body_elements = root.xpath('//*[local-name()="body"]')
        container = body_elements[0] if body_elements else root

        blocks: list[dict[str, Any]] = []
        ordinal = 0
        total_chars = 0
        p_idx = 0
        tbl_idx = 0

        for elem in container:
            tag = etree.QName(elem).localname
            if tag == "p":
                p_idx += 1
                text = "".join(elem.itertext()).strip()
                if text:
                    anchor = f"docx:p{p_idx}"
                    blocks.append({"anchor": anchor, "text": text, "ordinal": ordinal})
                    ordinal += 1
                    total_chars += len(text)
            elif tag == "tbl":
                tbl_idx += 1
                rows = elem.xpath('./*[local-name()="tr"]')
                for r_idx, row in enumerate(rows, start=1):
                    cells = row.xpath('./*[local-name()="tc"]')
                    for c_idx, cell in enumerate(cells, start=1):
                        paras = cell.xpath('./*[local-name()="p"]')
                        for p_c_idx, p in enumerate(paras, start=1):
                            text = "".join(p.itertext()).strip()
                            if text:
                                anchor = f"docx:t{tbl_idx}:r{r_idx}:c{c_idx}:p{p_c_idx}"
                                blocks.append({"anchor": anchor, "text": text, "ordinal": ordinal})
                                ordinal += 1
                                total_chars += len(text)

        if not blocks:
            sys.exit(EXIT_EMPTY_DOCUMENT)
        if total_chars > 200_000:
            sys.exit(EXIT_CHARACTER_LIMIT_EXCEEDED)
        return blocks


def main() -> None:
    parser = argparse.ArgumentParser(description="Child document parser sandbox.")
    parser.add_argument("--input", type=str, required=False, help="Input document path")
    parser.add_argument("--output", type=str, required=True, help="Output JSON path")
    parser.add_argument("--type", type=str, required=False, default="pdf", help="Document type (pdf, docx, env)")
    parser.add_argument("--test-env", action="store_true", help="Dump environment for isolation testing")
    parser.add_argument("--sleep", type=float, default=0.0, help="Sleep seconds for timeout testing")

    args = parser.parse_args()

    # Test mode: env inspection
    if args.test_env or args.type == "env":
        if os.getenv("APP_ENV") != "test":
            sys.exit(EXIT_GENERIC_ERROR)
        output_path = Path(args.output)
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(json.dumps(dict(os.environ)))
        sys.exit(0)

    # Test mode: sleep
    if args.sleep > 0:
        time.sleep(args.sleep)

    apply_limits()

    if not args.input:
        sys.exit(1)

    input_path = Path(args.input)
    if not input_path.exists():
        sys.exit(1)

    doc_type = args.type.lower()
    if "pdf" in doc_type:
        blocks = parse_pdf(input_path)
    elif "docx" in doc_type or "word" in doc_type:
        blocks = parse_docx(input_path)
    else:
        sys.exit(1)

    sha256 = hashlib.sha256(input_path.read_bytes()).hexdigest()
    result = {"blocks": blocks, "sha256": sha256}

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(result))
    sys.exit(0)


if __name__ == "__main__":
    main()
