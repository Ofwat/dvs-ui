"""Pure transitions for administrator submission setup and editing."""

from enum import Enum


class AdminState(str, Enum):
    SUBMISSION_LIST = "submission_list"
    CREATE_DETAILS = "create_details"
    UPLOAD_RULES = "upload_rules"
    SELECT_CHECKS = "select_checks"
    CONFIGURE_COMPANIES = "configure_companies"
    ADD_COMPANY = "add_company"
    ADD_EXISTING_COMPANY = "add_existing_company"
    SUBMISSION_CREATED = "submission_created"
    EDIT_SUBMISSION = "edit_submission"
    EDIT_COMPANY = "edit_company"
    CONFIRM_REMOVE_COMPANY = "confirm_remove_company"
    CONFIRM_REMOVE_SUBMISSION = "confirm_remove_submission"
    TEST_SUBMISSION = "test_submission"


class AdminEvent(str, Enum):
    ADD_SUBMISSION = "add_submission"
    DETAILS_SAVED = "details_saved"
    RULES_STEP_COMPLETED = "rules_step_completed"
    CHECKS_SAVED = "checks_saved"
    ADD_COMPANY = "add_company"
    COMPANY_SAVED = "company_saved"
    EXISTING_COMPANY_SAVED = "existing_company_saved"
    CREATE_SUBMISSION = "create_submission"
    SAVE_SUBMISSION = "save_submission"
    CONFIRM_REMOVAL = "confirm_removal"
    CANCEL_DRAFT = "cancel_draft"
    MANAGE = "manage"
    EDIT_COMPANY = "edit_company"
    REMOVE_COMPANY = "remove_company"
    REMOVE_SUBMISSION = "remove_submission"
    CANCEL_REMOVE = "cancel_remove"
    CANCEL_REMOVE_SUBMISSION = "cancel_remove_submission"
    CONFIRM_SUBMISSION_REMOVAL = "confirm_submission_removal"
    TEST = "test"
    BACK = "back"


_TRANSITIONS = {
    (AdminState.SUBMISSION_LIST, AdminEvent.ADD_SUBMISSION): AdminState.CREATE_DETAILS,
    (AdminState.CREATE_DETAILS, AdminEvent.DETAILS_SAVED): AdminState.UPLOAD_RULES,
    (AdminState.CREATE_DETAILS, AdminEvent.BACK): AdminState.SUBMISSION_LIST,
    (AdminState.UPLOAD_RULES, AdminEvent.RULES_STEP_COMPLETED): AdminState.SELECT_CHECKS,
    (AdminState.UPLOAD_RULES, AdminEvent.BACK): AdminState.CREATE_DETAILS,
    (AdminState.SELECT_CHECKS, AdminEvent.CHECKS_SAVED): AdminState.CONFIGURE_COMPANIES,
    (AdminState.SELECT_CHECKS, AdminEvent.BACK): AdminState.UPLOAD_RULES,
    (AdminState.CONFIGURE_COMPANIES, AdminEvent.ADD_COMPANY): AdminState.ADD_COMPANY,
    (AdminState.CONFIGURE_COMPANIES, AdminEvent.BACK): AdminState.SELECT_CHECKS,
    (AdminState.ADD_COMPANY, AdminEvent.COMPANY_SAVED): AdminState.CONFIGURE_COMPANIES,
    (AdminState.ADD_COMPANY, AdminEvent.BACK): AdminState.CONFIGURE_COMPANIES,
    (AdminState.ADD_COMPANY, AdminEvent.CANCEL_DRAFT): AdminState.SUBMISSION_LIST,
    (AdminState.CONFIGURE_COMPANIES, AdminEvent.CANCEL_DRAFT): AdminState.SUBMISSION_LIST,
    (AdminState.SELECT_CHECKS, AdminEvent.CANCEL_DRAFT): AdminState.SUBMISSION_LIST,
    (AdminState.UPLOAD_RULES, AdminEvent.CANCEL_DRAFT): AdminState.SUBMISSION_LIST,
    (AdminState.CREATE_DETAILS, AdminEvent.CANCEL_DRAFT): AdminState.SUBMISSION_LIST,
    (AdminState.SUBMISSION_LIST, AdminEvent.MANAGE): AdminState.EDIT_SUBMISSION,
    (AdminState.CONFIGURE_COMPANIES, AdminEvent.CREATE_SUBMISSION): AdminState.SUBMISSION_CREATED,
    (AdminState.EDIT_SUBMISSION, AdminEvent.SAVE_SUBMISSION): AdminState.EDIT_SUBMISSION,
    (AdminState.EDIT_SUBMISSION, AdminEvent.REMOVE_SUBMISSION): AdminState.CONFIRM_REMOVE_SUBMISSION,
    (AdminState.CONFIRM_REMOVE_SUBMISSION, AdminEvent.CANCEL_REMOVE_SUBMISSION): AdminState.EDIT_SUBMISSION,
    (AdminState.CONFIRM_REMOVE_SUBMISSION, AdminEvent.CONFIRM_SUBMISSION_REMOVAL): AdminState.SUBMISSION_LIST,
    (AdminState.EDIT_SUBMISSION, AdminEvent.ADD_COMPANY): AdminState.ADD_EXISTING_COMPANY,
    (AdminState.ADD_EXISTING_COMPANY, AdminEvent.EXISTING_COMPANY_SAVED): AdminState.EDIT_SUBMISSION,
    (AdminState.ADD_EXISTING_COMPANY, AdminEvent.BACK): AdminState.EDIT_SUBMISSION,
    (AdminState.EDIT_SUBMISSION, AdminEvent.EDIT_COMPANY): AdminState.EDIT_COMPANY,
    (AdminState.EDIT_COMPANY, AdminEvent.COMPANY_SAVED): AdminState.EDIT_SUBMISSION,
    (AdminState.EDIT_COMPANY, AdminEvent.REMOVE_COMPANY): AdminState.CONFIRM_REMOVE_COMPANY,
    (AdminState.CONFIRM_REMOVE_COMPANY, AdminEvent.CANCEL_REMOVE): AdminState.EDIT_COMPANY,
    (AdminState.CONFIRM_REMOVE_COMPANY, AdminEvent.CONFIRM_REMOVAL): AdminState.EDIT_SUBMISSION,
    (AdminState.SUBMISSION_LIST, AdminEvent.TEST): AdminState.TEST_SUBMISSION,
}


def transition(state: AdminState, event: AdminEvent) -> AdminState:
    try:
        return _TRANSITIONS[(state, event)]
    except KeyError as exc:
        raise ValueError(f"Event {event.value!r} is not valid from state {state.value!r}.") from exc
