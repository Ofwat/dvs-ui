from dash import html

from components.logo import build_crown_logo


def build_header():
    return html.Header(
        className="govuk-header",
        **{"data-module": "govuk-header"},
        children=[
            html.Div(
                className="govuk-header__container govuk-width-container",
                children=[
                    html.Div(
                        className="govuk-header__logo",
                        children=[
                            html.A(
                                href="#",
                                className="govuk-header__link govuk-header__link--homepage",
                                children=[
                                    build_crown_logo(
                                        include_title=True,
                                        className="govuk-header__logotype",
                                    ),
                                    html.Span(
                                        "Ocean",
                                        className="govuk-header__product-name",
                                    ),
                                ],
                            )
                        ],
                    )
                ],
            )
        ],
    )

