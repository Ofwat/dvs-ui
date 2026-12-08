"""User identity for the Validation Service web application."""

from .application import IdentityApplicationPort, IdentityService, SignInOptions
from .errors import AuthenticationError
from .models import Principal
from .provider import (
    EntraWebIdentityProvider,
    LocalAccountProvider,
    LocalInteractiveIdentityProvider,
    MicrosoftGraphProfileClient,
)
from .settings import IdentitySettings
from .web import authenticated_action, current_principal, current_session_scope, log_page_view, register_identity_routes

__all__ = [
    "EntraWebIdentityProvider",
    "AuthenticationError",
    "IdentityApplicationPort",
    "IdentityService",
    "IdentitySettings",
    "LocalAccountProvider",
    "LocalInteractiveIdentityProvider",
    "MicrosoftGraphProfileClient",
    "Principal",
    "SignInOptions",
    "authenticated_action",
    "current_principal",
    "current_session_scope",
    "log_page_view",
    "register_identity_routes",
]
