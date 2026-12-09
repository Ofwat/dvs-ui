"""Stable application API for starting and polling basic validation jobs."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from application.basic_validation_models import (
    BasicValidationPoll,
    BasicValidationRequest,
)


class BasicValidationJobs(Protocol):
    """Job transport port implemented by local workers or a future durable queue."""

    def validate_request(self, request: BasicValidationRequest) -> None: ...

    def submit(self, owner_id: str, request: BasicValidationRequest) -> str: ...

    def poll(self, owner_id: str, job_id: str) -> BasicValidationPoll: ...

    def cancel(self, owner_id: str, job_id: str) -> bool: ...


@dataclass(frozen=True)
class BasicValidationApplication:
    """Use cases for the basic validation flow, independent of Dash and transport."""

    jobs: BasicValidationJobs

    def start(self, owner_id: str, request: BasicValidationRequest) -> str:
        self.jobs.validate_request(request)
        return self.jobs.submit(owner_id, request)

    def poll(self, owner_id: str, job_id: str) -> BasicValidationPoll:
        return self.jobs.poll(owner_id, job_id)

    def cancel(self, owner_id: str, job_id: str) -> bool:
        return self.jobs.cancel(owner_id, job_id)

    def shutdown(self) -> None:
        """Close the backing adapter when the desktop application exits."""
        shutdown = getattr(self.jobs, "shutdown", None)
        if callable(shutdown):
            shutdown()
