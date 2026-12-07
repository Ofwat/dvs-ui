from dash import html


def build_phase_banner(
    phase_label: str = "Alpha",
    phase_message: str = "This is a new service. Help us improve it and ",
    link_text: str = "give your feedback by email",
    link_href: str = "#",
) -> html.Div:
    return html.Div(
        className="govuk-phase-banner",
        children=[
            html.Div(
                className="govuk-phase-banner__content govuk-width-container",
                children=[
                    html.P(
                        className="govuk-phase-banner__content__tag govuk-phase-banner__content__tag--alpha",
                        children=phase_label,
                    ),
                    html.P(
                        className="govuk-phase-banner__text",
                        children=[
                            phase_message,
                            html.A(
                                link_text,
                                href=link_href,
                                className="govuk-link",
                            ),
                        ],
                    ),
                ],
            )
        ],
    )

