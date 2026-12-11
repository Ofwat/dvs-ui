from __future__ import annotations

from dataclasses import dataclass
import re
from typing import Protocol
from uuid import uuid4
from pathlib import PurePosixPath, PureWindowsPath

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


def email_matches_pattern(email: str, pattern: str) -> bool:
    """Match a verified email against an admin-configured exact address or domain."""
    if not isinstance(email, str) or not isinstance(pattern, str):
        return False
    address = email.strip()
    if address.count("@") != 1:
        return False
    local_part, domain = address.rsplit("@", 1)
    if not local_part or not domain:
        return False
    configured = pattern.strip()
    exact_local_part = None
    if configured.startswith("*@"):
        configured = configured[2:]
    elif "@" in configured:
        configured_local, configured_domain = configured.rsplit("@", 1)
        if not configured_local:
            return False
        exact_local_part = configured_local
        configured = configured_domain
    try:
        normalized_domain = domain.encode("idna").decode("ascii").casefold()
        configured_domain = configured.encode("idna").decode("ascii").casefold()
    except UnicodeError:
        return False
    return normalized_domain == configured_domain and (
        exact_local_part is None or local_part.casefold() == exact_local_part.casefold()
    )


class AdminConfigurationRepository(Protocol):
    def list_submissions(self) -> tuple[SubmissionConfig, ...]: ...
    def get_submission(self, submission_id: str) -> SubmissionConfig | None: ...
    def record_company_login(self, submission_id: str, company_id: str) -> None: ...
    def create_draft(self, owner_id: str) -> SubmissionDraft: ...
    def get_draft(self, owner_id: str, draft_id: str) -> SubmissionDraft | None: ...
    def update_draft_details(self, owner_id: str, draft_id: str, version: int, process_name: str, period: str) -> SubmissionDraft: ...
    def complete_draft_rules_step(self, owner_id: str, draft_id: str, version: int) -> SubmissionDraft: ...
    def save_draft_rules(self, owner_id: str, draft_id: str, version: int, filename: str | None, contents: bytes | None) -> SubmissionDraft: ...
    def save_draft_checks(self, owner_id: str, draft_id: str, version: int, checks: tuple[str, ...]) -> SubmissionDraft: ...
    def add_draft_company(self, owner_id: str, draft_id: str, version: int, name: str, email_pattern: str, filename: str, contents: bytes) -> SubmissionDraft: ...
    def create_submission(self, owner_id: str, draft_id: str, version: int, idempotency_key: str) -> SubmissionConfig: ...
    def update_submission(self, actor_id: str, submission_id: str, version: int, *, process_name: str, period: str, status: str, checks: tuple[str, ...], rules: tuple[str, bytes] | None) -> SubmissionConfig: ...
    def remove_submission(self, actor_id: str, submission_id: str, version: int) -> None: ...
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
        if value is None:
            value = ""
        if not isinstance(value, str):
            raise AdminValidationError({field: f"Enter {label} using text only."})
        value = value.strip()
        if not value:
            raise AdminValidationError({field: f"Enter {label}."})
        if len(value) > limit:
            raise AdminValidationError({field: f"{label.capitalize()} must be {limit} characters or fewer."})
        if any(ord(char) < 32 or ord(char) == 127 for char in value):
            raise AdminValidationError({field: f"{label.capitalize()} cannot contain control characters."})
        return value

    @staticmethod
    def _required_fields(fields: dict[str, tuple[str | None, str]]) -> dict[str, str]:
        values: dict[str, str] = {}
        errors: dict[str, str] = {}
        for key, (value, label) in fields.items():
            try:
                values[key] = AdminManagementApplication._required(value, key, label)
            except AdminValidationError as exc:
                errors.update(exc.errors)
        if errors:
            raise AdminValidationError(errors)
        return values

    @staticmethod
    def _email_pattern(value: str | None) -> str:
        pattern = AdminManagementApplication._required(value, "email_pattern", "an email address or domain", 254)
        invalid = {"email_pattern": "Enter a valid email address, domain or *@domain pattern."}
        if any(char.isspace() for char in pattern) or pattern.count("*") > 1:
            raise AdminValidationError(invalid)
        if pattern.startswith("*@"):
            domain = pattern[2:]
        elif "@" in pattern:
            if pattern.count("@") != 1:
                raise AdminValidationError(invalid)
            local, domain = pattern.rsplit("@", 1)
            if (
                not local or len(local) > 64 or local.startswith(".") or local.endswith(".") or ".." in local
                or not re.fullmatch(r"[A-Za-z0-9.!#$%&'*+/=?^_`{|}~-]+", local)
            ):
                raise AdminValidationError(invalid)
        else:
            domain = pattern
        try:
            ascii_domain = domain.encode("idna").decode("ascii")
        except UnicodeError as exc:
            raise AdminValidationError(invalid) from exc
        labels = ascii_domain.split(".")
        if (
            len(ascii_domain) > 253 or len(labels) < 2
            or any(not re.fullmatch(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?", label) for label in labels)
        ):
            raise AdminValidationError(invalid)
        return pattern

    @staticmethod
    def _company_fields(name: str | None, email_pattern: str | None) -> tuple[str, str]:
        errors: dict[str, str] = {}
        try:
            clean_name = AdminManagementApplication._required(name, "company_name", "a company name")
        except AdminValidationError as exc:
            clean_name = ""
            errors.update(exc.errors)
        try:
            clean_pattern = AdminManagementApplication._email_pattern(email_pattern)
        except AdminValidationError as exc:
            clean_pattern = ""
            errors.update(exc.errors)
        if errors:
            raise AdminValidationError(errors)
        return clean_name, clean_pattern

    @staticmethod
    def _filename(value: str | None, field: str, extensions: tuple[str, ...]) -> str:
        if not isinstance(value, str):
            raise AdminValidationError({field: "Choose a file with an accepted filename."})
        filename = value.strip()
        if (
            not filename or len(filename) > 255
            or any(ord(char) < 32 or ord(char) == 127 for char in filename)
            or "/" in filename or "\\" in filename
            or PurePosixPath(filename).name != filename or PureWindowsPath(filename).name != filename
            or not filename.casefold().endswith(extensions)
        ):
            accepted = ", ".join(extensions)
            raise AdminValidationError({field: f"Choose a file with one of these extensions: {accepted}."})
        return filename

    @staticmethod
    def _file_contents(contents: bytes | None, field: str, limit: int, label: str) -> bytes:
        if not isinstance(contents, bytes) or not contents:
            raise AdminValidationError({field: f"Upload a non-empty {label}."})
        if len(contents) > limit:
            raise AdminValidationError({field: f"The {label} must be {limit // (1024 * 1024)} MB or smaller."})
        return contents

    @staticmethod
    def _checks(checks: tuple[str, ...]) -> tuple[str, ...]:
        if not isinstance(checks, (tuple, list)) or any(not isinstance(item, str) for item in checks):
            raise AdminValidationError({"checks": "Select at least one valid validation check."})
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
        fields = self._required_fields({"process_name": (process_name, "a process name"), "period": (period, "a submission period")})
        try:
            return self.repository.update_draft_details(owner_id, draft_id, version, fields["process_name"], fields["period"])
        except KeyError as exc:
            raise AdminNotFound("The draft could not be found or has expired.") from exc

    def complete_rules_step(self, actor: Principal, draft_id: str, version: int, filename: str | None = None, contents: bytes | None = None) -> SubmissionDraft:
        owner_id = self._authorize(actor)
        if filename is None and contents is None:
            try:
                return self.repository.complete_draft_rules_step(owner_id, draft_id, version)
            except KeyError as exc:
                raise AdminNotFound("The draft could not be found or has expired.") from exc
        filename = self._filename(filename, "rules", (".yaml", ".yml"))
        contents = self._file_contents(contents, "rules", 10 * 1024 * 1024, "YAML file")
        try:
            self.file_validator.validate_rules(contents)
        except ValueError as exc:
            raise AdminValidationError({"rules": str(exc)}) from exc
        try:
            return self.repository.save_draft_rules(owner_id, draft_id, version, filename, contents)
        except KeyError as exc:
            raise AdminNotFound("The draft could not be found or has expired.") from exc

    def save_checks(self, actor: Principal, draft_id: str, version: int, checks: tuple[str, ...]) -> SubmissionDraft:
        try:
            return self.repository.save_draft_checks(self._authorize(actor), draft_id, version, self._checks(checks))
        except KeyError as exc:
            raise AdminNotFound("The draft could not be found or has expired.") from exc

    def add_company(self, actor: Principal, draft_id: str, version: int, name: str, email_pattern: str, filename: str, contents: bytes) -> SubmissionDraft:
        owner_id = self._authorize(actor)
        name, email_pattern = self._company_fields(name, email_pattern)
        filename = self._filename(filename, "template", (".xlsx",))
        contents = self._file_contents(contents, "template", 100 * 1024 * 1024, "Excel template")
        try:
            self.file_validator.validate_template(contents)
        except ValueError as exc:
            raise AdminValidationError({"template": str(exc)}) from exc
        try:
            return self.repository.add_draft_company(owner_id, draft_id, version, name, email_pattern, filename, contents)
        except ValueError as exc:
            raise AdminValidationError({"company_name": str(exc)}) from exc
        except KeyError as exc:
            raise AdminNotFound("The draft could not be found or has expired.") from exc

    def add_submission_company(self, actor: Principal, submission_id: str, version: int, name: str, email_pattern: str, filename: str, contents: bytes) -> SubmissionConfig:
        actor_id = self._authorize(actor)
        name, email_pattern = self._company_fields(name, email_pattern)
        filename = self._filename(filename, "template", (".xlsx",))
        contents = self._file_contents(contents, "template", 100 * 1024 * 1024, "Excel template")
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
        key = idempotency_key if idempotency_key is not None else uuid4().hex
        if not isinstance(key, str) or not key.strip() or len(key) > 200 or any(ord(char) < 32 for char in key):
            raise AdminValidationError({"configuration": "The create request could not be identified. Reload the page and try again."})
        draft = self.repository.get_draft(owner_id, draft_id)
        if draft is not None:
            if not draft.process_name or not draft.period:
                raise AdminValidationError({"details": "Enter the process name and submission period."})
            if not draft.selected_checks or not draft.companies:
                raise AdminValidationError({"configuration": "Select at least one validation check and add at least one company."})
        try:
            return self.repository.create_submission(owner_id, draft_id, version, key)
        except KeyError as exc:
            raise AdminNotFound("The draft could not be found.") from exc
        except ValueError as exc:
            raise AdminValidationError({"configuration": str(exc)}) from exc

    def update_submission(self, actor: Principal, submission_id: str, version: int, status: str, checks: tuple[str, ...], rules_filename: str | None = None, rules_contents: bytes | None = None, process_name: str | None = None, period: str | None = None) -> SubmissionConfig:
        actor_id = self._authorize(actor)
        fields = self._required_fields({"process_name": (process_name, "a process name"), "period": (period, "a submission period")})
        if not isinstance(status, str) or status not in {"open", "closed"}:
            raise AdminValidationError({"status": "Choose Open or Closed."})
        rules = None
        if rules_filename is not None or rules_contents is not None:
            rules_filename = self._filename(rules_filename, "rules", (".yaml", ".yml"))
            rules_contents = self._file_contents(rules_contents, "rules", 10 * 1024 * 1024, "YAML file")
            try:
                self.file_validator.validate_rules(rules_contents)
            except ValueError as exc:
                raise AdminValidationError({"rules": str(exc)}) from exc
            rules = (rules_filename, rules_contents)
        try:
            return self.repository.update_submission(actor_id, submission_id, version, process_name=fields["process_name"], period=fields["period"], status=status, checks=self._checks(checks), rules=rules)
        except KeyError as exc:
            raise AdminNotFound("The submission could not be found.") from exc

    def remove_submission(self, actor: Principal, submission_id: str, version: int) -> None:
        actor_id = self._authorize(actor)
        try:
            self.repository.remove_submission(actor_id, submission_id, version)
        except KeyError as exc:
            raise AdminNotFound("The submission could not be found.") from exc

    def update_company(self, actor: Principal, submission_id: str, company_id: str, version: int, name: str, email_pattern: str, filename: str | None = None, contents: bytes | None = None) -> SubmissionConfig:
        self._authorize(actor)
        name, email_pattern = self._company_fields(name, email_pattern)
        template = None
        if filename is not None or contents is not None:
            filename = self._filename(filename, "template", (".xlsx",))
            contents = self._file_contents(contents, "template", 100 * 1024 * 1024, "Excel template")
            template = (filename, contents)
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

