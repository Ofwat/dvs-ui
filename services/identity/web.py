from __future__ import annotations

from functools import wraps
from typing import Any, Callable, TypeVar
from urllib.parse import quote, urlencode, urlsplit
from uuid import uuid4

from flask import Blueprint, current_app, redirect, request, session

from .application import AuthenticatedSignIn, IdentityApplicationPort
from .errors import AuthenticationError
from .models import Principal


F = TypeVar("F", bound=Callable[..., Any])


def authenticated_action(callback: F) -> F:
    """Require an identity at a Dash adapter boundary before running the action."""
    @wraps(callback)
    def wrapped(*args, **kwargs):
        if current_principal() is None:
            from dash.exceptions import PreventUpdate

            raise PreventUpdate
        return callback(*args, **kwargs)

    return wrapped  # type: ignore[return-value]


def current_principal() -> Principal | None:
    """Return the principal for this request's session; no process-wide user state."""
    try:
        return Principal.from_session(session.get("identity_principal"))
    except RuntimeError:
        return None


def current_session_scope() -> str:
    """Return a non-identifying, per-user or per-anonymous-browser ownership key."""
    principal = current_principal()
    if principal:
        return f"user:{principal.subject}"
    try:
        scope = session.get("anonymous_scope")
        if not isinstance(scope, str):
            scope = uuid4().hex
            session["anonymous_scope"] = scope
        return f"browser:{scope}"
    except RuntimeError:
        # Dash callback requests always have Flask context; this fallback keeps
        # direct unit use deterministic without creating shared process state.
        return "anonymous:unscoped"


def safe_local_path(value: str | None, fallback: str = "/") -> str:
    if not isinstance(value, str) or not value:
        return fallback
    if "\\" in value or any(ord(character) < 32 for character in value):
        return fallback
    try:
        parsed = urlsplit(value)
    except ValueError:
        return fallback
    if parsed.scheme or parsed.netloc or not parsed.path.startswith("/") or parsed.path.startswith("//"):
        return fallback
    return value


def _sign_in_error_path(error: str, next_path: str) -> str:
    """Keep the protected destination when sign-in needs to be retried."""
    return f"/auth?{urlencode({'error': error, 'next': safe_local_path(next_path)})}"


def _store_principal(principal: Principal) -> None:
    session.clear()
    session.permanent = True
    session["identity_principal"] = principal.to_session()
    from web.audit_log import record_request_event

    record_request_event("login_succeeded", status=principal.auth_method)
    current_app.logger.info(
        "User signed in",
        extra={"tenant_id": principal.tenant_id, "object_id": principal.object_id},
    )


def register_identity_routes(server, identity: IdentityApplicationPort) -> None:
    """Register login/logout routes. Per-user state lives only in Flask's signed session."""

    blueprint = Blueprint("identity", __name__)

    def complete_callback():
        flow = session.pop("entra_auth_flow", None)
        next_path = safe_local_path(session.pop("auth_next_path", None), "/")
        if not isinstance(flow, dict):
            from web.audit_log import record_request_event

            record_request_event("login_failed", status="expired_auth_flow")
            session.clear()
            return redirect(_sign_in_error_path("expired", next_path))
        try:
            principal = identity.complete_sign_in(flow, request.args.to_dict(flat=True))
        except AuthenticationError:
            from web.audit_log import record_request_event

            record_request_event("login_failed", status="authentication_error")
            session.clear()
            current_app.logger.info("Microsoft sign-in did not complete successfully")
            return redirect(_sign_in_error_path("signin", next_path))
        except Exception as exc:
            from web.audit_log import record_request_event

            record_request_event("login_failed", status=type(exc).__name__)
            session.clear()
            current_app.logger.warning("Microsoft sign-in callback failed (%s)", type(exc).__name__)
            return redirect(_sign_in_error_path("signin", next_path))

        _store_principal(principal)
        return redirect(next_path)

    @blueprint.before_app_request
    def local_root_callback():
        callback_uri = urlsplit(current_app.config.get("LOCAL_AUTH_REDIRECT_URI", ""))
        is_local_root_callback = (
            current_app.config.get("APP_ENV") == "local"
            and callback_uri.hostname == "localhost"
            and callback_uri.path in {"", "/"}
            and request.path == "/"
            and ("code" in request.args or "error" in request.args)
        )
        if is_local_root_callback:
            return complete_callback()
        return None

    @blueprint.get("/auth/login")
    def login():
        next_path = safe_local_path(request.args.get("next"), "/")
        if current_principal():
            return redirect(next_path)
        callback_uri = urlsplit(current_app.config.get("LOCAL_AUTH_REDIRECT_URI", ""))
        if (
            current_app.config.get("APP_ENV") == "local"
            and callback_uri.hostname == "localhost"
            and request.host.casefold() != callback_uri.netloc.casefold()
        ):
            return redirect(
                f"{callback_uri.scheme}://{callback_uri.netloc}/auth/login?next={quote(next_path, safe='')}"
            )
        try:
            result = identity.begin_sign_in()
        except AuthenticationError:
            from web.audit_log import record_request_event

            record_request_event("login_failed", status="authentication_error")
            return redirect(_sign_in_error_path("signin", next_path))
        except Exception as exc:
            from web.audit_log import record_request_event

            record_request_event("login_failed", status=type(exc).__name__)
            current_app.logger.warning("Could not start Microsoft sign-in (%s)", type(exc).__name__)
            return redirect(_sign_in_error_path("signin", next_path))

        if isinstance(result, AuthenticatedSignIn):
            _store_principal(result.principal)
            return redirect(next_path)

        session.clear()
        session.permanent = True
        session["entra_auth_flow"] = dict(result.flow)
        session["auth_next_path"] = next_path
        return redirect(result.authorization_uri)

    @blueprint.get("/auth/callback")
    def callback():
        return complete_callback()

    @blueprint.get("/auth/local")
    def local_admin_login():
        next_path = safe_local_path(request.args.get("next"), "/flow-preview/manage-submissions")
        try:
            principal = identity.create_local_account()
        except AuthenticationError:
            from web.audit_log import record_request_event

            record_request_event("login_failed", status="local_account_unavailable")
            return "Not found", 404
        _store_principal(principal)
        return redirect(next_path)

    @blueprint.get("/auth/logout")
    def logout():
        principal = current_principal()
        from web.audit_log import record_request_event

        record_request_event("signed_out", status=principal.auth_method if principal else "")
        if principal:
            current_app.logger.info(
                "User signed out",
                extra={"tenant_id": principal.tenant_id, "object_id": principal.object_id},
            )
        session.clear()
        return redirect("/")

    server.register_blueprint(blueprint)


def log_page_view(principal: Principal | None, pathname: str | None) -> None:
    if not pathname:
        return
    safe_path = pathname[:200].split("?", 1)[0]
    from web.audit_log import record_request_event

    record_request_event("page_view", page_path=safe_path)
    if principal is None:
        return
    current_app.logger.info(
        "Page viewed",
        extra={
            "event_type": "PAGE_VIEW",
            "tenant_id": principal.tenant_id,
            "object_id": principal.object_id,
            "page_path": safe_path,
        },
    )
