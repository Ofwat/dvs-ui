from dataclasses import dataclass

from dash import html
import dash_svg as svg


@dataclass(frozen=True)
class FooterLink:
    label: str
    href: str
    target: str | None = None
    rel: str | None = None


def build_footer(service_links: list[FooterLink | tuple[str, str]] | None = None, version: str | None = None):
    footer = html.Footer(
    className="govuk-footer",
    children=[
        # Container for the footer
        html.Div(
            className="govuk-width-container",
            children=[
                # SVG logo
                svg.Svg(
                    className="govuk-footer__crown",
                    height="30",
                    width="32",
                    viewBox="0 0 64 60",
                    fill="currentColor",
                    **{"aria-hidden": "true", "role": "presentation"},
                    children=[
                        svg.G(
                            children=[
                                svg.Circle(cx="20", cy="17.6", r="3.7"),
                                svg.Circle(cx="10.2", cy="23.5", r="3.7"),
                                svg.Circle(cx="3.7", cy="33.2", r="3.7"),
                                svg.Circle(cx="31.7", cy="30.6", r="3.7"),
                                svg.Circle(cx="43.3", cy="17.6", r="3.7"),
                                svg.Circle(cx="53.2", cy="23.5", r="3.7"),
                                svg.Circle(cx="59.7", cy="33.2", r="3.7"),
                                svg.Circle(cx="31.7", cy="30.6", r="3.7"),
                                svg.Path(d="M33.1,9.8c.2-.1.3-.3.5-.5l4.6,2.4v-6.8l-4.6,1.5c-.1-.2-.3-.3-.5-.5l1.9-5.9h-6.7l1.9,5.9c-.2.1-.3.3-.5.5l-4.6-1.5v6.8l4.6-2.4c.1.2.3.3.5.5l-2.6,8c-.9,2.8,1.2,5.7,4.1,5.7h0c3,0,5.1-2.9,4.1-5.7l-2.6-8ZM37,37.9s-3.4,3.8-4.1,6.1c2.2,0,4.2-.5,6.4-2.8l-.7,8.5c-2-2.8-4.4-4.1-5.7-3.8.1,3.1.5,6.7,5.8,7.2,3.7.3,6.7-1.5,7-3.8.4-2.6-2-4.3-3.7-1.6-1.4-4.5,2.4-6.1,4.9-3.2-1.9-4.5-1.8-7.7,2.4-10.9,3,4,2.6,7.3-1.2,11.1,2.4-1.3,6.2,0,4,4.6-1.2-2.8-3.7-2.2-4.2.2-.3,1.7.7,3.7,3,4.2,1.9.3,4.7-.9,7-5.9-1.3,0-2.4.7-3.9,1.7l2.4-8c.6,2.3,1.4,3.7,2.2,4.5.6-1.6.5-2.8,0-5.3l5,1.8c-2.6,3.6-5.2,8.7-7.3,17.5-7.4-1.1-15.7-1.7-24.5-1.7h0c-8.8,0-17.1.6-24.5,1.7-2.1-8.9-4.7-13.9-7.3-17.5l5-1.8c-.5,2.5-.6,3.7,0,5.3.8-.8,1.6-2.3,2.2-4.5l2.4,8c-1.5-1-2.6-1.7-3.9-1.7,2.3,5,5.2,6.2,7,5.9,2.3-.4,3.3-2.4,3-4.2-.5-2.4-3-3.1-4.2-.2-2.2-4.6,1.6-6,4-4.6-3.7-3.7-4.2-7.1-1.2-11.1,4.2,3.2,4.3,6.4,2.4,10.9,2.5-2.8,6.3-1.3,4.9,3.2-1.8-2.7-4.1-1-3.7,1.6.3,2.3,3.3,4.1,7,3.8,5.4-.5,5.7-4.2,5.8-7.2-1.3-.2-3.7,1-5.7,3.8l-.7-8.5c2.2,2.3,4.2,2.7,6.4,2.8-.7-2.3-4.1-6.1-4.1-6.1h10.6,0Z")
                            ]
                        )
                    ]
                ),
                # Meta content
                html.Div(
                    className="govuk-footer__meta",
                    children=[
                        # License and link
                        html.Div(
                            className="govuk-footer__meta-item govuk-footer__meta-item--grow",
                            children=[
                                svg.Svg(
                                    className="govuk-footer__licence-logo",
                                    viewBox="0 0 483.2 195.7",
                                    height="17",
                                    width="41",
                                    **{"aria-hidden": "true", "role": "presentation"},
                                    children=[
                                        svg.Path(
                                            fill="currentColor",
                                            d="M421.5 142.8V.1l-50.7 32.3v161.1h112.4v-50.7zm-122.3-9.6A47.12 47.12 0 0 1 221 97.8c0-26 21.1-47.1 47.1-47.1 16.7 0 31.4 8.7 39.7 21.8l42.7-27.2A97.63 97.63 0 0 0 268.1 0c-36.5 0-68.3 20.1-85.1 49.7A98 98 0 0 0 97.8 0C43.9 0 0 43.9 0 97.8s43.9 97.8 97.8 97.8c36.5 0 68.3-20.1 85.1-49.7a97.76 97.76 0 0 0 149.6 25.4l19.4 22.2h3v-87.8h-80l24.3 27.5zM97.8 145c-26 0-47.1-21.1-47.1-47.1s21.1-47.1 47.1-47.1 47.2 21 47.2 47S123.8 145 97.8 145"
                                        )
                                    ]
                                ),
                                html.Span(
                                    className="govuk-footer__licence-description",
                                    children=[
                                        "All content is available under the ",
                                        html.A(
                                            className="govuk-footer__link",
                                            href="https://www.nationalarchives.gov.uk/doc/open-government-licence/version/3/",
                                            rel="license",
                                            children="Open Government Licence v3.0"
                                        ),
                                        ", except where otherwise stated.",
                                        html.Br(),
                                        "Validation Service software is licensed under the ",
                                        html.A(
                                            className="govuk-footer__link",
                                            href="https://www.gnu.org/licenses/gpl-3.0.html",
                                            rel="license",
                                            children="GNU General Public License v3.0",
                                        ),
                                        ".",
                                    ]
                                )
                            ]
                        ),
                        # Copyright link
                        html.Div(
                            className="govuk-footer__meta-item",
                            children=[
                                html.A(
                                    className="govuk-footer__link govuk-footer__copyright-logo",
                                    href="https://www.nationalarchives.gov.uk/information-management/re-using-public-sector-information/uk-government-licensing-framework/crown-copyright/",
                                    children="© Crown copyright"
                                )
                            ]
                        )
                    ]
                )
            ]
        )
    ]
)

    if service_links:
        footer_container = footer.children[0]
        links = []
        for item in service_links:
            footer_link = item if isinstance(item, FooterLink) else FooterLink(*item)
            link_attributes = {"href": footer_link.href, "className": "govuk-footer__link"}
            if footer_link.target:
                link_attributes["target"] = footer_link.target
            if footer_link.rel:
                link_attributes["rel"] = footer_link.rel
            links.append(
                html.Li(
                    html.A(footer_link.label, **link_attributes),
                    className="govuk-footer__inline-list-item",
                )
            )
        if version:
            links.append(
                html.Li(
                    html.Span(f"Version: {version}"),
                    className="govuk-footer__inline-list-item",
                )
            )
        meta_item = footer_container.children[1].children[0]
        meta_item.children.insert(
            0,
            html.H2("Support links", className="govuk-visually-hidden"),
        )
        meta_item.children.insert(
            1,
            html.Ul(links, className="govuk-footer__inline-list"),
        )

    return footer



