from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Mapping, Protocol

from .models import Principal
from .errors import AuthenticationError
from .settings import IdentitySettings


@dataclass(frozen=True)
class SignInOptions:
    """Presentation-safe sign-in capabilities; contains no provider configuration."""

    microsoft_enabled: bool
    local_account_enabled: bool
    local_development: bool


@dataclass(frozen=True)
class RedirectSignIn:
    authorization_uri: str
    flow: Mapping[str, Any]


@dataclass(frozen=True)
class AuthenticatedSignIn:
    principal: Principal


SignInStart = RedirectSignIn | AuthenticatedSignIn


class WebSignInPort(Protocol):
    def begin_sign_in(self) -> dict[str, Any]: ...

    def complete_sign_in(self, flow: Mapping[str, Any], response: Mapping[str, Any]) -> Principal: ...


class LocalAccountPort(Protocol):
    def create(self) -> Principal: ...


class IdentityApplicationPort(Protocol):
    def sign_in_options(self) -> SignInOptions: ...

    def begin_sign_in(self) -> SignInStart: ...

    def complete_sign_in(self, flow: Mapping[str, Any], response: Mapping[str, Any]) -> Principal: ...

    def create_local_account(self) -> Principal: ...


class IdentityService:
    """Application API coordinating identity providers without exposing their settings."""

    def __init__(
        self,
        settings: IdentitySettings,
        web_sign_in: WebSignInPort,
        local_browser_sign_in: WebSignInPort,
        local_account: LocalAccountPort,
    ):
        self._settings = settings
        self._web_sign_in = web_sign_in
        self._local_browser_sign_in = local_browser_sign_in
        self._local_account = local_account

    def sign_in_options(self) -> SignInOptions:
        local = self._settings.environment == "local"
        return SignInOptions(
            microsoft_enabled=self._settings.entra_web_configured or self._settings.local_entra_configured,
            local_account_enabled=self._settings.local_bypass_enabled,
            local_development=local,
        )

    def begin_sign_in(self) -> SignInStart:
        if self._settings.environment == "local":
            if not self._settings.local_entra_configured:
                raise AuthenticationError("Microsoft sign-in is not configured for local use.")
            flow = self._local_browser_sign_in.begin_sign_in()
            authorization_uri = str(flow.get("auth_uri", ""))
            if not authorization_uri:
                raise AuthenticationError("Microsoft sign-in could not be started.")
            return RedirectSignIn(authorization_uri, flow)
        if self._settings.entra_web_configured:
            flow = self._web_sign_in.begin_sign_in()
            authorization_uri = str(flow.get("auth_uri", ""))
            if not authorization_uri:
                raise AuthenticationError("Microsoft sign-in could not be started.")
            return RedirectSignIn(authorization_uri, flow)
        raise AuthenticationError("Microsoft sign-in is not configured for this environment.")

    def complete_sign_in(self, flow: Mapping[str, Any], response: Mapping[str, Any]) -> Principal:
        if self._settings.environment == "local":
            return self._local_browser_sign_in.complete_sign_in(flow, response)
        return self._web_sign_in.complete_sign_in(flow, response)

    def create_local_account(self) -> Principal:
        if not self._settings.local_bypass_enabled:
            raise AuthenticationError("Local account sign-in is not available.")
        return self._local_account.create()
