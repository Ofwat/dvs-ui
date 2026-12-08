"""Transport independent request and input error types for basic validation."""

from __future__ import annotations

from dataclasses import dataclass


class BasicValidationInputError(ValueError):
    """A correctable request error with a semantic field name, not a UI element ID."""

    def __init__(self, message: str, field: str = "candidate_upload"):
        super().__init__(message)
        self.field = field


class BasicValidationBusyError(RuntimeError):
    """The requester already has an active validation or local capacity is full."""


@dataclass(frozen=True)
class BasicValidationRequest:
    candidate_contents: str | None
    candidate_filename: str | None
    template_contents: str | None
    template_filename: str | None
    selected_checks: tuple[str, ...]

