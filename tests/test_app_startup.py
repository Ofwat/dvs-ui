from __future__ import annotations

import importlib
import sys
import unittest
from pathlib import Path

from flask import session

from public_flow.state_machine import FlowContext, FlowState, Submission
from services.identity.models import Principal


class AppStartupTests(unittest.TestCase):
    def test_public_flow_context_survives_page_navigation_in_the_tab_session(self):
        refactor_dir = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(refactor_dir))
        try:
            sys.modules.pop("app", None)
            module = importlib.import_module("app")
            context = next(
                child for child in module.app.layout.children
                if getattr(child, "id", None) == "public-flow-context"
            )
            self.assertEqual(context.storage_type, "session")
        finally:
            sys.path.remove(str(refactor_dir))
            sys.modules.pop("app", None)

    def test_app_import_does_not_load_example_dqchecks(self):
        refactor_dir = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(refactor_dir))
        try:
            sys.modules.pop("example_dqchecks", None)
            module = importlib.import_module("app")
            self.assertIsNotNone(module)
            self.assertNotIn("example_dqchecks", sys.modules)
        finally:
            sys.path.remove(str(refactor_dir))
            sys.modules.pop("app", None)

    def test_app_layout_includes_footer(self):
        refactor_dir = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(refactor_dir))
        try:
            sys.modules.pop("app", None)
            module = importlib.import_module("app")
            layout_text = str(module.app.layout)
            self.assertIn("govuk-footer", layout_text)
            self.assertIn("Crown copyright", layout_text)
        finally:
            sys.path.remove(str(refactor_dir))
            sys.modules.pop("app", None)

    def test_shared_document_uses_the_rebranded_service_favicon(self):
        refactor_dir = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(refactor_dir))
        try:
            sys.modules.pop("app", None)
            module = importlib.import_module("app")
            self.assertIn(
                '<link rel="icon" href="/assets/rebrand/images/favicon.ico" type="image/x-icon">',
                module.app.index_string,
            )
            self.assertNotIn("MHCLG_favicon.png", module.app.index_string)
        finally:
            sys.path.remove(str(refactor_dir))
            sys.modules.pop("app", None)

    def test_dash_loading_does_not_replace_the_browser_tab_title(self):
        refactor_dir = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(refactor_dir))
        try:
            sys.modules.pop("app", None)
            module = importlib.import_module("app")
            self.assertIsNone(module.app.config.update_title)
        finally:
            sys.path.remove(str(refactor_dir))
            sys.modules.pop("app", None)

    def test_shared_main_content_uses_govuk_spacing_before_footer(self):
        refactor_dir = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(refactor_dir))
        try:
            sys.modules.pop("app", None)
            module = importlib.import_module("app")
            main = next(
                child for child in module.app.layout.children
                if getattr(child, "id", None) == "main-content"
            )
            self.assertIn("govuk-!-padding-bottom-8", main.className)
        finally:
            sys.path.remove(str(refactor_dir))
            sys.modules.pop("app", None)

    def test_app_layout_starts_with_alpha_phase_banner(self):
        refactor_dir = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(refactor_dir))
        try:
            sys.modules.pop("app", None)
            module = importlib.import_module("app")
            layout_text = str(module.app.layout)
            self.assertIn("govuk-phase-banner", layout_text)
            self.assertIn("Alpha", layout_text)
        finally:
            sys.path.remove(str(refactor_dir))
            sys.modules.pop("app", None)

    def test_home_page_shows_phase_banner(self):
        refactor_dir = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(refactor_dir))
        try:
            sys.modules.pop("app", None)
            module = importlib.import_module("app")
            home_page = module.get_page_by_path("/")
            self.assertTrue(home_page["show_phase"])
        finally:
            sys.path.remove(str(refactor_dir))
            sys.modules.pop("app", None)

    def test_local_home_and_activity_logs_do_not_require_sign_in(self):
        refactor_dir = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(refactor_dir))
        try:
            sys.modules.pop("app", None)
            module = importlib.import_module("app")
            original_environment = module.APP_ENV
            module.APP_ENV = "local"
            with module.app.server.test_request_context("/"):
                home = module.render_page("/", None, None)
            with module.app.server.test_request_context("/developer/logs"):
                logs = module.render_page("/developer/logs", None, None)

            self.assertIn("View activity logs", str(home[4]))
            self.assertIn("Activity logs", str(logs[4]))
            self.assertIn("Recent user and service activity", str(logs[4]))

            module.APP_ENV = "production"
            with module.app.server.test_request_context("/developer/logs"):
                hosted_logs = module.render_page("/developer/logs", None, None)
            self.assertIn("Sign in", str(hosted_logs[4]))
            module.APP_ENV = original_environment
        finally:
            sys.path.remove(str(refactor_dir))
            sys.modules.pop("app", None)

    def test_basic_validation_uses_the_shared_service_footer(self):
        refactor_dir = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(refactor_dir))
        try:
            sys.modules.pop("app", None)
            module = importlib.import_module("app")
            result = module.render_page("/basic-validation", None, None)
            self.assertIn("Sign in", str(result[4]))
            self.assertIn("govuk-footer", str(result[5]))
            self.assertIn("Support links", str(result[5]))
            self.assertIn("Help using this service", str(result[5]))
            self.assertIn("Source code", str(result[5]))
        finally:
            sys.path.remove(str(refactor_dir))
            sys.modules.pop("app", None)

    def test_protected_routes_keep_the_requested_destination_on_sign_in(self):
        refactor_dir = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(refactor_dir))
        try:
            sys.modules.pop("app", None)
            module = importlib.import_module("app")
            previous_environment = module.APP_ENV
            module.APP_ENV = "production"
            admin = module.render_page("/admin/submissions", "?page=2", None)
            logs = module.render_page("/developer/logs", "?range=30d&page=3", None)
            public_flow = module.render_page("/public-flow/submission-id", "?ref=invite", None)

            self.assertIn("/auth/local?next=%2Fadmin%2Fsubmissions%3Fpage%3D2", str(admin[4]))
            self.assertIn("/auth/local?next=%2Fdeveloper%2Flogs%3Frange%3D30d%26page%3D3", str(logs[4]))
            self.assertIn("/auth/local?next=%2Fpublic-flow%2Fsubmission-id%3Fref%3Dinvite", str(public_flow[4]))
            module.APP_ENV = previous_environment
        finally:
            sys.path.remove(str(refactor_dir))
            sys.modules.pop("app", None)

    def test_basic_validation_page_is_hidden_outside_local_mode(self):
        refactor_dir = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(refactor_dir))
        try:
            sys.modules.pop("app", None)
            module = importlib.import_module("app")
            original_environment = module.APP_ENV
            module.APP_ENV = "production"
            result = module.render_page("/basic-validation", None, None)
            self.assertIn("Page not found", str(result[4]))
            self.assertNotIn("Upload your workbooks", str(result[4]))
            module.APP_ENV = original_environment
        finally:
            sys.path.remove(str(refactor_dir))
            sys.modules.pop("app", None)

    def test_authenticated_local_user_can_open_basic_validation(self):
        refactor_dir = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(refactor_dir))
        try:
            sys.modules.pop("app", None)
            module = importlib.import_module("app")
            with module.app.server.test_request_context("/basic-validation"):
                session["identity_principal"] = Principal(
                    tenant_id="tenant",
                    object_id="user",
                    email="user@example.com",
                    display_name="Example User",
                    company_name="Example Company",
                    role="user",
                ).to_session()
                result = module.render_page("/basic-validation", None, None)
            self.assertIn("Upload workbooks", str(result[4]))
        finally:
            sys.path.remove(str(refactor_dir))
            sys.modules.pop("app", None)

    def test_direct_admin_test_url_hides_client_forged_company_details_from_users(self):
        refactor_dir = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(refactor_dir))
        try:
            sys.modules.pop("app", None)
            module = importlib.import_module("app")
            context = FlowContext(
                state=FlowState.SUBMISSION_FOUND,
                submission_id="configured-submission",
                submission=Submission(
                    submission_id="configured-submission",
                    process_name="PRIVATE PROCESS",
                    period="PRIVATE PERIOD",
                    company_name="PRIVATE COMPANY",
                    template_filename="private-template.xlsx",
                    company_id="configured-company",
                ),
                admin_test=False,
            )
            with module.app.server.test_request_context("/public-flow/submission-found"):
                session["identity_principal"] = Principal(
                    tenant_id="tenant",
                    object_id="user",
                    email="user@example.com",
                    display_name="Example User",
                    company_name="Example Company",
                    role="user",
                ).to_session()
                result = module.render_page("/public-flow/submission-found", None, context.to_dict())
            rendered = str(result[4])
            self.assertIn("You cannot access this test submission", rendered)
            self.assertNotIn("PRIVATE COMPANY", rendered)
            self.assertNotIn("private-template.xlsx", rendered)
        finally:
            sys.path.remove(str(refactor_dir))
            sys.modules.pop("app", None)

    def test_new_submission_route_ignores_stale_public_flow_session_state(self):
        refactor_dir = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(refactor_dir))
        try:
            sys.modules.pop("app", None)
            module = importlib.import_module("app")
            stale_context = FlowContext(
                state=FlowState.UPLOAD_WORKBOOK,
                submission_id="aaaa-bbbb-cccc-1234",
                submission=Submission(
                    submission_id="aaaa-bbbb-cccc-1234",
                    process_name="Quarterly Data",
                    period="2026 to 2027, Quarter 2",
                    company_name="Anglian Water",
                    template_filename="AFW_QD_template.xlsx",
                ),
                workbook_filename="candidate.xlsx",
                error="Select an Excel workbook (.xlsx) file.",
            )
            with module.app.server.test_request_context("/public-flow/new-submission"):
                session["identity_principal"] = Principal(
                    tenant_id="tenant",
                    object_id="user",
                    email="user@example.com",
                    display_name="Example User",
                    company_name="Example Company",
                    role="user",
                ).to_session()
                result = module.render_page(
                    "/public-flow/new-submission", None, stale_context.to_dict()
                )
            rendered = str(result[4])
            self.assertIn("Enter your submission ID", rendered)
            self.assertNotIn("Upload your workbook", rendered)
            self.assertNotIn("Select an Excel workbook (.xlsx) file.", rendered)
        finally:
            sys.path.remove(str(refactor_dir))
            sys.modules.pop("app", None)

    def test_direct_admin_url_rejects_a_user_but_remains_available_to_an_admin(self):
        refactor_dir = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(refactor_dir))
        try:
            sys.modules.pop("app", None)
            module = importlib.import_module("app")
            with module.app.server.test_request_context("/admin/submissions"):
                session["identity_principal"] = Principal(
                    tenant_id="tenant",
                    object_id="user",
                    email="user@example.com",
                    display_name="Example User",
                    company_name="Example Company",
                    role="user",
                ).to_session()
                user_result = module.render_page("/admin/submissions", None, None)
            self.assertIn("You need an administrator account", str(user_result[4]))
            with module.app.server.test_request_context("/admin/submissions"):
                session["identity_principal"] = Principal(
                    tenant_id="tenant",
                    object_id="admin",
                    email="admin@ofwat.gov.uk",
                    display_name="Example Admin",
                    company_name="Ofwat",
                    role="admin",
                ).to_session()
                admin_result = module.render_page("/admin/submissions", None, None)
            self.assertIn("Manage submissions", str(admin_result[4]))
        finally:
            sys.path.remove(str(refactor_dir))
            sys.modules.pop("app", None)

    def test_sign_in_uses_the_shared_service_footer(self):
        refactor_dir = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(refactor_dir))
        try:
            sys.modules.pop("app", None)
            module = importlib.import_module("app")
            result = module.render_page("/auth", None, None)
            footer = str(result[5])
            self.assertIn("Help using this service", footer)
            self.assertIn("Report a problem with this page", footer)
            self.assertIn("Source code", footer)
            self.assertIn(f"Version: {module.APP_VERSION}", footer)
        finally:
            sys.path.remove(str(refactor_dir))
            sys.modules.pop("app", None)

    def test_service_pages_show_phase_banner(self):
        refactor_dir = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(refactor_dir))
        try:
            sys.modules.pop("app", None)
            module = importlib.import_module("app")
            self.assertTrue(module.get_page_by_path("/services/data-validation")["show_phase"])
            self.assertTrue(module.get_page_by_path("/services/dimension-loader")["show_phase"])
            self.assertTrue(module.get_page_by_path("/services/interim-solution")["show_phase"])
            self.assertIn("govuk-phase-banner", str(module.render_page("/component-preview", None, None)[2]))
        finally:
            sys.path.remove(str(refactor_dir))
            sys.modules.pop("app", None)

    def test_component_preview_is_available_without_creating_a_product_page(self):
        refactor_dir = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(refactor_dir))
        try:
            sys.modules.pop("app", None)
            module = importlib.import_module("app")
            result = module.render_page("/component-preview", None, None)
            self.assertEqual(result[6], {"display": "none"})
            self.assertIn("Reusable components preview", str(result[4]))
            self.assertIsNone(result[5])
            self.assertEqual(module.get_page_by_path("/component-preview")["path"], "/")
        finally:
            sys.path.remove(str(refactor_dir))
            sys.modules.pop("app", None)

    def test_mockup_preview_uses_shared_shell_and_has_static_screen_routes(self):
        refactor_dir = Path(__file__).resolve().parents[1]
        sys.path.insert(0, str(refactor_dir))
        try:
            sys.modules.pop("app", None)
            module = importlib.import_module("app")
            index = module.render_page("/flow-preview", None, None)
            admin = module.render_page("/flow-preview/edit-submission", None, None)
            self.assertIn("Validation Service page preview", str(index[4]))
            self.assertIn("govuk-footer", str(index[5]))
            self.assertEqual(index[6], {})
            self.assertIn("Ofwat administration", str(admin[3]))
            self.assertIn("Manage submissions", str(admin[1]))
            self.assertIn("Edit submission", str(admin[4]))
        finally:
            sys.path.remove(str(refactor_dir))
            sys.modules.pop("app", None)


if __name__ == "__main__":
    unittest.main()
