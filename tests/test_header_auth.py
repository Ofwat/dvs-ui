from __future__ import annotations

import unittest

from refactor.components.header import build_auth_widget, build_header
from refactor.components.service_navigation import build_service_navigation


class HeaderAuthTests(unittest.TestCase):
    def test_signed_out_widget_does_not_show_public_sign_in(self):
        widget = build_auth_widget()
        payload = widget.to_plotly_json()
        self.assertEqual(payload["props"]["className"], "app-auth-widget app-auth-widget--signed-out")
        self.assertIsNone(payload["props"]["children"])

    def test_signed_in_widget_shows_identity_and_sign_out(self):
        widget = build_auth_widget(
            {
                "signed_in": True,
                "display_name": "Example User",
                "username": "user@example.com",
                "initials": "SZ",
                "organisation_name": "Ofwat",
                "status_message": "Signed in.",
                "permission_summary": "Granted: SharePoint, Fabric | Not currently available: OneLake",
            }
        )
        payload = widget.to_plotly_json()
        children = payload["props"]["children"]
        self.assertEqual(len(children), 2)
        self.assertEqual(
            children[0].to_plotly_json()["props"]["children"],
            "Example User from Ofwat",
        )
        sign_out = children[1].to_plotly_json()
        self.assertEqual(sign_out["type"], "A")
        self.assertEqual(sign_out["props"]["children"], "Sign out")

    def test_signed_in_widget_allows_a_separate_preview_action_id(self):
        widget = build_auth_widget(
            {"signed_in": True, "display_name": "Alex Example", "organisation_name": "Example Water"},
            logout_button_id="component-preview-logout-example",
        )
        sign_out = widget.children[1].to_plotly_json()
        self.assertEqual(sign_out["props"]["id"], "component-preview-logout-example")

    def test_header_uses_the_govuk_product_name_treatment(self):
        header = build_header()
        product_link = header.children.children.children
        self.assertEqual(product_link.href, "/")
        self.assertEqual(product_link.children[1].children, "Validation Service")
        self.assertEqual(product_link.children[1].className, "govuk-header__product-name")
        navigation = build_service_navigation([], auth_widget=build_auth_widget({"signed_in": False}))
        self.assertIsNone(navigation.children.children[0].children)
        self.assertIn("govuk-service-navigation__inlining-container", navigation.children.className)
        self.assertEqual(navigation.children.children[1].id, "auth-widget")


if __name__ == "__main__":
    unittest.main()
