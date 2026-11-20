"""Unit tests for isolated parser child process, security boundaries, and anchors."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

from app.errors import AppError
from app.modules.documents.parsers import parse_file
from app.modules.documents.security import (
    _clean_basename,
    candidate_name_from_filename,
    format_rfc5987_content_disposition,
    sanitize_filename,
    sniff_media_type,
    validate_zip_safety,
)
from tests.fixtures.synthetic_documents import (
    make_docx,
    make_dtd_archive,
    make_encrypted_pdf,
    make_external_rels_archive,
    make_pdf,
    make_scan_pdf,
    make_symlink_archive,
    make_traversal_archive,
    make_zip_bomb,
)


def test_child_env_has_no_parent_secrets_or_db_env(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("DATABASE_URL", "postgresql://secret_user:secret_pass@db:5432/db")
    monkeypatch.setenv("LLM_API_KEY", "super-secret-api-key-999")
    monkeypatch.setenv("APP_SECRET", "app-secret-token")

    out_file = tmp_path / "env_out.json"
    cmd = [
        sys.executable,
        "-m",
        "app.modules.documents.parser_child",
        "--output",
        str(out_file),
        "--test-env",
    ]
    proc = subprocess.run(
        cmd,
        env={"PATH": "/usr/local/bin:/usr/bin:/bin", "APP_ENV": "test"},
        check=False,
        capture_output=True,
        text=True,
    )
    assert proc.returncode == 0
    assert out_file.exists()
    child_env = json.loads(out_file.read_text())

    assert "DATABASE_URL" not in child_env
    assert "LLM_API_KEY" not in child_env
    assert "APP_SECRET" not in child_env
    assert set(child_env.keys()).issubset({"PATH", "LC_CTYPE", "APP_ENV"})


def test_child_env_dump_rejected_when_not_test_env(tmp_path: Path) -> None:
    out_file = tmp_path / "env_out.json"
    cmd = [
        sys.executable,
        "-m",
        "app.modules.documents.parser_child",
        "--output",
        str(out_file),
        "--test-env",
    ]
    # Without APP_ENV
    proc = subprocess.run(
        cmd,
        env={"PATH": "/usr/local/bin:/usr/bin:/bin"},
        check=False,
        capture_output=True,
        text=True,
    )
    assert proc.returncode != 0
    assert not out_file.exists()

    # With APP_ENV="production"
    proc_prod = subprocess.run(
        cmd,
        env={"PATH": "/usr/local/bin:/usr/bin:/bin", "APP_ENV": "production"},
        check=False,
        capture_output=True,
        text=True,
    )
    assert proc_prod.returncode != 0
    assert not out_file.exists()

    # With --type env and APP_ENV="production"
    cmd_type_env = [
        sys.executable,
        "-m",
        "app.modules.documents.parser_child",
        "--output",
        str(out_file),
        "--type",
        "env",
    ]
    proc_type = subprocess.run(
        cmd_type_env,
        env={"PATH": "/usr/local/bin:/usr/bin:/bin", "APP_ENV": "production"},
        check=False,
        capture_output=True,
        text=True,
    )
    assert proc_type.returncode != 0
    assert not out_file.exists()


def test_parser_timeout_kills_and_reaps_process_group(tmp_path: Path) -> None:
    input_file = tmp_path / "dummy.pdf"
    input_file.write_bytes(make_pdf())

    with pytest.raises(AppError) as exc_info:
        parse_file(
            input_file,
            "application/pdf",
            timeout=0.1,
            working_directory=tmp_path,
            extra_args=["--sleep", "1.0"],
        )

    assert exc_info.value.code == "parser_timeout"
    assert exc_info.value.status == 422


def test_output_size_cap_enforced(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    input_file = tmp_path / "valid.pdf"
    input_file.write_bytes(make_pdf())

    # Create a dummy child that writes >2MiB
    oversized_file = tmp_path / "oversized.json"
    oversized_file.write_text(" " * (2 * 1024 * 1024 + 50))

    with pytest.raises(AppError) as exc_info:
        # Running against an oversized output path
        parse_file(
            input_file,
            "application/pdf",
            working_directory=tmp_path,
            extra_args=["--output", str(oversized_file)],
        )
    assert exc_info.value.code == "parser_failed"
    assert exc_info.value.status == 422


def test_xml_dtd_and_external_entities_rejected(tmp_path: Path) -> None:
    bad_docx = tmp_path / "dtd.docx"
    bad_docx.write_bytes(make_dtd_archive())

    with pytest.raises(AppError) as exc_info:
        validate_zip_safety(bad_docx)
    assert exc_info.value.code == "zip_unsafe"

    with pytest.raises(AppError) as exc_info2:
        parse_file(bad_docx, "application/vnd.openxmlformats-officedocument.wordprocessingml.document", working_directory=tmp_path)
    assert exc_info2.value.code == "corrupted_document"


def test_external_relationships_rejected(tmp_path: Path) -> None:
    ext_docx = tmp_path / "external.docx"
    ext_docx.write_bytes(make_external_rels_archive())

    with pytest.raises(AppError) as exc_info:
        validate_zip_safety(ext_docx)
    assert exc_info.value.code == "zip_unsafe"


def test_traversal_archive_rejected(tmp_path: Path) -> None:
    trav_docx = tmp_path / "traversal.docx"
    trav_docx.write_bytes(make_traversal_archive())

    with pytest.raises(AppError) as exc_info:
        validate_zip_safety(trav_docx)
    assert exc_info.value.code == "zip_unsafe"


def test_zip_bomb_rejected(tmp_path: Path) -> None:
    bomb_docx = tmp_path / "bomb.docx"
    bomb_docx.write_bytes(make_zip_bomb())

    with pytest.raises(AppError) as exc_info:
        validate_zip_safety(bomb_docx)
    assert exc_info.value.code == "zip_unsafe"


def test_symlink_archive_rejected(tmp_path: Path) -> None:
    symlink_docx = tmp_path / "symlink.docx"
    symlink_docx.write_bytes(make_symlink_archive())

    with pytest.raises(AppError) as exc_info:
        validate_zip_safety(symlink_docx)
    assert exc_info.value.code == "zip_unsafe"


def test_encrypted_pdf_rejected(tmp_path: Path) -> None:
    enc_pdf = tmp_path / "encrypted.pdf"
    enc_pdf.write_bytes(make_encrypted_pdf())

    with pytest.raises(AppError) as exc_info:
        parse_file(enc_pdf, "application/pdf", working_directory=tmp_path)
    assert exc_info.value.code == "encrypted_pdf"
    assert exc_info.value.status == 422


def test_scan_pdf_empty_text_rejected(tmp_path: Path) -> None:
    scan_pdf = tmp_path / "scan.pdf"
    scan_pdf.write_bytes(make_scan_pdf())

    with pytest.raises(AppError) as exc_info:
        parse_file(scan_pdf, "application/pdf", working_directory=tmp_path)
    assert exc_info.value.code == "empty_document"
    assert exc_info.value.status == 422


def test_page_limit_exceeded_rejected(tmp_path: Path) -> None:
    large_pdf = tmp_path / "pages25.pdf"
    large_pdf.write_bytes(make_pdf("Page content", pages=25))

    with pytest.raises(AppError) as exc_info:
        parse_file(large_pdf, "application/pdf", working_directory=tmp_path)
    assert exc_info.value.code == "page_limit_exceeded"
    assert exc_info.value.status == 422


def test_character_limit_exceeded_rejected(tmp_path: Path) -> None:
    large_docx = tmp_path / "large.docx"
    text = ["Candidate experience description for software engineering role " + str(i) for i in range(4000)]
    large_docx.write_bytes(make_docx(paragraphs=text))

    with pytest.raises(AppError) as exc_info:
        parse_file(
            large_docx,
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            working_directory=tmp_path,
        )
    assert exc_info.value.code == "character_limit_exceeded"
    assert exc_info.value.status == 422


def test_corrupted_document_rejected(tmp_path: Path) -> None:
    bad_pdf = tmp_path / "corrupt.pdf"
    bad_pdf.write_bytes(b"%PDF-1.4 garbage binary stream not a valid pdf")

    with pytest.raises(AppError) as exc_info:
        parse_file(bad_pdf, "application/pdf", working_directory=tmp_path)
    assert exc_info.value.code == "corrupted_document"
    assert exc_info.value.status == 422


def test_pdf_anchors_and_blocks(tmp_path: Path) -> None:
    pdf_bytes = make_pdf("Built SQL reports.")
    pdf_path = tmp_path / "test.pdf"
    pdf_path.write_bytes(pdf_bytes)

    result = parse_file(pdf_path, "application/pdf", working_directory=tmp_path)
    assert len(result.blocks) == 1
    block = result.blocks[0]
    assert block.anchor == "pdf:p1:b1"
    assert block.text == "Built SQL reports."
    assert block.ordinal == 0
    assert result.sha256 == hashlib.sha256(pdf_bytes).hexdigest()


def test_docx_anchors_and_blocks(tmp_path: Path) -> None:
    docx_bytes = make_docx(
        paragraphs=["First paragraph text"],
        table_rows=[["Table cell text"]],
    )
    docx_path = tmp_path / "test.docx"
    docx_path.write_bytes(docx_bytes)

    result = parse_file(
        docx_path,
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        working_directory=tmp_path,
    )
    assert len(result.blocks) == 2
    b1, b2 = result.blocks
    assert b1.anchor == "docx:p1"
    assert b1.text == "First paragraph text"
    assert b1.ordinal == 0

    assert b2.anchor == "docx:t1:r1:c1:p1"
    assert b2.text == "Table cell text"
    assert b2.ordinal == 1
    assert result.sha256 == hashlib.sha256(docx_bytes).hexdigest()


def test_security_helpers() -> None:
    assert sniff_media_type(make_pdf()) == "application/pdf"
    assert (
        sniff_media_type(make_docx())
        == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
    )
    with pytest.raises(AppError):
        sniff_media_type(b"plain text content")

    assert _clean_basename("foo/bar/test.pdf") == "test.pdf"
    assert _clean_basename("foo\\bar\\test.pdf") == "test.pdf"
    assert _clean_basename("foo/bar/test\x00\x1f\x7f.pdf") == "test.pdf"

    assert sanitize_filename("../../../etc/passwd\x00.pdf") == "passwd.pdf"
    assert candidate_name_from_filename("John_Doe_Resume_2026.pdf") == "John_Doe_Resume_2026"
    assert candidate_name_from_filename("...docx") == "Unnamed candidate"

    cd = format_rfc5987_content_disposition("cv résumé.pdf")
    assert 'filename="cv r_sum_.pdf"' in cd
    assert "filename*=UTF-8''cv%20r%C3%A9sum%C3%A9.pdf" in cd
