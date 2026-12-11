"""Authorization rules for public-flow contexts backed by configuration."""

from collections.abc import Callable

from services.identity.models import Principal

from .state_machine import FlowContext


def can_access_context(
    context: FlowContext | None,
    principal: Principal | None,
    company_access: Callable[[str, str, str], bool] | None = None,
) -> bool:
    """Authorize configured company contexts by the caller's verified email."""
    if principal is None:
        return False
    if context and context.submission and context.submission.company_id:
        if company_access is None:
            return False
        return company_access(
            context.submission_id,
            context.submission.company_id,
            principal.email,
        )
    return True
