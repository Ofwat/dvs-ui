"""Pure state transitions for the public workbook submission journey."""

from __future__ import annotations

from dataclasses import asdict, dataclass, replace
from enum import Enum
from typing import Any

from application.basic_validation_models import (
    MAX_ESTIMATED_SECONDS,
    BasicValidationStage,
    CHECKING_WORKBOOKS,
    RUNNING_CHECKS,
)


class FlowState(str, Enum):
    START = "start"
    ENTER_SUBMISSION_ID = "enter_submission_id"
    LOOKING_UP_SUBMISSION = "looking_up_submission"
    SUBMISSION_FOUND = "submission_found"
    SUBMISSION_CLOSED = "submission_closed"
    UPLOAD_WORKBOOK = "upload_workbook"
    VALIDATING = "validating"
    VALIDATION_BUSY = "validation_busy"
    SUCCEEDED = "succeeded"
    NEEDS_CHANGES = "needs_changes"
    SERVICE_ERROR = "service_error"


class TransitionEvent(str, Enum):
    START_NOW = "start_now"
    GO_BACK = "go_back"
    SUBMIT_SUBMISSION_ID = "submit_submission_id"
    SUBMISSION_RESOLVED = "submission_resolved"
    SUBMISSION_NOT_FOUND = "submission_not_found"
    LOOKUP_FAILED = "lookup_failed"
    CONTINUE_TO_UPLOAD = "continue_to_upload"
    SUBMIT_WORKBOOK = "submit_workbook"
    UPLOAD_REJECTED = "upload_rejected"
    CANCEL_VALIDATION = "cancel_validation"
    VALIDATION_BUSY = "validation_busy"
    BUSY_VALIDATION_FINISHED = "busy_validation_finished"
    VALIDATION_SUCCEEDED = "validation_succeeded"
    VALIDATION_HAS_ISSUES = "validation_has_issues"
    VALIDATION_FAILED = "validation_failed"
    RETRY_UPLOAD = "retry_upload"
    UPLOAD_CORRECTED_WORKBOOK = "upload_corrected_workbook"
    SUBMISSION_ACCESS_REVOKED = "submission_access_revoked"
    RESET = "reset"


@dataclass(frozen=True)
class Submission:
    submission_id: str
    process_name: str
    period: str
    company_name: str
    template_filename: str
    status: str = "open"
    company_id: str = ""
    selected_checks: tuple[str, ...] = ()


def _has_unsafe_text_character(value: str) -> bool:
    return any(
        ord(character) < 32
        or ord(character) == 127
        or 0xD800 <= ord(character) <= 0xDFFF
        for character in value
    )


@dataclass(frozen=True)
class FlowContext:
    state: FlowState = FlowState.START
    submission_id: str = ""
    submission: Submission | None = None
    workbook_filename: str = ""
    error: str = ""
    validation_job_id: str = ""
    validation_operation_id: str = ""
    admin_test: bool = False
    validation_stage: BasicValidationStage = CHECKING_WORKBOOKS
    validation_started_at: int = 0
    validation_estimated_seconds: int = 0

    @property
    def validation_busy(self) -> bool:
        """Whether this tab is waiting to retry an upload after a busy response."""
        return self.state is FlowState.VALIDATION_BUSY

    def to_dict(self) -> dict[str, Any]:
        return {
            "state": self.state.value,
            "submission_id": self.submission_id,
            "submission": asdict(self.submission) if self.submission else None,
            "workbook_filename": self.workbook_filename,
            "error": self.error,
            "validation_job_id": self.validation_job_id,
            "validation_operation_id": self.validation_operation_id,
            "admin_test": self.admin_test,
            "validation_stage": self.validation_stage,
            "validation_started_at": self.validation_started_at,
            "validation_estimated_seconds": self.validation_estimated_seconds,
            # Retained as a derived field for older browser sessions. The enum is
            # the single source of truth for the current flow state.
            "validation_busy": self.validation_busy,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "FlowContext":
        if not isinstance(data, dict):
            return cls()
        try:
            raw_submission = data.get("submission")
            submission = None
            if raw_submission is not None:
                if not isinstance(raw_submission, dict):
                    return cls()
                expected_fields = {
                    "submission_id", "process_name", "period", "company_name",
                    "template_filename", "status", "company_id", "selected_checks",
                }
                if set(raw_submission) - expected_fields:
                    return cls()
                selected_checks = raw_submission.get("selected_checks", ())
                if (
                    not isinstance(selected_checks, (list, tuple))
                    or len(selected_checks) > 32
                    or any(not isinstance(item, str) for item in selected_checks)
                    or any(len(item) > 100 for item in selected_checks if isinstance(item, str))
                ):
                    return cls()
                submission_data = dict(raw_submission)
                submission_data["selected_checks"] = tuple(selected_checks)
                submission = Submission(**submission_data)
                submission_text = (
                    submission.submission_id,
                    submission.process_name,
                    submission.period,
                    submission.company_name,
                    submission.template_filename,
                    submission.status,
                    submission.company_id,
                )
                if any(
                    not isinstance(value, str)
                    or len(value) > 255
                    or _has_unsafe_text_character(value)
                    for value in submission_text
                ):
                    return cls()
                if submission.status.casefold() not in {"open", "closed"}:
                    return cls()

            state = FlowState(data.get("state", FlowState.START.value))
            submission_id = data.get("submission_id", "")
            workbook_filename = data.get("workbook_filename", "")
            error = data.get("error", "")
            validation_job_id = data.get("validation_job_id", "")
            validation_operation_id = data.get("validation_operation_id", "")
            admin_test = data.get("admin_test", False)
            validation_stage = data.get("validation_stage", CHECKING_WORKBOOKS)
            validation_started_at = data.get("validation_started_at", 0)
            validation_estimated_seconds = data.get("validation_estimated_seconds", 0)
            validation_busy = data.get("validation_busy", False)
            if validation_busy and state is FlowState.UPLOAD_WORKBOOK:
                # Migrate session state written before busy became an explicit FSM state.
                state = FlowState.VALIDATION_BUSY
            if (
                any(not isinstance(value, str) for value in (submission_id, workbook_filename, error, validation_job_id, validation_operation_id))
                or not isinstance(admin_test, bool)
                or validation_stage not in {CHECKING_WORKBOOKS, RUNNING_CHECKS}
                or isinstance(validation_started_at, bool)
                or not isinstance(validation_started_at, int)
                or not 0 <= validation_started_at <= 4_102_444_800
                or isinstance(validation_estimated_seconds, bool)
                or not isinstance(validation_estimated_seconds, int)
                or not 0 <= validation_estimated_seconds <= MAX_ESTIMATED_SECONDS
                or not isinstance(validation_busy, bool)
                or len(submission_id) > 255
                or len(workbook_filename) > 255
                or len(error) > 4000
                or len(validation_job_id) > 255
                or (validation_operation_id and (
                    len(validation_operation_id) != 32
                    or any(character not in "0123456789abcdef" for character in validation_operation_id)
                ))
                or any(
                    _has_unsafe_text_character(value)
                    for value in (submission_id, workbook_filename, error, validation_job_id)
                )
            ):
                return cls()
            if not isinstance(validation_busy, bool):
                return cls()
            if validation_busy is not (state is FlowState.VALIDATION_BUSY):
                return cls()
            if validation_job_id and state not in {
                FlowState.VALIDATING,
                FlowState.VALIDATION_BUSY,
                FlowState.SUCCEEDED,
                FlowState.NEEDS_CHANGES,
            }:
                return cls()
            if state is FlowState.VALIDATION_BUSY and not workbook_filename:
                return cls()
            states_with_submission = {
                FlowState.SUBMISSION_FOUND,
                FlowState.SUBMISSION_CLOSED,
                FlowState.UPLOAD_WORKBOOK,
                FlowState.VALIDATING,
                FlowState.VALIDATION_BUSY,
                FlowState.SUCCEEDED,
                FlowState.NEEDS_CHANGES,
                FlowState.SERVICE_ERROR,
            }
            if state in states_with_submission and (submission is None or not submission_id):
                return cls()
            if state is FlowState.LOOKING_UP_SUBMISSION and not submission_id:
                return cls()
            if state in {FlowState.VALIDATING, FlowState.SUCCEEDED, FlowState.NEEDS_CHANGES} and not validation_job_id:
                return cls()
            if admin_test and submission is None:
                return cls()
            return cls(
                state=state,
                submission_id=submission_id,
                submission=submission,
                workbook_filename=workbook_filename,
                error=error,
                validation_job_id=validation_job_id,
                validation_operation_id=validation_operation_id,
                admin_test=admin_test,
                validation_stage=validation_stage,
                validation_started_at=validation_started_at,
                validation_estimated_seconds=validation_estimated_seconds,
            )
        except (TypeError, ValueError, KeyError):
            # Browser session storage is client-controlled; invalid or stale
            # serialized state must not turn a direct link into a server error.
            return cls()


class InvalidTransition(ValueError):
    """Raised when an event is not valid in the current flow state."""


def transition(
    context: FlowContext,
    event: TransitionEvent,
    *,
    submission_id: str | None = None,
    submission: Submission | None = None,
    filename: str | None = None,
    error: str | None = None,
    active_job_id: str | None = None,
) -> FlowContext:
    """Return a new context for an event, without performing side effects."""
    if event is TransitionEvent.SUBMISSION_ACCESS_REVOKED:
        return FlowContext(
            state=FlowState.ENTER_SUBMISSION_ID,
            error=(
                "This submission is no longer available. Enter another submission ID "
                "or contact the person who invited you."
            ),
        )

    if event is TransitionEvent.RESET:
        return FlowContext(state=FlowState.ENTER_SUBMISSION_ID)

    if event is TransitionEvent.GO_BACK:
        if context.state is FlowState.VALIDATION_BUSY and context.validation_job_id:
            raise InvalidTransition("Cancel or finish the active validation before leaving this state.")
        if context.state is FlowState.ENTER_SUBMISSION_ID:
            return FlowContext(state=FlowState.START)
        if context.state in {FlowState.SUBMISSION_FOUND, FlowState.SUBMISSION_CLOSED}:
            return FlowContext(
                state=FlowState.ENTER_SUBMISSION_ID,
                submission_id=context.submission_id,
            )
        if context.state in {
            FlowState.UPLOAD_WORKBOOK,
            FlowState.VALIDATION_BUSY,
            FlowState.SERVICE_ERROR,
        } and context.submission:
            return replace(
                context,
                state=FlowState.SUBMISSION_FOUND,
                workbook_filename="",
                error="",
                validation_job_id="",
            )
        if context.state in {FlowState.SUCCEEDED, FlowState.NEEDS_CHANGES} and context.submission:
            return replace(
                context,
                state=FlowState.UPLOAD_WORKBOOK,
                workbook_filename="",
                error="",
                validation_job_id="",
            )

    if event is TransitionEvent.START_NOW and context.state is FlowState.START:
        return FlowContext(state=FlowState.ENTER_SUBMISSION_ID)

    if event is TransitionEvent.SUBMIT_SUBMISSION_ID and context.state is FlowState.ENTER_SUBMISSION_ID:
        if submission_id is not None and not isinstance(submission_id, str):
            return replace(context, error="The submission ID is not valid. Check the ID and try again.")
        cleaned_id = (submission_id or "").strip()
        if not cleaned_id:
            return replace(context, error="Enter your submission ID.")
        if len(cleaned_id) > 255 or any(ord(character) < 32 or ord(character) == 127 for character in cleaned_id):
            return replace(context, error="The submission ID is not valid. Check the ID and try again.")
        return replace(
            context,
            state=FlowState.LOOKING_UP_SUBMISSION,
            submission_id=cleaned_id,
            submission=None,
            workbook_filename="",
            error="",
            validation_job_id="",
        )

    if event is TransitionEvent.SUBMISSION_RESOLVED and context.state is FlowState.LOOKING_UP_SUBMISSION:
        if submission is None:
            raise ValueError("A resolved submission is required.")
        state = FlowState.SUBMISSION_FOUND if submission.status.lower() == "open" else FlowState.SUBMISSION_CLOSED
        return replace(context, state=state, submission=submission, error="")

    if event in {TransitionEvent.SUBMISSION_NOT_FOUND, TransitionEvent.LOOKUP_FAILED} and context.state is FlowState.LOOKING_UP_SUBMISSION:
        default_error = (
            "The submission ID is not valid. Check the ID and try again."
            if event is TransitionEvent.SUBMISSION_NOT_FOUND
            else "We could not look up this submission. Try again."
        )
        return replace(
            context,
            state=FlowState.ENTER_SUBMISSION_ID,
            submission=None,
            error=error or default_error,
        )

    if event is TransitionEvent.CONTINUE_TO_UPLOAD and context.state is FlowState.SUBMISSION_FOUND:
        return replace(context, state=FlowState.UPLOAD_WORKBOOK, error="")

    if event is TransitionEvent.SUBMIT_WORKBOOK and (
        context.state is FlowState.UPLOAD_WORKBOOK
        or (context.state is FlowState.VALIDATION_BUSY and not context.validation_job_id)
    ):
        if filename is not None and not isinstance(filename, str):
            return replace(context, error="Choose a valid Excel workbook (.xlsx) file.")
        if not filename:
            return replace(context, error="Select an Excel workbook (.xlsx) file.")
        if len(filename) > 255 or any(ord(character) < 32 or ord(character) == 127 for character in filename):
            return replace(context, error="Choose a valid Excel workbook (.xlsx) file.")
        if not filename.lower().endswith(".xlsx"):
            return replace(
                context,
                error="The Excel workbook (.xlsx) must have a .xlsx extension.",
            )
        return replace(
            context,
            state=FlowState.VALIDATING,
            workbook_filename=filename,
            error="",
            validation_job_id="",
        )

    if event is TransitionEvent.UPLOAD_REJECTED and context.state is FlowState.VALIDATING:
        return replace(
            context,
            state=FlowState.UPLOAD_WORKBOOK,
            validation_job_id="",
            error=error or "The uploaded file could not be opened as an Excel workbook.",
        )

    if (
        event is TransitionEvent.CANCEL_VALIDATION
        and context.state is FlowState.VALIDATION_BUSY
        and context.validation_job_id
    ):
        return replace(
            context,
            validation_job_id="",
            validation_started_at=0,
            validation_stage=CHECKING_WORKBOOKS,
            validation_estimated_seconds=0,
            error="The previous validation was cancelled. Select Check workbook to run your upload.",
        )

    if event is TransitionEvent.CANCEL_VALIDATION and context.state is FlowState.VALIDATING:
        return replace(
            context,
            state=FlowState.UPLOAD_WORKBOOK,
            workbook_filename="",
            validation_job_id="",
            error="",
        )

    if event is TransitionEvent.VALIDATION_BUSY and context.state is FlowState.VALIDATING:
        if active_job_id is not None and (
            not isinstance(active_job_id, str)
            or not active_job_id
            or len(active_job_id) > 255
            or _has_unsafe_text_character(active_job_id)
        ):
            raise ValueError("The active validation job identifier is invalid.")
        return replace(
            context,
            state=FlowState.VALIDATION_BUSY,
            validation_job_id=active_job_id or "",
            error=(
                "A validation is already running for your account. Wait for it to finish, then select Check workbook again."
                if not active_job_id
                else ""
            ),
        )

    if (
        event is TransitionEvent.BUSY_VALIDATION_FINISHED
        and context.state is FlowState.VALIDATION_BUSY
        and context.validation_job_id
    ):
        return replace(
            context,
            validation_job_id="",
            validation_started_at=0,
            validation_stage=CHECKING_WORKBOOKS,
            validation_estimated_seconds=0,
            error="The previous validation has finished. Select Check workbook to run your upload.",
        )

    if event is TransitionEvent.VALIDATION_SUCCEEDED and context.state is FlowState.VALIDATING:
        return replace(context, state=FlowState.SUCCEEDED, error="")

    if event is TransitionEvent.VALIDATION_HAS_ISSUES and context.state is FlowState.VALIDATING:
        return replace(context, state=FlowState.NEEDS_CHANGES, error="")

    if event is TransitionEvent.VALIDATION_FAILED and context.state is FlowState.VALIDATING:
        return replace(
            context,
            state=FlowState.SERVICE_ERROR,
            validation_job_id="",
            error=error or "We could not check this workbook. Try again.",
        )

    if event is TransitionEvent.RETRY_UPLOAD and context.state is FlowState.SERVICE_ERROR:
        return replace(
            context,
            state=FlowState.UPLOAD_WORKBOOK,
            workbook_filename="",
            validation_job_id="",
            error="",
        )

    if event is TransitionEvent.UPLOAD_CORRECTED_WORKBOOK and context.state is FlowState.NEEDS_CHANGES:
        return replace(
            context,
            state=FlowState.UPLOAD_WORKBOOK,
            workbook_filename="",
            validation_job_id="",
            error="",
        )

    raise InvalidTransition(f"Event {event.value!r} is not valid in state {context.state.value!r}.")
