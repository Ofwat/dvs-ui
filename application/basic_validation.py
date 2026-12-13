"""Stable application API for starting and polling basic validation jobs."""

from __future__ import annotations

from dataclasses import dataclass
from math import ceil
from typing import Protocol

from application.basic_validation_models import (
    MAX_ESTIMATED_SECONDS,
    BasicValidationPoll,
    BasicValidationRequest,
)

_ESTIMATE_BASE_SECONDS = 45
_ESTIMATE_SECONDS_PER_MEGABYTE = 60


class BasicValidationJobs(Protocol):
    """Job transport port implemented by local workers or a future durable queue."""

    def validate_request(self, request: BasicValidationRequest) -> None: ...

    def find_operation(self, owner_id: str, operation_id: str) -> str | None: ...

    def submit(self, owner_id: str, request: BasicValidationRequest) -> str: ...

    def replace(
        self,
        owner_id: str,
        request: BasicValidationRequest,
        operation_id: str | None = None,
    ) -> str: ...

    def poll(self, owner_id: str, job_id: str) -> BasicValidationPoll: ...

    def cancel(self, owner_id: str, job_id: str) -> bool: ...


@dataclass(frozen=True)
class BasicValidationApplication:
    """Use cases for the basic validation flow, independent of Dash and transport."""

    jobs: BasicValidationJobs

    def start(
        self,
        owner_id: str,
        request: BasicValidationRequest,
        *,
        operation_id: str | None = None,
    ) -> str:
        if operation_id is not None:
            if (
                not isinstance(operation_id, str)
                or len(operation_id) != 32
                or any(character not in "0123456789abcdef" for character in operation_id)
            ):
                raise ValueError("The validation operation identifier is invalid.")
            existing_job_id = self.jobs.find_operation(owner_id, operation_id)
            if existing_job_id is not None:
                return existing_job_id
        self.jobs.validate_request(request)
        if operation_id is None:
            return self.jobs.replace(owner_id, request)
        return self.jobs.replace(owner_id, request, operation_id=operation_id)

    def poll(self, owner_id: str, job_id: str) -> BasicValidationPoll:
        return self.jobs.poll(owner_id, job_id)

    def cancel(self, owner_id: str, job_id: str) -> bool:
        return self.jobs.cancel(owner_id, job_id)

    def shutdown(self) -> None:
        """Close the backing adapter when the desktop application exits."""
        shutdown = getattr(self.jobs, "shutdown", None)
        if callable(shutdown):
            shutdown()


def estimate_validation_seconds(request: BasicValidationRequest) -> int:
    """Return a conservative size-based estimate for display, never job control."""
    encoded_size = 0
    for contents in (request.candidate_contents, request.template_contents):
        if not isinstance(contents, str):
            continue
        payload = contents.partition(",")[2]
        if not payload:
            continue
        padding = len(payload) - len(payload.rstrip("="))
        encoded_size += max(0, (len(payload) * 3 // 4) - padding)
    return _estimate_seconds_for_bytes(encoded_size)


def _estimate_seconds_for_bytes(size_bytes: int) -> int:
    """Add a startup allowance and a conservative processing allowance per MB."""
    if isinstance(size_bytes, bool) or not isinstance(size_bytes, int):
        size_bytes = 0
    size_bytes = max(0, size_bytes)
    processing_seconds = (
        size_bytes * _ESTIMATE_SECONDS_PER_MEGABYTE + 999_999
    ) // 1_000_000
    return min(
        MAX_ESTIMATED_SECONDS,
        _ESTIMATE_BASE_SECONDS + processing_seconds,
    )
