"""Presentation-facing exports of the shared, transport-neutral result mapping."""

from collections.abc import Sequence

from dash import html

from application.validation_findings import format_not_run_reason, format_rule_findings


def build_not_run_section(rule_code: str, events: Sequence[dict], *, has_findings: bool):
    """Render shared, plain-language context for checks that were skipped."""
    if has_findings:
        heading = "Why some comparisons were skipped"
    else:
        heading = {
            "formula_difference": "Why we could not compare formulas",
            "unexpected_formula": "Why we could not check for unexpected formulas",
        }.get(rule_code, "Why this check was not run")

    return [
        html.H2(heading, className="govuk-heading-m"),
        html.Ul(
            [html.Li(format_not_run_reason(event)) for event in events],
            className="govuk-list",
        ),
    ]


__all__ = ["build_not_run_section", "format_not_run_reason", "format_rule_findings"]
