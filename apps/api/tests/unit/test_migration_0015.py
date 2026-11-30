"""Unit tests for migration 0015_vacancy_deletion."""

import importlib
from unittest.mock import patch

m0015 = importlib.import_module("migrations.versions.0015_vacancy_deletion")


def test_migration_0015_metadata():
    assert m0015.revision == "0015_vacancy_deletion"
    assert m0015.down_revision == "0014_recruiter_ranking"


def test_migration_0015_upgrade_and_downgrade():
    with patch.object(m0015, "op") as mock_op:
        m0015.upgrade()
        executed = "\n".join(call.args[0] for call in mock_op.execute.call_args_list)
        assert "CREATE FUNCTION check_vacancy_cleanup()" in executed
        assert "CREATE TRIGGER vacancies_capture_deleting" in executed
        assert "CREATE OR REPLACE FUNCTION reject_approved_criteria_mutation()" in executed
        assert "CREATE OR REPLACE FUNCTION reject_evaluation_mutation()" in executed
        assert "CREATE OR REPLACE FUNCTION reject_review_action_mutation()" in executed
        assert "app.deleting_vacancy_verified" in executed
        mock_op.drop_constraint.assert_called_once_with(
            "evaluations_criteria_version_id_fkey", "evaluations", type_="foreignkey"
        )
        mock_op.create_foreign_key.assert_called_once_with(
            "evaluations_criteria_version_id_fkey",
            "evaluations",
            "criteria_versions",
            ["criteria_version_id"],
            ["id"],
            ondelete="CASCADE",
        )

        mock_op.execute.reset_mock()
        mock_op.drop_constraint.reset_mock()
        mock_op.create_foreign_key.reset_mock()
        m0015.downgrade()
        downgraded = "\n".join(call.args[0] for call in mock_op.execute.call_args_list)
        assert "DROP TRIGGER IF EXISTS vacancies_capture_deleting ON vacancies" in downgraded
        assert "DROP FUNCTION IF EXISTS check_vacancy_cleanup()" in downgraded
        mock_op.drop_constraint.assert_called_once_with(
            "evaluations_criteria_version_id_fkey", "evaluations", type_="foreignkey"
        )
        mock_op.create_foreign_key.assert_called_once_with(
            "evaluations_criteria_version_id_fkey",
            "evaluations",
            "criteria_versions",
            ["criteria_version_id"],
            ["id"],
        )
