"""Unit tests for migration 0012_jobs_application_indexes."""

import importlib
from unittest.mock import patch

m0012 = importlib.import_module("migrations.versions.0012_jobs_application_indexes")


def test_migration_0012_metadata():
    assert m0012.revision == "0012_jobs_application_indexes"
    assert m0012.down_revision == "0011_review"


def test_migration_0012_upgrade_and_downgrade():
    with patch.object(m0012, "op") as mock_op:
        m0012.upgrade()
        assert mock_op.create_index.call_count == 2
        calls = mock_op.create_index.call_args_list

        # First index: candidate_id
        assert calls[0][0][0] == "ix_jobs_candidate_id"
        assert calls[0][0][1] == "jobs"
        assert calls[0][0][2] == ["candidate_id"]

        # Second index: payload->>application_id
        assert calls[1][0][0] == "ix_jobs_payload_application_id"
        assert calls[1][0][1] == "jobs"
        assert "(payload->>'application_id')" in str(calls[1][0][2][0])

        m0012.downgrade()
        assert mock_op.drop_index.call_count == 2
        drop_calls = mock_op.drop_index.call_args_list
        assert drop_calls[0][0][0] == "ix_jobs_payload_application_id"
        assert drop_calls[0][1]["table_name"] == "jobs"
        assert drop_calls[1][0][0] == "ix_jobs_candidate_id"
        assert drop_calls[1][1]["table_name"] == "jobs"
