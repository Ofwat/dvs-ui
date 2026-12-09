from __future__ import annotations

import unittest

from flask import Flask

from services.identity.application import SignInOptions
from services.identity.models import Principal
from services.identity.views import build_sign_in_page
from services.identity.web import register_identity_routes


class _Identity:
    def sign_in_options(self):
        return SignInOptions(
            microsoft_enabled=True,
            local_account_enabled=True,
            local_development=True,
        )

    def create_local_account(self):
        return Principal(
            tenant_id="local",
            object_id="developer",
            email="developer@localhost",
            display_name="Local Developer",
            company_name="Local",
            role="admin",
            auth_method="local",
        )


class IdentityWebTests(unittest.TestCase):
    def setUp(self):
        self.server = Flask(__name__)
        self.server.secret_key = "test-only-session-secret"
        register_identity_routes(self.server, _Identity())
        self.client = self.server.test_client()

    def test_local_sign_in_link_preserves_basic_validation_next_path(self):
        page = str(
            build_sign_in_page(
                _Identity().sign_in_options(),
                next_path="/basic-validation",
            )
        )
        self.assertIn("/auth/local?next=%2Fbasic-validation", page)

    def test_local_account_redirects_to_requested_safe_path(self):
        response = self.client.get("/auth/local?next=%2Fbasic-validation")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/basic-validation")

    def test_local_account_rejects_external_next_path(self):
        response = self.client.get("/auth/local?next=https%3A%2F%2Fevil.example")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/flow-preview/manage-submissions")


if __name__ == "__main__":
    unittest.main()
