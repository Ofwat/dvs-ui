"""Template read adapter for admin configured companies and public demo fixture."""

from public_flow.application import SampleSubmissionRepository, SampleTemplateRepository
from public_flow.state_machine import Submission


class ConfiguredTemplateRepository:
    def __init__(self, admin_repository, demo_repository: SampleTemplateRepository):
        self._admin = admin_repository
        self._demo = demo_repository

    def get(self, owner_id: str, template_filename: str, company_id: str = "", submission_id: str = "") -> bytes:
        if company_id and submission_id:
            configured_name, contents = self._admin.get_template(submission_id, company_id)
            if configured_name != template_filename:
                raise FileNotFoundError("The configured workbook template could not be found.")
            return contents
        return self._demo.get(owner_id, template_filename)


class ConfiguredSubmissionRepository:
    def __init__(self, admin_repository, demo_repository: SampleSubmissionRepository):
        self._admin = admin_repository
        self._demo = demo_repository

    def find(self, owner_id: str, submission_id: str, company_id: str = ""):
        if company_id:
            config = self._admin.get_submission(submission_id)
            if config is None:
                return None
            company = next((item for item in config.companies if item.company_id == company_id), None)
            if company is None:
                return None
            return Submission(config.submission_id, config.process_name, config.period, company.name, company.template_filename, config.status, company.company_id)
        return self._demo.find(owner_id, submission_id)
