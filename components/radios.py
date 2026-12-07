from dash import dcc, html

from components.choices import build_govuk_choice_markup


def build_radio_group(
    legend: str,
    radio_id: str,
    options: list[dict[str, str]],
    value: str | None = None,
) -> html.Div:
    return html.Div(
        className="govuk-form-group",
        children=[
            html.Fieldset(
                className="govuk-fieldset",
                children=[
                    html.Legend(
                        className="govuk-fieldset__legend",
                        children=legend,
                    ),
                    build_govuk_choice_markup(
                        radio_id,
                        options,
                        {value} if value is not None else set(),
                        choice_type="radio",
                    ),
                ],
            ),
            dcc.RadioItems(
                id=radio_id,
                options=options,
                value=value,
                style={"display": "none"},
            ),
        ],
    )
