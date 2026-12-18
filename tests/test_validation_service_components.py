from __future__ import annotations

import sys
import unittest
from pathlib import Path

from dash import dcc, html

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from components.validation_service import (
    build_action_group,
    build_back_link,
    build_checkbox_group,
    build_error_summary,
    build_file_upload,
    build_link_button,
    build_destructive_link,
    build_notification_banner,
    build_pagination,
    build_paginated_data_table,
    build_page_heading,
    build_page_section,
    build_primary_button,
    build_secondary_button,
    build_data_table,
    build_download_button,
    build_progress_indicator,
    build_progress_region,
    render_paginated_table_page,
    build_select,
    build_service_footer,
    build_text_input,
    build_textarea,
    build_validation_results,
    build_validation_check_status_table,
    has_positive_click_count,
    build_warning_button,
    build_warning_text,
    build_validation_progress_content,
    validation_progress_detail,
    validation_progress_timing,
)
from components.component_preview import (
    build_component_preview,
    format_component_preview_state,
)


class ValidationServiceComponentTests(unittest.TestCase):
    def test_dynamic_pattern_callbacks_ignore_inserted_zero_click_values(self):
        self.assertFalse(has_positive_click_count([0, 0, 0]))
        self.assertFalse(has_positive_click_count([None, 0]))
        self.assertTrue(has_positive_click_count([0, 1, 0]))
        self.assertTrue(has_positive_click_count([1]))

    def test_pagination_uses_govuk_semantics_and_marks_current_page(self):
        pagination = build_pagination(
            [
                {"number": 1, "href": "?page=1"},
                {"ellipsis": True},
                {"number": 4, "href": "?page=4"},
                {"number": 5, "href": "?page=5", "current": True},
                {"number": 6, "href": "?page=6"},
            ],
            previous={"href": "?page=4"},
            next={"href": "?page=6"},
        )

        self.assertEqual(pagination.to_plotly_json()["type"], "Nav")
        self.assertEqual(pagination.className, "govuk-pagination")
        self.assertEqual(pagination.to_plotly_json()["props"]["aria-label"], "Pagination")
        previous, page_list, next_link = pagination.children
        self.assertEqual(previous.children.rel, "prev")
        self.assertEqual(next_link.children.rel, "next")
        self.assertEqual(
            page_list.children[3].children.to_plotly_json()["props"]["aria-current"],
            "page",
        )
        self.assertEqual(
            page_list.children[1].className,
            "govuk-pagination__item govuk-pagination__item--ellipsis",
        )
        self.assertIn("app-preserve-scroll-link", str(pagination))

    def test_pagination_hides_previous_and_next_when_not_provided(self):
        pagination = build_pagination(
            [
                {"number": 1, "href": "?page=1", "current": True},
                {"number": 2, "href": "?page=2"},
            ]
        )

        self.assertEqual(len(pagination.children), 1)
        self.assertEqual(pagination.children[0].className, "govuk-pagination__list")

    def test_pagination_is_not_rendered_for_a_single_page(self):
        pagination = build_pagination(
            [{"number": 1, "href": "?page=1", "current": True}]
        )

        self.assertIsNone(pagination)

    def test_back_link_uses_dash_navigation_for_internal_pages(self):
        back_link = build_back_link("Back to validation results", href="/public-flow/needs-changes")

        self.assertEqual(back_link.to_plotly_json()["type"], "Link")
        self.assertEqual(back_link.href, "/public-flow/needs-changes")
        self.assertEqual(back_link.className, "govuk-back-link")

    def test_result_back_link_can_preserve_scroll_through_shared_behavior(self):
        back_link = build_back_link(
            "Back to validation results",
            href="/public-flow/success",
            preserve_scroll=True,
        )

        self.assertEqual(back_link.className, "govuk-back-link app-preserve-scroll-link")

    def test_secondary_button_uses_the_official_design_system_variant(self):
        button = build_secondary_button("Download results", element_id="download-results")

        self.assertEqual(button.className, "govuk-button govuk-button--secondary")
        self.assertEqual(button.id, "download-results")

    def test_navigation_link_can_use_shared_button_variants(self):
        secondary = build_link_button(
            "Test submission", "/admin/submissions/example/test", element_id="test-submission"
        )
        warning = build_link_button(
            "Remove this submission", "/admin/submissions/example/remove", variant="warning"
        )

        self.assertEqual(secondary.className, "govuk-button govuk-button--secondary")
        self.assertEqual(secondary.href, "/admin/submissions/example/test")
        self.assertEqual(secondary.id, "test-submission")
        self.assertEqual(warning.className, "govuk-button govuk-button--warning")
        self.assertEqual(warning.href, "/admin/submissions/example/remove")

        with self.assertRaises(ValueError):
            build_link_button("Invalid", "/", variant="custom")

    def test_download_button_uses_the_official_button_treatment_and_download_semantics(self):
        button = build_download_button(
            "Download template", "/template.xlsx", filename="template.xlsx"
        )

        self.assertEqual(button.to_plotly_json()["type"], "A")
        self.assertEqual(button.className, "govuk-button")
        self.assertEqual(button.href, "/template.xlsx")
        self.assertEqual(button.download, "template.xlsx")
        self.assertEqual(button.role, "button")

    def test_secondary_download_button_uses_the_official_secondary_treatment(self):
        button = build_download_button(
            "Download template", "/template.xlsx", filename="template.xlsx", secondary=True
        )

        self.assertEqual(button.className, "govuk-button govuk-button--secondary")

    def test_stacked_action_group_uses_the_official_button_group(self):
        group = build_action_group([build_secondary_button("Download template"), build_primary_button("Continue")], stacked=True)

        self.assertEqual(group.className, "govuk-button-group")
        self.assertEqual([item.children for item in group.children], ["Download template", "Continue"])

    def test_validation_results_own_shared_result_markup(self):
        component = build_validation_results(
            "Validation complete",
            "No issues were found in the selected checks.",
            "final.xlsx",
            [["Formula difference", "Passed", "0"]],
            download_button_id="download-results",
            section_id="validation-results",
            heading_id="validation-results-heading",
        )

        def find_by_id(node, element_id):
            if getattr(node, "id", None) == element_id:
                return node
            children = getattr(node, "children", None)
            if isinstance(children, (list, tuple)):
                for child in children:
                    found = find_by_id(child, element_id)
                    if found is not None:
                        return found
            elif children is not None:
                return find_by_id(children, element_id)
            return None

        self.assertEqual(component.id, "validation-results")
        self.assertEqual(getattr(component, "aria-labelledby"), "validation-results-heading")
        self.assertIsNotNone(find_by_id(component, "validation-results-heading"))
        self.assertIsNotNone(find_by_id(component, "download-results"))
        self.assertIn("Check status", str(component.children))
        self.assertNotIn("Items checked", str(component.children))
        self.assertNotIn("Cells checked", str(component.children))
        self.assertNotIn("Invalid formula", str(component.children))

    def test_check_status_table_has_one_row_per_check_and_links_only_checks_with_details(self):
        outcomes = [
            {"rule_code": "formula_difference", "label": "Formula difference", "status": "issues", "issue_count": 2, "processed_count": 10},
            {"rule_code": "sheet_structure", "label": "Structure difference", "status": "passed", "issue_count": 0, "processed_count": 4},
            {"rule_code": "formula_error", "label": "Formula error", "status": "passed", "issue_count": 0, "processed_count": 8},
            {"rule_code": "unexpected_formula", "label": "Unexpected formula", "status": "not_run", "issue_count": 0, "processed_count": 0},
        ]
        events = [
            {"rule_code": "formula_difference", "type": "error"},
            {"rule_code": "unexpected_formula", "type": "not_run"},
        ]
        table = build_validation_check_status_table(
            outcomes,
            events,
            link_for_rule=lambda rule_code, label: html.A(label, href=f"/{rule_code}"),
        )
        rows = table.children.children[2].children

        self.assertEqual(len(rows), 4)
        self.assertTrue(all(len(row.children) == 3 for row in rows))
        self.assertEqual(rows[0].children[0].children.children, "Formula difference")
        self.assertEqual(rows[1].children[0].children, "Structure difference")
        self.assertEqual(rows[2].children[0].children, "Formula error")
        self.assertEqual(rows[3].children[0].children.children, "Unexpected formula")
        self.assertEqual(rows[0].children[1].children, "Issues found")
        self.assertEqual(rows[3].children[1].children, "Not run")

    def test_paginated_table_shows_only_the_requested_page_of_rows(self):
        rows = [[f"Data", f"A{index}", "Formula changed."] for index in range(1, 26)]
        component = build_paginated_data_table(
            ["Sheet", "Cell", "Explanation"],
            rows,
            caption="Formula difference findings",
            component_id="formula-findings",
            page_size=20,
        )
        state = component.children[0].data

        self.assertEqual(len(component.children[1].children.children.children[2].children), 20)
        self.assertEqual(component.children[2].children.className, "govuk-pagination")
        _, _, first_page_navigation = render_paginated_table_page(state, 1, "formula-findings")
        self.assertEqual(first_page_navigation.children[0].children[1].children.href, "#formula-findings")

        page_two_state, page_two_table, page_two_navigation = render_paginated_table_page(
            state, 2, "formula-findings"
        )
        self.assertEqual(page_two_state["page"], 2)
        self.assertEqual(len(page_two_table.children.children[2].children), 5)
        self.assertIsNotNone(page_two_navigation)

    def test_paginated_table_defaults_to_ten_rows_per_page(self):
        rows = [["Data", f"A{index}"] for index in range(1, 26)]

        component = build_paginated_data_table(
            ["Sheet", "Cell"], rows, caption="Findings", component_id="findings"
        )
        state = component.children[0].data

        self.assertEqual(state["page_size"], 10)
        self.assertEqual(len(component.children[1].children.children.children[2].children), 10)
        final_state, final_table, _ = render_paginated_table_page(state, 3, "findings")
        self.assertEqual(final_state["page"], 3)
        self.assertEqual(len(final_table.children.children[2].children), 5)

    def test_paginated_table_clamps_page_numbers_to_available_rows(self):
        state = {
            "headers": ["Sheet", "Cell"],
            "rows": [["Data", f"A{index}"] for index in range(1, 26)],
            "caption": "Findings",
            "page_size": 20,
            "page": 1,
            "first_column_is_row_header": False,
        }

        last_page, table, navigation = render_paginated_table_page(state, 99, "findings")

        self.assertEqual(last_page["page"], 2)
        self.assertEqual(len(table.children.children[2].children), 5)
        self.assertIsNotNone(navigation)

    def test_paginated_table_rejects_malformed_browser_state_without_building_markup(self):
        valid = {
            "headers": ["Sheet", "Cell"],
            "rows": [["Data", "A1"]],
            "caption": "Findings",
            "page_size": 20,
            "page": 1,
            "first_column_is_row_header": False,
        }
        invalid_states = [
            None,
            [],
            {**valid, "headers": "Sheet"},
            {**valid, "rows": "not rows"},
            {**valid, "rows": [["wrong number of cells"]]},
            {**valid, "page_size": True},
            {**valid, "page_size": 101},
            {**valid, "caption": []},
            {**valid, "first_column_is_row_header": "false"},
        ]

        for state in invalid_states:
            with self.subTest(state_type=type(state).__name__):
                with self.assertRaises(ValueError):
                    render_paginated_table_page(state, 1, "findings")

    def test_paginated_table_builder_rejects_invalid_page_sizes_and_input_shapes(self):
        for page_size in (True, 1.5, 0, 101):
            with self.subTest(page_size=page_size):
                with self.assertRaises(ValueError):
                    build_paginated_data_table(
                        ["Sheet"], [["Data"]], caption="Findings",
                        component_id="findings", page_size=page_size,
                    )

        with self.assertRaises(ValueError):
            build_paginated_data_table(
                "Sheet", [["Data"]], caption="Findings", component_id="findings"
            )

    def test_paginated_table_rejects_invalid_rows_only_when_they_are_requested(self):
        state = {
            "headers": ["Sheet", "Cell"],
            "rows": [["Data", "A1"], ["malformed row"]],
            "caption": "Findings",
            "page_size": 1,
            "page": 1,
            "first_column_is_row_header": False,
        }

        with self.assertRaises(ValueError):
            render_paginated_table_page(state, 2, "findings")

    def test_paginated_table_drops_unrecognised_client_state_fields(self):
        state = {
            "headers": ["Sheet", "Cell"],
            "rows": [["Data", "A1"]],
            "caption": "Findings",
            "page_size": 20,
            "page": 1,
            "first_column_is_row_header": False,
            "untrusted_extra": "preserve me?",
        }

        updated, _, _ = render_paginated_table_page(state, 1, "findings")

        self.assertNotIn("untrusted_extra", updated)

    def test_page_heading_supports_intro_and_step_guidance(self):
        component = build_page_heading(
            "Add a submission",
            intro="Step 1 of 4",
            hint="Create a submission before adding companies.",
        )
        self.assertEqual(component.children[0].children, "Step 1 of 4")
        self.assertEqual(component.children[1].children, "Add a submission")
        self.assertIn("Create a submission", str(component.children[2].children))

    def test_page_section_and_action_group_provide_shared_layout(self):
        section = build_page_section("Company details", [])
        actions = build_action_group([])
        self.assertEqual(section.className, "govuk-!-margin-bottom-8")
        self.assertEqual(section.children[0].children, "Company details")
        self.assertEqual(actions.className, "app-action-group")

    def test_preview_keeps_download_and_continue_in_shared_action_group(self):
        preview = build_component_preview()
        file_actions = next(
            child for child in preview.children
            if getattr(child, "id", None) == "component-preview-file-actions"
        )
        actions = file_actions.children[3]
        self.assertEqual(actions.className, "app-action-group")
        self.assertEqual(actions.children[0].children, "Download AFW_APR.xlsx")
        self.assertEqual(actions.children[1].children, "Continue")

    def test_preview_demonstrates_centrally_spaced_separate_action_groups(self):
        preview = build_component_preview()
        section = next(
            child for child in preview.children
            if getattr(child, "id", None) == "component-preview-action-spacing"
        )
        groups = [
            child for child in section.children
            if getattr(child, "className", None) == "app-action-group"
        ]
        self.assertEqual(len(groups), 2)
        self.assertEqual(groups[0].id, "component-preview-action-group-one")
        self.assertEqual(groups[1].id, "component-preview-action-group-two")
        self.assertEqual(groups[0].children[0].children, "Continue")
        self.assertEqual(groups[1].children[0].children, "Download AFW_APR.xlsx")
        self.assertTrue(
            any(
                "Example page content" in str(child.children)
                for child in section.children
                if hasattr(child, "children")
            )
        )

    def test_text_input_has_label_hint_and_associated_error(self):
        component = build_text_input(
            "submission-id",
            "Submission ID",
            hint="Enter the ID from your invitation.",
            error="Enter a valid submission ID.",
        )
        label, hint, error, visible_input = component.children
        self.assertEqual(label.htmlFor, "submission-id")
        self.assertEqual(visible_input.id, "submission-id")
        self.assertNotIn("className", visible_input.to_plotly_json()["props"])
        self.assertEqual(visible_input.type, "text")
        self.assertEqual(visible_input.required, False)
        self.assertEqual(error.id, "submission-id-error")
        self.assertEqual(
            component.to_plotly_json()["props"]["data-control-class"],
            "govuk-input govuk-!-width-two-thirds govuk-input--error",
        )
        self.assertEqual(component.to_plotly_json()["props"]["data-hint-id"], "submission-id-hint")
        self.assertEqual(component.to_plotly_json()["props"]["data-error-id"], "submission-id-error")

    def test_textarea_uses_labelled_govuk_control(self):
        component = build_textarea("problem-detail", "What went wrong?")
        self.assertEqual(component.children[0].htmlFor, "problem-detail")
        self.assertEqual(component.children[-1].id, "problem-detail")
        self.assertIn("govuk-textarea", component.children[-1].className)

    def test_checkbox_group_preserves_multiple_selection_and_hint(self):
        component = build_checkbox_group(
            "Checks to run",
            "checks",
            [{"label": "Formula errors", "value": "formula-errors"}],
            hint="Select all that apply.",
        )
        fieldset = component.children[0]
        choices = fieldset.children[-1]
        markup = choices.children.children
        state = component.children[1]
        self.assertEqual(fieldset.children[0].children, "Checks to run")
        self.assertEqual(choices.className, "govuk-checkboxes")
        self.assertIn('class="govuk-checkboxes__item"', markup)
        self.assertIn('id="checks-option-0"', markup)
        self.assertIn('class="govuk-checkboxes__input"', markup)
        self.assertIn('class="govuk-label govuk-checkboxes__label"', markup)
        self.assertNotIn(" checked", markup)
        self.assertEqual(choices.to_plotly_json()["props"]["data-govuk-choice-selected-values"], "[]")
        self.assertEqual(
            choices.to_plotly_json()["props"]["data-module"],
            "govuk-checkboxes",
        )
        self.assertIsInstance(state, dcc.Store)
        self.assertEqual(state.data, [])
        self.assertFalse(hasattr(state, "style"))
        self.assertEqual(fieldset.to_plotly_json()["props"]["aria-describedby"], "checks-hint")

    def test_checkbox_group_stores_initial_selection_without_react_controlled_inputs(self):
        component = build_checkbox_group(
            "Checks to run",
            "checks",
            [
                {"label": "Formula difference", "value": "formula_difference"},
                {"label": "Formula errors", "value": "formula_error"},
            ],
            value=["formula_error"],
        )
        choices = component.children[0].children[-1]
        markup = choices.children.children
        self.assertNotIn(" checked", markup)
        self.assertEqual(
            choices.to_plotly_json()["props"]["data-govuk-choice-selected-values"],
            '["formula_error"]',
        )

    def test_file_upload_exposes_file_types_and_upload_feedback_target(self):
        component = build_file_upload(
            "Workbook template",
            {"type": "template-upload", "index": 1},
            accept=".xlsx",
            hint="Upload the workbook template for this company.",
        )
        upload_group = component.children[-2]
        upload = upload_group.children
        self.assertEqual(upload.accept, ".xlsx")
        self.assertIn("Accepted file extension: .xlsx.", component.children[1].children)
        self.assertFalse(upload.multiple)
        self.assertEqual(upload.id, {"type": "template-upload", "index": 1})
        self.assertEqual(upload_group.to_plotly_json()["props"]["data-module"], "govuk-file-upload")
        self.assertEqual(component.children[0].htmlFor, "template-upload-label-1-input")
        self.assertEqual(upload_group.to_plotly_json()["props"]["data-file-input-id"], "template-upload-label-1-input")
        self.assertEqual(upload_group.to_plotly_json()["props"]["data-reset-count"], 0)
        self.assertEqual(component.children[-1].id, "template-upload-label-1-upload-error")

    def test_file_upload_can_show_an_existing_configured_filename(self):
        component = build_file_upload(
            "Excel template (.xlsx)",
            "company-template",
            current_filename="AFW_QD.xlsx",
        )
        self.assertEqual(component.children[2].children, "Current file: AFW_QD.xlsx")

    def test_file_upload_shows_each_accepted_extension(self):
        component = build_file_upload(
            "Rules file",
            "rules-upload",
            accept=".yaml,.yml",
        )
        self.assertEqual(component.children[1].children, "Accepted file extensions: .yaml, .yml.")

    def test_select_has_empty_prompt_and_selected_value(self):
        component = build_select(
            "submission-status",
            "Status",
            [{"label": "Open", "value": "open"}, {"label": "Closed", "value": "closed"}],
            value="open",
            placeholder="Choose a status",
            store_id="submission-status-store",
        )
        select = component.children[-1]
        self.assertEqual(select.className, "govuk-select")
        self.assertEqual(select.to_plotly_json()["props"]["data-govuk-select-state-id"], "submission-status-store")
        self.assertEqual(component.children[-2].id, "submission-status-store")
        self.assertEqual(component.children[-2].data, "open")
        self.assertEqual(select.children[0].value, "")
        self.assertTrue(select.children[1].selected)
        self.assertFalse(select.children[2].selected)
        self.assertEqual(select.children[0].children, "Choose a status")

    def test_error_summary_links_to_problem_control(self):
        component = build_error_summary(
            "There is a problem",
            [{"message": "Enter a valid submission ID.", "field_id": "submission-id"}],
        )
        self.assertEqual(component.to_plotly_json()["props"]["data-module"], "govuk-error-summary")
        self.assertEqual(component.to_plotly_json()["props"]["data-disable-auto-focus"], "true")
        self.assertEqual(component.children[0].role, "alert")
        self.assertIn("#submission-id", str(component.to_plotly_json()))

    def test_error_summary_can_be_kept_hidden_until_client_validation_finds_an_error(self):
        component = build_error_summary("There is a problem", [], hidden=True)

        self.assertTrue(component.hidden)
        self.assertEqual(component.className, "govuk-error-summary")

    def test_notification_banner_supports_success_and_failure_states(self):
        success = build_notification_banner("Validation complete", "All checks passed.", kind="success")
        failure = build_notification_banner("Your workbook needs changes", "123 issues found.", kind="failure")
        self.assertIn("govuk-notification-banner--success", success.className)
        self.assertEqual(failure.className, "govuk-notification-banner")
        for banner in (success, failure):
            props = banner.to_plotly_json()["props"]
            self.assertEqual(props["role"], "alert")
            self.assertEqual(props["data-disable-auto-focus"], "true")

    def test_progress_uses_a_clamped_native_progress_value(self):
        component = build_progress_indicator("Checking workbook", value=120, maximum=100)
        progress = component.children[1]
        self.assertEqual(progress.value, "100")
        self.assertEqual(progress.max, 100)

    def test_progress_without_a_value_uses_the_native_indeterminate_animation(self):
        component = build_progress_indicator("Checking workbook", value=None)
        progress = component.children[1]
        self.assertNotIn("value", progress.to_plotly_json()["props"])

    def test_progress_region_owns_shared_markup_and_interval(self):
        component = build_progress_region(
            "Checking workbook",
            value=None,
            element_id="shared-progress",
            hidden=True,
        )
        self.assertEqual(component.id, "shared-progress-region")
        self.assertTrue(component.hidden)
        self.assertEqual(component.to_plotly_json()["props"]["aria-live"], "polite")
        self.assertEqual(component.children[0].className, "govuk-form-group")
        self.assertNotIn("value", component.children[0].children[1].to_plotly_json()["props"])
        interval = component.children[1]
        self.assertEqual(interval.id, "shared-progress-tick")
        self.assertEqual(interval.interval, 300)
        self.assertTrue(interval.disabled)

    def test_validation_progress_has_shared_stage_explanation_and_rough_timing(self):
        content = build_validation_progress_content(
            "checking_workbooks",
            elapsed_seconds=12,
            estimated_seconds=45,
            element_id="shared-progress",
        )
        self.assertEqual(content[0].children, "Checking your workbooks")
        self.assertEqual(content[0]._type, "H1")
        self.assertIn("valid workbooks and can be compared", content[1].children)
        self.assertIn("several minutes for large files", content[1].children)
        self.assertIn("checks will start when this is done", content[1].children)
        self.assertIn("Time elapsed: 12 seconds", content[2].children)
        self.assertIn("Estimated time: about 45 seconds", content[2].children)
        self.assertEqual(content[2].id, "shared-progress-elapsed")

        checking_detail = validation_progress_detail("running_checks")
        self.assertIn("worksheet structure and formulas", checking_detail)
        self.assertIn("Excel errors and unexpected formulas", checking_detail)
        self.assertIn("Large workbooks can take several minutes", checking_detail)

    def test_validation_progress_timing_handles_long_runs_without_promising_a_deadline(self):
        text = validation_progress_timing(120, 60)
        self.assertIn("2 minutes", text)
        self.assertIn("Larger or complex workbooks can take longer.", text)

    def test_validation_progress_timing_formats_hour_long_estimates_clearly(self):
        text = validation_progress_timing(65, 6_045)
        self.assertIn("Time elapsed: 1 minute 5 seconds", text)
        self.assertIn("Estimated time: about 1 hour 40 minutes", text)

    def test_progress_region_can_include_a_shared_cancel_action(self):
        component = build_progress_region(
            "Checking workbook",
            value=None,
            element_id="cancelable-progress",
            interval_enabled=True,
            cancel_button_id="cancel-workbook-check",
        )

        cancel_action = component.children[2]
        cancel_button = cancel_action.children[0]
        self.assertEqual(cancel_action.id, "cancelable-progress-cancel-action")
        self.assertEqual(cancel_button.id, "cancel-workbook-check")
        self.assertEqual(cancel_button.children, "Cancel validation")
        self.assertIn("govuk-button--secondary", cancel_button.className)

    def test_progress_region_rejects_invalid_interval(self):
        with self.assertRaises(ValueError):
            build_progress_region(
                "Checking workbook",
                value=None,
                element_id="shared-progress",
                interval_ms=0,
            )

    def test_results_table_has_caption_and_rejects_misaligned_rows(self):
        region = build_data_table(["Sheet", "Cell"], [["Inputs", "A1"]], caption="Issues found")
        self.assertEqual(region.className, "app-table-scroll")
        self.assertEqual(region.role, "region")
        self.assertEqual(region.tabIndex, 0)
        self.assertEqual(region.to_plotly_json()["props"]["aria-label"], "Issues found")
        table = region.children
        self.assertEqual(table.children[0].children, "Issues found")
        self.assertEqual(table.children[1].className, "govuk-table__head")
        self.assertEqual(table.children[1].children.children[0].className, "govuk-table__header")
        self.assertEqual(table.children[2].children[0].children[0].className, "govuk-table__cell")
        with self.assertRaises(ValueError):
            build_data_table(["Sheet", "Cell"], [["Inputs"]], caption="Issues found")

    def test_status_tags_use_govuk_colour_tokens(self):
        from components.validation_service import build_status_tag

        self.assertEqual(build_status_tag("Open", status="open").className, "govuk-tag govuk-tag--green")
        self.assertEqual(build_status_tag("Closed", status="closed").className, "govuk-tag govuk-tag--grey")

    def test_warning_button_uses_govuk_warning_variant(self):
        component = build_warning_button("Remove company", element_id="remove-company")
        self.assertEqual(component.className, "govuk-button govuk-button--warning")
        self.assertEqual(component.id, "remove-company")

    def test_action_buttons_allow_static_pages_without_control_ids(self):
        primary = build_primary_button("Continue")
        warning = build_warning_button("Remove company")
        self.assertNotIn("id", primary.to_plotly_json()["props"])
        self.assertNotIn("id", warning.to_plotly_json()["props"])

    def test_company_removal_uses_red_link_and_warning_text(self):
        link = build_destructive_link("Remove this company", "#remove-company")
        warning = build_warning_text("The company will no longer be able to use this submission.")
        self.assertEqual(link.className, "govuk-link app-link--destructive")
        self.assertEqual(link.href, "#remove-company")
        self.assertEqual(warning.className, "govuk-warning-text")
        self.assertIn("The company will no longer be able to use this submission.", str(warning.children))

    def test_footer_includes_help_reporting_source_and_version(self):
        component = build_service_footer(
            help_href="/help",
            report_href="/report",
            version="1.2.3",
        )
        text = str(component.children)
        for expected in ("Help", "Report a problem", "Source code", "1.2.3"):
            self.assertIn(expected, text)

    def test_service_footer_reuses_govuk_footer_with_service_links(self):
        component = build_service_footer(
            help_href="/help",
            report_href="/report",
            version="1.2.3",
        )
        self.assertEqual(component.className, "govuk-footer")
        footer_container = component.children[0]
        self.assertEqual(footer_container.className, "govuk-width-container")
        self.assertEqual(len(footer_container.children), 2)
        meta = footer_container.children[1]
        license_meta = meta.children[0]
        service_links = license_meta.children[1]
        self.assertEqual(service_links.className, "govuk-footer__inline-list")
        self.assertIn("Open Government Licence v3.0", str(meta.children))
        self.assertIn("Crown copyright", str(meta.children))
        self.assertEqual(service_links.children[0].children.children, "Help using this service")
        source_link = service_links.children[2].children
        self.assertEqual(source_link.children, "Source code on GitHub")
        self.assertEqual(source_link.href, "https://github.com/Ofwat/dvs-ui")
        self.assertNotIn("target", source_link.to_plotly_json()["props"])
        self.assertNotIn("rel", source_link.to_plotly_json()["props"])
        self.assertEqual(len(service_links.children), 4)
        self.assertNotIn("Software licence", str(component))

    def test_component_preview_exposes_the_component_test_page(self):
        preview = build_component_preview()
        text = str(preview.children)
        for expected in (
            "Submission ID",
            "Process name",
            "Select validation checks",
            "Excel workbook (.xlsx)",
            "There is a problem",
            "Validation complete",
            "Formula differences",
            "Input_O1",
            "component-preview-progress",
            "Radio component demonstration",
            "Option A",
            "Option B",
            "Version: development",
            "Signed-in account row example",
            "Leonhard Euler from Anglian Water",
            "component-preview-logout-example",
            "Manage submissions",
            "Pagination",
            "Do not use it to move through a step-by-step form.",
            "Manage",
            "Edit",
            "Remove this company",
            "Edit company",
            "Remove Anglian Water?",
            "Remove company",
            "The company will no longer be able to use this submission.",
        ):
            self.assertIn(expected, text)

    def test_component_preview_shows_both_shared_progress_states(self):
        preview = build_component_preview()
        text = str(preview.children)

        self.assertIn("Shared progress component", text)
        self.assertIn("component-preview-progress-indeterminate-region", text)
        self.assertIn("component-preview-progress-region", text)

        management = next(
            child for child in preview.children
            if getattr(child, "id", None) == "component-preview-management-tables"
        )
        companies_table = management.children[4]
        self.assertNotIn("Remove this company", str(companies_table))

        edit_company = next(
            child for child in preview.children
            if getattr(child, "id", None) == "component-preview-edit-company"
        )
        self.assertIn("Remove this company", str(edit_company))

        confirmation = next(
            child for child in preview.children
            if getattr(child, "id", None) == "component-preview-remove-company-confirmation"
        )
        self.assertIn("The company will no longer be able to use this submission.", str(confirmation))

    def test_component_preview_shows_shared_pagination_component(self):
        preview = build_component_preview()
        section = next(
            child for child in preview.children
            if getattr(child, "id", None) == "component-preview-pagination"
        )

        self.assertEqual(section.children[0].className, "govuk-heading-l")
        pagination = section.children[2]
        self.assertEqual(pagination.className, "govuk-pagination")
        self.assertEqual(pagination.children[0].children.href, "#component-preview-page-4")

    def test_component_preview_matches_formula_differences_mockup_table(self):
        preview = build_component_preview()
        text = str(preview.children)
        for expected in (
            "Validation results for AFW_QD.xlsx",
            "Formula differences",
            "Examples of issues found in this workbook.",
            "Expected",
            "Found",
            "Explanation",
            "=SUM(A1:A2)",
            "=A1+A2",
            "Formula changed.",
            "Input_O1",
            "Formula added.",
        ):
            self.assertIn(expected, text)

    def test_preview_summary_reports_radio_choice(self):
        message = format_component_preview_state(
            None, None, [], None, None, "option-b"
        )
        self.assertIn("radio: option-b", message)

    def test_component_preview_feedback_reflects_user_selections(self):
        message = format_component_preview_state(
            "Annual Performance Review",
            "2026 to 2027",
            ["formula-errors", "workbook-structure"],
            "open",
            "completed.xlsx",
        )
        for expected in (
            "Annual Performance Review",
            "2026 to 2027",
            "formula-errors, workbook-structure",
            "open",
            "completed.xlsx",
        ):
            self.assertIn(expected, message)


if __name__ == "__main__":
    unittest.main()
