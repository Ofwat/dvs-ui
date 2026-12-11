from __future__ import annotations

import unittest
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from components.button_start import build_start_button
from pages.home import build_home_masthead


class ButtonStartTests(unittest.TestCase):
    def test_button_includes_svg_icon(self):
        button = build_start_button()
        payload = button.to_plotly_json()
        children = payload["props"]["children"]

        self.assertEqual(payload["type"], "Link")
        self.assertEqual(children[0].to_plotly_json()["type"], "Span")
        self.assertEqual(children[1].to_plotly_json()["type"], "Svg")
        self.assertEqual(
            children[1].to_plotly_json()["props"]["className"], "govuk-button__start-icon"
        )

    def test_home_masthead_uses_start_button_component(self):
        masthead = build_home_masthead()
        text = str(masthead)
        self.assertIn("govuk-button__start-icon", text)
        self.assertIn("Start now", text)
        self.assertIn("/public-flow/new-submission", text)

    def test_local_home_masthead_starts_basic_validation(self):
        masthead = build_home_masthead(local_mode=True)
        text = str(masthead)

        self.assertIn("/basic-validation", text)
        self.assertNotIn("/public-flow/new-submission", text)

    def test_home_has_managed_validation_section_with_both_actions(self):
        from pages.home import build_home_content

        content = build_home_content(local_mode=True)
        text = str(content)

        self.assertIn("Managed validation service", text)
        self.assertIn("Start validation", text)
        self.assertIn("/public-flow/new-submission", text)
        self.assertIn("Manage validation", text)
        self.assertIn("/admin/submissions", text)
        self.assertIn("View activity logs", text)
        self.assertIn("/developer/logs", text)
        self.assertIn("govuk-button--secondary", text)
        self.assertNotIn("Open basic validation", text)

    def test_managed_validation_section_is_available_outside_local_mode(self):
        from pages.home import build_home_content

        content = build_home_content()

        self.assertIn("Managed validation service", str(content))
        self.assertIn("Start validation", str(content))
        self.assertIn("Manage validation", str(content))

    def test_developer_section_groups_component_preview_and_flow(self):
        from pages.home import build_home_content

        content = build_home_content()
        markup = str(content)

        self.assertIn("Developer", markup)
        self.assertIn("Component preview", markup)
        self.assertIn("Flow", markup)

    def test_home_hides_logs_by_default_outside_local_mode(self):
        from pages.home import build_home_content

        markup = str(build_home_content())

        self.assertNotIn("Activity logs", markup)
        self.assertNotIn("/developer/logs", markup)


if __name__ == "__main__":
    unittest.main()
