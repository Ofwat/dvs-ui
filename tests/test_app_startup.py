from __future__ import annotations

import importlib
import sys
import unittest
from pathlib import Path

from flask import session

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
            self.assertIn("Upload your workbooks", str(result[4]))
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
