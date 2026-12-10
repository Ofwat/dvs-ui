import unittest
from io import BytesIO

from openpyxl import Workbook

from admin_flow.application import AdminManagementApplication
from admin_flow.file_validation import AdminConfigurationFileValidator
from admin_flow.models import AdminAccessDenied, AdminConflict, AdminValidationError
from admin_flow.public_adapter import ConfiguredSubmissionRepository, ConfiguredTemplateRepository
from admin_flow.sqlite_repository import SQLiteAdminConfigurationRepository
from admin_flow.state_machine import AdminEvent, AdminState, transition
from admin_flow.views import details_page, edit_submission_page
from public_flow.application import ManagedPublicFlow, SampleSubmissionRepository, SampleTemplateRepository
from public_flow.state_machine import FlowState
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
        self.draft = self.application.save_rules(ADMIN, self.draft.draft_id, self.draft.version, "rules.yaml", b"checks:\n  - formula_difference\n")
        self.draft = self.application.save_checks(ADMIN, self.draft.draft_id, self.draft.version, ("formula_difference", "sheet_structure"))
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
            self.application.update_submission(ADMIN, updated.submission_id, self.submission.version, "closed", ("formula_difference",))
        closed = self.application.update_submission(ADMIN, updated.submission_id, updated.version, "closed", ("formula_difference",))
        self.assertEqual(closed.status, "closed")
        remaining = self.application.remove_company(ADMIN, closed.submission_id, company.company_id, closed.version)
        self.assertEqual(len(remaining.companies), 1)
        with self.assertRaises(AdminValidationError):
            self.application.remove_company(ADMIN, remaining.submission_id, remaining.companies[0].company_id, remaining.version)

    def test_create_requires_rules_checks_and_a_company_and_rejects_invalid_yaml(self):
        draft = self.application.start_draft(ADMIN)
        with self.assertRaises(AdminValidationError):
            self.application.create_submission(ADMIN, draft.draft_id, draft.version, "incomplete")
        with self.assertRaises(AdminValidationError):
            self.application.save_rules(ADMIN, draft.draft_id, draft.version, "bad.yaml", b"key: [")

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

    def test_state_machine_guards_expected_management_transitions(self):
        self.assertEqual(transition(AdminState.SUBMISSION_LIST, AdminEvent.ADD_SUBMISSION), AdminState.CREATE_DETAILS)
        self.assertEqual(transition(AdminState.EDIT_SUBMISSION, AdminEvent.ADD_COMPANY), AdminState.ADD_EXISTING_COMPANY)
        with self.assertRaises(ValueError):
            transition(AdminState.EDIT_COMPANY, AdminEvent.CREATE_SUBMISSION)

    def test_forms_use_shared_govuk_error_summary_only_when_errors_exist(self):
        no_error_page = str(details_page(self.application.start_draft(ADMIN)))
        self.assertNotIn("govuk-error-summary", no_error_page)
        edit_page = str(edit_submission_page(self.submission))
        self.assertIn("Last login", edit_page)
        self.assertIn("Modified", edit_page)


if __name__ == "__main__":
    unittest.main()
