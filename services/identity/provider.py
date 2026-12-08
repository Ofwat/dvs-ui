from __future__ import annotations

from typing import Any, Mapping

import requests

from .models import Principal
from .errors import AuthenticationError
from .settings import IdentitySettings


class MicrosoftGraphProfileClient:
    """Small stateless Graph API adapter for signed-in user profiles."""

    PROFILE_URL = "https://graph.microsoft.com/v1.0/me"

    def __init__(self, *, http_get=requests.get):
        self._http_get = http_get

    def get_profile(self, access_token: str, *, expected_object_id: str | None = None) -> dict[str, Any] | None:
        try:
            response = self._http_get(
                self.PROFILE_URL,
                headers={"Authorization": f"Bearer {access_token}"},
                params={"$select": "id,displayName,mail,userPrincipalName,companyName"},
                timeout=(3, 8),
            )
            if not response.ok:
                return None
            profile = response.json()
        except (requests.RequestException, ValueError, TypeError):
            return None
        if not isinstance(profile, dict):
            return None
        if expected_object_id and str(profile.get("id", "")).casefold() != expected_object_id.casefold():
            return None
        return profile


def _principal_from_graph_profile(
    profile: Mapping[str, Any], *, tenant_id: str, fallback_email: str = "", fallback_name: str = ""
) -> Principal:
    email = str(profile.get("mail") or profile.get("userPrincipalName") or fallback_email).strip()
    display_name = str(profile.get("displayName") or fallback_name or email or "User").strip()
    object_id = str(profile.get("id") or "").strip()
    if not email or not object_id or not tenant_id:
        raise AuthenticationError("Microsoft did not return a usable email, tenant and user ID.")
    return Principal(
        tenant_id=tenant_id,
        object_id=object_id,
        email=email,
        display_name=display_name,
        company_name=str(profile.get("companyName") or "").strip(),
        role="admin" if email.casefold().endswith("@ofwat.gov.uk") else "user",
        auth_method="entra",
    )


class EntraWebIdentityProvider:
    """Confidential-client auth-code adapter used by deployed web applications."""

    SCOPES = ["openid", "profile", "email", "User.Read"]

    def __init__(self, settings: IdentitySettings, graph: MicrosoftGraphProfileClient):
        self._settings = settings
        self._graph = graph

    def begin_sign_in(self) -> dict[str, Any]:
        if not self._settings.entra_web_configured:
            raise AuthenticationError("Microsoft web sign-in is not configured.")
        try:
            import msal
        except ImportError as exc:
            raise AuthenticationError("Microsoft sign-in support is not installed.") from exc
        flow = self._client(msal).initiate_auth_code_flow(
            scopes=self.SCOPES,
            redirect_uri=self._settings.redirect_uri,
            response_mode="query",
            prompt="select_account",
        )
        if not flow.get("auth_uri") or flow.get("error"):
            raise AuthenticationError("Microsoft sign-in could not be started.")
        return flow

    def complete_sign_in(self, flow: Mapping[str, Any], response: Mapping[str, Any]) -> Principal:
        try:
            import msal

            result = self._client(msal).acquire_token_by_auth_code_flow(dict(flow), response)
        except (ValueError, TypeError) as exc:
            raise AuthenticationError("The sign-in response could not be verified. Please try again.") from exc
        except ImportError as exc:
            raise AuthenticationError("Microsoft sign-in support is not installed.") from exc
        if not isinstance(result, dict) or "access_token" not in result:
            raise AuthenticationError("Microsoft sign-in failed. Please try again.")

        claims = result.get("id_token_claims")
        if not isinstance(claims, dict):
            raise AuthenticationError("Microsoft did not return a user identity.")
        tenant_id = str(claims.get("tid", ""))
        object_id = str(claims.get("oid", ""))
        if not tenant_id or not object_id:
            raise AuthenticationError("Microsoft did not return a stable user identity.")
        if tenant_id.casefold() != self._settings.tenant_id.casefold():
            raise AuthenticationError("This account is not from the configured organisation.")

        profile = self._graph.get_profile(result["access_token"], expected_object_id=object_id) or {}
        return _principal_from_graph_profile(
            profile,
            tenant_id=tenant_id,
            fallback_email=str(claims.get("preferred_username") or claims.get("email") or ""),
            fallback_name=str(claims.get("name") or ""),
        )

    def _client(self, msal_module):
        authority = f"https://login.microsoftonline.com/{self._settings.tenant_id}"
        return msal_module.ConfidentialClientApplication(
            self._settings.client_id,
            authority=authority,
            client_credential=self._settings.client_secret,
        )


class LocalInteractiveIdentityProvider:
    """Public-client browser login for one local developer; never used in Azure."""

    GRAPH_SCOPE = "https://graph.microsoft.com/.default"

    def __init__(self, settings: IdentitySettings, graph: MicrosoftGraphProfileClient):
        self._settings = settings
        self._graph = graph

    def authenticate(self) -> Principal:
        if self._settings.environment != "local":
            raise AuthenticationError("Interactive browser sign-in is only available locally.")
        try:
            from azure.identity import InteractiveBrowserCredential
        except ImportError as exc:
            raise AuthenticationError("Local Microsoft sign-in support is not installed.") from exc

        options: dict[str, str] = {}
        if self._settings.tenant_id:
            options["tenant_id"] = self._settings.tenant_id
        if self._settings.client_id:
            options["client_id"] = self._settings.client_id

        credential = InteractiveBrowserCredential(**options)
        try:
            record = credential.authenticate(scopes=[self.GRAPH_SCOPE])
            token = credential.get_token(self.GRAPH_SCOPE)
            profile = self._graph.get_profile(token.token)
        except Exception as exc:
            raise AuthenticationError("Microsoft sign-in or profile lookup failed. Please try again.") from exc
        finally:
            credential.close()
        if not profile:
            raise AuthenticationError("Microsoft did not return your user profile. Please try again.")
        return _principal_from_graph_profile(profile, tenant_id=str(getattr(record, "tenant_id", "")))


class LocalAccountProvider:
    """Creates the explicitly labelled local-only development identity."""

    @staticmethod
    def create() -> Principal:
        from uuid import uuid4

        return Principal(
            tenant_id="local",
            object_id=uuid4().hex,
            email="local-admin@localhost",
            display_name="Local developer",
            company_name="Local development",
            role="admin",
            auth_method="local",
        )
