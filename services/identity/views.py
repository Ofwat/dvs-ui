from __future__ import annotations

from urllib.parse import quote

from dash import dcc, html

from components.validation_service import build_page_grid

from .application import SignInOptions
from .models import Principal


def build_sign_in_page(
    options: SignInOptions,
    *,
    next_path: str = "/",
    principal: Principal | None = None,
    error: str | None = None,
):
    children = [html.H1("Sign in", className="govuk-heading-xl")]
    if error == "unavailable":
        children.append(
            html.Div(
                [html.H2("Microsoft sign-in is not configured", className="govuk-heading-m"),
                 html.P("Set the Entra application settings for this environment, then try again.", className="govuk-body")],
                className="govuk-error-summary",
                role="alert",
            )
        )
    elif error in {"signin", "expired"}:
        children.append(
            html.Div(
                [html.H2("There is a problem signing in", className="govuk-heading-m"),
                 html.P("Your sign-in could not be completed. Try again.", className="govuk-body")],
                className="govuk-error-summary",
                role="alert",
            )
        )

    if principal:
        children.extend(
            [
                html.P(f"You are signed in as {principal.display_name}.", className="govuk-body"),
                dcc.Link("Continue", href=next_path, className="govuk-button"),
            ]
        )
    else:
        if options.microsoft_enabled:
            if options.local_development:
                children.append(
                    html.P(
                        "Microsoft sign-in is available for local testing, but is not recommended for routine development. It uses your name and email from your Microsoft sign-in. Use the local account for routine development.",
                        className="govuk-body",
                    )
                )
            children.append(
                html.A(
                    "Sign in with Microsoft",
                    href=f"/auth/login?next={quote(next_path, safe='')}",
                    className="govuk-button",
                )
            )
        else:
            message = (
                "Microsoft sign-in is not configured for local use. Use a local account or configure the service's Entra client."
                if options.local_development
                else "Microsoft sign-in is not configured for this environment."
            )
            children.append(html.P(message, className="govuk-body"))

        if options.local_account_enabled:
            children.extend(
                [
                    html.H2("Use a local account", className="govuk-heading-m"),
                    html.P(
                        "Continue as the local developer admin account. This account is separate from Microsoft Entra and is only available when running locally.",
                        className="govuk-body",
                    ),
                    html.A(
                        "Continue with local account",
                        href=f"/auth/local?next={quote(next_path, safe='')}",
                        className="govuk-button govuk-button--secondary",
                    ),
                ]
            )

    return build_page_grid(children)
