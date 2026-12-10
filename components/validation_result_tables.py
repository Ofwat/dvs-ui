"""Shared formatting for the managed and basic validation finding tables."""

from __future__ import annotations

from typing import Any


def format_not_run_reason(event: dict[str, Any]) -> str:
    """Include the affected sheet when a check could not run for that sheet."""
    description = str(event.get("description") or "")
    sheet_name = event.get("sheet_name")
    if not sheet_name:
        return description
    return f"Sheet {sheet_name}: {description}"


def format_rule_findings(
    rule_code: str,
    findings: list[dict[str, Any]],
) -> tuple[list[str], list[list[str]]]:
    """Format findings using the table columns shared by managed result pages."""
    if rule_code == "sheet_structure":
        return (
            ["Sheet", "Expected", "Found", "Explanation"],
            [
                [
                    event.get("sheet_name") or "",
                    event.get("expected_value") or "No sheet",
                    event.get("actual_value") or "No sheet",
                    event.get("description") or "",
                ]
                for event in findings
            ],
        )
    if rule_code == "formula_error":
        return (
            ["Sheet", "Cell", "Error", "Explanation"],
            [
                [
                    event.get("sheet_name") or "",
                    event.get("cell_reference") or "",
                    "No cached value"
                    if event.get("type") == "not_run"
                    else event.get("actual_value") or "",
                    (
                        "Recalculate the workbook to update the formula output."
                        if event.get("type") == "not_run"
                        else "Cached formula returns an error."
                    ),
                ]
                for event in findings
            ],
        )
    if rule_code == "formula_difference":
        return (
            ["Sheet", "Cell", "Expected", "Found", "Explanation"],
            [
                [
                    event.get("sheet_name") or "",
                    event.get("cell_reference") or "",
                    event.get("expected_value") or "",
                    event.get("actual_value") or "",
                    _with_full_stop(event.get("description") or ""),
                ]
                for event in findings
            ],
        )
    if rule_code == "unexpected_formula":
        return (
            ["Sheet", "Cell", "Formula found", "Explanation"],
            [
                [
                    event.get("sheet_name") or "",
                    event.get("cell_reference") or "",
                    event.get("actual_value") or "",
                    "A formula was used where a value was expected.",
                ]
                for event in findings
            ],
        )
    return (
        ["Sheet", "Cell", "Details", "Actual value", "Expected value"],
        [
            [
                event.get("sheet_name") or "",
                event.get("cell_reference") or "",
                event.get("description") or "",
                event.get("actual_value") or "",
                event.get("expected_value") or "",
            ]
            for event in findings
        ],
    )


def _with_full_stop(text: str) -> str:
    text = text.strip()
    return text if not text or text.endswith((".", "!", "?")) else f"{text}."
