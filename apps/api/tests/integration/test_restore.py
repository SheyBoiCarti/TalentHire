"""T022 integration tests: verified backup and coordinated restore."""

import hashlib
import json
import tarfile
import uuid
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

from app.cli.backup import backup
from app.cli.restore import restore
from app.errors import AppError
from app.modules.candidates.models import Candidate
from app.modules.candidates.profile_models import ProfileAttribute, ProfileVersion
from app.modules.documents.models import Document
from app.modules.retrieval.models import AttributeEmbedding, EmbeddingGeneration, ProfileIndex
from app.modules.settings.models import AISetting
from app.modules.settings.secrets import SecretStore
from app.modules.settings.service import SettingsService


def test_backup_and_restore_cycle(
    db_engine: Any, db_factory: sessionmaker[Session], tmp_path: Path
) -> None:
    docs_root = tmp_path / "documents"
    files_dir = docs_root / "files"
    files_dir.mkdir(parents=True, exist_ok=True)

    backup_dir = tmp_path / "backups" / "backup_1"
    target_docs = tmp_path / "restored_documents"
    target_db = f"tv_test_restored_{uuid.uuid4().hex}"
    invalid_docs_db = f"{target_db}_bad_docs"

    doc_key = uuid.uuid4()
    cand_id = uuid.uuid4()
    pv_id = uuid.uuid4()
    gen_id = uuid.uuid4()
    pa_id = uuid.uuid4()
    doc_bytes = b"%PDF-1.4 synthetic restored document content"

    (files_dir / str(doc_key)).write_bytes(doc_bytes)

    # 1. Seed database with candidate, document, profile, vectors, and settings with secrets
    with db_factory.begin() as session:
        gen = EmbeddingGeneration(
            id=gen_id,
            identity_hash="restore-test-hash",
            regeneration_nonce=0,
            identity={"provider": "mock"},
            dimension=2,
        )
        session.add(gen)

        cand = Candidate(id=cand_id, display_name="Restore Candidate", status="active", revision=1)
        session.add(cand)
        session.flush()

        doc = Document(
            id=uuid.uuid4(),
            candidate_id=cand.id,
            storage_key=doc_key,
            safe_filename="restore.pdf",
            media_type="application/pdf",
            sha256=hashlib.sha256(doc_bytes).hexdigest(),
            size_bytes=len(doc_bytes),
            status="parsed",
        )
        session.add(doc)
        session.flush()

        pv = ProfileVersion(
            id=pv_id,
            candidate_id=cand.id,
            document_id=doc.id,
            ordinal=1,
            revision=1,
            base_candidate_revision=1,
            status="draft",
            provenance={"provider": "mock"},
        )
        session.add(pv)
        session.flush()

        pa = ProfileAttribute(
            id=pa_id,
            profile_version_id=pv.id,
            kind="skill",
            facts={"name": "Postgres"},
            evidence=[{"block_id": "b1", "start": 0, "end": 8, "excerpt": "Postgres"}],
            claim_context={"claim_type": "self_reported_claim", "responsibility": "individual", "negated": False},
            confirmed=True,
            scoreable=True,
        )
        session.add(pa)
        session.flush()

        pv.status = "approved"
        session.flush()
        cand.approved_profile_version_id = pv.id
        session.flush()

        pindex = ProfileIndex(
            profile_version_id=pv.id,
            generation_id=gen.id,
            state="ready",
            expected_count=1,
        )
        session.add(pindex)

        emb = AttributeEmbedding(
            attribute_id=pa.id,
            profile_version_id=pv.id,
            embedding_generation_id=gen.id,
            embedding=[0.3, 0.4],
        )
        session.add(emb)

        setting = AISetting(
            id=1,
            llm={
                "config": {
                    "provider": "openai",
                    "model": "gpt-4o",
                    "hosted": True,
                    "destination_consent": True,
                    "adapter_revision": "v1",
                },
                "key_ref": "super-secret-key-ref-42",
            },
            embedding={
                "config": {
                    "provider": "mock",
                    "model": "synthetic-v1",
                    "hosted": False,
                    "destination_consent": False,
                    "dimension": 2,
                    "adapter_revision": "v1",
                },
                "key_ref": None,
            },
        )
        session.merge(setting)

    # 2. Run backup
    manifest = backup(
        destination=backup_dir,
        engine=db_engine,
        documents_root=docs_root,
    )
    assert (backup_dir / "manifest.json").exists()
    assert (backup_dir / "database.dump").exists()
    assert (backup_dir / "documents.tar").exists()
    assert manifest["database_dump"]["sha256"]

    # 3. Guard: Reject restore over running/default data
    with pytest.raises(AppError) as exc_info:
        restore(
            source=backup_dir,
            target_db=db_engine.url.database,
            target_documents=tmp_path / "valid_target_docs",
            engine=db_engine,
        )
    assert exc_info.value.code == "invalid_target"

    target_docs.mkdir()
    unrelated = target_docs / "keep.txt"
    unrelated.write_text("keep me")
    with pytest.raises(AppError, match="must be empty"):
        restore(backup_dir, target_db, target_docs, engine=db_engine)
    assert unrelated.read_text() == "keep me"
    unrelated.unlink()

    with pytest.raises(AppError) as exc_info:
        restore(
            source=backup_dir,
            target_db=target_db,
            target_documents=docs_root,
            engine=db_engine,
            default_documents_root=docs_root,
        )
    assert exc_info.value.code == "invalid_target"

    # 4. Manifest corruption rejection
    dump_file = backup_dir / "database.dump"
    original_dump_bytes = dump_file.read_bytes()
    dump_file.write_bytes(original_dump_bytes + b"\x00")
    try:
        with pytest.raises(AppError) as exc_info:
            restore(
                source=backup_dir,
                target_db=target_db,
                target_documents=target_docs,
                engine=db_engine,
            )
        assert exc_info.value.code == "corrupted_backup"
    finally:
        dump_file.write_bytes(original_dump_bytes)

    # 5. Successful restore into fresh target
    admin_url = db_engine.url.set(database="postgres")
    try:
        result = restore(
            source=backup_dir,
            target_db=target_db,
            target_documents=target_docs,
            engine=db_engine,
        )
        assert result["status"] == "success"
        assert result["candidate_count"] == 1
        assert result["profile_count"] == 1
        assert result["vector_count"] == 1

        other_docs = tmp_path / "another_empty_target"
        with pytest.raises(AppError, match="already exists"):
            restore(backup_dir, target_db, other_docs, engine=db_engine)
        assert not other_docs.exists()

        # Verify restored document file
        restored_file = target_docs / "files" / str(doc_key)
        assert restored_file.exists()
        assert restored_file.read_bytes() == doc_bytes

        # Verify secret scrubbing in restored database
        restored_engine = create_engine(db_engine.url.set(database=target_db))
        try:
            with Session(restored_engine) as session:
                st = session.get(AISetting, 1)
                assert st is not None
                assert st.llm is not None
                # key_ref must be scrubbed (None)
                assert st.llm.get("key_ref") is None
            settings = SettingsService(
                sessionmaker(restored_engine), SecretStore(tmp_path / "restore-secrets" / "secrets.json"),
            ).read()
            assert settings.llm.ready is False
        finally:
            restored_engine.dispose()

        # An otherwise valid archive must still match the restored database.
        documents_tar = backup_dir / "documents.tar"
        with tarfile.open(documents_tar, "w"):
            pass
        manifest["documents_tar"]["sha256"] = hashlib.sha256(documents_tar.read_bytes()).hexdigest()
        (backup_dir / "manifest.json").write_text(json.dumps(manifest))
        invalid_docs = tmp_path / "invalid_documents"
        with pytest.raises(AppError, match="Document verification failed") as error:
            restore(backup_dir, invalid_docs_db, invalid_docs, engine=db_engine)
        assert error.value.code == "parity_failure"
        assert list(invalid_docs.iterdir()) == []

    finally:
        admin_engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
        with admin_engine.connect() as admin_conn:
            admin_conn.execute(text(f'DROP DATABASE IF EXISTS "{target_db}" WITH (FORCE)'))
            admin_conn.execute(text(f'DROP DATABASE IF EXISTS "{invalid_docs_db}" WITH (FORCE)'))
        admin_engine.dispose()
