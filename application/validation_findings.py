"""Stable finding-to-row mappings shared by screen and workbook adapters."""

from __future__ import annotations

from collections.abc import Iterable, Iterator, Mapping
from typing import Any


def format_not_run_reason(event: dict[str, Any]) -> str:
    description = str(event.get("description") or "")
    sheet_name = event.get("sheet_name")
    return f"Sheet {sheet_name}: {description}" if sheet_name else description


def rule_finding_headers(rule_code: str) -> list[str]:
    if rule_code == "sheet_structure":
        return ["Sheet", "Expected", "Found", "Explanation"]
    if rule_code == "formula_error":
        return ["Sheet", "Cell", "Error", "Explanation"]
    if rule_code == "formula_difference":
        return ["Sheet", "Cell", "Expected", "Found", "Explanation"]
    if rule_code == "unexpected_formula":
        return ["Sheet", "Cell", "Formula found", "Explanation"]
    return ["Sheet", "Cell", "Details", "Actual value", "Expected value"]


def iter_rule_finding_rows(
    rule_code: str,
    findings: Iterable[Mapping[str, Any]],
) -> Iterator[list[str]]:
    """Format findings lazily so large result workbooks do not need row copies in memory."""
    for event in findings:
        if rule_code == "sheet_structure":
            row = [
                event.get("sheet_name") or "",
                event.get("expected_value") or "No sheet",
                event.get("actual_value") or "No sheet",
                event.get("description") or "",
            ]
        elif rule_code == "formula_error":
            is_not_run = event.get("type") == "not_run"
            row = [
                event.get("sheet_name") or "",
                event.get("cell_reference") or "",
                "No cached value" if is_not_run else event.get("actual_value") or "",
                "Recalculate the workbook to update the formula output."
                if is_not_run
                else "Cached formula returns an error.",
            ]
        elif rule_code == "formula_difference":
            row = [
                event.get("sheet_name") or "",
                event.get("cell_reference") or "",
                event.get("expected_value") or "",
                event.get("actual_value") or "",
                _with_full_stop(event.get("description") or ""),
            ]
        elif rule_code == "unexpected_formula":
            row = [
                event.get("sheet_name") or "",
                event.get("cell_reference") or "",
                event.get("actual_value") or "",
                "A formula was used where a value was expected.",
            ]
        else:
            row = [
                event.get("sheet_name") or "",
                event.get("cell_reference") or "",
                event.get("description") or "",
                event.get("actual_value") or "",
                event.get("expected_value") or "",
            ]
        yield [str(value) for value in row]


def format_rule_findings(
    rule_code: str,
    findings: list[dict[str, Any]],
) -> tuple[list[str], list[list[str]]]:
    """Compatibility adapter for page renderers that require eager row data."""
    return rule_finding_headers(rule_code), list(iter_rule_finding_rows(rule_code, findings))


def _with_full_stop(text: str) -> str:
    text = text.strip()
    return text if not text or text.endswith((".", "!", "?")) else f"{text}."
