from dash import html

from components.button_start import build_start_button
from components import build_action_group, build_link_button, build_page_section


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


def build_home_content(*, local_mode: bool = False, show_audit_logs: bool | None = None):
    """Provide entry points for validation and the design previews."""
    if show_audit_logs is None:
        show_audit_logs = local_mode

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
                    build_action_group(
                        [
                            build_link_button(
                                "Start validation",
                                href="/public-flow/new-submission",
                                variant="primary",
                            ),
                            build_link_button(
                                "Manage validation",
                                href="/admin/submissions",
                                variant="secondary",
                            ),
                        ]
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
                    build_action_group(
                        [build_link_button(
                            "Open component preview",
                            href="/component-preview",
                        )]
                    ),
                    html.H3("Flow", className="govuk-heading-m"),
                    html.P(
                        "Browse the Validation Service screens from start to finish.",
                        className="govuk-body",
                    ),
                    build_action_group(
                        [build_link_button(
                            "Open flow preview",
                            href="/flow-preview",
                        )]
                    ),
                    *(
                        [
                            html.H3("Activity logs", className="govuk-heading-m"),
                            html.P(
                                "Review recent user activity and validation diagnostics.",
                                className="govuk-body",
                            ),
                            build_action_group(
                                [build_link_button(
                                    "View activity logs",
                                    href="/developer/logs",
                                )]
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
