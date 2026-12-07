"""Application use cases and demo-only ports for the first public flow slice."""

from __future__ import annotations

import base64
from dataclasses import dataclass
from io import BytesIO
from typing import Protocol
from zipfile import BadZipFile, ZipFile

from .state_machine import FlowContext, FlowState, Submission, TransitionEvent, transition


class SubmissionRepository(Protocol):
    def find(self, submission_id: str) -> Submission | None: ...


class WorkbookValidator(Protocol):
    def validate(self, filename: str, contents: str) -> None: ...


class DemoSubmissionRepository:
    """A single sample submission; replace with a configured repository adapter."""

    SAMPLE = Submission(
        submission_id="aaaa-bbbb-cccc-1234",
        process_name="Quarterly Data",
        period="2026 to 2027, Quarter 2",
        company_name="Anglian Water",
        template_filename="AFW_QD_demo.xlsx",
    )

    def find(self, submission_id: str) -> Submission | None:
        return self.SAMPLE if submission_id.casefold() == self.SAMPLE.submission_id.casefold() else None


class DemoWorkbookValidator:
    """Check that an XLSX package can be opened; this does not run DVS rules."""

    REQUIRED_PARTS = {"[Content_Types].xml", "xl/workbook.xml"}

    def validate(self, filename: str, contents: str) -> None:
        if not filename.lower().endswith(".xlsx"):
            raise ValueError("Select an Excel workbook (.xlsx) file.")
        try:
            encoded = contents.split(",", 1)[1] if "," in contents else contents
            workbook_bytes = base64.b64decode(encoded, validate=True)
            with ZipFile(BytesIO(workbook_bytes)) as workbook:
                if not self.REQUIRED_PARTS.issubset(workbook.namelist()):
                    raise ValueError
                if workbook.testzip() is not None:
                    raise ValueError
        except (ValueError, BadZipFile, IndexError):
            raise ValueError("The uploaded file could not be opened as an Excel workbook.") from None


@dataclass
class DemoPublicFlow:
    """Orchestrate flow actions through injectable repository and validator ports."""

    submissions: SubmissionRepository
    validator: WorkbookValidator

    def start(self, context: FlowContext | None = None) -> FlowContext:
        return transition(context or FlowContext(), TransitionEvent.START_NOW)

    def submit_submission_id(self, context: FlowContext, value: str | None) -> FlowContext:
        context = transition(context, TransitionEvent.SUBMIT_SUBMISSION_ID, submission_id=value)
        if context.state is not FlowState.LOOKING_UP_SUBMISSION:
            return context
        try:
            submission = self.submissions.find(context.submission_id)
        except Exception:
            return transition(context, TransitionEvent.LOOKUP_FAILED)
        if submission is None:
            return transition(context, TransitionEvent.SUBMISSION_NOT_FOUND)
        return transition(context, TransitionEvent.SUBMISSION_RESOLVED, submission=submission)

    def continue_to_upload(self, context: FlowContext) -> FlowContext:
        return transition(context, TransitionEvent.CONTINUE_TO_UPLOAD)

    def submit_workbook(self, context: FlowContext, filename: str | None, contents: str | None) -> FlowContext:
        if context.state is FlowState.SERVICE_ERROR:
            context = transition(context, TransitionEvent.RETRY_UPLOAD)
        if not contents:
            return transition(context, TransitionEvent.SUBMIT_WORKBOOK, filename=None)
        context = transition(context, TransitionEvent.SUBMIT_WORKBOOK, filename=filename)
        if context.state is not FlowState.VALIDATING:
            return context
        try:
            self.validator.validate(context.workbook_filename, contents)
        except ValueError as exc:
            return transition(context, TransitionEvent.UPLOAD_REJECTED, error=str(exc))
        except Exception:
            return transition(context, TransitionEvent.VALIDATION_FAILED)
        return transition(context, TransitionEvent.VALIDATION_SUCCEEDED)

