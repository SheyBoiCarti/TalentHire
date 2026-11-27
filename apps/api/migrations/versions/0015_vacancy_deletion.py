"""Allow verified vacancy cascade deletion across immutable child tables."""

from alembic import op

revision = "0015_vacancy_deletion"
down_revision = "0014_recruiter_ranking"
branch_labels = None
depends_on = None


def upgrade():
    op.execute(
        """
        CREATE FUNCTION check_vacancy_cleanup() RETURNS trigger AS $$
        DECLARE
            cleanup_id text;
        BEGIN
            cleanup_id := NULLIF(current_setting('app.cleanup_vacancy_id', true), '');
            IF cleanup_id = OLD.id::text THEN
                PERFORM set_config('app.deleting_vacancy_verified', OLD.id::text, true);
            END IF;
            RETURN OLD;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER vacancies_capture_deleting
        BEFORE DELETE ON vacancies
        FOR EACH ROW EXECUTE FUNCTION check_vacancy_cleanup();
        """
    )

    op.drop_constraint("evaluations_criteria_version_id_fkey", "evaluations", type_="foreignkey")
    op.create_foreign_key(
        "evaluations_criteria_version_id_fkey",
        "evaluations",
        "criteria_versions",
        ["criteria_version_id"],
        ["id"],
        ondelete="CASCADE",
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION reject_approved_criteria_mutation() RETURNS trigger AS $$
        BEGIN
            IF TG_OP = 'DELETE' AND OLD.status = 'approved' THEN
                IF current_setting('app.deleting_vacancy_verified', true) = OLD.vacancy_id::text THEN
                    RETURN OLD;
                END IF;
                RAISE EXCEPTION 'approved criteria are immutable';
            ELSIF OLD.status = 'approved' THEN
                RAISE EXCEPTION 'approved criteria are immutable';
            END IF;
            RETURN COALESCE(NEW, OLD);
        END;
        $$ LANGUAGE plpgsql;
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION reject_evaluation_mutation() RETURNS trigger AS $$
        DECLARE
            verified_candidate_id text;
            verified_vacancy_id text;
            app_candidate_id uuid;
            eval_vacancy_id uuid;
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                RAISE EXCEPTION 'Evaluations are immutable';
            ELSIF TG_OP = 'DELETE' THEN
                verified_candidate_id := NULLIF(current_setting('app.deleting_candidate_verified', true), '');
                IF verified_candidate_id IS NOT NULL THEN
                    SELECT candidate_id INTO app_candidate_id FROM profile_versions WHERE id = OLD.profile_version_id;
                    IF app_candidate_id IS NULL THEN
                        SELECT candidate_id INTO app_candidate_id FROM applications WHERE id = OLD.application_id;
                    END IF;
                    IF app_candidate_id IS NULL OR verified_candidate_id = app_candidate_id::text THEN
                        RETURN OLD;
                    END IF;
                END IF;
                verified_vacancy_id := NULLIF(current_setting('app.deleting_vacancy_verified', true), '');
                IF verified_vacancy_id IS NOT NULL THEN
                    SELECT vacancy_id INTO eval_vacancy_id FROM criteria_versions WHERE id = OLD.criteria_version_id;
                    IF eval_vacancy_id IS NULL THEN
                        SELECT vacancy_id INTO eval_vacancy_id FROM applications WHERE id = OLD.application_id;
                    END IF;
                    IF eval_vacancy_id IS NULL OR verified_vacancy_id = eval_vacancy_id::text THEN
                        RETURN OLD;
                    END IF;
                END IF;
                RAISE EXCEPTION 'Evaluations are immutable';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )

    op.execute(
        """
        CREATE OR REPLACE FUNCTION reject_review_action_mutation() RETURNS trigger AS $$
        DECLARE
            verified_candidate_id text;
            verified_vacancy_id text;
            app_candidate_id uuid;
            app_vacancy_id uuid;
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                RAISE EXCEPTION 'Review actions are append-only';
            ELSIF TG_OP = 'DELETE' THEN
                verified_candidate_id := NULLIF(current_setting('app.deleting_candidate_verified', true), '');
                IF verified_candidate_id IS NOT NULL THEN
                    SELECT candidate_id INTO app_candidate_id FROM applications WHERE id = OLD.application_id;
                    IF app_candidate_id IS NULL OR verified_candidate_id = app_candidate_id::text THEN
                        RETURN OLD;
                    END IF;
                END IF;
                verified_vacancy_id := NULLIF(current_setting('app.deleting_vacancy_verified', true), '');
                IF verified_vacancy_id IS NOT NULL THEN
                    SELECT vacancy_id INTO app_vacancy_id FROM applications WHERE id = OLD.application_id;
                    IF app_vacancy_id IS NULL OR verified_vacancy_id = app_vacancy_id::text THEN
                        RETURN OLD;
                    END IF;
                END IF;
                RAISE EXCEPTION 'Review actions are append-only';
            END IF;
            RETURN OLD;
        END;
        $$ LANGUAGE plpgsql;
        """
    )


def downgrade():
    op.execute(
        """
        CREATE OR REPLACE FUNCTION reject_review_action_mutation() RETURNS trigger AS $$
        DECLARE
            verified_candidate_id text;
            app_candidate_id uuid;
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                RAISE EXCEPTION 'Review actions are append-only';
            ELSIF TG_OP = 'DELETE' THEN
                verified_candidate_id := NULLIF(current_setting('app.deleting_candidate_verified', true), '');
                IF verified_candidate_id IS NOT NULL THEN
                    SELECT candidate_id INTO app_candidate_id FROM applications WHERE id = OLD.application_id;
                    IF app_candidate_id IS NULL OR verified_candidate_id = app_candidate_id::text THEN
                        RETURN OLD;
                    END IF;
                END IF;
                RAISE EXCEPTION 'Review actions are append-only';
            END IF;
            RETURN OLD;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION reject_evaluation_mutation() RETURNS trigger AS $$
        DECLARE
            verified_candidate_id text;
            app_candidate_id uuid;
        BEGIN
            IF TG_OP = 'UPDATE' THEN
                RAISE EXCEPTION 'Evaluations are immutable';
            ELSIF TG_OP = 'DELETE' THEN
                verified_candidate_id := NULLIF(current_setting('app.deleting_candidate_verified', true), '');
                IF verified_candidate_id IS NOT NULL THEN
                    SELECT candidate_id INTO app_candidate_id FROM profile_versions WHERE id = OLD.profile_version_id;
                    IF app_candidate_id IS NULL THEN
                        SELECT candidate_id INTO app_candidate_id FROM applications WHERE id = OLD.application_id;
                    END IF;
                    IF app_candidate_id IS NULL OR verified_candidate_id = app_candidate_id::text THEN
                        RETURN OLD;
                    END IF;
                END IF;
                RAISE EXCEPTION 'Evaluations are immutable';
            END IF;
            RETURN NEW;
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE OR REPLACE FUNCTION reject_approved_criteria_mutation() RETURNS trigger AS $$
        BEGIN
            IF OLD.status = 'approved' THEN
                RAISE EXCEPTION 'approved criteria are immutable';
            END IF;
            RETURN COALESCE(NEW, OLD);
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.drop_constraint("evaluations_criteria_version_id_fkey", "evaluations", type_="foreignkey")
    op.create_foreign_key(
        "evaluations_criteria_version_id_fkey",
        "evaluations",
        "criteria_versions",
        ["criteria_version_id"],
        ["id"],
    )
    op.execute("DROP TRIGGER IF EXISTS vacancies_capture_deleting ON vacancies")
    op.execute("DROP FUNCTION IF EXISTS check_vacancy_cleanup()")
