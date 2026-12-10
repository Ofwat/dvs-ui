from __future__ import annotations

from unittest import TestCase

from services.identity.application import IdentityService, RedirectSignIn
from services.identity.errors import AuthenticationError
from services.identity.settings import IdentitySettings


class _BrowserSignIn:
    def begin_sign_in(self):
        return {"auth_uri": "https://login.microsoftonline.com/authorize", "state": "state"}

    def complete_sign_in(self, flow, response):
        assert flow == {"state": "state"}
        assert response == {"code": "code"}
        return "principal"


class _WebSignIn:
    def begin_sign_in(self):
        raise AssertionError("Local sign-in must not use the deployed web provider.")

    def complete_sign_in(self, _flow, _response):
        raise AssertionError("Local sign-in must not use the deployed web provider.")


class IdentityServiceTests(TestCase):
    def setUp(self):
        self.settings = IdentitySettings(
            environment="local",
            tenant_id="tenant-1",
            client_id="client-1",
            client_secret="",
            redirect_uri="http://localhost:8050",
            local_bypass_enabled=True,
        )
        self.browser = _BrowserSignIn()
        self.service = IdentityService(
            self.settings,
            web_sign_in=_WebSignIn(),
            local_browser_sign_in=self.browser,
            local_account=lambda: None,
        )

    def test_local_sign_in_starts_redirect_in_current_browser(self):
        self.assertTrue(self.service.sign_in_options().microsoft_enabled)
        result = self.service.begin_sign_in()
        self.assertIsInstance(result, RedirectSignIn)
        self.assertEqual(result.authorization_uri, "https://login.microsoftonline.com/authorize")
        self.assertEqual(result.flow, {"auth_uri": result.authorization_uri, "state": "state"})

    def test_local_callback_uses_local_browser_provider(self):
        principal = self.service.complete_sign_in({"state": "state"}, {"code": "code"})
        self.assertEqual(principal, "principal")

    def test_missing_local_callback_disables_microsoft_sign_in(self):
        settings = IdentitySettings(
            environment="local",
            tenant_id="",
            client_id="",
            client_secret="",
            redirect_uri="",
            local_bypass_enabled=True,
        )
        service = IdentityService(settings, _WebSignIn(), self.browser, lambda: None)
        self.assertFalse(service.sign_in_options().microsoft_enabled)
        with self.assertRaises(AuthenticationError):
            service.begin_sign_in()


if __name__ == "__main__":
    import unittest

    unittest.main()
