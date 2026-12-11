from dash import dcc, html

from components.button_start import build_start_button
from components.validation_service import build_page_section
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
                            address="/public-flow/new-submission",
                            inverse=True,
                        ),
                    ],
                ),
            ),
        ),
    )


def build_home_content():
    """Provide entry points for validation and the design previews."""
    return html.Div(
        [
            html.Hr(
                className="govuk-section-break govuk-section-break--visible govuk-section-break--xl"
            ),
            build_page_section(
                "Basic validation",
                [
                    html.P(
                        "Upload a final Excel workbook and its template, then choose the checks to run.",
                        className="govuk-body",
                    ),
                    dcc.Link(
                        "Open basic validation",
                        href="/basic-validation",
                        className="govuk-link",
                    ),
                ],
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
            build_page_section(
                "Administration",
                [
                    html.P(
                        "Create and manage submissions, company access and templates. Administrator access is required.",
                        className="govuk-body",
                    ),
                    dcc.Link(
                        "Manage submissions",
                        href="/admin/submissions",
                        className="govuk-link",
                    ),
                ],
            ),
        ],
        className="govuk-!-margin-top-8",
    )
