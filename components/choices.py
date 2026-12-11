"""Shared GOV.UK radio and checkbox option markup."""

from __future__ import annotations

from html import escape as escape_html
import json

from dash import Input, Output, dcc, html


def build_govuk_choice_markup(
    state_id: str,
    options: list[dict[str, str]],
    selected_values: set[str],
    *,
    choice_type: str,
    hint_id: str | None = None,
    error_id: str | None = None,
):
    if choice_type not in {"checkbox", "radio"}:
        raise ValueError("choice_type must be 'checkbox' or 'radio'")

    component = "checkboxes" if choice_type == "checkbox" else "radios"
    described_by = " ".join(item for item in (hint_id, error_id) if item) or None
    option_markup = []
    for index, option in enumerate(options):
        option_id = f"{state_id}-option-{index}"
        attributes = [
            f'class="govuk-{component}__input"',
            f'id="{escape_html(option_id, quote=True)}"',
            f'name="{escape_html(f"{state_id}--govuk-choice", quote=True)}"',
            f'type="{choice_type}"',
            f'value="{escape_html(str(option["value"]), quote=True)}"',
        ]
        if described_by:
            attributes.append(f'aria-describedby="{escape_html(described_by, quote=True)}"')
        if error_id:
            attributes.append('aria-invalid="true"')
        option_markup.append(
            f'<div class="govuk-{component}__item">'
            f'<input {" ".join(attributes)}>'
            f'<label class="govuk-label govuk-{component}__label" '
            f'for="{escape_html(option_id, quote=True)}">'
            f'{escape_html(str(option["label"]))}</label>'
            "</div>"
        )

    return html.Div(
        dcc.Markdown("\n".join(option_markup), dangerously_allow_html=True),
        className=f"govuk-{component}",
        **{
            "data-module": f"govuk-{component}",
            "data-govuk-choice-state-id": state_id,
            "data-govuk-choice-type": "checkbox" if component == "checkboxes" else "radio",
            "data-govuk-choice-selected-values": json.dumps(sorted(selected_values)),
        },
    )


def register_choice_group_sync_callbacks(app, state_ids: list[str]) -> None:
    """Register client-side syncing for shared choice groups whose value changes externally."""
    for state_id in state_ids:
        app.clientside_callback(
            """
            function (selection) {
              if (!selection || !Array.isArray(selection.values)) {
                return window.dash_clientside.no_update;
              }
              if (window.govukChoiceComponents) {
                window.govukChoiceComponents.syncChoiceInputs(STATE_ID, selection.values);
              }
              return selection.values;
            }
            """.replace("STATE_ID", repr(state_id)),
            Output(state_id, "data"),
            Input(f"{state_id}-yaml", "data", allow_optional=True),
            prevent_initial_call=True,
        )
