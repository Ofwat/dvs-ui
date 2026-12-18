import unittest
import base64
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from flask import Flask
from dash import Dash, html

from openpyxl import Workbook

from admin_flow.application import AdminManagementApplication
from admin_flow.file_validation import AdminConfigurationFileValidator
from admin_flow.models import AdminAccessDenied, AdminConflict, AdminNotFound, AdminValidationError
from admin_flow.public_adapter import ConfiguredSubmissionRepository, ConfiguredTemplateRepository
from admin_flow.dash_adapter import _decode_upload, _expected_version, register_admin_callbacks
from admin_flow.sqlite_repository import SQLiteAdminConfigurationRepository
from admin_flow.state_machine import AdminEvent, AdminState, transition
from admin_flow.views import details_page, edit_submission_page, render_admin_page, validation_configuration_page
from public_flow.application import ManagedPublicFlow, SampleSubmissionRepository, SampleTemplateRepository
from public_flow.authorization import can_access_context, context_requires_admin
from public_flow.dash_adapter import register_public_flow_callbacks
from public_flow.state_machine import FlowContext, FlowState, Submission
from public_flow.views import PUBLIC_FLOW_START_PATH
from application.basic_validation import BasicValidationApplication
from application.basic_validation_models import BasicValidationJobError, BasicValidationPoll
from services.identity.models import Principal


ADMIN = Principal("tenant", "admin-object", "admin@ofwat.gov.uk", "Admin User", "Ofwat", "admin")
USER = Principal("tenant", "user-object", "user@example.com", "User", "Example", "user")


def xlsx_bytes(label):
    workbook = Workbook()
    workbook.active["A1"] = label
    stream = BytesIO()
    workbook.save(stream)
    return stream.getvalue()


class AdminManagementTests(unittest.TestCase):
    def setUp(self):
        self.repository = SQLiteAdminConfigurationRepository(":memory:")
        self.application = AdminManagementApplication(self.repository, AdminConfigurationFileValidator())
        self.draft = self.application.start_draft(ADMIN)
        self.draft = self.application.save_details(ADMIN, self.draft.draft_id, self.draft.version, "Annual Returns", "2026 to 2027")
        self.draft = self.application.configure_draft_validation(
            ADMIN, self.draft.draft_id, self.draft.version,
            ("formula_difference", "sheet_structure"), "rules.yaml",
            b"checks:\n  - formula_difference\n  - sheet_structure\n",
        )
        self.template_a = xlsx_bytes("a")
        self.template_b = xlsx_bytes("b")
        self.draft = self.application.add_company(ADMIN, self.draft.draft_id, self.draft.version, "Anglian Water", "*@anglianwater.co.uk", "anglian.xlsx", self.template_a)
        self.draft = self.application.add_company(ADMIN, self.draft.draft_id, self.draft.version, "Thames Water", "*@thameswater.co.uk", "thames.xlsx", self.template_b)
        self.submission = self.application.create_submission(ADMIN, self.draft.draft_id, self.draft.version, "create-test")

    def test_non_admin_cannot_read_or_create_admin_configuration(self):
        with self.assertRaises(AdminAccessDenied):
            self.application.list_submissions(USER)
        with self.assertRaises(AdminAccessDenied):
            self.application.start_draft(USER)
        with self.assertRaises(AdminAccessDenied):
            self.application.get_template(USER, self.submission.submission_id, self.submission.companies[0].company_id)

    def test_missing_admin_page_uses_shared_action_spacing_for_return_link(self):
        page = str(render_admin_page(self.application, ADMIN, "/admin/submissions/missing"))
        self.assertIn("Page not found", page)
        self.assertIn("Back to submissions", page)
        self.assertIn("app-action-group", page)

    def test_draft_is_owner_scoped_for_reads_writes_and_cancel(self):
        other_admin = Principal("other-tenant", "other-admin", "admin@ofwat.gov.uk", "Other Admin", "Ofwat", "admin")
        draft = self.application.start_draft(ADMIN)
        self.assertIsNone(self.repository.get_draft(other_admin.subject, draft.draft_id))
        with self.assertRaises(AdminNotFound):
            self.application.save_details(other_admin, draft.draft_id, draft.version, "Other", "2026")
        self.application.discard_draft(other_admin, draft.draft_id)
        self.assertIsNotNone(self.repository.get_draft(ADMIN.subject, draft.draft_id))

    def test_expired_draft_cannot_be_updated_through_a_stale_callback(self):
        draft = self.application.start_draft(ADMIN)
        with self.repository._connection:
            self.repository._connection.execute("UPDATE drafts SET created_at=datetime('now','-2 hours') WHERE id=?", (draft.draft_id,))
        with self.assertRaises(AdminNotFound):
            self.application.save_details(ADMIN, draft.draft_id, draft.version, "Annual Returns", "2026 to 2027")

    def test_local_admin_audit_retention_is_one_month(self):
        with self.repository._connection:
            self.repository._connection.execute(
                "INSERT INTO admin_audit(actor_id,action,resource_id,created_at) VALUES(?,?,?,datetime('now','-31 days'))",
                (ADMIN.subject, "old.event", "old-resource"),
            )
        self.application.start_draft(ADMIN)
        old_events = self.repository._connection.execute("SELECT COUNT(*) FROM admin_audit WHERE action='old.event'").fetchone()[0]
        self.assertEqual(old_events, 0)

    def test_creation_persists_details_rules_checks_and_company_templates(self):
        stored = self.application.get_submission(ADMIN, self.submission.submission_id)
        self.assertEqual(stored.process_name, "Annual Returns")
        self.assertEqual(stored.selected_checks, ("formula_difference", "sheet_structure"))
        self.assertEqual([company.name for company in stored.companies], ["Anglian Water", "Thames Water"])
        filename, contents = self.application.get_template(ADMIN, stored.submission_id, stored.companies[0].company_id)
        self.assertEqual((filename, contents), ("anglian.xlsx", self.template_a))

    def test_admin_test_lookup_selects_the_requested_company_template(self):
        submissions = ConfiguredSubmissionRepository(self.repository, SampleSubmissionRepository())
        templates = ConfiguredTemplateRepository(self.repository, SampleTemplateRepository())
        company = self.submission.companies[1]
        selected = submissions.find("user:test", self.submission.submission_id, company.company_id)
        self.assertEqual(selected.company_name, "Thames Water")
        self.assertEqual(selected.company_id, company.company_id)
        self.assertEqual(templates.get("user:test", company.template_filename, company.company_id, self.submission.submission_id), self.template_b)

    def test_managed_flow_has_no_demo_submission_or_template_fallback(self):
        submissions = ConfiguredSubmissionRepository(self.repository)
        templates = ConfiguredTemplateRepository(self.repository)
        self.assertIsNone(submissions.find("user:test", "aaaa-bbbb-cccc-1234"))
        with self.assertRaises(FileNotFoundError):
            templates.get("user:test", "AFW_QD_template.xlsx")

    def test_public_lookup_resolves_configured_submission_by_submitter_email(self):
        submissions = ConfiguredSubmissionRepository(self.repository, SampleSubmissionRepository())
        templates = ConfiguredTemplateRepository(self.repository, SampleTemplateRepository())
        public_flow = ManagedPublicFlow(submissions, templates, validation=object())
        start = FlowContext(state=FlowState.ENTER_SUBMISSION_ID)

        resolved = public_flow.find_submission(
            start,
            "user:tenant:thames-user",
            self.submission.submission_id,
            submitter_email="analyst@thameswater.co.uk",
        )
        self.assertEqual(resolved.state, FlowState.SUBMISSION_FOUND)
        self.assertEqual(resolved.submission.company_name, "Thames Water")
        self.assertEqual(resolved.submission.template_filename, "thames.xlsx")
        self.assertEqual(resolved.submission.selected_checks, ("formula_difference", "sheet_structure"))
        public_flow.record_submission_login(resolved, "user:tenant:thames-user", "analyst@thameswater.co.uk")
        logged_in_company = self.application.get_submission(ADMIN, self.submission.submission_id).companies[1]
        self.assertIsNotNone(logged_in_company.last_login)
        self.assertRegex(logged_in_company.last_login, r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$")
        public_flow.record_submission_login(resolved, "user:tenant:other", "intruder@example.net")
        self.assertEqual(
            self.application.get_submission(ADMIN, self.submission.submission_id).companies[1].last_login,
            logged_in_company.last_login,
        )
        allowed_principal = Principal(
            "tenant", "thames-user", "analyst@thameswater.co.uk", "Submitter", "Thames Water", "user"
        )
        company_access = lambda submission_id, company_id, email: public_flow.can_access_configured_company(
            "user:tenant:thames-user", submission_id, company_id, email
        )
        self.assertTrue(can_access_context(resolved, allowed_principal, company_access))
        self.assertFalse(
            can_access_context(
                resolved,
                Principal("tenant", "other", "user@other.example", "Other", "Other", "user"),
                company_access,
            )
        )
        self.assertEqual(
            public_flow.get_template(
                "user:tenant:thames-user",
                self.submission.submission_id,
                resolved.submission.company_id,
                "analyst@thameswater.co.uk",
            ),
            ("thames.xlsx", self.template_b),
        )

        forged = FlowContext(
            state=FlowState.UPLOAD_WORKBOOK,
            submission_id=self.submission.submission_id,
            submission=Submission(
                self.submission.submission_id,
                "Forged process",
                "Forged period",
                "Forged company",
                "attacker-template.xlsx",
                company_id=resolved.submission.company_id,
                selected_checks=("formula_error",),
            ),
        )
        refreshed = public_flow.refresh_context_submission(
            forged,
            "user:tenant:thames-user",
            submitter_email="analyst@thameswater.co.uk",
        )
        self.assertEqual(refreshed.submission.process_name, "Annual Returns")
        self.assertEqual(refreshed.submission.period, "2026 to 2027")
        self.assertEqual(refreshed.submission.company_name, "Thames Water")
        self.assertEqual(refreshed.submission.template_filename, "thames.xlsx")
        self.assertEqual(refreshed.submission.selected_checks, ("formula_difference", "sheet_structure"))

        denied = public_flow.find_submission(
            start,
            "user:tenant:outsider",
            self.submission.submission_id,
            submitter_email="outsider@other.example",
        )
        self.assertEqual(denied.state, FlowState.ENTER_SUBMISSION_ID)
        self.assertIn("not valid", denied.error)

    def test_public_lookup_fails_closed_when_email_matches_multiple_companies(self):
        updated = self.application.update_company(
            ADMIN,
            self.submission.submission_id,
            self.submission.companies[1].company_id,
            self.submission.version,
            "Thames Water",
            "analyst@anglianwater.co.uk",
        )
        submissions = ConfiguredSubmissionRepository(self.repository, SampleSubmissionRepository())
        matched = submissions.find(
            "user:tenant:analyst",
            updated.submission_id,
            submitter_email="analyst@anglianwater.co.uk",
        )
        self.assertIsNone(matched)

    def test_stale_public_context_observes_admin_close_and_reopen(self):
        public_flow = ManagedPublicFlow(
            ConfiguredSubmissionRepository(self.repository, SampleSubmissionRepository()),
            ConfiguredTemplateRepository(self.repository, SampleTemplateRepository()),
            validation=object(),
        )
        context = public_flow.find_submission(
            FlowContext(state=FlowState.ENTER_SUBMISSION_ID),
            "user:tenant:submitter",
            self.submission.submission_id,
            submitter_email="person@anglianwater.co.uk",
        )
        context = public_flow.continue_to_upload(context)
        closed = self.application.update_submission(
            ADMIN,
            self.submission.submission_id,
            self.submission.version,
            "closed",
            self.submission.selected_checks,
            process_name=self.submission.process_name,
            period=self.submission.period,
        )

        refreshed = public_flow.refresh_context_submission(
            context,
            "user:tenant:submitter",
            submitter_email="person@anglianwater.co.uk",
        )
        self.assertEqual(refreshed.state, FlowState.SUBMISSION_CLOSED)
        self.assertEqual(refreshed.submission.status, "closed")
        self.assertEqual(refreshed.validation_job_id, "")

        reopened = self.application.update_submission(
            ADMIN,
            closed.submission_id,
            closed.version,
            "open",
            closed.selected_checks,
            process_name=closed.process_name,
            period=closed.period,
        )
        refreshed = public_flow.refresh_context_submission(
            refreshed,
            "user:tenant:submitter",
            submitter_email="person@anglianwater.co.uk",
        )
        self.assertEqual(refreshed.state, FlowState.SUBMISSION_FOUND)
        self.assertEqual(refreshed.submission.status, "open")
        self.assertEqual(reopened.version, closed.version + 1)

    def test_public_flow_api_starts_admin_test_for_selected_company(self):
        submissions = ConfiguredSubmissionRepository(self.repository, SampleSubmissionRepository())
        templates = ConfiguredTemplateRepository(self.repository, SampleTemplateRepository())
        public_flow = ManagedPublicFlow(submissions, templates, validation=object())
        company = self.submission.companies[1]
        context = public_flow.start_admin_test("admin:admin-object", self.submission.submission_id, company.company_id)
        self.assertEqual(context.state, FlowState.SUBMISSION_FOUND)
        self.assertTrue(context.admin_test)
        self.assertEqual(context.submission.company_id, company.company_id)
        self.assertEqual(context.submission.company_name, "Thames Water")

    def test_public_flow_api_rejects_unconfigured_admin_test_company(self):
        submissions = ConfiguredSubmissionRepository(self.repository, SampleSubmissionRepository())
        public_flow = ManagedPublicFlow(submissions, SampleTemplateRepository(), validation=object())
        with self.assertRaises(LookupError):
            public_flow.start_admin_test("admin:admin-object", self.submission.submission_id, "unconfigured-company")

    def test_admin_test_back_navigation_returns_one_context_for_its_dash_output(self):
        public_flow = ManagedPublicFlow(
            SampleSubmissionRepository(),
            SampleTemplateRepository(),
            BasicValidationApplication(object()),
        )
        server = Flask("admin-test-navigation")
        server.secret_key = "test-only-secret"
        dash_app = Dash(__name__, server=server)
        dash_app.layout = html.Div()
        register_public_flow_callbacks(dash_app, public_flow, lambda: "admin:admin-object")
        callback = None
        for entry in dash_app.callback_map.values():
            candidate = entry["callback"]
            while hasattr(candidate, "__wrapped__"):
                candidate = candidate.__wrapped__
            if candidate.__name__ == "navigate_public_flow":
                callback = candidate
                break
        self.assertIsNotNone(callback)

        context = public_flow.start_admin_test(
            "admin:admin-object",
            SampleSubmissionRepository.SAMPLE.submission_id,
            "",
        )
        back_path = f"/admin/submissions/{context.submission_id}/test"
        with patch("public_flow.dash_adapter.current_principal", return_value=ADMIN):
            with server.test_request_context(back_path):
                response = callback(back_path, context.to_dict())

        self.assertIsInstance(response, tuple)
        self.assertEqual(FlowContext.from_dict(response[0]), FlowContext())
        self.assertIsNone(response[1])

    def test_back_during_managed_validation_records_cancellation(self):
        class Jobs:
            def validate_request(self, request):
                return None

            def submit(self, owner_id, request):
                return "job-id"

            def replace(self, owner_id, request, operation_id=None):
                return self.submit(owner_id, request)

            def poll(self, owner_id, job_id):
                return BasicValidationPoll(complete=False)

            def cancel(self, owner_id, job_id):
                return owner_id == "admin:admin-object" and job_id == "job-id"

        public_flow = ManagedPublicFlow(
            SampleSubmissionRepository(),
            SampleTemplateRepository(),
            BasicValidationApplication(Jobs()),
        )
        server = Flask("managed-back-cancellation-audit")
        server.secret_key = "test-only-secret"
        dash_app = Dash(__name__, server=server)
        dash_app.layout = html.Div()
        register_public_flow_callbacks(dash_app, public_flow, lambda: "admin:admin-object")
        callback = None
        for entry in dash_app.callback_map.values():
            candidate = entry["callback"]
            while hasattr(candidate, "__wrapped__"):
                candidate = candidate.__wrapped__
            if candidate.__name__ == "navigate_public_flow":
                callback = candidate
                break
        self.assertIsNotNone(callback)

        submission = SampleSubmissionRepository.SAMPLE
        context = FlowContext(
            state=FlowState.VALIDATING,
            submission_id=submission.submission_id,
            submission=submission,
            validation_job_id="job-id",
            admin_test=True,
        )
        back_path = f"/public-flow/upload-workbook"
        with patch("public_flow.dash_adapter.current_principal", return_value=ADMIN), patch(
            "public_flow.dash_adapter.record_request_event"
        ) as record_event:
            with server.test_request_context(back_path):
                response = callback(back_path, context.to_dict())

        self.assertIsInstance(response, tuple)
        self.assertEqual(FlowContext.from_dict(response[0]).state, FlowState.UPLOAD_WORKBOOK)
        self.assertIsNone(response[1])
        record_event.assert_called_once_with(
            "validation_cancelled",
            target_id="managed-validation",
            target_type="job",
            status="cancelled",
            correlation_id="job-id",
        )

    def test_poll_recovers_when_admin_removes_company_during_validation(self):
        class Jobs:
            def __init__(self):
                self.cancelled = []
                self.polled = []

            def cancel(self, owner_id, job_id):
                self.cancelled.append((owner_id, job_id))
                return True

            def poll(self, owner_id, job_id):
                self.polled.append((owner_id, job_id))
                return BasicValidationPoll(complete=False)

        owner_id = "user:tenant:user-object"
        email = "analyst@anglianwater.co.uk"
        principal = Principal("tenant", "user-object", email, "Analyst", "Anglian Water", "user")
        company = self.submission.companies[0]
        jobs = Jobs()
        public_flow = ManagedPublicFlow(
            ConfiguredSubmissionRepository(self.repository),
            ConfiguredTemplateRepository(self.repository),
            BasicValidationApplication(jobs),
        )
        resolved = public_flow.find_submission(
            FlowContext(state=FlowState.ENTER_SUBMISSION_ID),
            owner_id,
            self.submission.submission_id,
            submitter_email=email,
        )
        context = FlowContext(
            state=FlowState.VALIDATING,
            submission_id=resolved.submission_id,
            submission=resolved.submission,
            workbook_filename="candidate.xlsx",
            validation_job_id="active-job",
        )
        self.application.remove_company(
            ADMIN, self.submission.submission_id, company.company_id, self.submission.version
        )

        server = Flask("revoked-managed-validation-access")
        server.secret_key = "test-only-secret"
        dash_app = Dash(__name__, server=server)
        dash_app.layout = html.Div()
        register_public_flow_callbacks(dash_app, public_flow, lambda: owner_id)
        callback = None
        for entry in dash_app.callback_map.values():
            candidate = entry["callback"]
            while hasattr(candidate, "__wrapped__"):
                candidate = candidate.__wrapped__
            if candidate.__name__ == "poll_public_workbook":
                callback = candidate
                break
        self.assertIsNotNone(callback)

        with patch("public_flow.dash_adapter.current_principal", return_value=principal), patch(
            "public_flow.dash_adapter.record_request_event"
        ) as record_event:
            with server.test_request_context("/public-flow/checking-workbook"):
                path, raw_recovered = callback(1, context.to_dict())

        recovered = FlowContext.from_dict(raw_recovered)
        self.assertEqual(path, PUBLIC_FLOW_START_PATH)
        self.assertEqual(recovered.state, FlowState.ENTER_SUBMISSION_ID)
        self.assertIsNone(recovered.submission)
        self.assertEqual(recovered.validation_job_id, "")
        self.assertIn("submission is no longer available", recovered.error)
        self.assertEqual(jobs.cancelled, [(owner_id, "active-job")])
        self.assertEqual(jobs.polled, [])
        record_event.assert_called_once_with(
            "validation_access_revoked",
            target_id="managed-validation",
            target_type="job",
            status="access_revoked",
            correlation_id="active-job",
        )

    def test_two_admins_testing_different_companies_get_separate_owners_and_templates(self):
        class Jobs:
            def __init__(self):
                self.submissions = []
                self.operations = {}

            def validate_request(self, request):
                return None

            def find_operation(self, owner_id, operation_id):
                return self.operations.get((owner_id, operation_id))

            def submit(self, owner_id, request):
                job_id = f"job-{len(self.submissions) + 1}"
                self.submissions.append((owner_id, request, job_id))
                return job_id

            def replace(self, owner_id, request, operation_id=None):
                if operation_id is not None:
                    existing = self.find_operation(owner_id, operation_id)
                    if existing is not None:
                        return existing
                job_id = self.submit(owner_id, request)
                if operation_id is not None:
                    self.operations[(owner_id, operation_id)] = job_id
                return job_id

            def poll(self, owner_id, job_id):
                item = next((item for item in self.submissions if item[2] == job_id), None)
                if item is None or item[0] != owner_id:
                    return BasicValidationPoll(complete=True, error=BasicValidationJobError("service_error", "Not found."))
                return BasicValidationPoll(complete=False)

            def cancel(self, owner_id, job_id):
                return any(item[0] == owner_id and item[2] == job_id for item in self.submissions)

        jobs = Jobs()
        public_flow = ManagedPublicFlow(
            ConfiguredSubmissionRepository(self.repository, SampleSubmissionRepository()),
            ConfiguredTemplateRepository(self.repository, SampleTemplateRepository()),
            BasicValidationApplication(jobs),
        )
        candidate = "data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64," + base64.b64encode(self.template_a).decode("ascii")
        owners = ("user:tenant:user-a", "user:tenant:user-b")
        company_ids = (self.submission.companies[0].company_id, self.submission.companies[1].company_id)
        contexts = []
        for owner_id, company_id in zip(owners, company_ids):
            context = public_flow.start_admin_test(owner_id, self.submission.submission_id, company_id)
            context = public_flow.continue_to_upload(context)
            contexts.append(public_flow.submit_workbook(context, owner_id, "candidate.xlsx", candidate))

        self.assertEqual([item[0] for item in jobs.submissions], list(owners))
        self.assertNotEqual(contexts[0].validation_job_id, contexts[1].validation_job_id)
        for (_, request, _), company in zip(jobs.submissions, self.submission.companies):
            expected_template = base64.b64encode(
                self.repository.get_template(self.submission.submission_id, company.company_id)[1]
            ).decode("ascii")
            self.assertTrue(request.template_contents.endswith(expected_template))
        self.assertIsNone(public_flow.get_validation_result(owners[1], contexts[0].validation_job_id))

    def test_forged_admin_test_flag_or_company_id_requires_admin(self):
        context = FlowContext(
            state=FlowState.SUBMISSION_FOUND,
            submission_id=self.submission.submission_id,
            submission=Submission(
                self.submission.submission_id,
                self.submission.process_name,
                self.submission.period,
                self.submission.companies[0].name,
                self.submission.companies[0].template_filename,
                company_id=self.submission.companies[0].company_id,
            ),
            admin_test=False,
        )
        self.assertFalse(context_requires_admin(context))
        self.assertFalse(can_access_context(context, USER))
        self.assertFalse(can_access_context(context, USER, lambda *_: False))
        self.assertTrue(can_access_context(context, USER, lambda *_: True))
        self.assertTrue(can_access_context(context, ADMIN))

        admin_test = FlowContext(
            state=FlowState.SUBMISSION_FOUND,
            submission_id=self.submission.submission_id,
            submission=context.submission,
            admin_test=True,
        )
        self.assertTrue(context_requires_admin(admin_test))
        self.assertFalse(can_access_context(admin_test, USER, lambda *_: True))

    def test_submission_and_company_edits_are_versioned_and_removal_keeps_one_company(self):
        company = self.submission.companies[0]
        updated = self.application.update_company(
            ADMIN,
            self.submission.submission_id,
            company.company_id,
            self.submission.version,
            "Anglian Water Group",
            "*@anglianwater.co.uk",
        )
        self.assertEqual(updated.version, self.submission.version + 1)
        with self.assertRaises(AdminConflict):
            self.application.update_submission(ADMIN, updated.submission_id, self.submission.version, "closed", ("formula_difference",), process_name=updated.process_name, period=updated.period)
        closed = self.application.update_submission(ADMIN, updated.submission_id, updated.version, "closed", ("formula_difference",), process_name=updated.process_name, period=updated.period)
        self.assertEqual(closed.status, "closed")
        remaining = self.application.remove_company(ADMIN, closed.submission_id, company.company_id, closed.version)
        self.assertEqual(len(remaining.companies), 1)
        with self.assertRaises(AdminValidationError):
            self.application.remove_company(ADMIN, remaining.submission_id, remaining.companies[0].company_id, remaining.version)

    def test_create_allows_no_yaml_when_checks_and_company_are_configured(self):
        draft = self.application.start_draft(ADMIN)
        draft = self.application.save_details(ADMIN, draft.draft_id, draft.version, "Annual Returns", "2026 to 2027")
        draft = self.application.configure_draft_validation(ADMIN, draft.draft_id, draft.version, (
            "formula_difference", "sheet_structure", "formula_error", "unexpected_formula",
        ))
        draft = self.application.add_company(ADMIN, draft.draft_id, draft.version, "Anglian Water", "*@anglianwater.co.uk", "anglian.xlsx", self.template_a)
        submission = self.application.create_submission(ADMIN, draft.draft_id, draft.version, "create-without-yaml")
        self.assertEqual(submission.selected_checks, ("formula_difference", "sheet_structure", "formula_error", "unexpected_formula"))
        self.assertEqual(submission.rules_filename, "")
        with self.assertRaises(AdminNotFound):
            self.application.get_rules_file(ADMIN, submission.submission_id)

    def test_new_submission_has_yaml_and_check_choices_on_the_same_screen(self):
        draft = self.application.start_draft(ADMIN)
        page = validation_configuration_page(draft)
        checkbox_group = page.children[6]
        self.assertEqual(checkbox_group.children[1].data, [])
        self.assertIn("YAML file (optional)", str(page))
        self.assertIn("Checks marked as enabled in the file are selected below", str(page))
        self.assertIn("/admin/submissions/new/", str(page))
        self.assertNotIn("admin-save-checks", str(page))

    def test_dataprepkit_yaml_updates_the_available_check_selection(self):
        contents = b"""workbook_checks:\n  - rule_code: formula_difference\n    enabled: true\n  - rule_code: extra_sheet\n    enabled: true\n  - rule_code: formula_error\n    enabled: false\n  - rule_code: unexpected_formula\n    enabled: true\n"""
        checks = self.application.preview_validation_checks(ADMIN, "validation.yaml", contents)
        self.assertEqual(checks, ("formula_difference", "sheet_structure", "unexpected_formula"))

    def test_simple_yaml_checks_list_is_supported_and_unknown_checks_are_rejected(self):
        checks = self.application.preview_validation_checks(ADMIN, "validation.yml", b"checks:\n  - formula_error\n")
        self.assertEqual(checks, ("formula_error",))
        with self.assertRaises(AdminValidationError):
            self.application.preview_validation_checks(ADMIN, "validation.yml", b"checks:\n  - unknown_check\n")

    def test_create_requires_checks_and_a_company_and_rejects_invalid_yaml(self):
        draft = self.application.start_draft(ADMIN)
        with self.assertRaises(AdminValidationError):
            self.application.create_submission(ADMIN, draft.draft_id, draft.version, "incomplete")
        with self.assertRaises(AdminValidationError):
            self.application.configure_draft_validation(ADMIN, draft.draft_id, draft.version, ("formula_error",), "bad.yaml", b"key: [")

    def test_completing_rules_step_without_upload_preserves_existing_yaml(self):
        draft = self.application.start_draft(ADMIN)
        uploaded = self.application.configure_draft_validation(ADMIN, draft.draft_id, draft.version, ("formula_error",), "custom.yaml", b"checks: []\n")
        completed = self.application.configure_draft_validation(ADMIN, draft.draft_id, uploaded.version, ("formula_error",))
        self.assertEqual(completed.rules_filename, "custom.yaml")
        self.assertTrue(completed.has_rules)

    def test_create_retry_returns_the_same_submission_after_draft_is_deleted(self):
        replay = self.application.create_submission(ADMIN, self.draft.draft_id, self.draft.version, "create-test")
        self.assertEqual(replay.submission_id, self.submission.submission_id)

    def test_idempotency_key_cannot_be_reused_for_a_different_owner_or_draft(self):
        with self.assertRaises(AdminConflict):
            self.repository.create_submission("other-tenant:other-admin", "different-draft", 1, "create-test")

    def test_invalid_form_inputs_are_rejected_together(self):
        draft = self.application.start_draft(ADMIN)
        with self.assertRaises(AdminValidationError) as captured:
            self.application.save_details(ADMIN, draft.draft_id, draft.version, "", "")
        self.assertEqual(set(captured.exception.errors), {"process_name", "period"})
        with self.assertRaises(AdminValidationError) as captured:
            self.application.add_company(ADMIN, draft.draft_id, draft.version, "", "not-an-email-or-domain", "../evil.xlsx", self.template_a)
        self.assertEqual(set(captured.exception.errors), {"company_name", "email_pattern"})

    def test_malformed_check_values_and_client_filenames_are_rejected(self):
        draft = self.application.start_draft(ADMIN)
        for invalid_checks in (None, "formula_difference", (None,), ("unknown",)):
            with self.subTest(invalid_checks=invalid_checks), self.assertRaises(AdminValidationError):
                self.application.configure_draft_validation(ADMIN, draft.draft_id, draft.version, invalid_checks)
        with self.assertRaises(AdminValidationError):
            self.application.add_submission_company(ADMIN, self.submission.submission_id, self.submission.version, "South Water", "south.example", "..\\payload.xlsx", self.template_a)

    def test_untrusted_callback_upload_and_version_values_fail_as_validation_errors(self):
        self.assertEqual(_decode_upload(123), b"")
        self.assertEqual(_decode_upload("data:application/octet-stream;base64,%%%"), b"")
        encoded_too_large = "data:application/octet-stream;base64," + ("A" * 8)
        with self.assertRaises(AdminValidationError):
            _decode_upload(encoded_too_large, max_bytes=3, field="rules")
        for invalid in (None, True, 0, -1, [], "NaN", "9" * 5000):
            with self.subTest(version=type(invalid).__name__):
                with self.assertRaises(AdminValidationError):
                    _expected_version(invalid)
        self.assertEqual(_expected_version("12"), 12)

    def test_stale_updates_and_last_company_removal_are_atomic(self):
        company = self.submission.companies[0]
        updated = self.application.update_company(ADMIN, self.submission.submission_id, company.company_id, self.submission.version, "Anglian Water Group", "*@anglianwater.co.uk")
        with self.assertRaises(AdminConflict):
            self.application.add_submission_company(ADMIN, updated.submission_id, self.submission.version, "Southern Water", "*@southernwater.co.uk", "southern.xlsx", xlsx_bytes("s"))
        self.assertEqual(len(self.application.get_submission(ADMIN, updated.submission_id).companies), 2)

    def test_company_can_be_added_after_submission_creation(self):
        updated = self.application.add_submission_company(
            ADMIN,
            self.submission.submission_id,
            self.submission.version,
            "Southern Water",
            "*@southernwater.co.uk",
            "southern.xlsx",
            xlsx_bytes("c"),
        )
        self.assertEqual(updated.version, self.submission.version + 1)
        self.assertEqual([item.name for item in updated.companies], ["Anglian Water", "Thames Water", "Southern Water"])

    def test_edit_company_rejects_duplicate_company_or_email_pattern(self):
        company = self.submission.companies[0]
        with self.assertRaises(AdminValidationError):
            self.application.update_company(
                ADMIN,
                self.submission.submission_id,
                company.company_id,
                self.submission.version,
                "Thames Water",
                "*@different.example",
            )

    def test_template_validator_rejects_non_workbooks_and_malformed_workbook_xml(self):
        validator = AdminConfigurationFileValidator()
        with self.assertRaises(ValueError):
            validator.validate_template(b"not an xlsx")
        malformed = BytesIO()
        from zipfile import ZIP_DEFLATED, ZipFile
        with ZipFile(malformed, "w", compression=ZIP_DEFLATED) as package:
            package.writestr("[Content_Types].xml", "<Types/>")
            package.writestr("xl/workbook.xml", "<workbook>")
        with self.assertRaises(ValueError):
            validator.validate_template(malformed.getvalue())

    def test_template_validator_rejects_duplicate_zip_parts(self):
        from zipfile import ZipFile

        workbook = BytesIO(xlsx_bytes("valid"))
        with ZipFile(workbook, "a") as package:
            original_workbook_xml = package.read("xl/workbook.xml")
            package.writestr("xl/workbook.xml", original_workbook_xml)

        with self.assertRaisesRegex(ValueError, "duplicate workbook parts"):
            AdminConfigurationFileValidator().validate_template(workbook.getvalue())

    def test_admin_download_endpoints_require_admin_and_prevent_caching(self):
        submissions = ConfiguredSubmissionRepository(self.repository, SampleSubmissionRepository())
        templates = ConfiguredTemplateRepository(self.repository, SampleTemplateRepository())
        public_flow = ManagedPublicFlow(submissions, templates, validation=object())
        server = Flask("admin-download-test")
        server.secret_key = "test-only-secret"
        dash_app = Dash(__name__, server=server)
        dash_app.layout = html.Div()
        register_admin_callbacks(dash_app, self.application, public_flow)
        register_public_flow_callbacks(dash_app, public_flow, lambda: "user:tenant:user")
        client = server.test_client()
        rules_path = f"/admin/submissions/{self.submission.submission_id}/rules/download"
        self.assertEqual(client.get(rules_path).status_code, 401)
        with client.session_transaction() as session:
            session["identity_principal"] = USER.to_session()
        self.assertEqual(client.get(rules_path).status_code, 403)
        company = self.submission.companies[0]
        template_path = f"/submission-files/{self.submission.submission_id}/template?company_id={company.company_id}"
        self.assertEqual(client.get(template_path).status_code, 404)
        allowed_user = Principal(
            "tenant", "anglian-user", "submitter@anglianwater.co.uk", "Submitter", "Anglian Water", "user"
        )
        with client.session_transaction() as session:
            session["identity_principal"] = allowed_user.to_session()
        allowed_response = client.get(template_path)
        self.assertEqual(allowed_response.status_code, 200)
        self.assertEqual(allowed_response.headers["Cache-Control"], "private, no-store")
        with client.session_transaction() as session:
            session["identity_principal"] = ADMIN.to_session()
        response = client.get(rules_path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["Cache-Control"], "private, no-store")
        self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
        template_response = client.get(template_path)
        self.assertEqual(template_response.status_code, 200)
        self.assertEqual(template_response.headers["Cache-Control"], "private, no-store")

    def test_state_machine_guards_expected_management_transitions(self):
        self.assertEqual(transition(AdminState.SUBMISSION_LIST, AdminEvent.ADD_SUBMISSION), AdminState.CREATE_DETAILS)
        self.assertEqual(transition(AdminState.EDIT_SUBMISSION, AdminEvent.ADD_COMPANY), AdminState.ADD_EXISTING_COMPANY)
        self.assertEqual(transition(AdminState.EDIT_SUBMISSION, AdminEvent.REMOVE_SUBMISSION), AdminState.CONFIRM_REMOVE_SUBMISSION)
        self.assertEqual(transition(AdminState.CONFIRM_REMOVE_SUBMISSION, AdminEvent.CONFIRM_SUBMISSION_REMOVAL), AdminState.SUBMISSION_LIST)
        self.assertEqual(transition(AdminState.CONFIRM_REMOVE_SUBMISSION, AdminEvent.CANCEL_REMOVE_SUBMISSION), AdminState.EDIT_SUBMISSION)
        with self.assertRaises(ValueError):
            transition(AdminState.EDIT_COMPANY, AdminEvent.CREATE_SUBMISSION)

    def test_forms_use_shared_govuk_error_summary_only_when_errors_exist(self):
        no_error_page = str(details_page(self.application.start_draft(ADMIN)))
        self.assertNotIn("govuk-error-summary", no_error_page)
        edit_page = str(edit_submission_page(self.submission))
        self.assertIn("Last login", edit_page)
        self.assertIn("Modified", edit_page)
        self.assertIn("admin-edit-process-name", edit_page)
        self.assertIn("admin-edit-period", edit_page)
        self.assertIn("admin-add-another-company", edit_page)
        self.assertIn("admin-test-submission", edit_page)
        self.assertIn("Run validation using one of the configured companies.", edit_page)
        self.assertIn("govuk-button govuk-button--secondary", edit_page)
        self.assertIn("app-link--destructive", edit_page)
        self.assertIn(f"/admin/submissions/{self.submission.submission_id}/remove", edit_page)
        self.assertIn("Remove this submission", edit_page)
        self.assertIn("govuk-tag govuk-tag--green", str(render_admin_page(self.application, ADMIN, "/admin/submissions")))

    def test_submission_process_and_period_can_be_edited_and_are_validated(self):
        updated = self.application.update_submission(
            ADMIN, self.submission.submission_id, self.submission.version,
            "open", self.submission.selected_checks,
            process_name="Revised process", period="2027 to 2028",
        )
        self.assertEqual(updated.process_name, "Revised process")
        self.assertEqual(updated.period, "2027 to 2028")
        self.assertEqual(updated.version, self.submission.version + 1)
        with self.assertRaises(AdminValidationError) as caught:
            self.application.update_submission(
                ADMIN, updated.submission_id, updated.version, "open", updated.selected_checks,
                process_name=" ", period="2027 to 2028",
            )
        self.assertIn("process_name", caught.exception.errors)

    def test_submission_removal_deletes_company_templates_rules_and_create_request_atomically(self):
        submission_id = self.submission.submission_id
        company_ids = [company.company_id for company in self.submission.companies]
        self.application.remove_submission(ADMIN, submission_id, self.submission.version)
        self.assertIsNone(self.repository.get_submission(submission_id))
        self.assertEqual(self.repository._connection.execute("SELECT COUNT(*) FROM companies WHERE submission_id=?", (submission_id,)).fetchone()[0], 0)
        self.assertEqual(self.repository._connection.execute("SELECT COUNT(*) FROM create_requests WHERE submission_id=?", (submission_id,)).fetchone()[0], 0)
        audit = self.repository._connection.execute("SELECT action,resource_id FROM admin_audit WHERE action='submission.removed'").fetchone()
        self.assertEqual((audit["action"], audit["resource_id"]), ("submission.removed", submission_id))
        with self.assertRaises(AdminNotFound):
            self.application.get_template(ADMIN, submission_id, company_ids[0])
        with self.assertRaises(AdminNotFound):
            self.application.get_rules_file(ADMIN, submission_id)

    def test_submission_removal_requires_admin_and_current_version(self):
        with self.assertRaises(AdminAccessDenied):
            self.application.remove_submission(USER, self.submission.submission_id, self.submission.version)
        with self.assertRaises(AdminConflict):
            self.application.remove_submission(ADMIN, self.submission.submission_id, self.submission.version + 1)
        self.assertIsNotNone(self.repository.get_submission(self.submission.submission_id))

    def test_submission_removal_confirmation_route_uses_admin_confirmation_view(self):
        page = str(render_admin_page(self.application, ADMIN, f"/admin/submissions/{self.submission.submission_id}/remove"))
        self.assertIn("Remove submission", page)
        self.assertIn("validation rules and all configured companies and templates", page)

    def test_admin_company_activity_shows_date_and_time(self):
        company = self.submission.companies[0]
        with self.repository._connection:
            self.repository._connection.execute(
                "UPDATE companies SET last_login='2026-12-11 09:07:00', modified_at='2026-12-10 14:35:00' WHERE id=?",
                (company.company_id,),
            )
        page = str(edit_submission_page(self.application.get_submission(ADMIN, self.submission.submission_id)))
        self.assertIn("11 December 2026 at 09:07 UTC", page)
        self.assertIn("10 December 2026 at 14:35 UTC", page)


if __name__ == "__main__":
    unittest.main()
