"""Presentation-facing exports of the shared, transport-neutral result mapping."""

from application.validation_findings import format_not_run_reason, format_rule_findings

__all__ = ["format_not_run_reason", "format_rule_findings"]
