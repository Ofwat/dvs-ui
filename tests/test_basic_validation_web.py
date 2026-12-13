from __future__ import annotations

import unittest

from dash.exceptions import PreventUpdate
from flask import Flask, session

from services.identity.models import Principal
from web.basic_validation import _result_view_for_fragment, require_local_authenticated_user


class BasicValidationWebBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.flask = Flask(__name__)
        self.flask.secret_key = "test-only-session-secret"

    def test_local_validation_callback_requires_an_authenticated_principal(self):
        callback = require_local_authenticated_user(lambda: "called")

        with self.flask.test_request_context("/"):
            self.flask.config["APP_ENV"] = "local"
            with self.assertRaises(PreventUpdate):
                callback()

            session["identity_principal"] = Principal(
                tenant_id="tenant",
                object_id="user",
                email="user@example.com",
                display_name="Example User",
                company_name="Example Company",
                role="user",
                auth_method="entra",
            ).to_session()
            self.assertEqual(callback(), "called")

    def test_local_validation_callback_is_disabled_outside_local_mode(self):
        callback = require_local_authenticated_user(lambda: "called")

        with self.flask.test_request_context("/"):
            self.flask.config["APP_ENV"] = "production"
            session["identity_principal"] = Principal(
                tenant_id="tenant",
                object_id="user",
                email="user@example.com",
                display_name="Example User",
                company_name="Example Company",
                role="user",
                auth_method="entra",
            ).to_session()
            with self.assertRaises(PreventUpdate):
                callback()

    def test_tampered_result_store_renders_recovery_message_instead_of_callback_error(self):
        malformed_results = (
            [],
            {"status": "unknown"},
            {"status": "passed", "candidate_filename": "final.xlsx", "outcomes": [None], "events": []},
            {"status": "failed", "candidate_filename": "final.xlsx", "outcomes": [], "events": [None]},
        )

        for result in malformed_results:
            with self.subTest(result=result):
                page = _result_view_for_fragment(result, "#basic-validation-detail-formula_error")
                self.assertIn("Results are no longer available", str(page))


if __name__ == "__main__":
    unittest.main()
