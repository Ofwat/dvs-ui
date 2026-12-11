"""Composition-root selection for validation job infrastructure."""

from __future__ import annotations

from application.basic_validation import BasicValidationJobs


def build_validation_jobs(app_env: str) -> BasicValidationJobs:
    """Select local ephemeral jobs or the hosted durable adapter explicitly.

    Local selection deliberately avoids importing hosted SDK modules or checking
    Blob/SQL/Queue availability. Hosted environments fail closed if misconfigured.
    """
    if app_env.strip().casefold() == "local":
        from services.local_basic_validation_jobs import LocalBasicValidationJobs

        return LocalBasicValidationJobs()
    from services.azure_basic_validation_jobs import AzureBasicValidationJobs

    return AzureBasicValidationJobs.from_environment()
