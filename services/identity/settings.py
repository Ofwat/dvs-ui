from __future__ import annotations

from dataclasses import dataclass, field
import os


@dataclass(frozen=True)
class IdentitySettings:
    """Identity configuration assembled once at the application composition root."""

    environment: str
    tenant_id: str
    client_id: str
    client_secret: str = field(repr=False)
    redirect_uri: str
    local_bypass_enabled: bool

    @property
    def entra_web_configured(self) -> bool:
        return bool(self.tenant_id and self.client_id and self.client_secret and self.redirect_uri)

    @property
    def local_entra_configured(self) -> bool:
        return self.environment == "local" and bool(self.redirect_uri)

    @classmethod
    def from_environment(cls) -> IdentitySettings:
        default_environment = "production" if os.getenv("WEBSITE_SITE_NAME") else "local"
        environment = os.getenv("APP_ENV", default_environment).strip().casefold()
        redirect_uri = os.getenv("ENTRA_REDIRECT_URI", "").strip()
        if environment == "local":
            redirect_uri = redirect_uri or "http://localhost:8050"
        return cls(
            environment=environment,
            tenant_id=(os.getenv("ENTRA_TENANT_ID") or os.getenv("AZURE_TENANT_ID", "")).strip(),
            client_id=(os.getenv("ENTRA_CLIENT_ID") or os.getenv("AZURE_CLIENT_ID", "")).strip(),
            client_secret=(os.getenv("ENTRA_CLIENT_SECRET") or os.getenv("AZURE_CLIENT_SECRET", "")).strip(),
            redirect_uri=redirect_uri,
            local_bypass_enabled=(
                environment == "local"
                and not os.getenv("WEBSITE_SITE_NAME")
                and os.getenv("LOCAL_AUTH_BYPASS_ENABLED", "true").strip().casefold() in {"1", "true", "yes"}
            ),
        )
