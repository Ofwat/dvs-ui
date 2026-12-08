"""Shared GOV.UK radio and checkbox option markup."""

from __future__ import annotations

from html import escape as escape_html

from dash import dcc, html


def build_govuk_choice_markup(
    state_id: str,
    options: list[dict[str, str]],
    selected_values: set[str],
    *,
    choice_type: str,
    hint_id: str | None = None,
    error_id: str | None = None,
):
    component = "checkboxes" if choice_type == "checkbox" else "radios"
    described_by = " ".join(item for item in (hint_id, error_id) if item) or None
    option_markup = []
    for index, option in enumerate(options):
        option_id = f"{state_id}-option-{index}"
        value = str(option["value"])
        attributes = [
            f'class="govuk-{component}__input"',
            f'id="{escape_html(option_id, quote=True)}"',
            # Keep the visible native input group separate from Dash's hidden
            # RadioItems/checkbox state inputs, which use the component ID as
            # their own HTML name.
            f'name="{escape_html(f"{state_id}--govuk-choice", quote=True)}"',
            f'type="{choice_type}"',
            f'value="{escape_html(value, quote=True)}"',
        ]
        if value in selected_values:
            attributes.append('data-default-checked="true"')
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
        dcc.Markdown(
            "\n".join(option_markup),
            dangerously_allow_html=True,
        ),
        className=f"govuk-{component}",
        **{
            "data-module": f"govuk-{component}",
            "data-govuk-choice-state-id": state_id,
            "data-govuk-choice-type": choice_type,
        },
    )
