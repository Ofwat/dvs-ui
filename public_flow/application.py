"""Managed public-flow use cases and local sample infrastructure adapters."""

from __future__ import annotations

import base64
import logging
from dataclasses import dataclass, replace
from time import time
from typing import Protocol
from uuid import uuid4

from application.basic_validation import BasicValidationApplication, estimate_validation_seconds
from application.basic_validation_models import (
    DEFAULT_BASIC_CHECKS,
    BasicValidationBusyError,
    BasicValidationInputError,
    BasicValidationPoll,
    BasicValidationResult,
    BasicValidationRequest,
)
from .demo_template import build_demo_template
from .state_machine import FlowContext, FlowState, Submission, TransitionEvent, transition


_LOGGER = logging.getLogger(__name__)
_POLL_RETRY_MESSAGE = (
    "We are having trouble checking validation progress. We will keep trying. "
    "You can cancel the validation if needed."
)


class SubmissionRepository(Protocol):
    """Lookup port implemented by the configured-submission adapter."""

    def find(self, owner_id: str, submission_id: str, company_id: str = "", submitter_email: str = "") -> Submission | None: ...
    def record_company_login(self, owner_id: str, submission_id: str, company_id: str, submitter_email: str) -> None: ...


class TemplateRepository(Protocol):
    """Read port for the template version assigned to a submission."""

    def get(self, owner_id: str, template_filename: str, company_id: str = "", submission_id: str = "") -> bytes: ...


class SampleSubmissionRepository:
    """Explicit test fixture; the application composition does not use this repository."""

    SAMPLE = Submission(
        submission_id="aaaa-bbbb-cccc-1234",
        process_name="Quarterly Data",
        period="2026 to 2027, Quarter 2",
        company_name="Anglian Water",
        template_filename="AFW_QD_template.xlsx",
    )
    CLOSED_SAMPLE = Submission(
        submission_id="dddd-eeee-ffff-2343",
        process_name="Quarterly Data",
        period="2025 to 2026 Q2",
        company_name="Anglian Water",
        template_filename="AFW_QD_template.xlsx",
        status="closed",
    )

    def find(self, owner_id: str, submission_id: str, company_id: str = "", submitter_email: str = "") -> Submission | None:
        candidates = (self.SAMPLE, self.CLOSED_SAMPLE)
        return next(
            (item for item in candidates if submission_id.strip().casefold() == item.submission_id.casefold()),
            None,
        )

    def record_company_login(self, owner_id: str, submission_id: str, company_id: str, submitter_email: str) -> None:
        """The sample repository has no persisted activity metadata."""
        return None


class SampleTemplateRepository:
    """Generate a template fixture for unit tests only."""

    def get(self, owner_id: str, template_filename: str, company_id: str = "", submission_id: str = "") -> bytes:
        if template_filename != SampleSubmissionRepository.SAMPLE.template_filename:
            raise FileNotFoundError("The configured workbook template could not be found.")
        return build_demo_template()


@dataclass
class ManagedPublicFlow:
    """Coordinate the public flow through submission, template and validation APIs."""

    submissions: SubmissionRepository
    templates: TemplateRepository
    validation: BasicValidationApplication

    def start(
        self,
        context: FlowContext | None = None,
        owner_id: str | None = None,
    ) -> FlowContext:
        context = context or FlowContext()
        if context.state is FlowState.VALIDATING or (
            context.state is FlowState.VALIDATION_BUSY and context.validation_job_id
        ):
            if not owner_id:
                return context
            context = self.cancel_validation(context, owner_id)
            if context.state in {FlowState.VALIDATING, FlowState.VALIDATION_BUSY} and context.validation_job_id:
                return context
        if context.state is not FlowState.START:
            context = FlowContext()
        return transition(context, TransitionEvent.START_NOW)

    def start_admin_test(self, owner_id: str, submission_id: str, company_id: str) -> FlowContext:
        """Start the public submission journey with an admin-selected company."""
        submission = self.submissions.find(owner_id, submission_id, company_id)
        if submission is None:
            raise LookupError("The configured submission or company could not be found.")
        return FlowContext(
            state=FlowState.SUBMISSION_FOUND,
            submission_id=submission.submission_id,
            submission=submission,
            admin_test=True,
        )

    def go_back(self, context: FlowContext, owner_id: str) -> FlowContext:
        """Move back and cancel this user's active validation before leaving it."""
        if context.state is FlowState.VALIDATING or (
            context.state is FlowState.VALIDATION_BUSY and context.validation_job_id
        ):
            return self.cancel_validation(context, owner_id)
        updated = transition(context, TransitionEvent.GO_BACK)
        if updated.state is FlowState.UPLOAD_WORKBOOK:
            return replace(updated, validation_operation_id=uuid4().hex)
        return updated

    def find_submission(
        self,
        context: FlowContext,
        owner_id: str,
        submission_id: str | None,
        submitter_email: str = "",
    ) -> FlowContext:
        context = transition(context, TransitionEvent.SUBMIT_SUBMISSION_ID, submission_id=submission_id)
        if context.state is not FlowState.LOOKING_UP_SUBMISSION:
            return context
        try:
            submission = self.submissions.find(owner_id, context.submission_id, submitter_email=submitter_email)
        except Exception:
            return transition(context, TransitionEvent.LOOKUP_FAILED)
        if submission is None:
            return transition(context, TransitionEvent.SUBMISSION_NOT_FOUND)
        return transition(context, TransitionEvent.SUBMISSION_RESOLVED, submission=submission)

    def record_submission_login(self, context: FlowContext, owner_id: str, submitter_email: str) -> None:
        """Record a verified submitter's successful lookup for company activity metadata."""
        if context.state not in {FlowState.SUBMISSION_FOUND, FlowState.SUBMISSION_CLOSED} or context.submission is None:
            return
        self.submissions.record_company_login(
            owner_id,
            context.submission.submission_id,
            context.submission.company_id,
            submitter_email,
        )

    def get_template(
        self,
        owner_id: str,
        submission_id: str,
        company_id: str = "",
        submitter_email: str = "",
    ) -> tuple[str, bytes]:
        submission = self.submissions.find(owner_id, submission_id, company_id, submitter_email)
        if submission is None:
            raise LookupError("The submission could not be found.")
        return submission.template_filename, self.templates.get(owner_id, submission.template_filename, company_id or submission.company_id, submission_id)

    def can_access_configured_company(
        self,
        owner_id: str,
        submission_id: str,
        company_id: str,
        submitter_email: str,
    ) -> bool:
        """Confirm a configured company context against the caller's trusted email."""
        if not company_id or not submitter_email:
            return False
        return self.submissions.find(
            owner_id,
            submission_id,
            company_id=company_id,
            submitter_email=submitter_email,
        ) is not None

    def refresh_context_submission(
        self,
        context: FlowContext,
        owner_id: str,
        submitter_email: str = "",
        *,
        administrator: bool = False,
    ) -> FlowContext:
        """Replace browser-supplied submission details with repository data.

        Dash's session store is client-controlled. It may carry navigation state,
        but must never decide which template or checks the validator uses.
        """
        if context.submission is None:
            return context
        submission_id = context.submission_id or context.submission.submission_id
        company_id = context.submission.company_id
        submission = self.submissions.find(
            owner_id,
            submission_id,
            company_id=company_id,
            submitter_email="" if administrator else submitter_email,
        )
        if submission is None or (company_id and submission.company_id != company_id):
            raise LookupError("The submission could not be found.")
        refreshed = replace(context, submission_id=submission.submission_id, submission=submission)
        if refreshed.state in {
            FlowState.SUBMISSION_FOUND,
            FlowState.SUBMISSION_CLOSED,
            FlowState.UPLOAD_WORKBOOK,
            FlowState.SERVICE_ERROR,
        }:
            if submission.status.casefold() != "open":
                return replace(
                    refreshed,
                    state=FlowState.SUBMISSION_CLOSED,
                    workbook_filename="",
                    validation_job_id="",
                    error="",
                )
            if refreshed.state is FlowState.SUBMISSION_CLOSED:
                return replace(refreshed, state=FlowState.SUBMISSION_FOUND)
        return refreshed

    def continue_to_upload(self, context: FlowContext) -> FlowContext:
        updated = transition(context, TransitionEvent.CONTINUE_TO_UPLOAD)
        if updated.state is FlowState.UPLOAD_WORKBOOK:
            return replace(updated, validation_operation_id=uuid4().hex)
        return updated

    def submit_workbook(
        self,
        context: FlowContext,
        owner_id: str,
        filename: str | None,
        contents: str | None,
    ) -> FlowContext:
        if context.state is FlowState.SERVICE_ERROR:
            context = transition(context, TransitionEvent.RETRY_UPLOAD)
            context = replace(context, validation_operation_id=uuid4().hex)
        elif not context.validation_operation_id:
            # Migrate older browser state into a stable request token. Current
            # flows create this token when the user enters the upload screen.
            context = replace(context, validation_operation_id=uuid4().hex)
        context = transition(context, TransitionEvent.SUBMIT_WORKBOOK, filename=filename)
        if context.state is not FlowState.VALIDATING:
            return context
        if not contents:
            return transition(
                context,
                TransitionEvent.UPLOAD_REJECTED,
                error="Choose the Excel workbook you want to check.",
            )
        if context.submission is None:
            return transition(
                context,
                TransitionEvent.VALIDATION_FAILED,
                error="We could not find this submission. Enter its ID again and try again.",
            )

        try:
            template_filename = context.submission.template_filename
            template_bytes = self.templates.get(owner_id, template_filename, context.submission.company_id, context.submission.submission_id)
            template_contents = (
                "data:application/vnd.openxmlformats-officedocument.spreadsheetml.sheet;base64,"
                + base64.b64encode(template_bytes).decode("ascii")
            )
            request = BasicValidationRequest(
                candidate_contents=contents,
                candidate_filename=filename,
                template_contents=template_contents,
                template_filename=template_filename,
                selected_checks=context.submission.selected_checks or DEFAULT_BASIC_CHECKS,
            )
            job_id = self.validation.start(
                owner_id,
                request,
                operation_id=context.validation_operation_id,
            )
        except BasicValidationInputError as exc:
            return transition(context, TransitionEvent.UPLOAD_REJECTED, error=str(exc))
        except BasicValidationBusyError as exc:
            updated = transition(
                context,
                TransitionEvent.VALIDATION_BUSY,
                active_job_id=exc.active_job_id,
            )
            if exc.active_job_id:
                return replace(
                    updated,
                    validation_started_at=int(time()),
                    validation_estimated_seconds=estimate_validation_seconds(request),
                )
            return replace(
                updated,
                error="The validation service is busy. Wait for another check to finish, then select Check workbook again.",
            )
        except Exception:
            return transition(context, TransitionEvent.VALIDATION_FAILED)

        return replace(
            context,
            validation_job_id=job_id,
            validation_started_at=int(time()),
            validation_estimated_seconds=estimate_validation_seconds(request),
        )

    def poll_validation(self, context: FlowContext, owner_id: str) -> FlowContext:
        if context.state not in {FlowState.VALIDATING, FlowState.VALIDATION_BUSY} or not context.validation_job_id:
            return context
        try:
            poll = self.validation.poll(owner_id, context.validation_job_id)
        except Exception as exc:
            # A transport failure is not authoritative job completion. Keep the
            # job identity so the next scheduled poll can recover without
            # orphaning the worker or allowing a duplicate validation.
            log_poll_error = _LOGGER.warning if context.error != _POLL_RETRY_MESSAGE else _LOGGER.debug
            log_poll_error("Managed validation status poll failed (%s)", type(exc).__name__)
            return replace(context, error=_POLL_RETRY_MESSAGE)
        return self._context_for_poll(context, poll)

    @staticmethod
    def _context_for_poll(context: FlowContext, poll: BasicValidationPoll) -> FlowContext:
        """Apply one authoritative job poll to the flow state."""
        if context.state is FlowState.VALIDATION_BUSY:
            if poll.complete:
                return transition(context, TransitionEvent.BUSY_VALIDATION_FINISHED)
            return replace(context, error="", validation_stage=poll.stage)
        if not poll.complete:
            return replace(context, error="", validation_stage=poll.stage)
        if poll.error is not None:
            if poll.error.code == "cancelled":
                updated = transition(context, TransitionEvent.CANCEL_VALIDATION)
                if updated.state is FlowState.UPLOAD_WORKBOOK:
                    return replace(updated, validation_operation_id=uuid4().hex)
                return updated
            if poll.error.code == "input_error":
                updated = transition(
                    context,
                    TransitionEvent.UPLOAD_REJECTED,
                    error=poll.error.message,
                )
                return replace(updated, validation_operation_id=uuid4().hex)
            updated = transition(
                context,
                TransitionEvent.VALIDATION_FAILED,
                error=poll.error.message
                or "We could not check this workbook. Upload it again and try again.",
            )
            return replace(updated, validation_operation_id=uuid4().hex)
        if poll.result is None:
            updated = transition(context, TransitionEvent.VALIDATION_FAILED)
            return replace(updated, validation_operation_id=uuid4().hex)
        status = poll.result.status
        event = TransitionEvent.VALIDATION_SUCCEEDED if status == "passed" else TransitionEvent.VALIDATION_HAS_ISSUES
        return replace(
            transition(context, event),
            validation_operation_id=uuid4().hex,
        )

    def cancel_validation(self, context: FlowContext, owner_id: str) -> FlowContext:
        """Cancel only this owner's active job, resolving completion races by polling."""
        if context.state not in {FlowState.VALIDATING, FlowState.VALIDATION_BUSY} or not context.validation_job_id:
            return context
        try:
            cancelled = self.validation.cancel(owner_id, context.validation_job_id)
        except Exception as exc:
            _LOGGER.warning("Managed validation cancellation failed (%s)", type(exc).__name__)
            return replace(context, error=_POLL_RETRY_MESSAGE)
        if not cancelled:
            try:
                poll = self.validation.poll(owner_id, context.validation_job_id)
            except Exception as exc:
                _LOGGER.warning("Managed validation status poll failed (%s)", type(exc).__name__)
                return replace(context, error=_POLL_RETRY_MESSAGE)
            return self._context_for_poll(context, poll)
        updated = transition(context, TransitionEvent.CANCEL_VALIDATION)
        if updated.state is FlowState.UPLOAD_WORKBOOK:
            return replace(updated, validation_operation_id=uuid4().hex)
        return updated

    def recover_unavailable_submission(self, context: FlowContext, owner_id: str) -> FlowContext:
        """Stop a validation and clear session state after its configured access is revoked."""
        if context.state in {FlowState.VALIDATING, FlowState.VALIDATION_BUSY} and context.validation_job_id:
            stopped = self.cancel_validation(context, owner_id)
            if stopped.state in {FlowState.VALIDATING, FlowState.VALIDATION_BUSY} and stopped.validation_job_id:
                _LOGGER.warning(
                    "Validation could not be stopped after submission access was revoked",
                    extra={"job_id": context.validation_job_id},
                )
        return transition(context, TransitionEvent.SUBMISSION_ACCESS_REVOKED)

    def get_validation_result(self, owner_id: str, job_id: str) -> BasicValidationResult | None:
        """Read a completed, owner-scoped result through the validation API."""
        poll = self.validation.poll(owner_id, job_id)
        return poll.result if poll.complete and poll.error is None else None
