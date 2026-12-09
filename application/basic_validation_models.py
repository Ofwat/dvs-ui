"""Transport independent request and input error types for basic validation."""

from __future__ import annotations

from dataclasses import dataclass


DEFAULT_BASIC_CHECKS = (
    "formula_difference",
    "sheet_structure",
    "formula_error",
    "unexpected_formula",
)


@dataclass(frozen=True)
class BasicValidationFieldError:
    field: str
    message: str


class BasicValidationInputError(ValueError):
    """One or more correctable field errors, independent of presentation IDs."""

    def __init__(
        self,
        message: str | None = None,
        field: str = "candidate_upload",
        *,
        errors: tuple[BasicValidationFieldError, ...] | None = None,
    ):
        self.errors = errors or (
            BasicValidationFieldError(field, message or "The submitted value is invalid."),
        )
        self.field = self.errors[0].field
        super().__init__(self.errors[0].message)


class BasicValidationBusyError(RuntimeError):
    """The requester already has an active validation or local capacity is full."""


@dataclass(frozen=True)
class BasicValidationRequest:
    candidate_contents: str | None
    candidate_filename: str | None
    template_contents: str | None
    template_filename: str | None
    selected_checks: tuple[str, ...]
