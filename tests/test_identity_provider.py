from __future__ import annotations

import sys
import types
from unittest import TestCase
from unittest.mock import patch

from services.identity.provider import DEFAULT_LOCAL_CLIENT_ID, LocalBrowserIdentityProvider
from services.identity.settings import IdentitySettings


class _PublicClient:
    def initiate_auth_code_flow(self, **kwargs):
        assert kwargs["scopes"] == ["email"]
        assert kwargs["redirect_uri"] == "http://localhost:8050"
        return {"auth_uri": "https://login.microsoftonline.com/authorize", "state": "state-1"}

    def acquire_token_by_auth_code_flow(self, flow, response):
        assert flow["state"] == "state-1"
        assert response["state"] == "state-1"
        return {
            "id_token_claims": {
                "tid": "tenant-1",
                "oid": "user-1",
                "preferred_username": "user@example.com",
                "name": "Example User",
            },
        }


class LocalBrowserIdentityProviderTests(TestCase):
    def setUp(self):
        self.settings = IdentitySettings(
            environment="local",
            tenant_id="tenant-1",
            client_id="client-1",
            client_secret="",
            redirect_uri="http://localhost:8050",
            local_bypass_enabled=True,
        )
        self.client = _PublicClient()
        self.msal = types.ModuleType("msal")
        self.msal.PublicClientApplication = lambda *_args, **_kwargs: self.client

    def test_begin_sign_in_returns_redirect_for_the_current_browser(self):
        provider = LocalBrowserIdentityProvider(self.settings)

        with patch.dict(sys.modules, {"msal": self.msal}):
            flow = provider.begin_sign_in()

        self.assertEqual(flow["auth_uri"], "https://login.microsoftonline.com/authorize")

    def test_complete_sign_in_uses_identity_token_claims_without_graph_access(self):
        provider = LocalBrowserIdentityProvider(self.settings)

        with patch.dict(sys.modules, {"msal": self.msal}):
            principal = provider.complete_sign_in(
                {"state": "state-1"},
                {"state": "state-1", "code": "authorization-code"},
            )

        self.assertEqual(principal.email, "user@example.com")
        self.assertEqual(principal.display_name, "Example User")
        self.assertEqual(principal.company_name, "")
        self.assertEqual(principal.tenant_id, "tenant-1")

    def test_local_flow_uses_existing_microsoft_client_without_graph_scope(self):
        default_settings = IdentitySettings(
            environment="local",
            tenant_id="",
            client_id="",
            client_secret="",
            redirect_uri="http://localhost:8050",
            local_bypass_enabled=True,
        )
        captured = {}

        def create_client(client_id, *, authority):
            captured.update(client_id=client_id, authority=authority)
            return self.client

        self.msal.PublicClientApplication = create_client
        provider = LocalBrowserIdentityProvider(default_settings)
        with patch.dict(sys.modules, {"msal": self.msal}):
            flow = provider.begin_sign_in()
        self.assertEqual(captured["client_id"], DEFAULT_LOCAL_CLIENT_ID)
        self.assertEqual(captured["authority"], "https://login.microsoftonline.com/organizations")
        self.assertIn("auth_uri", flow)


if __name__ == "__main__":
    import unittest

    unittest.main()
