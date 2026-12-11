"""Authorization rules for public-flow contexts backed by configuration."""

from collections.abc import Callable

from services.identity.models import Principal

from .state_machine import FlowContext


def context_requires_admin(context: FlowContext | None) -> bool:
    """Admin test contexts always require an administrator on every request."""
    return bool(context and context.admin_test)


def can_access_context(
    context: FlowContext | None,
    principal: Principal | None,
    company_access: Callable[[str, str, str], bool] | None = None,
) -> bool:
    """Authorize admin tests as admins and public company contexts by verified email."""
    if principal is None:
        return False
    if context_requires_admin(context):
        return principal.role == "admin"
    if context and context.submission and context.submission.company_id and principal.role != "admin":
        if company_access is None:
            return False
        return company_access(
            context.submission_id,
            context.submission.company_id,
            principal.email,
        )
    return True
