"""Route mapping for restoring the managed flow from its session state."""

from __future__ import annotations

from .state_machine import FlowContext, FlowState
def back_path_for_context(context: FlowContext) -> str | None:
    """Return the safe previous-screen URL for states with a back action."""
    from .views import PUBLIC_FLOW_PATH, PUBLIC_FLOW_START_PATH

    if context.state is FlowState.ENTER_SUBMISSION_ID:
        return "/"
    if context.state in {FlowState.SUBMISSION_FOUND, FlowState.SUBMISSION_CLOSED}:
        if context.admin_test and context.submission:
            return f"/admin/submissions/{context.submission.submission_id}/test"
        return PUBLIC_FLOW_START_PATH
    if context.state is FlowState.VALIDATION_BUSY and context.validation_job_id and context.submission:
        return f"{PUBLIC_FLOW_PATH}/upload-workbook"
    if context.state in {FlowState.UPLOAD_WORKBOOK, FlowState.VALIDATION_BUSY, FlowState.SERVICE_ERROR} and context.submission:
        return f"{PUBLIC_FLOW_PATH}/submission-found"
    if context.state is FlowState.VALIDATING:
        return f"{PUBLIC_FLOW_PATH}/upload-workbook"
    if context.state is FlowState.VALIDATION_BUSY and context.validation_job_id and context.submission:
        return f"{PUBLIC_FLOW_PATH}/upload-workbook"
    if context.state in {FlowState.SUCCEEDED, FlowState.NEEDS_CHANGES} and context.submission:
        return f"{PUBLIC_FLOW_PATH}/upload-workbook"
    return None


def is_back_navigation(context: FlowContext, requested_path: str | None) -> bool:
    """Recognize an in-flow back link or browser Back to its previous step."""
    expected = back_path_for_context(context)
    requested = (requested_path or "").rstrip("/") or "/"
    if context.state in {FlowState.SUBMISSION_FOUND, FlowState.SUBMISSION_CLOSED}:
        if context.admin_test and context.submission:
            return requested == expected
        from .views import PUBLIC_FLOW_ENTRY_PATH

        return requested in {expected, PUBLIC_FLOW_ENTRY_PATH}
    return expected is not None and requested == expected


def path_for_context(context: FlowContext) -> str:
    """Return the canonical URL for the current public-flow state."""
    from .views import PUBLIC_FLOW_ENTRY_PATH, PUBLIC_FLOW_PATH, PUBLIC_FLOW_START_PATH

    if context.state is FlowState.START:
        return PUBLIC_FLOW_ENTRY_PATH
    if context.state in {FlowState.ENTER_SUBMISSION_ID, FlowState.LOOKING_UP_SUBMISSION}:
        return PUBLIC_FLOW_START_PATH
    if context.state is FlowState.SUBMISSION_FOUND:
        return f"{PUBLIC_FLOW_PATH}/submission-found"
    if context.state is FlowState.SUBMISSION_CLOSED:
        return f"{PUBLIC_FLOW_PATH}/closed"
    if context.state is FlowState.VALIDATING or (
        context.state is FlowState.VALIDATION_BUSY and context.validation_job_id
    ):
        return f"{PUBLIC_FLOW_PATH}/checking-workbook"
    if context.state is FlowState.SUCCEEDED:
        return f"{PUBLIC_FLOW_PATH}/success"
    if context.state is FlowState.NEEDS_CHANGES:
        return f"{PUBLIC_FLOW_PATH}/needs-changes"
    if context.state in {FlowState.SERVICE_ERROR, FlowState.UPLOAD_WORKBOOK} or (
        context.state is FlowState.VALIDATION_BUSY and not context.validation_job_id
    ):
        return f"{PUBLIC_FLOW_PATH}/upload-workbook"
    return PUBLIC_FLOW_ENTRY_PATH


def screen_for_context(context: FlowContext, requested_path: str | None = None) -> str:
    """Resolve the screen from session state, preserving valid result detail links."""
    from .views import PUBLIC_FLOW_PATH

    normalized_path = (requested_path or "").rstrip("/")
    if (
        normalized_path.startswith(f"{PUBLIC_FLOW_PATH}/results/")
        and context.state in {FlowState.SUCCEEDED, FlowState.NEEDS_CHANGES}
    ):
        return normalized_path.removeprefix(f"{PUBLIC_FLOW_PATH}/")
    return path_for_context(context).removeprefix(f"{PUBLIC_FLOW_PATH}/")
