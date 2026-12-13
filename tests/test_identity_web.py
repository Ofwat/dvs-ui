from __future__ import annotations

import unittest

from flask import Flask

from services.identity.application import SignInOptions
from services.identity.errors import AuthenticationError
from services.identity.models import Principal
from services.identity.views import build_sign_in_page
from services.identity.web import register_identity_routes, safe_local_path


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

    def begin_sign_in(self):
        from services.identity.application import RedirectSignIn

        return RedirectSignIn(
            "https://login.microsoftonline.com/authorize",
            {"state": "test-state"},
        )

    def complete_sign_in(self, flow, response):
        if flow != {"state": "test-state"} or response.get("state") != "test-state":
            raise AssertionError("Unexpected sign-in state.")
        return Principal(
            tenant_id="tenant",
            object_id="user",
            email="person@example.com",
            display_name="Example User",
            company_name="",
            role="user",
        )


class IdentityWebTests(unittest.TestCase):
    def setUp(self):
        self.server = Flask(__name__)
        self.server.secret_key = "test-only-session-secret"
        self.server.config.update(APP_ENV="local", LOCAL_AUTH_REDIRECT_URI="http://localhost:8050")
        register_identity_routes(self.server, _Identity())
        self.client = self.server.test_client()

    def test_local_sign_in_link_preserves_basic_validation_next_path(self):
        component = build_sign_in_page(
            _Identity().sign_in_options(),
            next_path="/basic-validation",
        )
        page = str(component)

        self.assertEqual(component.className, "govuk-grid-row")
        self.assertEqual(component.children.className, "govuk-grid-column-full")
        self.assertIn("/auth/local?next=%2Fbasic-validation", page)

    def test_sign_in_failures_use_shared_notification_banner(self):
        cases = {
            "unavailable": "Microsoft sign-in is not configured",
            "signin": "There is a problem signing in",
            "expired": "There is a problem signing in",
        }

        for error, title in cases.items():
            with self.subTest(error=error):
                page = str(
                    build_sign_in_page(
                        _Identity().sign_in_options(),
                        error=error,
                    )
                )

                self.assertIn("govuk-notification-banner", page)
                self.assertIn(title, page)
                self.assertNotIn("govuk-error-summary", page)

    def test_local_account_redirects_to_requested_safe_path(self):
        response = self.client.get("/auth/local?next=%2Fbasic-validation")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/basic-validation")

    def test_local_account_rejects_external_next_path(self):
        response = self.client.get("/auth/local?next=https%3A%2F%2Fevil.example")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/flow-preview/manage-submissions")

    def test_local_account_rejects_malformed_next_path(self):
        response = self.client.get("/auth/local?next=http%3A%2F%2F%5B")
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/flow-preview/manage-submissions")
        self.assertEqual(safe_local_path("http://[", "/fallback"), "/fallback")
        self.assertEqual(safe_local_path([], "/fallback"), "/fallback")

    def test_malformed_session_identity_does_not_break_sign_out(self):
        principal = _Identity().create_local_account().to_session()
        principal["auth_method"] = []
        with self.client.session_transaction() as state:
            state["identity_principal"] = principal

        response = self.client.get("/auth/logout")

        self.assertEqual(response.status_code, 302)
        self.assertEqual(response.headers["Location"], "/")

    def test_sign_in_failure_keeps_the_requested_page_for_retry(self):
        class FailingIdentity(_Identity):
            def begin_sign_in(self):
                raise AuthenticationError("not configured")

        server = Flask(__name__)
        server.secret_key = "test-only-session-secret"
        server.config.update(APP_ENV="local", LOCAL_AUTH_REDIRECT_URI="http://localhost:8050")
        register_identity_routes(server, FailingIdentity())

        response = server.test_client().get(
            "/auth/login?next=%2Fbasic-validation",
            base_url="http://localhost:8050",
        )

        self.assertEqual(
            response.headers["Location"],
            "/auth?error=signin&next=%2Fbasic-validation",
        )

    def test_failed_callback_keeps_the_requested_page_for_retry(self):
        start = self.client.get(
            "/auth/login?next=%2Fpublic-flow%2Fsubmission-id",
            base_url="http://localhost:8050",
        )
        self.assertEqual(start.status_code, 302)

        callback = self.client.get(
            "/?code=authorization-code&state=wrong-state",
            base_url="http://localhost:8050",
        )

        self.assertEqual(
            callback.headers["Location"],
            "/auth?error=signin&next=%2Fpublic-flow%2Fsubmission-id",
        )

    def test_expired_callback_keeps_the_requested_page_for_retry(self):
        start = self.client.get(
            "/auth/login?next=%2Fadmin%2Fsubmissions%3Fpage%3D2",
            base_url="http://localhost:8050",
        )
        self.assertEqual(start.status_code, 302)
        with self.client.session_transaction() as state:
            state.pop("entra_auth_flow", None)

        callback = self.client.get(
            "/?code=authorization-code&state=test-state",
            base_url="http://localhost:8050",
        )

        self.assertEqual(
            callback.headers["Location"],
            "/auth?error=expired&next=%2Fadmin%2Fsubmissions%3Fpage%3D2",
        )

    def test_local_sign_in_canonicalizes_to_registered_loopback_host(self):
        response = self.client.get(
            "/auth/login?next=%2Fbasic-validation",
            base_url="http://127.0.0.1:8050",
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(
            response.headers["Location"],
            "http://localhost:8050/auth/login?next=%2Fbasic-validation",
        )

    def test_loopback_root_callback_completes_sign_in_in_same_browser_session(self):
        start = self.client.get(
            "/auth/login?next=%2Fbasic-validation",
            base_url="http://localhost:8050",
        )
        self.assertEqual(start.status_code, 302)
        self.assertEqual(start.headers["Location"], "https://login.microsoftonline.com/authorize")

        callback = self.client.get(
            "/?code=authorization-code&state=test-state",
            base_url="http://localhost:8050",
        )
        self.assertEqual(callback.status_code, 302)
        self.assertEqual(callback.headers["Location"], "/basic-validation")


if __name__ == "__main__":
    unittest.main()
