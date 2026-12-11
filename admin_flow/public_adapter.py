"""Template read adapter for admin configured companies and public demo fixture."""

from public_flow.application import SampleSubmissionRepository, SampleTemplateRepository
from public_flow.state_machine import Submission
from .application import email_matches_pattern


class ConfiguredTemplateRepository:
    def __init__(self, admin_repository, demo_repository: SampleTemplateRepository | None = None):
        self._admin = admin_repository
        self._demo = demo_repository

    def get(self, owner_id: str, template_filename: str, company_id: str = "", submission_id: str = "") -> bytes:
        if company_id and submission_id:
            configured_name, contents = self._admin.get_template(submission_id, company_id)
            if configured_name != template_filename:
                raise FileNotFoundError("The configured workbook template could not be found.")
            return contents
        if self._demo is None:
            raise FileNotFoundError("The configured workbook template could not be found.")
        return self._demo.get(owner_id, template_filename)


class ConfiguredSubmissionRepository:
    def __init__(self, admin_repository, demo_repository: SampleSubmissionRepository | None = None):
        self._admin = admin_repository
        self._demo = demo_repository

    def find(self, owner_id: str, submission_id: str, company_id: str = "", submitter_email: str = ""):
        config = self._admin.get_submission(submission_id)
        if config is not None:
            if company_id:
                companies = [item for item in config.companies if item.company_id == company_id]
                if submitter_email:
                    companies = [item for item in companies if email_matches_pattern(submitter_email, item.email_pattern)]
            elif submitter_email:
                companies = [
                    item for item in config.companies
                    if email_matches_pattern(submitter_email, item.email_pattern)
                ]
            else:
                companies = []
            if len(companies) != 1:
                return None
            company = companies[0]
            return Submission(
                config.submission_id,
                config.process_name,
                config.period,
                company.name,
                company.template_filename,
                config.status,
                company.company_id,
                config.selected_checks,
            )
        return self._demo.find(owner_id, submission_id) if self._demo is not None else None

    def record_company_login(self, owner_id: str, submission_id: str, company_id: str, submitter_email: str) -> None:
        """Persist last-login only after the verified email matches the company."""
        config = self._admin.get_submission(submission_id)
        if config is None:
            return
        matched = self.find(owner_id, submission_id, company_id, submitter_email)
        if matched is None:
            return
        self._admin.record_company_login(submission_id, company_id)
