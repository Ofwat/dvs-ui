from __future__ import annotations

from dataclasses import dataclass


class AdminFlowError(Exception):
    """Base class for stable administrator-flow failures."""


class AdminAccessDenied(AdminFlowError):
    pass


class AdminNotFound(AdminFlowError):
    pass


class AdminValidationError(AdminFlowError):
    def __init__(self, errors: dict[str, str]):
        self.errors = errors
        super().__init__("The administrator input is invalid.")


class AdminConflict(AdminFlowError):
    pass


@dataclass(frozen=True)
class CompanyConfig:
    company_id: str
    name: str
    email_pattern: str
    template_filename: str
    last_login: str | None = None
    modified_at: str | None = None


@dataclass(frozen=True)
class SubmissionConfig:
    submission_id: str
    process_name: str
    period: str
    status: str
    rules_filename: str
    selected_checks: tuple[str, ...]
    version: int
    companies: tuple[CompanyConfig, ...]
    created_at: str = ""


@dataclass(frozen=True)
class SubmissionDraft:
    draft_id: str
    process_name: str
    period: str
    rules_filename: str
    has_rules: bool
    selected_checks: tuple[str, ...]
    version: int
    companies: tuple[CompanyConfig, ...]

