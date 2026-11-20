"""T009 parser subprocess wrapper with process group reaping and bounded output."""

from __future__ import annotations

import os
import signal
import subprocess
import sys
import uuid
from pathlib import Path
from typing import Any

from app import config
from app.errors import AppError
from app.modules.documents.schemas import ParseResult

PARSER_EXIT_CODE_MAP: dict[int, tuple[str, str]] = {
    2: ("encrypted_pdf", "Document is encrypted and cannot be parsed"),
    3: ("page_limit_exceeded", "Document exceeds maximum page limit"),
    4: ("empty_document", "Document contains no extractable text"),
    5: ("character_limit_exceeded", "Document exceeds maximum character limit"),
    6: ("corrupted_document", "Document is corrupted or malformed"),
}


def parse_file(
    path: Path,
    media_type: str,
    limits: Any = None,
    *,
    timeout: float = 20.0,
    working_directory: Path | None = None,
    extra_args: list[str] | None = None,
) -> ParseResult:
    """Safely parse document by executing isolated parser_child in a fresh session."""
    if not path.exists():
        raise AppError("not_found", 404, "Document to parse does not exist")

    cwd = working_directory or (config.settings.documents_root / "tmp")
    cwd.mkdir(mode=0o700, parents=True, exist_ok=True)

    uid = uuid.uuid4().hex
    output_path = cwd / f"parser_out_{uid}.json"
    stdout_file = cwd / f"parser_stdout_{uid}.tmp"
    stderr_file = cwd / f"parser_stderr_{uid}.tmp"

    type_arg = "pdf" if "pdf" in media_type.lower() else ("docx" if "docx" in media_type.lower() or "word" in media_type.lower() else media_type)

    cmd = [
        sys.executable,
        "-m",
        "app.modules.documents.parser_child",
        "--input",
        str(path),
        "--output",
        str(output_path),
        "--type",
        type_arg,
    ]
    if extra_args:
        cmd.extend(extra_args)

    try:
        with open(stdout_file, "w+b") as stdout_f, open(stderr_file, "w+b") as stderr_f:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.DEVNULL,
                stdout=stdout_f,
                stderr=stderr_f,
                shell=False,
                env={"PATH": "/usr/local/bin:/usr/bin:/bin"},
                close_fds=True,
                start_new_session=True,
                cwd=str(cwd),
            )
            try:
                return_code = proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass
                proc.wait()
                raise AppError(
                    "parser_timeout", 422, "Document parsing exceeded the time limit"
                ) from None

        if return_code != 0:
            if return_code in PARSER_EXIT_CODE_MAP:
                err_code, err_msg = PARSER_EXIT_CODE_MAP[return_code]
                raise AppError(err_code, 422, err_msg)
            raise AppError("parser_failed", 422, "Document could not be parsed safely")

        if not output_path.exists():
            raise AppError("parser_failed", 422, "Document could not be parsed safely")

        out_size = output_path.stat().st_size
        if out_size > 2 * 1024 * 1024:
            raise AppError("parser_failed", 422, "Document output exceeded size limit")

        raw_bytes = output_path.read_bytes()
        return ParseResult.model_validate_json(raw_bytes)
    finally:
        for p in (output_path, stdout_file, stderr_file):
            if p.exists():
                try:
                    p.unlink()
                except OSError:
                    pass
