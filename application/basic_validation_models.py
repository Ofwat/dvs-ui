"""Transport independent request and input error types for basic validation."""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Literal, Mapping


DEFAULT_BASIC_CHECKS = (
    "formula_difference",
    "sheet_structure",
    "formula_error",
    "unexpected_formula",
)
MAX_ESTIMATED_SECONDS = 7_200

CHECKING_WORKBOOKS = "checking_workbooks"
RUNNING_CHECKS = "running_checks"
BasicValidationStage = Literal["checking_workbooks", "running_checks"]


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
    """Validation cannot start yet; an owner's active job may be attached safely."""

    def __init__(self, message: str, *, active_job_id: str | None = None) -> None:
        self.active_job_id = active_job_id
        super().__init__(message)


@dataclass(frozen=True)
class BasicValidationRequest:
    candidate_contents: str | None
    candidate_filename: str | None
    template_contents: str | None
    template_filename: str | None
    selected_checks: tuple[str, ...]


@dataclass(frozen=True)
class BasicCheckOutcome:
    rule_code: str
    label: str
    status: str
    issue_count: int
    processed_count: int


@dataclass(frozen=True)
class BasicValidationFinding:
    type: str
    rule_code: str
    rule_label: str
    sheet_name: str | None
    cell_reference: str | None
    description: str
    actual_value: str | None
    expected_value: str | None


@dataclass(frozen=True)
class BasicValidationResult:
    status: Literal["passed", "failed", "incomplete"]
    candidate_filename: str
    template_filename: str
    selected_count: int
    error_count: int
    warning_count: int
    complete: bool
    outcomes: tuple[BasicCheckOutcome, ...]
    events: tuple[BasicValidationFinding, ...]
    fill_colour_count: int

    def to_dict(self) -> dict[str, Any]:
        """Serialize the application result for a browser view model."""
        return asdict(self)

    @classmethod
    def from_dict(cls, value: Mapping[str, Any]) -> BasicValidationResult:
        """Restore the typed result at a web adapter boundary."""
        return cls(
            status=value["status"],
            candidate_filename=value["candidate_filename"],
            template_filename=value["template_filename"],
            selected_count=value["selected_count"],
            error_count=value["error_count"],
            warning_count=value["warning_count"],
            complete=value["complete"],
            outcomes=tuple(BasicCheckOutcome(**item) for item in value["outcomes"]),
            events=tuple(BasicValidationFinding(**item) for item in value["events"]),
            fill_colour_count=value["fill_colour_count"],
        )


@dataclass(frozen=True)
class BasicValidationJobError:
    code: Literal["service_error", "input_error", "cancelled"]
    message: str
    field: str | None = None

    def to_dict(self) -> dict[str, str]:
        """Map a job error to the safe shape used by the GOV.UK view layer."""
        value = {"status": self.code, "message": self.message}
        if self.field:
            value["field"] = self.field
        return value


@dataclass(frozen=True)
class BasicValidationProgress:
    """Internal worker progress event passed across the process boundary."""

    stage: BasicValidationStage


@dataclass(frozen=True)
class BasicValidationPoll:
    """Typed outcome of one owner-scoped validation job poll."""

    complete: bool
    result: BasicValidationResult | None = None
    error: BasicValidationJobError | None = None
    stage: BasicValidationStage = CHECKING_WORKBOOKS

    def __post_init__(self) -> None:
        if self.result is not None and self.error is not None:
            raise ValueError("A poll cannot contain both a result and an error.")
        if self.complete and self.result is None and self.error is None:
            raise ValueError("A completed poll must contain a result or error.")
        if not self.complete and (self.result is not None or self.error is not None):
            raise ValueError("A pending poll cannot contain a result or error.")
        if self.stage not in {CHECKING_WORKBOOKS, RUNNING_CHECKS}:
            raise ValueError("A validation poll has an unknown progress stage.")
