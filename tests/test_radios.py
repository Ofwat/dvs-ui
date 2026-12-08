from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from dash import dcc

from components.radios import build_radio_group
from pages.dimension_loader_service import build_dimension_loader_content
from pages.interim_solution_service import build_interim_solution_content


def find_component(component, predicate):
    if isinstance(component, (list, tuple)):
        for child in component:
            found = find_component(child, predicate)
            if found is not None:
                return found
        return None
    if not hasattr(component, "to_plotly_json"):
        return None
    if predicate(component):
        return component
    return find_component(component.children, predicate)


class RadioGroupTests(unittest.TestCase):
    def test_radio_group_renders_fieldset_and_options(self):
        component = build_radio_group(
            legend="Choose environment",
            radio_id="dimension-loader-environment",
            options=[
                {"label": "dev", "value": "dev"},
                {"label": "prod", "value": "prod"},
            ],
            value="dev",
        )
        fieldset = component.children[0]
        radios = fieldset.children[1]
        markup = radios.children
        state = component.children[1]
        self.assertEqual(component.className, "govuk-form-group")
        self.assertEqual(fieldset.className, "govuk-fieldset")
        self.assertEqual(radios.className, "govuk-radios")
        self.assertEqual(radios.to_plotly_json()["props"]["data-module"], "govuk-radios")
        self.assertIn('class="govuk-radios__input"', markup.children)
        self.assertIn('class="govuk-label govuk-radios__label"', markup.children)
        self.assertIn('name="dimension-loader-environment--govuk-choice"', markup.children)
        self.assertNotIn('name="dimension-loader-environment"', markup.children)
        self.assertIn('value="dev" data-default-checked="true"', markup.children)
        self.assertEqual(state.id, "dimension-loader-environment")
        self.assertIsInstance(state, dcc.RadioItems)
        self.assertEqual(state.value, "dev")
        self.assertEqual([option["value"] for option in state.options], ["dev", "prod"])

    def test_dimension_loader_page_uses_shared_radio_group(self):
        content = build_dimension_loader_content()
        radios = find_component(
            content,
            lambda item: item.to_plotly_json()["props"].get("data-govuk-choice-state-id")
            == "dimension-loader-environment",
        )
        self.assertEqual(radios.className, "govuk-radios")
        state = find_component(content, lambda item: getattr(item, "id", None) == "dimension-loader-environment")
        self.assertEqual(state.id, "dimension-loader-environment")

    def test_interim_solution_page_uses_shared_radio_group(self):
        content = build_interim_solution_content()
        radios = find_component(
            content,
            lambda item: item.to_plotly_json()["props"].get("data-govuk-choice-state-id")
            == "interim-solution-environment",
        )
        self.assertEqual(radios.className, "govuk-radios")
        state = find_component(content, lambda item: getattr(item, "id", None) == "interim-solution-environment")
        self.assertEqual(state.id, "interim-solution-environment")


if __name__ == "__main__":
    unittest.main()
