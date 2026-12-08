from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from pages.mockup_flow_preview import (
    FLOW_PREVIEW_PATH,
    SCREEN_GROUPS,
    SCREEN_LOOKUP,
    build_mockup_preview_index,
    get_mockup_screen,
)


def _walk_components(node):
    if hasattr(node, "to_plotly_json"):
        yield node
        children = getattr(node, "children", None)
        if isinstance(children, (list, tuple)):
            for child in children:
                yield from _walk_components(child)
        elif children is not None:
            yield from _walk_components(children)
    elif isinstance(node, (list, tuple)):
        for child in node:
            yield from _walk_components(child)


class MockupFlowPreviewTests(unittest.TestCase):
    def test_preview_index_links_to_every_static_screen(self):
        index = build_mockup_preview_index()
        links = [
            component
            for component in _walk_components(index)
            if getattr(component, "href", "").startswith(f"{FLOW_PREVIEW_PATH}/")
        ]
        expected_paths = {f"{FLOW_PREVIEW_PATH}/{slug}" for slug in SCREEN_LOOKUP}
        self.assertEqual({link.href for link in links}, expected_paths)
        self.assertIn("static screen", str(index.children))

    def test_mockup_pages_are_static_compositions_without_inline_styles(self):
        for slug, screen in SCREEN_LOOKUP.items():
            with self.subTest(screen=slug):
                component = get_mockup_screen(slug)
                self.assertIsNotNone(component)
                for child in _walk_components(component):
                    self.assertIsNone(getattr(child, "style", None), f"{slug} contains inline style")

    def test_screen_slugs_and_titles_are_unique_across_user_and_admin_flows(self):
        slugs = [slug for _, screens in SCREEN_GROUPS for slug, _, _, _ in screens]
        titles = [title for _, screens in SCREEN_GROUPS for _, title, _, _ in screens]
        self.assertEqual(len(slugs), len(set(slugs)))
        self.assertGreaterEqual(len(slugs), 25)
        self.assertIn("Manage submission and validation rules", titles)
        self.assertIn("Validation passed", titles)
        self.assertIn("Validation needs changes", titles)

    def test_submission_found_screen_uses_summary_and_template_download(self):
        screen = get_mockup_screen("submission-found")
        text = str(screen.children)
        self.assertIn("Submission ID", text)
        self.assertIn("Quarterly Data", text)
        self.assertIn("Download AFW_QD.xlsx", text)

    def test_manage_submission_keeps_status_rules_and_company_actions_together(self):
        screen = get_mockup_screen("edit-submission")
        text = str(screen.children)
        for expected in (
            "Open allows submissions; Closed stops them.",
            "Rules YAML file",
            "qd.yaml",
            "Formula Difference",
            "Last login",
            "Modified",
            "Edit",
        ):
            self.assertIn(expected, text)
        self.assertNotIn("Remove this company", text)

    def test_manage_list_uses_text_labelled_status_tags(self):
        screen = get_mockup_screen("manage-submissions")
        table = screen.children[1].children
        rows = table.children[2].children
        self.assertEqual(rows[0].children[4].children.className, "govuk-tag govuk-tag--green")
        self.assertEqual(rows[0].children[4].children.children, "Open")
        self.assertEqual(rows[1].children[4].children.className, "govuk-tag govuk-tag--grey")
        self.assertEqual(rows[1].children[4].children.children, "Closed")

    def test_success_and_failure_screens_have_page_headings_and_state_banners(self):
        success = get_mockup_screen("validation-success")
        failure = get_mockup_screen("validation-failure")
        self.assertEqual(success.children[0].children[0].children, "Validation complete")
        self.assertIn("govuk-notification-banner--success", success.children[1].className)
        self.assertEqual(failure.children[0].children[0].children, "Your workbook needs changes")
        self.assertEqual(failure.children[1].className, "govuk-notification-banner")

    def test_submission_created_confirmation_keeps_id_inside_success_banner(self):
        screen = get_mockup_screen("submission-created")
        self.assertEqual(screen.children[0].children[0].children, "Submission created")
        self.assertIn("govuk-notification-banner--success", screen.children[1].className)
        self.assertIn("aaaa-bbbb-ccc-2135", str(screen.children[1]))

    def test_company_removal_and_creation_pages_use_the_shared_upload_pattern(self):
        edit_company = str(get_mockup_screen("edit-company").children)
        add_company = str(get_mockup_screen("add-company").children)
        self.assertIn("Excel template (.xlsx)", edit_company)
        self.assertIn("AFW_QD.xlsx", edit_company)
        self.assertIn("Company name", add_company)
        self.assertIn("Email address or domain", add_company)
        self.assertIn("Excel template (.xlsx)", add_company)


if __name__ == "__main__":
    unittest.main()
