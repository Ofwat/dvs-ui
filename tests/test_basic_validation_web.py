from __future__ import annotations

import unittest

from dash.exceptions import PreventUpdate
from flask import Flask, session

from services.identity.models import Principal
from web.basic_validation import require_local_authenticated_user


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


if __name__ == "__main__":
    unittest.main()
