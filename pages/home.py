from dash import dcc, html

from components.button_start import build_start_button
from components.validation_service import build_page_section
from pages.mockup_flow_preview import FLOW_START_TARGET


def build_home_masthead():
    """Use the GOV.UK Design System homepage's masthead treatment."""
    return html.Div(
        className="app-masthead",
        children=html.Div(
            className="govuk-width-container",
            children=html.Div(
                className="govuk-grid-row",
                children=html.Div(
                    className="govuk-grid-column-two-thirds-from-desktop",
                    children=[
                        html.H1(
                            "Validation Service",
                            className="govuk-heading-xl app-masthead__title",
                        ),
                        html.P(
                            "Check your Excel workbook against the validation rules for your submission.",
                            className="app-masthead__description",
                        ),
                        build_start_button(
                            "Start now",
                            address=FLOW_START_TARGET,
                            inverse=True,
                        ),
                    ],
                ),
            ),
        ),
    )


def build_home_content():
    """Provide links to the component and end-to-end flow previews."""
    return html.Div(
        [
            html.Hr(
                className="govuk-section-break govuk-section-break--visible govuk-section-break--xl"
            ),
            build_page_section(
                "Component preview",
                [
                    html.P(
                        "Review the reusable GOV.UK components and their interactions.",
                        className="govuk-body",
                    ),
                    dcc.Link(
                        "Open component preview",
                        href="/component-preview",
                        className="govuk-link",
                    ),
                ],
            ),
            build_page_section(
                "Flow",
                [
                    html.P(
                        "Browse the Validation Service screens from start to finish.",
                        className="govuk-body",
                    ),
                    dcc.Link(
                        "Open flow preview",
                        href="/flow-preview",
                        className="govuk-link",
                    ),
                ],
            ),
        ],
        className="govuk-!-margin-top-8",
    )
