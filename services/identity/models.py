from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any


@dataclass(frozen=True)
class Principal:
    """Authenticated user identity safe to keep in the signed browser session."""

    tenant_id: str
    object_id: str
    email: str
    display_name: str
    company_name: str
    role: str
    auth_method: str = "entra"

    @property
    def subject(self) -> str:
        return f"{self.tenant_id}:{self.object_id}"

    def to_session(self) -> dict[str, str]:
        return asdict(self)

    @classmethod
    def from_session(cls, value: Any) -> Principal | None:
        if not isinstance(value, dict):
            return None
        required = ("tenant_id", "object_id", "email", "display_name", "company_name", "role")
        if any(not isinstance(value.get(key), str) for key in required):
            return None
        if value["role"] not in {"user", "admin"}:
            return None
        auth_method = value.get("auth_method", "entra")
        if not isinstance(auth_method, str) or auth_method not in {"entra", "local"}:
            return None
        return cls(**{key: value[key] for key in required}, auth_method=auth_method)

    def to_header_identity(self) -> dict[str, Any]:
        return {
            "signed_in": True,
            "display_name": self.display_name,
            "username": self.email,
            "organisation_name": self.company_name,
            "role": self.role,
            "auth_method": self.auth_method,
        }
