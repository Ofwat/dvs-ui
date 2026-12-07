from dash import html

from components.logo import build_crown_logo

LICENCE_URL = (
    "https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/"
)
COPYRIGHT_URL = (
    "https://www.nationalarchives.gov.uk/information-management/re-using-public-sector-information/"
    "uk-government-licensing-framework/crown-copyright/"
)


def build_footer():
    return html.Footer(
        className="govuk-footer",
        children=[
            html.Div(
                className="govuk-width-container",
                children=[
                    html.Div(
                        className="govuk-footer__meta",
                        children=[
                            html.Div(
                                className="govuk-footer__meta-item govuk-footer__meta-item--grow",
                                children=[
                                    build_crown_logo(
                                        height=30,
                                        width=32,
                                        className="govuk-footer__crown",
                                    ),
                                    html.Span(
                                        className="govuk-footer__licence-description",
                                        children=[
                                            "All content is available under the ",
                                            html.A(
                                                "Open Government Licence v3.0",
                                                href=LICENCE_URL,
                                                rel="license",
                                                className="govuk-footer__link",
                                            ),
                                            ", except where otherwise stated",
                                        ],
                                    ),
                                ],
                            ),
                            html.Div(
                                className="govuk-footer__meta-item",
                                children=[
                                    html.A(
                                        "© Crown copyright",
                                        href=COPYRIGHT_URL,
                                        className="govuk-footer__link govuk-footer__copyright-logo",
                                    )
                                ],
                            ),
                        ],
                    )
                ],
            )
        ],
    )

