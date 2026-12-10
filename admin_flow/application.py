from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol
from uuid import uuid4

from services.identity.models import Principal

from .models import (
    AdminAccessDenied,
    AdminConflict,
    AdminNotFound,
    AdminValidationError,
    CompanyConfig,
    SubmissionConfig,
    SubmissionDraft,
)


AVAILABLE_CHECKS = (
    "formula_difference",
    "sheet_structure",
    "formula_error",
    "unexpected_formula",
)


class AdminConfigurationRepository(Protocol):
    def list_submissions(self) -> tuple[SubmissionConfig, ...]: ...
    def get_submission(self, submission_id: str) -> SubmissionConfig | None: ...
    def create_draft(self, owner_id: str) -> SubmissionDraft: ...
    def get_draft(self, owner_id: str, draft_id: str) -> SubmissionDraft | None: ...
    def update_draft_details(self, owner_id: str, draft_id: str, version: int, process_name: str, period: str) -> SubmissionDraft: ...
    def save_draft_rules(self, owner_id: str, draft_id: str, version: int, filename: str, contents: bytes) -> SubmissionDraft: ...
    def save_draft_checks(self, owner_id: str, draft_id: str, version: int, checks: tuple[str, ...]) -> SubmissionDraft: ...
    def add_draft_company(self, owner_id: str, draft_id: str, version: int, name: str, email_pattern: str, filename: str, contents: bytes) -> SubmissionDraft: ...
    def create_submission(self, owner_id: str, draft_id: str, version: int, idempotency_key: str) -> SubmissionConfig: ...
    def update_submission(self, actor_id: str, submission_id: str, version: int, *, status: str, checks: tuple[str, ...], rules: tuple[str, bytes] | None) -> SubmissionConfig: ...
    def update_company(self, actor_id: str, submission_id: str, company_id: str, version: int, *, name: str, email_pattern: str, template: tuple[str, bytes] | None) -> SubmissionConfig: ...
    def remove_company(self, actor_id: str, submission_id: str, company_id: str, version: int) -> SubmissionConfig: ...
    def get_template(self, submission_id: str, company_id: str) -> tuple[str, bytes]: ...
    def discard_draft(self, owner_id: str, draft_id: str) -> None: ...
    def add_company_to_submission(self, actor_id: str, submission_id: str, version: int, name: str, email_pattern: str, filename: str, contents: bytes) -> SubmissionConfig: ...
    def get_rules_file(self, submission_id: str) -> tuple[str, bytes]: ...


class AdminConfigurationFileValidationPort(Protocol):
    def validate_rules(self, contents: bytes) -> None: ...
    def validate_template(self, contents: bytes) -> None: ...


@dataclass
class AdminManagementApplication:
    repository: AdminConfigurationRepository
    file_validator: AdminConfigurationFileValidationPort

    @staticmethod
    def _authorize(actor: Principal) -> str:
        if not actor or actor.role != "admin":
            raise AdminAccessDenied("Administrator access is required.")
        return actor.subject

    @staticmethod
    def _required(value: str | None, field: str, label: str, limit: int = 200) -> str:
        value = (value or "").strip()
        if not value:
            raise AdminValidationError({field: f"Enter {label}."})
        if len(value) > limit:
            raise AdminValidationError({field: f"{label.capitalize()} must be {limit} characters or fewer."})
        return value

    @staticmethod
    def _checks(checks: tuple[str, ...]) -> tuple[str, ...]:
        clean = tuple(dict.fromkeys(checks))
        if not clean or any(item not in AVAILABLE_CHECKS for item in clean):
            raise AdminValidationError({"checks": "Select at least one valid validation check."})
        return clean

    def list_submissions(self, actor: Principal) -> tuple[SubmissionConfig, ...]:
        self._authorize(actor)
        return self.repository.list_submissions()

    def get_submission(self, actor: Principal, submission_id: str) -> SubmissionConfig:
        self._authorize(actor)
        item = self.repository.get_submission(submission_id)
        if item is None:
            raise AdminNotFound("The submission could not be found.")
        return item

    def start_draft(self, actor: Principal) -> SubmissionDraft:
        return self.repository.create_draft(self._authorize(actor))

    def get_draft(self, actor: Principal, draft_id: str) -> SubmissionDraft:
        item = self.repository.get_draft(self._authorize(actor), draft_id)
        if item is None:
            raise AdminNotFound("The draft could not be found.")
        return item

    def save_details(self, actor: Principal, draft_id: str, version: int, process_name: str, period: str) -> SubmissionDraft:
        owner_id = self._authorize(actor)
        process_name = self._required(process_name, "process_name", "a process name")
        period = self._required(period, "period", "a submission period")
        return self.repository.update_draft_details(owner_id, draft_id, version, process_name, period)

    def save_rules(self, actor: Principal, draft_id: str, version: int, filename: str, contents: bytes) -> SubmissionDraft:
        owner_id = self._authorize(actor)
        if not filename.lower().endswith((".yaml", ".yml")) or not contents:
            raise AdminValidationError({"rules": "Upload a non-empty YAML file (.yaml or .yml)."})
        if len(contents) > 10 * 1024 * 1024:
            raise AdminValidationError({"rules": "The rules file must be smaller than 10 MB."})
        try:
            self.file_validator.validate_rules(contents)
        except ValueError as exc:
            raise AdminValidationError({"rules": str(exc)}) from exc
        return self.repository.save_draft_rules(owner_id, draft_id, version, filename, contents)

    def save_checks(self, actor: Principal, draft_id: str, version: int, checks: tuple[str, ...]) -> SubmissionDraft:
        return self.repository.save_draft_checks(self._authorize(actor), draft_id, version, self._checks(checks))

    def add_company(self, actor: Principal, draft_id: str, version: int, name: str, email_pattern: str, filename: str, contents: bytes) -> SubmissionDraft:
        owner_id = self._authorize(actor)
        name = self._required(name, "company_name", "a company name")
        email_pattern = self._required(email_pattern, "email_pattern", "an email address or domain")
        if not filename.lower().endswith(".xlsx") or not contents:
            raise AdminValidationError({"template": "Upload an Excel template (.xlsx)."})
        if len(contents) > 100 * 1024 * 1024:
            raise AdminValidationError({"template": "The template must be smaller than 100 MB."})
        try:
            self.file_validator.validate_template(contents)
        except ValueError as exc:
            raise AdminValidationError({"template": str(exc)}) from exc
        try:
            return self.repository.add_draft_company(owner_id, draft_id, version, name, email_pattern, filename, contents)
        except ValueError as exc:
            raise AdminValidationError({"company_name": str(exc)}) from exc

    def add_submission_company(self, actor: Principal, submission_id: str, version: int, name: str, email_pattern: str, filename: str, contents: bytes) -> SubmissionConfig:
        actor_id = self._authorize(actor)
        name = self._required(name, "company_name", "a company name")
        email_pattern = self._required(email_pattern, "email_pattern", "an email address or domain")
        if not filename.lower().endswith(".xlsx") or not contents:
            raise AdminValidationError({"template": "Upload an Excel template (.xlsx)."})
        if len(contents) > 100 * 1024 * 1024:
            raise AdminValidationError({"template": "The template must be smaller than 100 MB."})
        try:
            self.file_validator.validate_template(contents)
        except ValueError as exc:
            raise AdminValidationError({"template": str(exc)}) from exc
        try:
            return self.repository.add_company_to_submission(actor_id, submission_id, version, name, email_pattern, filename, contents)
        except ValueError as exc:
            raise AdminValidationError({"company_name": str(exc)}) from exc

    def create_submission(self, actor: Principal, draft_id: str, version: int, idempotency_key: str | None = None) -> SubmissionConfig:
        owner_id = self._authorize(actor)
        draft = self.get_draft(actor, draft_id)
        if not draft.process_name or not draft.period:
            raise AdminValidationError({"details": "Enter the process name and submission period."})
        if not draft.has_rules or not draft.selected_checks or not draft.companies:
            raise AdminValidationError({"configuration": "Upload rules, select checks and add at least one company."})
        try:
            return self.repository.create_submission(owner_id, draft_id, version, idempotency_key or uuid4().hex)
        except ValueError as exc:
            raise AdminValidationError({"configuration": str(exc)}) from exc

    def update_submission(self, actor: Principal, submission_id: str, version: int, status: str, checks: tuple[str, ...], rules_filename: str | None = None, rules_contents: bytes | None = None) -> SubmissionConfig:
        self._authorize(actor)
        if status not in {"open", "closed"}:
            raise AdminValidationError({"status": "Choose Open or Closed."})
        rules = None
        if rules_filename or rules_contents:
            if not rules_filename or not rules_filename.lower().endswith((".yaml", ".yml")) or not rules_contents:
                raise AdminValidationError({"rules": "Upload a non-empty YAML file (.yaml or .yml)."})
            if len(rules_contents) > 10 * 1024 * 1024:
                raise AdminValidationError({"rules": "The rules file must be smaller than 10 MB."})
            try:
                self.file_validator.validate_rules(rules_contents)
            except ValueError as exc:
                raise AdminValidationError({"rules": str(exc)}) from exc
            rules = (rules_filename, rules_contents)
        try:
            return self.repository.update_submission(self._authorize(actor), submission_id, version, status=status, checks=self._checks(checks), rules=rules)
        except KeyError as exc:
            raise AdminNotFound("The submission could not be found.") from exc

    def update_company(self, actor: Principal, submission_id: str, company_id: str, version: int, name: str, email_pattern: str, filename: str | None = None, contents: bytes | None = None) -> SubmissionConfig:
        self._authorize(actor)
        name = self._required(name, "company_name", "a company name")
        email_pattern = self._required(email_pattern, "email_pattern", "an email address or domain")
        template = None
        if filename or contents:
            if not filename or not filename.lower().endswith(".xlsx") or not contents:
                raise AdminValidationError({"template": "Upload an Excel template (.xlsx)."})
            template = (filename, contents)
            if len(contents) > 100 * 1024 * 1024:
                raise AdminValidationError({"template": "The template must be smaller than 100 MB."})
            try:
                self.file_validator.validate_template(contents)
            except ValueError as exc:
                raise AdminValidationError({"template": str(exc)}) from exc
        try:
            return self.repository.update_company(self._authorize(actor), submission_id, company_id, version, name=name, email_pattern=email_pattern, template=template)
        except KeyError as exc:
            raise AdminNotFound("The company could not be found.") from exc
        except ValueError as exc:
            raise AdminValidationError({"company_name": str(exc)}) from exc

    def remove_company(self, actor: Principal, submission_id: str, company_id: str, version: int) -> SubmissionConfig:
        self._authorize(actor)
        try:
            return self.repository.remove_company(self._authorize(actor), submission_id, company_id, version)
        except KeyError as exc:
            raise AdminNotFound("The company could not be found.") from exc
        except ValueError as exc:
            raise AdminValidationError({"company_name": str(exc)}) from exc

    def get_template(self, actor: Principal, submission_id: str, company_id: str) -> tuple[str, bytes]:
        self._authorize(actor)
        try:
            return self.repository.get_template(submission_id, company_id)
        except KeyError as exc:
            raise AdminNotFound("The configured template could not be found.") from exc

    def get_rules_file(self, actor: Principal, submission_id: str) -> tuple[str, bytes]:
        self._authorize(actor)
        try:
            return self.repository.get_rules_file(submission_id)
        except KeyError as exc:
            raise AdminNotFound("The configured rules file could not be found.") from exc

    def discard_draft(self, actor: Principal, draft_id: str) -> None:
        self.repository.discard_draft(self._authorize(actor), draft_id)

