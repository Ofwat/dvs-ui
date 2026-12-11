from dash import dcc, html

from components.button_start import build_start_button
from components.validation_service import build_page_section


def build_home_masthead(*, local_mode: bool = False):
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
                            address=(
                                "/basic-validation"
                                if local_mode
                                else "/public-flow/new-submission"
                            ),
                            inverse=True,
                        ),
                    ],
                ),
            ),
        ),
    )


def build_home_content(*, local_mode: bool = False, show_audit_logs: bool = False):
    """Provide entry points for validation and the design previews."""
    return html.Div(
        [
            html.Hr(
                className="govuk-section-break govuk-section-break--visible govuk-section-break--xl"
            ),
            build_page_section(
                "Managed validation service",
                [
                    html.P(
                        "Validate a workbook against a configured submission, or manage submissions and company access.",
                        className="govuk-body",
                    ),
                    html.Ul(
                        [
                            html.Li(
                                dcc.Link(
                                    "Start validation",
                                    href="/public-flow/new-submission",
                                    className="govuk-link",
                                )
                            ),
                            html.Li(
                                dcc.Link(
                                    "Manage validation",
                                    href="/admin/submissions",
                                    className="govuk-link",
                                )
                            ),
                        ],
                        className="govuk-list",
                    ),
                ],
            ),
            build_page_section(
                "Developer",
                [
                    html.H3("Component preview", className="govuk-heading-m"),
                    html.P(
                        "Review reusable GOV.UK components and their interactions.",
                        className="govuk-body",
                    ),
                    dcc.Link(
                        "Open component preview",
                        href="/component-preview",
                        className="govuk-link",
                    ),
                    html.H3("Flow", className="govuk-heading-m"),
                    html.P(
                        "Browse the Validation Service screens from start to finish.",
                        className="govuk-body",
                    ),
                    dcc.Link(
                        "Open flow preview",
                        href="/flow-preview",
                        className="govuk-link",
                    ),
                    *(
                        [
                            html.H3("Activity logs", className="govuk-heading-m"),
                            html.P(
                                "Review recent user activity and validation diagnostics.",
                                className="govuk-body",
                            ),
                            dcc.Link(
                                "View activity logs",
                                href="/developer/logs",
                                className="govuk-link",
                            ),
                        ]
                        if show_audit_logs
                        else []
                    ),
                ],
            ),
        ],
        className="govuk-!-margin-top-8",
    )
